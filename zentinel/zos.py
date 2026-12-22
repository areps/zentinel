"""The only place that runs z/OS commands.

The ZOAU console has MASTER authority, so RACF will not stop a wrong command for
us. This module is the guard: it runs display commands from a fixed list and
refuses everything else.
"""

import subprocess

ALLOWED_COMMANDS = (
    "$D SPOOLDEF",
    "D A,ALL",
    "D ASM",
    "F HZSPROC,DISPLAY,CHECKS,EXCEPTIONS",
)


class CommandError(RuntimeError):
    """A command was refused or did not run."""


def is_allowed(command):
    """Exact matches only. Nothing from configuration ever becomes part of a command."""
    return command in ALLOWED_COMMANDS


def _run(argv, timeout):
    # An argument list, never a shell string: "$D" must reach JES2, not a shell.
    try:
        done = subprocess.run(argv, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CommandError(f"{argv[0]} failed: {type(error).__name__}") from error
    if done.returncode != 0:
        raise CommandError(f"{argv[0]} ended with return code {done.returncode}")
    return done.stdout.decode("utf-8", "replace")


def operator_command(command, timeout=60):
    if not is_allowed(command):
        raise CommandError(f"command is not on the display-only list: {command!r}")
    return _run(["opercmd", command], timeout)


def console_log(timeout=120):
    """SYSLOG for the last 10 minutes."""
    return _run(["pcon", "-r"], timeout)
