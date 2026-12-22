"""Selected console messages from SYSLOG.

Only the message ID, the issuing job ID and the time leave this module. Message
text can hold user IDs and resource names, so it is dropped here.

Any program can write a message that looks like a system message. A "+" or "@"
can mark one written by an ordinary (problem state) program; those are labelled.
"""

import hashlib
import re

from .. import zos
from ..alerts import Event

# Hardcopy log layout: record type, routing code, system, date, time, job ID, flags, text.
# Command echoes (second column C) are skipped: they repeat whatever someone typed.
RECORD = re.compile(
    r"^(?P<type>[NMW])[ RI].{8}.{8}[ ]"
    r"(?P<date>\d{5}) (?P<time>\d\d:\d\d:\d\d\.\d\d) "
    r"(?P<job>.{8}) .{8} (?P<text>.*)$"
)
# A message that needs a reply has the reply number in front of its ID.
MESSAGE_ID = re.compile(r"^ *(?P<marker>[*@+]*)(?:\d{2,4} +[*@+]*)?(?P<id>\$HASP\d{3,4}|[A-Z]{3,5}\d{3,5}[A-Z]?)\b")
# The job column can also hold a console name, which may be a user ID.
JOB_ID = re.compile(r"(?:JOB|STC|TSU)\d{5}|[JST]\d{7}")


def parse(output):
    """Yield one dict per log record that starts with a message ID."""
    for line in output.splitlines():
        record = RECORD.match(line)
        if not record:
            continue
        message = MESSAGE_ID.match(record["text"])
        if not message:
            continue
        job = record["job"].strip()
        yield {
            "id": message["id"],
            "when": f"{record['date']} {record['time']}",
            "job": job if JOB_ID.fullmatch(job) else "",
            "from_program": "+" in message["marker"] or "@" in message["marker"],
            "fingerprint": hashlib.sha256(line.encode("utf-8")).hexdigest()[:16],
        }


def collect(settings, run=zos.console_log):
    wanted = settings["message_ids"]
    events = []
    output = run()
    records = list(parse(output))
    if output.strip() and not records:
        raise ValueError("console log lines did not match the expected layout")
    for item in records:
        severity = wanted.get(item["id"])
        if severity is None:
            continue
        fields = {"message_id": item["id"], "job_id": item["job"] or "-", "logged_system_time": item["when"]}
        if item["from_program"]:
            fields["origin"] = "written by a program, not verified"
            severity = "info"
        events.append(Event(f"message:{item['fingerprint']}", severity, "Console message", fields))
    return [], events
