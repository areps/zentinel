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
        pipeline = Pipeline(self.state, limits={"clear_after": 1})
        self.assertEqual([a.status for a in pipeline.process("spool", self.full(), [])], ["raised"])
        self.assertEqual(pipeline.process("spool", self.full(), []), [])
        self.assertEqual([a.status for a in pipeline.process("spool", self.full("high"), [])], ["raised"])
        self.assertEqual([a.status for a in pipeline.process("spool", [], [])], ["cleared"])

    def test_many_standing_problems_give_one_summary(self):
        problems = [Condition(f"health:{n}", "medium", "Exception", {}) for n in range(20)]
        pipeline = Pipeline(self.state)
        logged = pipeline.process("health", problems, [])
        self.assertEqual([(a.title, a.fields["count"]) for a in pipeline.pending()], [("Standing problems at start", 20)])
        self.assertEqual(len(logged), 21)  # each problem is in the local log too
        self.assertIn("and 5 more", pipeline.pending()[0].fields["text"])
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
        titles = []
        for _ in range(5):
            with self.assertLogs("zentinel", "WARNING"):
                alerts = agent.collect_once(settings, pipeline, {"health": broken, "spool": working})
            titles.append([a.title for a in alerts])
        self.assertEqual(titles, [["Spool"], [], ["Collector health is not working"], [], []])


