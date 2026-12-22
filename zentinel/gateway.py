"""Stay connected to the Discord Gateway: the bot shows online and gets commands.

The connection goes out from z/OS; nothing listens on the system. It runs in
its own thread, so a Discord problem never stops the monitoring.
"""

import json
import logging
import random
import threading
import time

from . import websocket

log = logging.getLogger("zentinel")
HOST, PATH = "gateway.discord.gg", "/?v=10&encoding=json"
DISPATCH, HEARTBEAT, IDENTIFY, RECONNECT, INVALID_SESSION, HELLO, HEARTBEAT_ACK = 0, 1, 2, 7, 9, 10, 11
# Close codes after which trying again cannot help: bad token, bad settings.
FATAL = {4004, 4010, 4011, 4012, 4013, 4014}
# Discord allows 1000 logins a day, so wait longer after each short connection.
FIRST_WAIT, LONGEST_WAIT, STABLE_SECONDS = 5, 300, 600


class Gateway(threading.Thread):
    def __init__(self, read_token, context, activity, on_ready, on_interaction, connect=websocket.connect,
                 clock=time.monotonic):
        super().__init__(name="gateway", daemon=True)
        self.read_token = read_token
        self.context = context
        self.activity = activity
        self.on_ready = on_ready
        self.on_interaction = on_interaction
        self.connect = connect
        self.clock = clock
        self.stopping = threading.Event()

    def stop(self):
        self.stopping.set()

    def identify(self):
        return {"op": IDENTIFY, "d": {
            "token": self.read_token(),
            "intents": 0,  # no messages or members: commands arrive without any
            "properties": {"os": "zos", "browser": "zentinel", "device": "zentinel"},
            "presence": {"status": "online", "afk": False, "since": None,
                         "activities": [{"name": self.activity, "type": 3}]},  # 3: "Watching"
        }}

    def session(self):
        """One connection, until it breaks or stop() is called."""
        socket = self.connect(HOST, PATH, self.context)
        sequence, interval, due, acknowledged = None, None, None, True
        started = self.clock()
        try:
            while not self.stopping.is_set():
                if interval is None and self.clock() - started > 30:
                    raise ConnectionError("no hello from the gateway")
                if due is not None and self.clock() >= due:
                    if not acknowledged:
                        raise ConnectionError("heartbeat was not answered")
                    socket.send_text(json.dumps({"op": HEARTBEAT, "d": sequence}))
                    acknowledged, due = False, self.clock() + interval
                text = socket.receive(1.0)
                if text is None:
                    continue
                message = json.loads(text)
                op, data = message.get("op"), message.get("d")
                if message.get("s") is not None:
                    sequence = message["s"]
                if op == HELLO:
                    interval = data["heartbeat_interval"] / 1000
                    due = self.clock() + interval * random.random()
                    socket.send_text(json.dumps(self.identify()))
                elif op == HEARTBEAT:
                    socket.send_text(json.dumps({"op": HEARTBEAT, "d": sequence}))
                elif op == HEARTBEAT_ACK:
                    acknowledged = True
                elif op in (RECONNECT, INVALID_SESSION):
                    raise ConnectionError("the gateway asked for a new connection")
                elif op == DISPATCH:
                    self.dispatch(message.get("t"), data)
        finally:
            socket.close(1000)

    def dispatch(self, kind, data):
        handler = {"READY": self.on_ready, "INTERACTION_CREATE": self.on_interaction}.get(kind)
        if handler is None:
            return
        try:
            handler(data)
        except Exception as error:  # a bad command must not drop the connection
            log.warning("discord %s failed: %s", kind, type(error).__name__)

    def run(self):
        wait = FIRST_WAIT
        while not self.stopping.is_set():
            started = self.clock()
            try:
                self.session()
            except websocket.Closed as error:
                if error.code in FATAL:
                    log.error("discord gateway refused the bot (close code %s); commands are off", error.code)
                    return
                log.warning("discord gateway: %s", error)
            except Exception as error:  # network, TLS, bad data: try again later
                log.warning("discord gateway: %s", type(error).__name__)
            if self.clock() - started >= STABLE_SECONDS:
                wait = FIRST_WAIT
            self.stopping.wait(wait)
            wait = min(wait * 2, LONGEST_WAIT)
