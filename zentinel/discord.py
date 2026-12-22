"""Send alerts to Discord channels as a bot, over verified HTTPS only."""

import http.client
import json
import os
import ssl
import time

from . import __version__

HOST = "discord.com"
LIMIT = 2000  # characters in one message
MARKS = {"info": "INFO", "low": "LOW", "medium": "MEDIUM", "high": "HIGH"}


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


def format_alert(alert, system):
    details = ", ".join(f"{name}={value}" for name, value in alert.fields.items())
    line = f"[{MARKS[alert.severity]}] {system} {alert.status}: {alert.title}"
    if details:
        line += f" ({details})"
    # Backticks would break out of the code block used below.
    return f"{alert.time} {line}".replace("`", "'")[: LIMIT - 10]


def batches(alerts, system):
    """Group alerts into messages. Yields (text, number_of_alerts)."""
    lines, size = [], 0
    for alert in alerts:
        line = format_alert(alert, system)
        if lines and size + len(line) + 1 > LIMIT - 8:
            yield "```\n" + "\n".join(lines) + "\n```", len(lines)
            lines, size = [], 0
        lines.append(line)
        size += len(line) + 1
    if lines:
        yield "```\n" + "\n".join(lines) + "\n```", len(lines)


def payload(text):
    # An empty "parse" list means no message can ping a user, a role or everyone.
    return {"content": text, "allowed_mentions": {"parse": []}}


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

    def send(self, text, channel_id=None):
        """True if delivered, False to retry later. http.client follows no redirects."""
        headers = {
            "Authorization": f"Bot {read_token(self.token_file)}",
            "Content-Type": "application/json",
            "User-Agent": f"DiscordBot (https://github.com/zentinel, {__version__})",
        }
        body = json.dumps(payload(text)).encode("utf-8")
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
