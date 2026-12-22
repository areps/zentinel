"""Exceptions reported by the IBM Health Checker."""

import re

from .. import zos
from ..alerts import Condition

ROW = re.compile(r"(?m)^\s+(\S+)\s+([A-Z0-9_@#$]+)\s+[AI][ED]G?\+?\s+EXCEPTION-(LOW|MED|HIGH)\b")
SEVERITY = {"LOW": "low", "MED": "medium", "HIGH": "high"}


def parse(output):
    if "HZS0200I" not in output:
        raise ValueError("no HZS0200I check summary in Health Checker output")
    return [(owner, check, SEVERITY[level]) for owner, check, level in ROW.findall(output)]


def collect(settings, run=zos.operator_command):
    wanted = settings["severities"]
    rows = parse(run("F HZSPROC,DISPLAY,CHECKS,EXCEPTIONS"))
    conditions = [
        Condition(f"health:{owner}:{check}", severity, "Health Checker exception", {"owner": owner, "check": check})
        for owner, check, severity in rows
        if severity in wanted
    ]
    return conditions, []
