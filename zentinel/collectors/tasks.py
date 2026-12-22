"""Are the critical started tasks up? One D A,ALL, checked against the watch list.

D A,L is not enough: it leaves out system address spaces such as HZSPROC, so
they would look like they are down.
"""

import re

from .. import zos
from ..alerts import Condition

JOB_NAME = re.compile(r"[A-Z$#@][A-Z0-9$#@]{0,7}")
# The first line for each address space starts with its name. The type stands
# before A=hhhh: S or * are started tasks and system address spaces, J is a
# batch job and T a TSO user, which anyone could name after a watched task.
ENTRY = re.compile(r"(?m)^ +([A-Z$#@][A-Z0-9$#@]{0,7}) .* (\S+) +A=[0-9A-F]{4}\b")


def active_names(output):
    """Names of all active address spaces, and an error if the list is unreadable."""
    names = {name for name, kind in ENTRY.findall(output) if kind[0] in "S*"}
    if "CNZ4106I" not in output or not names:
        raise ValueError("no address space list in D A,ALL output")
    return names


def collect(settings, run=zos.operator_command):
    names = active_names(run("D A,ALL"))
    conditions = [
        Condition(f"task:{name}", "high", f"Started task {name} is not active")
        for name in settings["watch"]
        if name not in names
    ]
    return conditions, []
