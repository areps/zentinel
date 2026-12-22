"""Space on every online disk volume, SMS-managed or not.

IDCAMS DCOLLECT writes one record per volume. The offsets are those of the
IDCDOUT mapping macro (SYS1.MACLIB); each record starts with its length.
"""

import fnmatch

from .. import zos
from ..alerts import Condition

VOLUME = "V ".encode("cp1047")
SHORTEST = 82  # up to the storage group name length


def parse(data):
    """One dict per volume. "used" is None where DCOLLECT could not measure it."""
    volumes, found, at = [], 0, 0
    while at + 4 <= len(data):
        length = int.from_bytes(data[at : at + 2], "big")
        record = data[at : at + length]
        if length < 24 or len(record) != length:
            raise ValueError("DCOLLECT output is not in the expected layout")
        at += length
        if record[4:6] != VOLUME:
            continue
        if length < SHORTEST:
            raise ValueError("DCOLLECT volume record is too short")
        found += 1
        free = int.from_bytes(record[36:40], "big")  # KB
        capacity = int.from_bytes(record[44:48], "big")
        volser = record[24:30].decode("cp1047").strip()
        problem = None
        if record[31]:
            problem = f"DCOLLECT error byte X'{record[31]:02X}'"
        elif not capacity:
            problem = "DCOLLECT reported no capacity"
        elif free > capacity:
            problem = "DCOLLECT reported more free space than capacity"
        if problem:
            volumes.append({"volser": volser, "used": None, "problem": problem})
            continue
        name_length = int.from_bytes(record[80:82], "big")
        volumes.append(
            {
                "volser": volser,
                "used": round(100 * (capacity - free) / capacity, 1),
                "free_gb": round(free / 1024 / 1024, 1),
                "total_gb": round(capacity / 1024 / 1024, 1),
                "group": record[82 : 82 + name_length].decode("cp1047").strip(),
            }
        )
    if not found or all(volume["used"] is None for volume in volumes):
        raise ValueError("DCOLLECT reported no usable volume")
    return volumes


def evaluate(volumes, settings):
    conditions = []
    for volume in volumes:
        name, used = volume["volser"], volume["used"]
        if any(fnmatch.fnmatch(name, p) for p in settings.get("ignore", [])):
            continue
        if used is None:
            # Same key as "full", so a full volume that stops answering is not "resolved".
            title = f"Volume {name} could not be measured"
            fields = {"why": volume["problem"]}
            conditions.append(Condition(f"dasd:{name}", "low", title, fields, raise_after=3))
            continue
        if used < settings["warn_percent"]:
            continue
        high = used >= settings["high_percent"]
        kind = f"SMS, storage group {volume['group']}" if volume["group"] else "non-SMS"
        fields = {
            "subject": name,
            "percent": used,
            "total": f"{volume['total_gb']} GB",
            "pool": f"storage group {volume['group']}" if volume["group"] else "non-SMS",
            "volume": f"{name} ({kind})",
            "free": f"{volume['free_gb']} GB",
            "alert_at": f"{settings['high_percent' if high else 'warn_percent']}%",
        }
        title = f"Volume {name} is {used}% full"
        conditions.append(Condition(f"dasd:{name}", "high" if high else "medium", title, fields))
    return conditions


def collect(settings, run=zos.volume_records):
    return evaluate(parse(run()), settings), []
