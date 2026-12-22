# Zentinel

A small z/OS monitoring agent that posts alerts to Discord. A learning project, not a product.

It runs on z/OS UNIX with IBM Python 3.11, ZOAU and SDSF. It only reads from the system, sends only outbound HTTPS, and opens no port.

## What it watches

| Collector | Source | Alerts when |
|---|---|---|
| `spool` | `$D SPOOLDEF` | spool use passes a threshold |
| `tasks` | `D A,ALL` | a task on the watch list is not active |
| `health` (off by default) | the SDSF `CK` panel (`host/health-checks.rexx`) | a medium or high check exception appears or clears |
| `messages` | SYSLOG through `pcon` | a listed message ID is logged |
| `resources` | `D ASM`, two control blocks | CPU, central or auxiliary storage is high |

RACF events from SMF are planned, not built.

## Layout

| Path | What |
|---|---|
| `zentinel/` | the program |
| `tests/` | unit tests, standard library only |
| `config/zentinel.example.json` | settings, including the watch lists |
| `host/` | launcher, started task JCL, RACF and SMF notes |
| `scripts/deploy.py` | copies everything to `/u/zentinel/app` |
| `docs/` | requirements, design, tasks, tests, setup |

## Quick start

```sh
# on the workstation
python -m unittest discover -s tests -t .
python scripts/deploy.py ZENTDEV@<host> /u/zentinel/app   # Git Bash: prefix MSYS_NO_PATHCONV=1

# on z/OS, sends nothing
cd /u/zentinel/app
ZENTINEL_CONFIG=$PWD/config/zentinel.example.json ./host/run.sh --once --dry-run
```

To send real alerts, follow [docs/setup.md](docs/setup.md).
