"""CPU, central storage and auxiliary storage utilisation.

Auxiliary storage comes from D ASM. CPU and central storage are read from two
z/OS control blocks, which any program may read. Each control block is checked
for its eyecatcher before a value is used, so a wrong offset fails loudly.
"""

import ctypes
import re
import sys

from .. import zos
from ..alerts import Condition

PAGE_DATASET = re.compile(r"(?m)^\s+(PLPA|COMMON|LOCAL)\s+(\d{1,3})%")


def parse_aux(output):
    """Highest percent full of any local page data set."""
    local = [int(percent) for kind, percent in PAGE_DATASET.findall(output) if kind == "LOCAL"]
    if not local:
        raise ValueError("no LOCAL page data set in D ASM output")
    return max(local)


def _bytes_at(address, length):
    return ctypes.string_at(address, length)


def read_cpu_and_storage(read=_bytes_at):
    """(cpu_percent, central_storage_percent) from the CCT and RCE."""

    def word(address):
        return int.from_bytes(read(address, 4), "big")

    def block(address, eyecatcher):
        address &= 0x7FFFFFFF
        found = read(address, len(eyecatcher))
        if found != eyecatcher.encode("cp1047"):
            raise ValueError(f"control block {eyecatcher.strip()} not where expected")
        return address

    cvt = word(16) & 0x7FFFFFFF  # PSA+x'10'
    rmct = block(word(cvt + 0x25C), "RMCT")  # CVTOPCTP
    cct = block(word(rmct + 4), "CCT ")  # RMCTCCT
    rce = block(word(cvt + 0x490), "RCE ")  # CVTRCEP

    cpu = int.from_bytes(read(cct + 0x66, 2), "big")  # CCVUTILP
    pool = word(rce + 0x04)  # RCEPOOL, frames
    available = word(rce + 0x88)  # RCEAFC, available frames
    if not (0 <= cpu <= 100 and 0 < pool and 0 <= available <= pool):
        raise ValueError("control block values are out of range")
    return cpu, round(100 * (pool - available) / pool, 1)


TITLES = {
    "cpu": "CPU is {}% busy",
    "central": "Central storage is {}% used",
    "aux": "Auxiliary storage is {}% full (fullest local page data set)",
}


SUBJECTS = {"cpu": "CPU", "central": "Central storage", "aux": "Auxiliary storage"}


def evaluate(values, settings):
    conditions = []
    for name, percent in values.items():
        limit = settings[f"{name}_percent"]
        if percent >= limit:
            title = TITLES[name].format(percent)
            fields = {"subject": SUBJECTS[name], "percent": percent, "alert_at": f"{limit}%"}
            # CPU and real storage jump around: report them only when they stay high.
            conditions.append(Condition(f"resource:{name}", "medium", title, fields, 1 if name == "aux" else 3))
    return conditions


def collect(settings, run=zos.operator_command, storage=read_cpu_and_storage):
    values = {"aux": parse_aux(run("D ASM"))}
    if storage is not read_cpu_and_storage or sys.platform == "zos":
        values["cpu"], values["central"] = storage()
    return evaluate(values, settings), []
