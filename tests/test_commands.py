"""Slash commands, reports, the gateway connection and the utilisation bars."""

import json
import struct
import unittest

from zentinel import commands, config, discord, gateway, reports, websocket
from zentinel.alerts import Alert
from zentinel.collectors import dasd, messages

from tests.test_collectors import volume

SETTINGS = {
    "system_alias": "TESTSYS",
    "collectors": {
        "dasd": {"warn_percent": 85, "high_percent": 95, "ignore": ["SPL*"]},
        "tasks": {"watch": ["SSHD", "TCPIP"]},
    },
    "discord": {"channel_id": "100", "channels": {"security": "200"}, "commands": True},
}


def text_of(cards):
    return "\n".join(child.get("content", "") for card in cards for child in card["components"])


class Bars(unittest.TestCase):
    def test_states_and_width(self):
        for percent, state in ((10, "OK"), (61, "WATCH"), (86, "WARN"), (96, "HIGH")):
            bar = discord.gauge("X", percent)
            self.assertIn(state, bar)
            self.assertEqual(sum(bar.count(mark) for mark in "\u2588\u2591"), 10)

    def test_a_volume_alert_is_drawn_as_a_bar(self):
        found = dasd.evaluate(dasd.parse(volume("VOL001", 90, "SGONE")), SETTINGS["collectors"]["dasd"])[0]
        card = discord.container(Alert("raised", found.severity, found.title, found.fields, "t", "performance"), "SYS")
        shown = text_of([card])
        self.assertIn("**VOL001**", shown)
        self.assertIn("**90%**", shown)
        self.assertIn("storage group SGONE", shown)
        self.assertNotIn("Volume:", shown)
        self.assertNotIn("percent", shown)

    def test_a_summary_of_several_draws_each(self):
        fields = {"source": "dasd", "count": 2, "gauges": [["VOL001", 90.0, "medium"], ["VOL002", 97.0, "high"]]}
        shown = text_of([discord.container(Alert("raised", "high", "Standing problems at start", fields, "t"), "SYS")])
        self.assertIn("**VOL002**", shown)
        self.assertNotIn("gauges", shown)


class Reports(unittest.TestCase):
    def test_storage_by_group_without_ignored_volumes(self):
        data = volume("VOL001", 90, "SGONE") + volume("VOL002", 50) + volume("SPL001", 99) + volume("BAD001", 0, error=1)
        shown = text_of(reports.storage(SETTINGS, run=lambda: data))
        self.assertIn("**SGONE**", shown)
        self.assertIn("**VOL002**", shown)
        self.assertNotIn("**SPL001**", shown)
        self.assertIn("Ignored: `SPL001`", shown)
        self.assertIn("Not measured: `BAD001`", shown)
        self.assertIn("1 volumes at 85% or more", shown)

    def test_users_without_their_addresses(self):
        listing = ("CNZ4105I 10.00.00 DISPLAY ACTIVITY\n JOBS     M/S    TS USERS    SYSAS    INITS   ACTIVE/MAX VTAM     OAS\n"
                   " 00001    00002    00001      00003    00004    00001/00040       00005\n ALICE    OWT\n")
        who = "BOB          ttyp0000             Jan  2 09:05  (192.0.2.7) \n"
        shown = text_of(reports.users(SETTINGS, run=lambda _: listing, who=lambda: who))
        self.assertIn("**TSO** (1): `ALICE`", shown)
        self.assertIn("`BOB` ttyp0000", shown)
        self.assertNotIn("192.0.2.7", shown)
        with self.assertRaises(ValueError):
            reports.users(SETTINGS, run=lambda _: "no answer", who=lambda: who)

    def test_system_status(self):
        answers = {
            "D ASM": "  LOCAL     12%       OK   0100  PAGE.LOCAL\n",
            "$D SPOOLDEF": "PERCENT=85.5",
            "D A,ALL": "CNZ4106I\n SSHD     STEP1    IN   SO  A=0001   PER=NO\n",
        }
        cards = reports.system(SETTINGS, run=answers.get, storage_read=lambda: (20, 40.0))
        shown = text_of(cards)
        for part in ("**CPU**", "**Central storage**", "**Auxiliary storage**", "**JES2 spool**", "`TCPIP`"):
            self.assertIn(part, shown)
        self.assertEqual(cards[0]["accent_color"], discord.COLOURS["high"])

    def test_a_long_report_stays_inside_the_limits(self):
        card = discord.report_card("T", ["x" * 100] * 100, system="SYS")
        self.assertLess(discord.size_of(card)[0], discord.TEXT_LIMIT)
        self.assertIn("more", text_of([card]))
        self.assertEqual(len(list(discord.messages([card, card]))), 2)


class Api:
    def __init__(self):
        self.calls = []

    def request(self, method, path, body=None):
        self.calls.append((method, path, body))
        return {"guild_id": "7"} if method == "GET" else {}


