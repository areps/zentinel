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
        severity = "high"
    elif percent >= settings["warn_percent"]:
        severity = "medium"
    else:
        return []
    return [Condition("spool", severity, "JES2 spool is filling up", {"used_percent": round(percent, 1)})]


def collect(settings, run=zos.operator_command):
    return evaluate(parse(run("$D SPOOLDEF")), settings), []
