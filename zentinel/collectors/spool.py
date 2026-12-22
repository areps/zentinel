"""JES2 spool utilisation from $D SPOOLDEF."""

import re

from .. import zos
from ..alerts import Condition


def parse(output):
    percent = re.search(r"\bPERCENT=(\d+(?:\.\d+)?)", output)
    if not percent:
        raise ValueError("no PERCENT value in $D SPOOLDEF output")
    return float(percent.group(1))


def evaluate(percent, settings):
    if percent >= settings["high_percent"]:
        severity, limit = "high", settings["high_percent"]
    elif percent >= settings["warn_percent"]:
        severity, limit = "medium", settings["warn_percent"]
    else:
        return []
    title = f"JES2 spool is {round(percent, 1)}% full"
    return [Condition("spool", severity, title, {"alert_at": f"{limit}%"})]


def collect(settings, run=zos.operator_command):
    return evaluate(parse(run("$D SPOOLDEF")), settings), []
