"""The only place that runs z/OS commands.

The ZOAU console can have wide authority, so RACF may not stop a wrong command
for us. This module is the guard: it runs display commands from a fixed list and
refuses everything else. It also runs one fixed REXX exec that only reads.
"""

import os
import subprocess
import tempfile
import threading

ALLOWED_COMMANDS = (
    "$D SPOOLDEF",
    "D A,ALL",
    "D ASM",
    "D TS,L",
)
# A fixed path inside this installation. It is run without arguments.
HEALTH_EXEC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "host", "health-checks.rexx")


# The monitoring loop and a slash command report must not run commands at once.
ONE_AT_A_TIME = threading.Lock()


class CommandError(RuntimeError):
    """A command was refused or did not run."""


def is_allowed(command):
    """Exact matches only. Nothing from configuration ever becomes part of a command."""
    return command in ALLOWED_COMMANDS


def _run(argv, timeout):
    # An argument list, never a shell string: "$D" must reach JES2, not a shell.
    try:
        with ONE_AT_A_TIME:
            done = subprocess.run(argv, capture_output=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise CommandError(f"{argv[0]} failed: {type(error).__name__}") from error
    if done.returncode != 0:
        raise CommandError(f"{argv[0]} ended with return code {done.returncode}")
    output = done.stdout
    # Some z/OS UNIX commands write EBCDIC into a pipe: its newline is x'15'.
    ebcdic = b"\x15" in output and b"\n" not in output
    return output.decode("cp1047" if ebcdic else "utf-8", "replace")


def operator_command(command, timeout=60):
    if not is_allowed(command):
        raise CommandError(f"command is not on the display-only list: {command!r}")
    return _run(["opercmd", command], timeout)


def sessions(timeout=60):
    """Who is logged on to a UNIX terminal."""
    return _run(["who"], timeout)


def health_checks(timeout=60):
    """Health Checker exceptions, read from SDSF. No console command."""
    return _run([HEALTH_EXEC], timeout)


# Read-only report: DCOLLECT lists volumes and their space, and changes nothing.
DCOLLECT = "  DCOLLECT OUTFILE(OUTFILE) VOLUMES(*) NODATAINFO\n"


def volume_records(timeout=300):
    """Binary DCOLLECT volume records. IDCAMS needs mvscmdauth (authorized)."""
    with tempfile.TemporaryDirectory() as folder:
        report = os.path.join(folder, "volumes.bin")
        argv = [
            "mvscmdauth", "--pgm=idcams", "--sysin=stdin", "--sysprint=*",
            f"--outfile={report},recfm=vb,lrecl=32756,blksize=32760,filedata=binary",
        ]
        try:
            with ONE_AT_A_TIME:
                done = subprocess.run(argv, input=DCOLLECT.encode("ascii"), capture_output=True, timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise CommandError(f"mvscmdauth failed: {type(error).__name__}") from error
        # 4 and 8 mean that some volume could not be read; the others are reported.
        if done.returncode not in (0, 4, 8) or not os.path.exists(report):
            raise CommandError(f"DCOLLECT ended with return code {done.returncode}")
        with open(report, "rb") as handle:
            return handle.read()


def console_log(timeout=120):
    """SYSLOG for the last 10 minutes."""
    return _run(["pcon", "-r"], timeout)