def asked(name="storage", channel="100", user="5"):
    return {"type": 2, "id": "1", "token": "abc", "application_id": "9", "channel_id": channel,
            "data": {"name": name}, "member": {"user": {"id": user}}}


class SlashCommands(unittest.TestCase):
    def setUp(self):
        self.api = Api()
        self.original = dict(commands.REPORTS)
        self.addCleanup(commands.REPORTS.update, self.original)
        commands.REPORTS["storage"] = ("x", lambda _: [discord.report_card("Report", ["fine"])])

    def test_registration_is_for_administrators(self):
        commands.Commands(self.api, SETTINGS).ready({"application": {"id": "9"}})
        method, path, body = self.api.calls[-1]
        self.assertEqual((method, path), ("PUT", "/applications/9/guilds/7/commands"))
        self.assertEqual({item["name"] for item in body}, {"system", "storage", "users"})
        self.assertTrue(all(item["default_member_permissions"] == "0" and "options" not in item for item in body))

    def test_an_answer_is_deferred_and_then_filled_in(self):
        commands.Commands(self.api, SETTINGS).interaction(asked()).join(5)
        self.assertEqual(self.api.calls[0][2], {"type": commands.DEFERRED})
        method, path, body = self.api.calls[1]
        self.assertEqual((method, path), ("PATCH", "/webhooks/9/abc/messages/@original"))
        self.assertEqual(body["allowed_mentions"], {"parse": []})

    def test_other_channels_and_users_get_nothing(self):
        limited = dict(SETTINGS, discord=dict(SETTINGS["discord"], command_users=["5"]))
        for request in (asked(channel="999"), asked(user="6")):
            self.api.calls.clear()
            self.assertIsNone(commands.Commands(self.api, limited).interaction(request))
            self.assertEqual(len(self.api.calls), 1)
            self.assertEqual(self.api.calls[0][2]["data"]["flags"], commands.EPHEMERAL)

    def test_one_report_at_a_time_and_unknown_names_ignored(self):
        agent = commands.Commands(self.api, SETTINGS)
        agent.interaction(asked(name="ipl"))
        self.assertEqual(self.api.calls, [])
        agent.busy.acquire()
        self.assertIsNone(agent.interaction(asked()))
        self.assertIn("already running", self.api.calls[0][2]["data"]["content"])

    def test_user_ids_are_shown_to_the_asker_only(self):
        commands.REPORTS["users"] = ("x", lambda _: [discord.report_card("Users", ["x"])])
        commands.Commands(self.api, SETTINGS).interaction(asked(name="users")).join(5)
        self.assertEqual(self.api.calls[0][2], {"type": commands.DEFERRED, "data": {"flags": commands.EPHEMERAL}})

    def test_refused_or_broken_requests_leave_no_lock(self):
        agent = commands.Commands(self.api, SETTINGS)
        for broken in (dict(asked(), token="a/../b"), dict(asked(), id=None)):
            self.assertIsNone(agent.interaction(broken))
        self.assertEqual(self.api.calls, [])
        self.api.request = lambda *_: None  # Discord refuses the first answer
        self.assertIsNone(agent.interaction(asked()))
        self.assertFalse(agent.busy.locked())

    def test_a_failing_report_says_so_and_frees_the_lock(self):
        commands.REPORTS["storage"] = ("x", lambda _: 1 / 0)
        agent = commands.Commands(self.api, SETTINGS)
        agent.interaction(asked()).join(5)
        self.assertIn("ZeroDivisionError", json.dumps(self.api.calls[-1][2]))
        self.assertFalse(agent.busy.locked())


class Socket:
    """Hands out prepared gateway messages, then stops the gateway."""

    def __init__(self, incoming):
        self.incoming, self.sent, self.owner = list(incoming), [], None

    def receive(self, _):
        if not self.incoming:
            self.owner.stop()
            return None
        return json.dumps(self.incoming.pop(0))

    def send_text(self, text):
        self.sent.append(json.loads(text))

    def close(self, code=1000):
        self.closed = code


class Gateway(unittest.TestCase):
    def test_identifies_and_hands_events_on(self):
        socket = Socket([
            {"op": 10, "d": {"heartbeat_interval": 45000}},
            {"op": 0, "t": "READY", "s": 1, "d": {"application": {"id": "9"}}},
            {"op": 1, "d": None},
            {"op": 0, "t": "INTERACTION_CREATE", "s": 2, "d": {"id": "1"}},
        ])
        seen = []
        link = gateway.Gateway(lambda: "secret", None, "TESTSYS", seen.append, seen.append, connect=lambda *_: socket)
        socket.owner = link
        link.session()
        self.assertEqual(socket.sent[0]["op"], gateway.IDENTIFY)
        self.assertEqual(socket.sent[0]["d"]["intents"], 0)
        self.assertEqual(socket.sent[0]["d"]["presence"]["status"], "online")
        self.assertIn({"op": gateway.HEARTBEAT, "d": 1}, socket.sent)
        self.assertEqual(len(seen), 2)
        self.assertEqual(socket.closed, 1000)

    def test_a_refused_token_ends_the_thread(self):
        def refuse(*_):
            raise websocket.Closed(4004)

        link = gateway.Gateway(lambda: "secret", None, "S", print, print, connect=refuse)
        with self.assertLogs("zentinel", "ERROR") as logged:
            link.run()
        self.assertNotIn("secret", "".join(logged.output))


