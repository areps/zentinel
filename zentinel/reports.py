"""Reports on demand. Each returns a list of Discord cards."""

import fnmatch
import re
import sys

from . import discord, zos
from .collectors import dasd, resources, spool, tasks

# D TS,L lists each TSO user as name and swap state.
TSO_USER = re.compile(r"(?<!\S)([A-Z$#@][A-Z0-9$#@]{0,7}) +(?:IN|OUT|OWT|NSW|LSW)\b")
# who: user, terminal, month, day, time. The address it may add is not sent.
SESSION = re.compile(r"(?m)^(\S+) +(\S+) +([A-Z][a-z]{2} +\d+ +\d\d:\d\d)")


def listed(names, most=60):
    """Names as short code chips; a very long list is cut and counted."""
    more = f" and {len(names) - most} more" if len(names) > most else ""
    return " ".join(f"`{name}`" for name in names[:most]) + more


def storage(settings, run=zos.volume_records):
    options = settings["collectors"].get("dasd", {})
    warn, high = options.get("warn_percent", 85), options.get("high_percent", 95)
    groups, plain, unmeasured, ignored = {}, [], [], []
    for volume in dasd.parse(run()):
        if any(fnmatch.fnmatch(volume["volser"], pattern) for pattern in options.get("ignore", [])):
            ignored.append(volume["volser"])
        elif volume["used"] is None:
            unmeasured.append(volume["volser"])
        elif volume["group"]:
            groups.setdefault(volume["group"], []).append(volume)
        else:
            plain.append(volume)

    def used(members):
        total = sum(volume["total_gb"] for volume in members)
        free = sum(volume["free_gb"] for volume in members)
        return (100 * (total - free) / total if total else 0), total

    managed = []
    for name, members in sorted(groups.items(), key=lambda item: -used(item[1])[0]):
        percent, total = used(members)
        count = f"{len(members)} vol{'s' if len(members) > 1 else ''}"
        names = listed([volume["volser"] for volume in members])
        detail = f"of {total:.0f} GB \u00b7 {count}"
        managed.append(discord.gauge(name, percent, detail, warn, high) + f"\n{names}")
    others = [
        discord.gauge(volume["volser"], volume["used"], f"of {volume['total_gb']:.0f} GB", warn, high)
        for volume in sorted(plain, key=lambda volume: -volume["used"])
    ]
    measured = [*plain, *(volume for members in groups.values() for volume in members)]
    full = sum(1 for volume in measured if volume["used"] >= warn)
    verdict = f"\u26A0\uFE0F {full} volumes at {warn}% or more" if full else "\u2705 All volumes within normal range"
    for label, names in (("Not measured", unmeasured), ("Ignored", ignored)):
        if names:
            verdict += f"\n{label}: {listed(names)}"
    cards = []
    if managed:
        cards.append(discord.report_card("\U0001F4BE SMS storage groups", managed))
    if others:
        cards.append(discord.report_card("\U0001F4BF Non-SMS volumes", others))
    severity = "medium" if full else "info"
    cards.append(discord.report_card("Storage summary", [verdict], severity, settings["system_alias"]))
    return cards


def users(settings, run=zos.operator_command, who=zos.sessions):
    listing = run("D TS,L")
    if "CNZ4105I" not in listing:
        raise ValueError("no TSO user list in D TS,L output")
    tso = TSO_USER.findall(listing.split("ACTIVE/MAX", 1)[-1])
    lines = [f"**TSO** ({len(tso)}): " + (listed(tso, 150) or "nobody")]
    sessions = SESSION.findall(who())
    rows = "\n".join(f"`{user}` {discord.escape(terminal)} since {discord.escape(since)}" for user, terminal, since in sessions[:25])
    more = f"\nand {len(sessions) - 25} more" if len(sessions) > 25 else ""
    lines.append(f"**UNIX terminals** ({len(sessions)}):\n" + (rows or "nobody") + more)
    return [discord.report_card("\U0001F465 Logged-on users", lines, "info", settings["system_alias"])]


def system(settings, run=zos.operator_command, storage_read=resources.read_cpu_and_storage):
    options = settings["collectors"]
    limit = options.get("resources", {})
    bars = []
    if storage_read is not resources.read_cpu_and_storage or sys.platform == "zos":
        cpu, central = storage_read()
        bars.append(discord.gauge("CPU", cpu, "busy", limit.get("cpu_percent", 90)))
        bars.append(discord.gauge("Central storage", central, "used", limit.get("central_percent", 90)))
    aux = resources.parse_aux(run("D ASM"))
    bars.append(discord.gauge("Auxiliary storage", aux, "fullest page data set", limit.get("aux_percent", 50)))
    spooled = spool.parse(run("$D SPOOLDEF"))
    warn, high = (options.get("spool", {}).get(name, value) for name, value in (("warn_percent", 80), ("high_percent", 90)))
    bars.append(discord.gauge("JES2 spool", spooled, "used", warn, high))
    watch = options.get("tasks", {}).get("watch", [])
    down = []
    if watch:
        active = tasks.active_names(run("D A,ALL"))
        down = [name for name in watch if name not in active]
        state = f"\u2705 All {len(watch)} watched tasks are active"
        if down:
            state = "\U0001F534 Not active: " + " ".join(f"`{name}`" for name in down)
        bars.append(state)
    severity = "high" if down else "info"
    return [discord.report_card("\U0001F5A5\uFE0F System status", bars, severity, settings["system_alias"])]
