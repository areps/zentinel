"""Send alerts to Discord channels as a bot, over verified HTTPS only."""

import calendar
import http.client
import json
import os
import re
import ssl
import time

from . import __version__

HOST = "discord.com"
# Components V2 message limits: https://docs.discord.com/developers/components/reference
TEXT_LIMIT, COMPONENT_LIMIT = 4000, 40
FLAGS = (1 << 15) | (1 << 2)  # components V2; no link previews
CONTAINER, TEXT = 17, 10
MARKS = {"info": "\U0001F535", "low": "\U0001F7E1", "medium": "\U0001F7E0", "high": "\U0001F534"}
COLOURS = {"info": 0x3498DB, "low": 0xF1C40F, "medium": 0xE67E22, "high": 0xED4245}
RESOLVED, GREEN = "\u2705", 0x57F287
DETAILS = ("volume", "free", "user", "step", "resource", "access", "why", "profile", "code")  # one line each
SUMMARISED = ("user", "step", "resource", "code")  # any of these: the raw text is not shown


class FatalSendError(RuntimeError):
    """Sending must stop until a person fixes the token or permissions."""


def read_token(path):
    if os.name == "posix" and os.stat(path).st_mode & 0o077:
        raise FatalSendError("token file must be readable by its owner only (chmod 600)")
    with open(path, encoding="utf-8", errors="replace") as handle:
        token = handle.read().strip()
    if not token:
        raise FatalSendError("token file is empty")
    # Anything else would end up, token and all, in an exception message.
    if not all("!" <= character <= "~" for character in token):
        raise FatalSendError("token file must hold only the token, on one line, in ASCII")
    return token


def escape(value):
    """Make a value from the system plain text: no formatting, links or mentions."""
    return re.sub(r"([\\`*_~|<>\[\]()#@:-])", r"\\\1", " ".join(str(value).split())[:300])


def parts(alert):
    """(mark, title, details, raw text, small print) of one alert, unescaped."""
    if alert.status == "cleared":
        return RESOLVED, f"Resolved: {alert.title}", [], None, []
    fields = alert.fields
    details = [(name.title(), fields[name]) for name in DETAILS if name in fields]
    text = None if any(name in fields for name in SUMMARISED) else fields.get("text")
    skip = {"text", "message_id", *DETAILS}
    small = [f"{'log' if name == 'system_time' else name.replace('_', ' ')} {value}" for name, value in fields.items() if name not in skip]
    return MARKS[alert.severity], alert.title, details, text, small


def format_alert(alert, system):
    """Plain-text form, for dry runs."""
    mark, title, details, text, small = parts(alert)
    lines = [f"{mark} {title} ({system})", *(f"    {label}: {value}" for label, value in details)]
    if text:
        lines.extend(f"    | {line}" for line in text.split("\n"))
    lines.append("    " + " | ".join([*small, alert.time]))
    return "\n".join(lines)


def when(stamp):
    """Discord shows this in the reader's own time zone."""
    try:
        return f"<t:{calendar.timegm(time.strptime(stamp, '%Y-%m-%d %H:%M:%SZ'))}:f>"
    except ValueError:
        return escape(stamp)


def container(alert, system):
    """One alert as a coloured card."""
    mark, title, details, text, small = parts(alert)
    children = [{"type": TEXT, "content": f"### {mark} {escape(title)}"}]
    if details:
        children.append({"type": TEXT, "content": "\n".join(f"**{label}:** {escape(value)}" for label, value in details)})
    if text:
        children.append({"type": TEXT, "content": "```\n" + text.replace("`", "'")[:1000] + "\n```"})
    footer = [escape(system), *(escape(item) for item in small), when(alert.time)]
    children.append({"type": TEXT, "content": "-# " + " \u00b7 ".join(footer)})
    colour = GREEN if alert.status == "cleared" else COLOURS[alert.severity]
    return {"type": CONTAINER, "accent_color": colour, "components": children}


def batches(alerts, system):
    """Group alerts into messages. Yields (components, number_of_alerts)."""
    cards, characters, components = [], 0, 0
    for alert in alerts:
        card = container(alert, system)
        length = sum(len(child.get("content", "")) for child in card["components"])
        count = 1 + len(card["components"])
        if cards and (characters + length > TEXT_LIMIT or components + count > COMPONENT_LIMIT):
            yield cards, len(cards)
            cards, characters, components = [], 0, 0
        cards.append(card)
        characters += length
        components += count
    if cards:
        yield cards, len(cards)


def payload(components):
    # An empty "parse" list means no message can ping a user, a role or everyone.
    return {"components": components, "flags": FLAGS, "allowed_mentions": {"parse": []}}


def message_path(channel_id):
    if not str(channel_id).isdigit():
        raise FatalSendError("channel_id must be the numeric Discord channel ID")
    return f"/api/v10/channels/{channel_id}/messages"


class Sender:
    def __init__(self, channel_id, token_file, ca_file=None, connect=None, sleep=time.sleep):
        self.default_channel = channel_id
        message_path(channel_id)  # fail at start, not at the first alert
        self.token_file = token_file
        self.context = ssl.create_default_context(cafile=ca_file)
        self.context.minimum_version = ssl.TLSVersion.TLSv1_2
        self.sleep = sleep
        self.connect = connect or (lambda: http.client.HTTPSConnection(HOST, context=self.context, timeout=30))

    def send(self, components, channel_id=None):
        """True if delivered, False to retry later. http.client follows no redirects."""
        headers = {
            "Authorization": f"Bot {read_token(self.token_file)}",
            "Content-Type": "application/json",
            "User-Agent": f"DiscordBot (https://github.com/zentinel, {__version__})",
        }
        body = json.dumps(payload(components)).encode("utf-8")
        path = message_path(channel_id or self.default_channel)
        for _ in range(3):
            connection = self.connect()
            try:
                connection.request("POST", path, body=body, headers=headers)
                response = connection.getresponse()
                status, answer = response.status, response.read()
            except (OSError, http.client.HTTPException):
                return False
            finally:
                connection.close()
            if 200 <= status < 300:
                return True
            if status in (401, 403, 404):
                raise FatalSendError(f"Discord refused the request with HTTP {status}")
            if status != 429:
                return False
            try:
                wait = float(json.loads(answer)["retry_after"])
            except (ValueError, KeyError, TypeError):
                return False
            if wait > 30:
                return False
            self.sleep(wait)
        return False
