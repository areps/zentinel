import json
import os
import tempfile
import unittest

from zentinel import __main__ as agent
from zentinel import config, discord
from zentinel.alerts import Alert, Condition, Event
from zentinel.pipeline import Pipeline

EXAMPLE = os.path.join(os.path.dirname(__file__), "..", "config", "zentinel.example.json")


class Temporary(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.state = os.path.join(self.folder, "state.json")


class PipelineRules(Temporary):
    def full(self, severity="medium"):
        return [Condition("spool", severity, "Spool", {"used_percent": 85})]

    def test_condition_is_reported_once_then_cleared(self):
        pipeline = Pipeline(self.state)
        self.assertEqual([a.status for a in pipeline.process("spool", self.full(), [])], ["raised"])
        self.assertEqual(pipeline.process("spool", self.full(), []), [])
        self.assertEqual([a.status for a in pipeline.process("spool", self.full("high"), [])], ["raised"])
        self.assertEqual([a.status for a in pipeline.process("spool", [], [])], ["cleared"])

    def test_many_standing_problems_give_one_summary(self):
        problems = [Condition(f"health:{n}", "medium", "Exception", {}) for n in range(20)]
        pipeline = Pipeline(self.state)
        alerts = pipeline.process("health", problems, [])
        self.assertEqual([(a.title, a.fields["count"]) for a in alerts], [("Standing problems at start", 20)])
        extra = problems + [Condition("health:new", "high", "Exception", {})]
        self.assertEqual(len(pipeline.process("health", extra, [])), 1)

    def test_events_are_not_repeated_and_survive_restart(self):
        event = [Event("message:abc", "high", "Console message", {"message_id": "ICH408I"})]
        pipeline = Pipeline(self.state)
        self.assertEqual(len(pipeline.process("messages", [], event)), 1)
        pipeline.save()
        again = Pipeline(self.state)
        self.assertEqual(again.process("messages", [], event), [])
        self.assertEqual(len(again.pending()), 1)

    def test_severity_going_up_and_down_alerts_only_on_a_new_worst(self):
        pipeline = Pipeline(self.state)
        raised = [len(pipeline.process("spool", self.full(level), [])) for level in ("medium", "high", "medium", "high")]
        self.assertEqual(raised, [1, 1, 0, 0])

    def test_one_broken_collector_does_not_stop_the_others(self):
        def broken(_):
            raise ValueError("boom")

        def working(_):
            return [Condition("spool", "high", "Spool", {})], []

        settings = {"collectors": {"health": {}, "spool": {}}}
        pipeline = Pipeline(self.state)
        with self.assertLogs("zentinel", "WARNING"):
            alerts = agent.collect_once(settings, pipeline, {"health": broken, "spool": working})
        self.assertEqual([a.title for a in alerts], ["Collector is not working", "Spool"])
        with self.assertLogs("zentinel", "WARNING"):
            self.assertEqual(agent.collect_once(settings, pipeline, {"health": broken, "spool": working}), [])


class FakeConnection:
    def __init__(self, replies, seen):
        self.replies, self.seen = replies, seen

    def request(self, method, path, body, headers):
        self.seen.append((method, path, json.loads(body), headers))

    def getresponse(self):
        status, answer = self.replies.pop(0)

        class Response:
            def read(self):
                return answer

        response = Response()
        response.status = status
        return response

    def close(self):
        pass


class Sending(Temporary):
    def sender(self, *replies):
        token = os.path.join(self.folder, "token")
        with open(token, "w", encoding="utf-8") as handle:
            handle.write("test-token\n")
        os.chmod(token, 0o600)
        self.seen, self.waits = [], []
        replies = list(replies)
        return discord.Sender("123", token, connect=lambda: FakeConnection(replies, self.seen), sleep=self.waits.append)

    def test_request_shape_and_no_pings(self):
        self.assertTrue(self.sender((200, b"{}")).send("hello @everyone"))
        method, path, body, headers = self.seen[0]
        self.assertEqual((method, path), ("POST", "/api/v10/channels/123/messages"))
        self.assertEqual(body["allowed_mentions"], {"parse": []})
        self.assertEqual(headers["Authorization"], "Bot test-token")
        self.assertTrue(headers["User-Agent"].startswith("DiscordBot ("))

    def test_rate_limit_waits_and_retries(self):
        sender = self.sender((429, b'{"retry_after": 1.5}'), (200, b"{}"))
        self.assertTrue(sender.send("x"))
        self.assertEqual(self.waits, [1.5])

    def test_bad_token_stops_without_retrying(self):
        with self.assertRaises(discord.FatalSendError):
            self.sender((401, b"{}")).send("x")
        self.assertEqual(len(self.seen), 1)

    def test_server_error_keeps_the_alert_for_later(self):
        self.assertFalse(self.sender((502, b"")).send("x"))

    def test_failed_delivery_keeps_the_unsent_alerts(self):
        replies = iter([True, False])

        class Flaky:
            def send(self, *_):
                return next(replies)

        pipeline = Pipeline(self.state)
        pipeline.process("messages", [], [Event(f"e{n}", "low", "T" * 100, {}) for n in range(40)])
        first = next(discord.batches(pipeline.pending(), "DEVLPAR"))[1]
        with self.assertLogs("zentinel", "WARNING"):
            agent.deliver({"system_alias": "DEVLPAR"}, pipeline, Flaky())
        self.assertEqual(len(pipeline.pending()), 40 - first)

    def test_each_subject_goes_to_its_channel(self):
        sent = []

        class Recorder:
            def send(self, text, channel):
                sent.append((channel, text))
                return channel != "2"  # this one channel is failing

        pipeline = Pipeline(self.state)
        pipeline.process("messages", [], [
            Event("a", "high", "Console message", {"message_id": "ICH408I"}),
            Event("b", "high", "Console message", {"message_id": "IRA200E"}),
            Event("c", "medium", "Console message", {"message_id": "IEF450I"}),
        ])
        pipeline.process("spool", [Condition("spool", "high", "Spool", {})], [])
        self.assertEqual([a.topic for a in pipeline.pending()], ["security", "performance", "health", "performance"])
        settings = {"system_alias": "DEVLPAR", "discord": {"channels": {"security": "1", "performance": "2"}}}
        with self.assertLogs("zentinel", "WARNING"):
            agent.deliver(settings, pipeline, Recorder())
        self.assertEqual([channel for channel, _ in sent], ["1", "2", None])
        self.assertEqual([a.topic for a in pipeline.pending()], ["performance", "performance"])

    def test_a_refused_channel_does_not_silence_the_others(self):
        class OneRefused:
            def send(self, text, channel):
                if channel == "1":
                    raise discord.FatalSendError("Discord refused the request with HTTP 403")
                return True

        pipeline = Pipeline(self.state)
        pipeline.process("messages", [], [Event("a", "high", "Console message", {"message_id": "ICH408I"})])
        pipeline.process("spool", [Condition("spool", "high", "Spool", {})], [])
        settings = {"system_alias": "DEVLPAR", "discord": {"channels": {"security": "1", "performance": "2"}}}
        with self.assertLogs("zentinel", "ERROR"), self.assertRaises(discord.FatalSendError):
            agent.deliver(settings, pipeline, OneRefused())
        self.assertEqual([a.topic for a in pipeline.pending()], ["security"])

    def test_alert_queued_before_topics_existed_still_loads(self):
        old = {"status": "event", "severity": "low", "title": "T", "fields": {}, "time": "x"}
        self.assertEqual(Alert.from_dict(old).topic, "health")

    def test_bad_token_file_is_refused_without_echoing_it(self):
        path = os.path.join(self.folder, "bad")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("# note\nFAKE-SECRET\n")
        os.chmod(path, 0o600)
        with self.assertRaises(discord.FatalSendError) as caught:
            discord.read_token(path)
        self.assertNotIn("FAKE-SECRET", str(caught.exception))

    def test_batches_stay_under_the_limit_and_lose_nothing(self):
        alerts = [Alert("event", "low", "T" * 100, {}, "2026-01-01 00:00:00") for _ in range(60)]
        messages = list(discord.batches(alerts, "DEVLPAR"))
        self.assertEqual(sum(count for _, count in messages), 60)
        self.assertTrue(all(len(text) <= 2000 for text, _ in messages))


class Configuration(unittest.TestCase):
    def test_example_is_valid(self):
        config.load(EXAMPLE)

    def test_token_and_bad_job_names_are_rejected(self):
        settings = config.load(EXAMPLE)
        settings["discord"]["token"] = "abc"
        with self.assertRaises(config.ConfigError):
            config.check(settings)
        del settings["discord"]["token"]
        for name, value in (("interval_seconds", 60.5), ("interval_seconds", "120")):
            with self.assertRaises(config.ConfigError):
                config.check(dict(settings, **{name: value}))
        for collectors in ({"spool": True}, {"health": {"severities": ["MED"]}}, {"health": {"severities": "high"}},
                           {"messages": {"message_ids": ["ICH408I"]}}):
            with self.assertRaises(config.ConfigError):
                config.check(dict(settings, collectors=collectors))
        for channels in ({"racf": "1"}, {"security": 1}, {"security": "#racf"}, ["1"]):
            bad = dict(settings, discord=dict(settings["discord"], channels=channels))
            with self.assertRaises(config.ConfigError):
                config.check(bad)
        settings["collectors"]["tasks"]["watch"] = ["JES2,L"]
        with self.assertRaises(config.ConfigError):
            config.check(settings)


if __name__ == "__main__":
    unittest.main()
