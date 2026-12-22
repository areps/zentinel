# Architecture

![Zentinel architecture](architecture.png)

Source of the picture: [architecture.drawio](architecture.drawio).

## How it starts

The started task `ZENTINEL` runs `BPXBATSL`, which runs `host/run.sh` under `/bin/sh`. The script sets the environment, because a started task does not read `/etc/profile`. It then starts `python3 -m zentinel` with the settings file `/u/zentinel/zentinel.json`.

## One cycle

1. Each enabled collector reads one source. A collector that fails does not stop the others.
2. A collector returns **conditions** (true now, such as a full volume) and **events** (happened once, such as a console message).
3. The pipeline compares them with `state.json` and decides what is new, cleared or repeated. The rules are in [No spam](../README.md#no-spam).
4. New alerts are appended to `alerts.log`, and the state is saved.
5. Alerts that wait are sent to Discord, to the channel for their subject. The state is saved again.
6. Zentinel waits `interval_seconds`, and checks for the stop file every second.

An alert that cannot be sent stays in the queue and is tried again in the next cycle. The queue holds 500 alerts. If it is full, the oldest ones are dropped and the job log says how many.

## Modules

| File in `zentinel/` | Job |
|---|---|
| `__main__.py` | the loop, stop handling, delivery, local log, dry run |
| `config.py` | load and check the JSON settings |
| `zos.py` | the only place that runs commands and programs, one at a time |
| `collectors/*.py` | read one source, parse it, apply limits |
| `alerts.py` | the alert types, and which subject an alert belongs to |
| `pipeline.py` | find new and cleared problems, limit repeats, queue |
| `discord.py` | build the cards and bars, batch them, send, handle rate limits |
| `websocket.py` | a small WebSocket client, because the standard library has none |
| `gateway.py` | the connection that shows the bot online and receives commands, in its own thread |
| `commands.py` | register the slash commands, check who asks, post the answer |
| `reports.py` | the reports behind the commands |

A collector is one function: `collect(settings)` returns `(conditions, events)` or raises an error. It raises when it cannot read its source, so a broken source is never taken to mean "all is well".

## What runs on z/OS

| Collector | What `zos.py` runs |
|---|---|
| `spool`, `tasks`, `resources` | `opercmd` with `$D SPOOLDEF`, `D A,ALL` or `D ASM`; no other command is accepted |
| `messages` | `pcon -r`, which returns the last 10 minutes of SYSLOG |
| `health` | `host/health-checks.rexx`, which reads the SDSF `CK` panel |
| `dasd` | `mvscmdauth` running IDCAMS with `DCOLLECT ... VOLUMES(*) NODATAINFO`, into a temporary file |

`resources` also reads CPU and central storage from two z/OS control blocks in memory, without a command.

The reports also run `D TS,L` and the UNIX command `who`.

## Slash commands

Discord can deliver a command in two ways: by calling a web address of the application, or over a connection that the application opens. Zentinel uses the second, so nothing has to listen on z/OS. The thread identifies with no intents, so it receives no messages or member data, only its commands. It answers within three seconds that it is working, then puts the report in that answer. If the connection breaks it tries again, waiting longer each time, up to 5 minutes. A refused token ends the thread; the monitoring goes on.

## Files it keeps

All are in `state_dir` (`/u/zentinel/var` in the example settings).

| File | What |
|---|---|
| `state.json` | active problems, events already seen, counters, alerts not yet sent |
| `alerts.log` | one JSON line per alert; it grows until you empty it |
| `stop` | you create it to stop the agent; Zentinel removes it |

## Choices and why

| Choice | Why |
|---|---|
| Standard library only | nothing to install on z/OS |
| `opercmd` and `pcon` from ZOAU | simplest supported way to run commands and read SYSLOG from USS |
| Commands run with an argument list, not a shell | a shell would expand `$D` |
| `DCOLLECT` for disk space | one read-only report gives the space of every online volume, SMS or not |
| Health results from the SDSF `CK` panel | READ is enough; `F HZSPROC,DISPLAY` needs `UPDATE`, which also allows changing checks |
| `D A,ALL`, not `D A,L` | `D A,L` omits system address spaces such as `HZSPROC` |
| CPU and storage from control blocks | no command returns CPU percent; each block is checked before use |
| Python files UTF-8, settings ISO8859-1, `host/` files EBCDIC | a UTF-8 shell script fails under the z/OS shell |
| UTC timestamps | a started task may have no time zone set |

## Limits

* A cycle takes tens of seconds, mostly in `opercmd` and `pcon` (about 6 seconds each). `DCOLLECT` took about 7 seconds for 26 volumes. The wait of `interval_seconds` comes on top.
* Each cycle's commands appear in SYSLOG.
* `pcon -r` covers 10 minutes. With an interval near that, or after a long stop, messages can be missed.
* The CPU figure is the system resource manager's view, not an RMF report.
* A volume that `DCOLLECT` cannot measure gets a "could not be measured" alert after 3 checks; its use is then unknown.
* A program can write a message that looks like a system message. Those with the `+` or `@` marker are labelled unverified. No marker is not proof.
* There is no heartbeat card. With slash commands on, the bot's online mark shows that the task runs and reaches Discord. It does not show that the collectors work.
