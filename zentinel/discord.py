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
GAUGE = ("percent", "subject", "total", "pool", "gauges")  # drawn as a bar, not as small print
LEVELS = {"high": "\U0001F534 HIGH", "medium": "\U0001F7E0 WARN", "watch": "\U0001F7E1 WATCH", "ok": "\U0001F7E2 OK"}
BAR_WIDTH, WATCH_PERCENT = 10, 60
CARD_TEXT = 3400  # of one report card, to leave room for its title and footer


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


def gauge(name, percent, detail="", warn=85, high=95, level=None):
    """A named utilisation bar with its state, for reports and alerts."""
    if level is None:
        level = "high" if percent >= high else "medium" if percent >= warn else "watch" if percent >= WATCH_PERCENT else "ok"
    filled = max(0, min(BAR_WIDTH, round(percent * BAR_WIDTH / 100)))
    bar = "\u2588" * filled + "\u2591" * (BAR_WIDTH - filled)
    tail = f" {detail}" if detail else ""
    return f"**{escape(name)}** \u00b7 {LEVELS[level]}\n`{bar}` **{round(percent)}%**{tail}"


def gauges_of(alert):
    """The bars of a utilisation alert, or of a summary of several."""
    fields = alert.fields
    if "gauges" in fields:
        return [gauge(name, percent, level=severity) for name, percent, severity in fields["gauges"]]
    if "percent" not in fields:
        return []
    detail = []
    if "total" in fields:
        detail.append(f"of {escape(fields['total'])}")
    if "free" in fields:
        detail.append(f"{escape(fields['free'])} free")
    if "alert_at" in fields:
        detail.append(f"alert at {escape(fields['alert_at'])}")
    if "pool" in fields:
        detail.append(escape(fields["pool"]))
    level = alert.severity if alert.severity in LEVELS else "medium"
    return [gauge(fields["subject"], fields["percent"], " \u00b7 ".join(detail), level=level)]


def parts(alert):
    """(mark, title, details, raw text, small print) of one alert, unescaped."""
    if alert.status == "cleared":
        return RESOLVED, f"Resolved: {alert.title}", [], None, []
    fields = alert.fields
    drawn = "percent" in fields  # the bar already says what these lines would
    details = [(name.title(), fields[name]) for name in DETAILS if name in fields and not drawn]
    text = None if any(name in fields for name in SUMMARISED) else fields.get("text")
    skip = {"text", "message_id", *DETAILS, *GAUGE, *(("alert_at",) if drawn else ())}
    small = [f"{'log' if name == 'system_time' else name.replace('_', ' ')} {value}" for name, value in fields.items() if name not in skip]
    return MARKS[alert.severity], alert.title, details, text, small


def format_alert(alert, system):
    """Plain-text form, for dry runs."""
    mark, title, details, text, small = parts(alert)
    lines = [f"{mark} {title} ({system})", *(f"    {label}: {value}" for label, value in details)]
    if alert.status != "cleared":
        lines.extend(f"    {line}" for bar in gauges_of(alert) for line in bar.replace("\\", "").split("\n"))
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
    if alert.status != "cleared":
        bars = gauges_of(alert)
        if bars:
            children.append({"type": TEXT, "content": "\n".join(bars)})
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
        length, count = size_of(card)
        if cards and (characters + length > TEXT_LIMIT or components + count > COMPONENT_LIMIT):
            yield cards, len(cards)
            cards, characters, components = [], 0, 0
        cards.append(card)
        characters += length
        components += count
    if cards:
        yield cards, len(cards)


def report_card(title, sections, severity="info", system=None):
    """One card of an on-demand report. Sections that do not fit are counted, not sent."""
    shown, size = [], 0
    for section in sections:
        if size + len(section) + 2 > CARD_TEXT:
            break
        shown.append(section)
        size += len(section) + 2
    if len(shown) < len(sections):
        shown.append(f"and {len(sections) - len(shown)} more")
    children = [{"type": TEXT, "content": f"### {title}"}]
    if shown:
        children.append({"type": TEXT, "content": "\n\n".join(shown)})
    if system:
        children.append({"type": TEXT, "content": f"-# {escape(system)} \u00b7 <t:{int(time.time())}:f>"})
    return {"type": CONTAINER, "accent_color": COLOURS[severity], "components": children}


def size_of(card):
    """(characters, components) that a card counts for in a message."""
    return sum(len(child.get("content", "")) for child in card["components"]), 1 + len(card["components"])


def messages(cards):
    """Group ready cards into as few messages as the limits allow."""
    group, characters, components = [], 0, 0
    for card in cards:
        length, count = size_of(card)
        if group and (characters + length > TEXT_LIMIT or components + count > COMPONENT_LIMIT):
            yield group
            group, characters, components = [], 0, 0
        group.append(card)
        characters += length
        components += count
    if group:
        yield group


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

    def request(self, method, path, body=None):
        """One API call for the slash commands. The answer, {} if empty, None if it failed.

        Never raises, and never logs the path: it can hold an interaction token.
        """
        for _ in range(2):
            connection = None
            try:
                headers = {
                    "Authorization": f"Bot {read_token(self.token_file)}",
                    "Content-Type": "application/json",
                    "User-Agent": f"DiscordBot (https://github.com/zentinel, {__version__})",
                }
                connection = self.connect()
                data = None if body is None else json.dumps(body).encode("utf-8")
                connection.request(method, f"/api/v10{path}", body=data, headers=headers)
                response = connection.getresponse()
                status, answer = response.status, response.read()
                if 200 <= status < 300:
                    return json.loads(answer) if answer else {}
                if status != 429:
                    return None
                wait = float(json.loads(answer)["retry_after"])
                if wait > 10:
                    return None
                self.sleep(wait)
            except (OSError, http.client.HTTPException, ValueError, KeyError, TypeError, FatalSendError):
                return None
            finally:
                if connection is not None:
                    connection.close()
        return None