class Wire:
    def __init__(self, *chunks):
        self.chunks, self.sent = list(chunks), []

    def settimeout(self, _):
        pass

    def recv(self, _):
        if not self.chunks:
            raise TimeoutError
        return self.chunks.pop(0)

    def sendall(self, data):
        self.sent.append(data)


def served(opcode, payload, final=True):
    size = len(payload)
    head = bytes([(0x80 if final else 0) | opcode])
    head += bytes([size]) if size < 126 else bytes([126]) + struct.pack(">H", size)
    return head + payload


class WebSockets(unittest.TestCase):
    def test_client_frames_are_masked(self):
        sent = websocket.frame(websocket.TEXT, b"hi" * 100, mask=b"\x01\x02\x03\x04")
        self.assertEqual(sent[:8], b"\x81\xfe\x00\xc8\x01\x02\x03\x04")
        self.assertEqual(len(sent), 208)

    def test_split_messages_pings_and_close(self):
        whole = served(websocket.TEXT, b"a" * 200, final=False)
        wire = Wire(whole[:3], whole[3:], served(websocket.PING, b"p"), served(websocket.CONTINUATION, b"b"),
                    served(websocket.CLOSE, struct.pack(">H", 4004)))
        link = websocket.WebSocket(wire)
        self.assertEqual(link.receive(1), "a" * 200 + "b")
        self.assertEqual(wire.sent[0][0], 0x80 | websocket.PONG)
        with self.assertRaises(websocket.Closed) as raised:
            link.receive(1)
        self.assertEqual(raised.exception.code, 4004)

    def test_nothing_yet(self):
        self.assertIsNone(websocket.WebSocket(Wire()).receive(1))


class UserNames(unittest.TestCase):
    def test_names_that_start_with_a_national_character(self):
        self.assertEqual(reports.TSO_USER.findall(" $ADM   OWT  #OPS  IN"), ["$ADM", "#OPS"])


class Noise(unittest.TestCase):
    LINE = "IEF450I {} STEP1 - ABEND=SEC6 U0000 REASON=0000FF{}"

    def test_broken_pipes_are_one_repeating_event(self):
        first, second = self.LINE.format("JOBA", "0D"), self.LINE.format("JOBB", "0D")
        self.assertEqual(messages.signal_of("IEF450I", first), 13)
        self.assertEqual(messages.signature("IEF450I", first), messages.signature("IEF450I", second))
        self.assertNotEqual(messages.signature("IEF450I", first),
                            messages.signature("IEF450I", self.LINE.format("JOBA", "09")))
        self.assertNotEqual(messages.signature("IEF450I", self.LINE.format("JOBA", "09")),
                            messages.signature("IEF450I", self.LINE.format("JOBB", "09")))
        self.assertIsNone(messages.signal_of("IEF450I", "IEF450I JOBA STEP1 - ABEND=S0C4 U0000 REASON=00000004"))


class CommandSettings(unittest.TestCase):
    def test_bad_values_are_refused(self):
        good = {"system_alias": "S", "interval_seconds": 60, "state_dir": "d", "collectors": {},
                "discord": {"channel_id": "1", "token_file": "t", "commands": True, "command_users": ["2"]}}
        config.check(good)
        for bad in ({"commands": "yes"}, {"command_users": "2"}, {"command_users": [2]}):
            with self.assertRaises(config.ConfigError):
                config.check(dict(good, discord=dict(good["discord"], **bad)))


class Requests(unittest.TestCase):
    def sender(self, status, body=b""):
        class Connection:
            def request(self, *_, **__):
                pass

            def getresponse(self):
                response = type("Response", (), {"status": status, "read": lambda _: body})()
                return response

            def close(self):
                pass

        link = discord.Sender("1", "unused", connect=Connection)
        return link

    def test_answers_without_raising(self):
        original, discord.read_token = discord.read_token, lambda _: "t"
        self.addCleanup(setattr, discord, "read_token", original)
        self.assertEqual(self.sender(204).request("POST", "/x", {}), {})
        self.assertEqual(self.sender(200, b'{"a": 1}').request("GET", "/x"), {"a": 1})
        self.assertIsNone(self.sender(404).request("PATCH", "/x", {}))


if __name__ == "__main__":
    unittest.main()
