"""The slash commands: register them, check who asks, answer with a report.

Commands take no input, so nothing typed in Discord reaches z/OS. Each one runs
a fixed, read-only report.
"""

import logging
import re
import threading

from . import discord, reports

log = logging.getLogger("zentinel")
REPORTS = {
    "system": ("CPU, storage, spool and started tasks now", reports.system),
    "storage": ("Disk space by SMS storage group and volume", reports.storage),
    "users": ("Who is logged on to TSO and to UNIX terminals", reports.users),
}
CHANNEL_MESSAGE, DEFERRED = 4, 5
EPHEMERAL = 1 << 6  # only the person who asked sees it
APPLICATION_COMMAND = 2
PRIVATE = {"users"}  # user IDs: shown only to the person who asked
# These go into request paths, so nothing but plain characters is accepted.
NUMBER, TOKEN = re.compile(r"\d+"), re.compile(r"[\w.-]+")


def definitions():
    # "0": only server administrators see the commands until the owner allows others.
    return [{"name": name, "description": text, "type": 1, "default_member_permissions": "0"}
            for name, (text, _) in REPORTS.items()]


class Commands:
    def __init__(self, api, settings):
        self.api = api
        self.settings = settings
        options = settings["discord"]
        self.channels = {str(options["channel_id"]), *options.get("channels", {}).values()}
        self.users = set(options.get("command_users", []))
        self.application = None
        self.busy = threading.Lock()  # one report at a time

    def ready(self, data):
        """Register the commands in the server that holds the alert channel."""
        self.application = data["application"]["id"]
        channel = self.api.request("GET", f"/channels/{self.settings['discord']['channel_id']}")
        if not channel or "guild_id" not in channel:
            log.warning("discord: cannot find the server of the alert channel; no commands")
            return
        path = f"/applications/{self.application}/guilds/{channel['guild_id']}/commands"
        if self.api.request("PUT", path, definitions()) is None:
            log.warning("discord: registering the commands failed")
        else:
            log.info("discord: online, commands /%s", " /".join(REPORTS))

    def allowed(self, data):
        user = (data.get("member") or {}).get("user") or data.get("user") or {}
        in_channel = data.get("channel_id") in self.channels
        return in_channel and (not self.users or user.get("id") in self.users)

    def _answer(self, data, body):
        return self.api.request("POST", f"/interactions/{data['id']}/{data['token']}/callback", body)

    def interaction(self, data):
        name = (data.get("data") or {}).get("name")
        if data.get("type") != APPLICATION_COMMAND or name not in REPORTS:
            return
        application = str(self.application or data.get("application_id"))
        well_formed = all(NUMBER.fullmatch(value) for value in (str(data.get("id")), application))
        if not (well_formed and TOKEN.fullmatch(str(data.get("token", "")))):
            log.warning("discord: a command without a usable id or token was ignored")
            return
        if not self.allowed(data):
            text = "Not allowed here. Use a Zentinel alert channel."
            self._answer(data, {"type": CHANNEL_MESSAGE, "data": {"content": text, "flags": EPHEMERAL}})
            return
        if not self.busy.acquire(blocking=False):  # no queue of authorized programs
            text = "A report is already running. Try again in a moment."
            self._answer(data, {"type": CHANNEL_MESSAGE, "data": {"content": text, "flags": EPHEMERAL}})
            return
        worker = None
        try:
            # Discord waits three seconds for a first answer; a report can take longer.
            first = {"type": DEFERRED}
            if name in PRIVATE:
                first["data"] = {"flags": EPHEMERAL}
            # Refused means answered elsewhere or too late: then there is nothing to fill in.
            if self._answer(data, first) is not None:
                worker = threading.Thread(target=self.report, args=(name, data), daemon=True)
                worker.start()
        finally:
            if worker is None:
                self.busy.release()
        return worker

    def report(self, name, data):
        """Run one report and put it where the "thinking" answer stands."""
        try:
            try:
                cards = REPORTS[name][1](self.settings)
            except Exception as error:
                log.warning("report %s failed: %s: %s", name, type(error).__name__, error)
                cards = [discord.report_card(f"/{name} failed", [f"{type(error).__name__}. See the job log."], "high")]
            webhook = f"/webhooks/{self.application or data['application_id']}/{data['token']}"
            method, path = "PATCH", f"{webhook}/messages/@original"
            for group in discord.messages(cards):
                body = discord.payload(group)
                if name in PRIVATE and method == "POST":
                    body["flags"] |= EPHEMERAL  # a follow-up does not inherit it
                if self.api.request(method, path, body) is None:
                    log.warning("discord: could not post the /%s report", name)
                    break
                method, path = "POST", webhook
        finally:
            self.busy.release()