class Quiet(Temporary):
    def setUp(self):
        super().setUp()
        self.now = 1_000_000.0

    def pipeline(self, **limits):
        return Pipeline(self.state, clock=lambda: self.now, limits=limits)

    def event(self, key, group="g", severity="high"):
        return [Event(key, severity, "RACF blocked A", {"message_id": "ICH408I"}, group)]

    def test_repeats_are_counted_and_reported_once(self):
        pipeline = self.pipeline()
        self.assertEqual(len(pipeline.process("messages", [], self.event("a"))), 1)
        for n in range(10):
            self.now += 60
            self.assertEqual(len(pipeline.process("messages", [], self.event(f"a{n}"))), 1)  # for the log
        self.assertEqual(len(pipeline.pending()), 1)  # but only one card
        self.now += 3600
        self.assertEqual([a.title for a in pipeline.process("messages", [], [])], ["RACF blocked A (10 more in 60 min)"])
        self.now += 3600
        self.assertEqual(pipeline.process("messages", [], []), [])

    def test_a_different_or_worse_event_is_not_held(self):
        pipeline = self.pipeline()
        pipeline.process("messages", [], self.event("a", severity="medium"))
        self.assertEqual(len(pipeline.process("messages", [], self.event("b", group="other"))), 1)
        self.assertEqual(len(pipeline.process("messages", [], self.event("c", severity="high"))), 1)

    def test_a_problem_that_flickers_is_reported_once(self):
        pipeline = self.pipeline()
        problem = [Condition("spool", "high", "Spool", {})]
        sent = []
        for present in (True, False, True, False, False, True, False, False, False):
            sent += [a.status for a in pipeline.process("spool", problem if present else [], [])]
        self.assertEqual(sent, ["raised", "cleared"])

    def test_a_spike_is_ignored(self):
        pipeline = self.pipeline()
        spike = [Condition("resource:cpu", "medium", "CPU", {}, raise_after=3)]
        results = [len(pipeline.process("resources", items, [])) for items in (spike, spike, [], spike, spike, spike)]
        self.assertEqual(results, [0, 0, 0, 0, 0, 1])

    def test_a_flood_of_minor_events_does_not_hide_an_important_one(self):
        pipeline = self.pipeline(max_per_hour=1)
        for n in range(3):
            pipeline.process("messages", [], self.event(f"i{n}", group=f"i{n}", severity="info"))
        pipeline.process("messages", [], self.event("h", group="h", severity="high"))
        for n in range(3):
            pipeline.process("tasks", [Condition(f"task:{n}", "high", f"Task {n}", {})], [])
        self.assertEqual([a.severity for a in pipeline.pending()], ["info", "info", "high", "high", "high", "high"])

    def test_summary_holds_only_what_is_reported_now(self):
        full = [Condition(f"dasd:{n}", "high", f"Volume {n} is full", {}) for n in range(4)]
        unsure = Condition("dasd:x", "low", "Volume x could not be measured", {}, raise_after=3)
        pipeline = self.pipeline()
        pipeline.process("dasd", full + [unsure], [])
        self.assertEqual(pipeline.pending()[0].fields["count"], 4)
        self.assertNotIn("x could not", pipeline.pending()[0].fields["text"])
        for _ in range(3):
            pipeline.process("dasd", full + [unsure], [])
        self.assertEqual([a.title for a in pipeline.pending()][1:], ["Volume x could not be measured"])

    def test_resolved_names_what_was_shown(self):
        pipeline = self.pipeline(clear_after=1)
        pipeline.process("dasd", [Condition("dasd:a", "high", "97% full", {})], [])
        pipeline.process("dasd", [Condition("dasd:a", "low", "could not be measured", {})], [])
        self.assertEqual([a.title for a in pipeline.process("dasd", [], [])], ["97% full"])

    def test_held_back_cards_reach_the_local_log(self):
        pipeline = self.pipeline(max_per_hour=1)
        for n in range(3):
            pipeline.process("messages", [], self.event(f"k{n}", group=f"g{n}"))
        self.now += 3600
        self.assertIn("2 more alerts were held back", [a.title for a in pipeline.process("messages", [], [])])

    def test_a_collector_that_comes_and_goes_is_reported_once(self):
        pipeline = self.pipeline()
        cards = []
        for good in (False, False, False, True, False, True, True, False, True, True, True):
            found = pipeline.source_recovered("x") if good else pipeline.source_failed("x", "OSError")
            cards += [a.status for a in found]
        self.assertEqual(cards, ["raised", "cleared"])

    def test_hourly_cap_per_subject(self):
        pipeline = self.pipeline(max_per_hour=2)
        for n in range(6):
            logged = pipeline.process("messages", [], self.event(f"k{n}", group=f"g{n}"))
            self.assertEqual([a.status for a in logged].count("event"), 1)
        self.assertEqual(len(pipeline.pending()), 3)  # two cards and the notice
        self.assertIn("Hourly limit reached", pipeline.pending()[2].title)
        pipeline.process("spool", [Condition("spool", "high", "Spool", {})], [])
        self.assertEqual(len(pipeline.pending()), 4)  # another subject has its own count
        self.now += 3600
        pipeline.process("messages", [], [])
        self.assertIn("4 more alerts were held back", [a.title for a in pipeline.pending()])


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
        self.assertEqual(body["flags"], (1 << 15) | (1 << 2))
        self.assertNotIn("content", body)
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

    def test_the_local_log_is_rotated(self):
        path = os.path.join(self.folder, "alerts.log")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("x" * (agent.MAX_LOG_BYTES + 1))
        agent.record(path, [Alert("event", "low", "T", {}, "t")])
        self.assertLess(os.path.getsize(path), 200)
        self.assertTrue(os.path.exists(path + ".1"))

    def test_every_alert_is_sent_exactly_once_over_many_messages(self):
        sent = []

        class Recorder:
            def send(self, cards, channel):
                sent.extend(card["components"][0]["content"] for card in cards)
                return True

        pipeline = Pipeline(self.state, limits={"max_per_hour": 100})
        pipeline.process("messages", [], [Event(f"e{n}", "low", f"alert{n:03}", {}) for n in range(60)])
        agent.deliver({"system_alias": "DEVLPAR"}, pipeline, Recorder())
        self.assertEqual([title[-8:] for title in sent], [f"alert{n:03}" for n in range(60)])
        self.assertEqual(pipeline.pending(), [])

    def test_failed_delivery_keeps_the_unsent_alerts(self):
        replies = iter([True, False])

        class Flaky:
            def send(self, *_):
                return next(replies)

        pipeline = Pipeline(self.state, limits={"max_per_hour": 100})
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

    def test_card_layout(self):
        fields = {"message_id": "ICH408I", "job": "STC00001", "user": "@everyone", "why": "**no**",
                  "text": "whole text"}
        alert = Alert("event", "high", "RACF blocked A", fields, "2026-01-01 00:00:00Z")
        card = discord.container(alert, "SYS")
        self.assertEqual((card["type"], card["accent_color"]), (17, 0xED4245))
        texts = [child.get("content") for child in card["components"]]
        self.assertEqual(texts[1], "**User:** \\@everyone\n**Why:** \\*\\*no\\*\\*")
        self.assertEqual(texts[2:], ["-# SYS \u00b7 job STC00001 \u00b7 <t:1767225600:f>"])
        self.assertNotIn("whole text", repr(card))

    def test_card_without_summary_shows_the_text(self):
        card = discord.container(Alert("event", "high", "T", {"text": "a\n```b"}, "t"), "SYS")
        self.assertIn("```\na\n'''b\n```", [child.get("content") for child in card["components"]])

    def test_resolved_card(self):
        gone = Alert("cleared", "info", "Started task X is not active", {"alert_at": "80%"}, "t")
        card = discord.container(gone, "SYS")
        self.assertEqual(card["accent_color"], 0x57F287)
        self.assertNotIn("80", repr(card))

    def test_batches_stay_under_the_limits_and_lose_nothing(self):
        for fields in ({}, {"text": "x" * 900}):
            alerts = [Alert("event", "low", "T" * 100, fields, "2026-01-01 00:00:00Z") for _ in range(60)]
            messages = list(discord.batches(alerts, "DEVLPAR"))
            self.assertEqual(sum(count for _, count in messages), 60)
            for cards, _ in messages:
                self.assertLessEqual(sum(1 + len(card["components"]) for card in cards), 40)
                self.assertLessEqual(sum(len(c.get("content", "")) for card in cards for c in card["components"]), 4000)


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
