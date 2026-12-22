"""Exceptions reported by the IBM Health Checker, read from the SDSF CK panel.

The console command F HZSPROC,DISPLAY would give the same list, but needs UPDATE
on a MODIFY profile, which also allows changing and deleting checks.
"""

import re

from .. import zos
from ..alerts import Condition

ROW = re.compile(r"(?m)^ZCK\|([^|\s]+)\|([^|\s]+)\|EXCEPTION-(LOW|MEDIUM|HIGH)[ ]*$")
TOTAL = re.compile(r"(?m)^ZCK CHECKS [1-9]\d* EXCEPTIONS (\d+)[ ]*$")
SEVERITY = {"LOW": "low", "MEDIUM": "medium", "HIGH": "high"}


def parse(output):
    total = TOTAL.search(output)
    rows = [(owner, check, SEVERITY[level]) for owner, check, level in ROW.findall(output)]
    # A missing or unmatched total means we did not see the whole list.
    if not total or int(total[1]) != len(rows):
        raise ValueError("incomplete check list from the SDSF CK panel")
    return rows


def collect(settings, run=zos.health_checks):
    wanted = settings["severities"]
    conditions = [
        Condition(f"health:{owner}:{check}", severity, "Health Checker exception", {"owner": owner, "check": check})
        for owner, check, severity in parse(run())
        if severity in wanted
    ]
    return conditions, []
