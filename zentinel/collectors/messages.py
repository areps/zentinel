"""Selected console messages from SYSLOG.

By default only the message ID, the issuing job ID and the time leave this
module. Message text can hold user IDs and resource names; it is included only
when the include_text setting is on.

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
MESSAGE_ID = re.compile(r"^ *(?P<marker>[*@+]*)(?:\d{2,4} +(?P<reply_marker>[*@+]*))?(?P<id>\$HASP\d{3,4}|[A-Z]{3,5}\d{3,5}[A-Z]?)\b")
# A later line of a multi-line message (D data, E end, L label) carries the
# number that ends the first line. S continues a long single line.
CONTINUATION = re.compile(r"^[DEL][ R] +(?P<number>\d{1,3}) [0-9A-F]{8} (?P<text>.*)$")
LINE_NUMBER = re.compile(r" +(\d{1,3}) *$")
MAX_LINES, MAX_TEXT = 12, 900
TITLES = {
    "ICH408I": "RACF security violation",
    "IEF450I": "Job or task abended",
    "IEA995I": "Symptom dump written",
    "IEC030I": "Data set ran out of space",
    "IRA200E": "Auxiliary storage shortage",
    "IRA201E": "Critical auxiliary storage shortage",
    "$HASP050": "JES2 resource shortage",
}
# The job column can also hold a console name, which may be a user ID.
JOB_ID = re.compile(r"(?:JOB|STC|TSU)\d{5}|[JST]\d{7}")


def summarize(message_id, text):
    """Title and short details taken from the message. No title: show the text."""
    first, *rest = text.split("\n")
    if message_id == "IEA995I":
        code = next((line for line in rest if "COMPLETION CODE" in line), "see SYSLOG")
        return "Symptom dump written", {"code": code}
    if message_id == "IEF450I":
        ended = re.match(r"IEF450I (\S+) (.*?) ?- ABEND=(\S+) (U\d+)(?: REASON=(\w+))?", first)
        if ended:
            code = ended[4] if ended[3] == "S000" else ended[3]
            details = {"step": ended[2]} if ended[2] else {}
            if ended[5] and ended[5].strip("0"):
                details["why"] = f"reason code {ended[5]}"
            return f"{ended[1]} abended with {code}", details
    user = re.match(r"ICH408I USER\(([^)]*)\) GROUP\(([^)]*)\) NAME\(([^)]*)\)", first)
    if message_id != "ICH408I" or not user:
        return None, {}
    details = {"user": f"{user[3]}, group {user[2]}"}
    # Line positions matter: a file name can hold any of the words looked for below.
    after = rest
    class_line = next((n for n, line in enumerate(rest) if line.startswith("CL(")), 0)
    if class_line:  # a UNIX path, on one or more lines, then its class
        kind = re.match(r"CL\(([^)]*)\)", rest[class_line])
        details["resource"] = f"{''.join(rest[:class_line])} ({kind[1] if kind else '?'})"
        after = rest[class_line + 1 :]
    elif rest:
        resource = re.match(r"(.+) CL\(([^)]*)\)", rest[0])
        if resource:
            details["resource"] = f"{resource[1]} ({resource[2]})"
            after = rest[1:]
    for line in after:
        access = re.match(r"ACCESS INTENT\(([^)]*)\) +ACCESS ALLOWED\(([^)]*)\)", line)
        if access:
            details["access"] = f"wanted {access[1].strip()}, has {access[2].strip()}"
        profile = re.match(r"FROM (\S+)", line)
        if profile:
            details["profile"] = profile[1]
    why = [line for line in after if line.startswith(("INSUFFICIENT", "LOGON", "PROFILE", "WARNING", "TERMINAL", "AT TERMINAL"))]
    # Without a reason the summary would hide what happened.
    if not why:
        return None, {}
    details["why"] = "; ".join(why)
    if any(line.startswith("WARNING") for line in why):
        return f"RACF warning: {user[1]} was allowed without authority", details
    return f"RACF blocked {user[1]}", details


def tidy(line):
    """Squeeze the column padding out of a message line."""
    return " ".join(line.split()).replace(" )", ")")


def whole_message(lines, index, record):
    """All lines of the message that starts at lines[index]."""
    first, more = record["text"], []
    number = LINE_NUMBER.search(first) if record["type"] == "M" else None
    if number:
        first = first[: number.start()]
        for later in lines[index + 1 : index + 200]:  # other messages can come in between
            part = CONTINUATION.match(later)
            if part and int(part["number"]) == int(number[1]) and len(more) < 100:
                more.append(part["text"])
                if later.startswith("E"):
                    break
    else:
        for later in lines[index + 1 : index + 100]:
            if not later.startswith("S "):
                break
            more.append(later[2:])
    kept = [tidy(line) for line in [first, *more] if line.strip()]
    whole = "\n".join(kept)
    short = "\n".join(kept[:MAX_LINES])[:MAX_TEXT]
    return short if short == whole else f"{short}\n(cut short, see SYSLOG)"


def parse(output):
    """Yield one dict per log record that starts with a message ID."""
    # Only a newline ends a record: other control characters in a message must not.
    lines = [line.rstrip("\r") for line in output.split("\n")]
    for index, line in enumerate(lines):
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
            "time": record["time"][:8],
            "job": job if JOB_ID.fullmatch(job) else "",
            "from_program": any(mark in f"{message['marker']}{message['reply_marker'] or ''}" for mark in "+@"),
            "text": whole_message(lines, index, record),
        }


# Abend EC6 with reason code xxxxFFss: a UNIX process ended by signal number ss.
SIGNALLED = re.compile(r"ABEND=SEC6 U\d+ REASON=[0-9A-F]{4}FF([0-9A-F]{2})\b")
CLOSED_PIPE = 13  # SIGPIPE: routine when a command's output is cut short, as by "| head"


def signal_of(message_id, text):
    """The signal that ended a UNIX process, if the message says so."""
    found = SIGNALLED.search(text.split("\n")[0]) if message_id == "IEF450I" else None
    return int(found[1], 16) if found else None


def signature(message_id, text):
    """What makes two messages "the same thing again": no times."""
    if signal_of(message_id, text) == CLOSED_PIPE:
        # Each process has its own job name and number: all of these are one thing.
        text = "closed pipe"
    elif message_id == "IEA995I":
        # The first line never changes: the abend code tells dumps apart.
        lines = text.split("\n")
        text = "\n".join([lines[0], *(line for line in lines if "COMPLETION CODE" in line)])
    elif message_id.startswith(("IRA", "$HASP")):
        text = re.sub(r"\d+", "#", text)  # percentages move while the shortage lasts
    text = re.sub(r"\b(TIME|DATE)=[\d.]+", "", text)
    return hashlib.sha256(f"{message_id}|{text}".encode("utf-8")).hexdigest()[:16]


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
        fields = {"message_id": item["id"], "job": item["job"] or "-", "system_time": item["time"]}
        if item["from_program"]:
            fields["origin"] = "written by a program, not verified"
            severity = "info"
        title = TITLES.get(item["id"], "Console message")
        closed_pipe = signal_of(item["id"], item["text"]) == CLOSED_PIPE
        if closed_pipe:
            severity = "info"
        if settings.get("include_text"):
            summary, details = (None, {}) if item["from_program"] else summarize(item["id"], item["text"])
            title = summary or title
            if closed_pipe:
                title = f"{title} (closed pipe, usually harmless)"
            # The text is always kept, so alerts.log has it. The card shows it only
            # when there is no summary.
            fields.update(details, text=item["text"])
        # RACF often writes the same message twice in one second: report it once.
        same = "|".join((item["when"][:14], item["job"], item["text"]))
        key = f"message:{hashlib.sha256(same.encode('utf-8')).hexdigest()[:16]}"
        events.append(Event(key, severity, title, fields, signature(item["id"], item["text"])))
    return [], events
