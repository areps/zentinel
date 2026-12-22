"""Are the critical started tasks up? One D A,ALL, checked against the watch list.

D A,L is not enough: it leaves out system address spaces such as HZSPROC, so
they would look like they are down.
"""

import re

from .. import zos
from ..alerts import Condition

JOB_NAME = re.compile(r"[A-Z$#@][A-Z0-9$#@]{0,7}")
# The first line for each address space starts with its name and carries A=hhhh.
ENTRY = re.compile(r"(?m)^ +([A-Z$#@][A-Z0-9$#@]{0,7}) .*\bA=[0-9A-F]{4}\b")


def active_names(output):
    """Names of all active address spaces, and an error if the list is unreadable."""
    names = set(ENTRY.findall(output))
    if "CNZ4106I" not in output or not names:
        raise ValueError("no address space list in D A,ALL output")
    return names


def collect(settings, run=zos.operator_command):
    names = active_names(run("D A,ALL"))
    conditions = [
        Condition(f"task:{name}", "high", "Started task is not active", {"task": name})
        for name in settings["watch"]
        if name not in names
    ]
    return conditions, []
