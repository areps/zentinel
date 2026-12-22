# Zentinel

A small z/OS monitoring agent that posts alerts to Discord. It is a learning project on a development system, not a product.

It runs as a started task in z/OS UNIX. It is written in Python 3.11 with the standard library only, and uses ZOAU and SDSF to read from the system. It changes nothing on z/OS, makes only outbound HTTPS and WebSocket connections to Discord, and opens no port.

## Architecture

![Zentinel architecture](docs/architecture.png)

To edit the picture, open its draw.io source, [docs/architecture.drawio](docs/architecture.drawio). The design is explained in [docs/architecture.md](docs/architecture.md).

Every cycle, Zentinel reads the system, compares the result with what it saw before, writes new alerts to a local log, and sends them to Discord. It can also answer [slash commands](#reports-on-demand) with a report.

## What is monitored

| Collector | What | Data source | Alerts when (example settings) |
|---|---|---|---|
| `spool` | JES2 spool use | `$D SPOOLDEF` | 80% (medium), 90% (high) |
| `dasd` | space on each online disk volume, SMS and non-SMS | IDCAMS `DCOLLECT` | 85% (medium), 95% (high) |
| `tasks` | started tasks on a watch list | `D A,ALL` | a task is not active (high) |
| `messages` | listed console message IDs, such as RACF `ICH408I` | SYSLOG, through `pcon` | a listed message is logged |
| `resources` | CPU | a z/OS control block | 90% or more, 3 checks in a row |
| `resources` | central storage | a z/OS control block | 90% or more, 3 checks in a row |
| `resources` | auxiliary storage | `D ASM` | the fullest local page data set is 50% or more |
| `health` (off) | IBM Health Checker exceptions | the SDSF `CK` panel | a medium or high exception appears |

The limits come from [config/zentinel.example.json](config/zentinel.example.json). You can change them in your own settings file.

RACF events from SMF are planned, not built.

## What an alert looks like

Each alert is one coloured card. This example uses made-up names and is shown as plain text:

```
[red]  RACF blocked DEMOUSR
User: EXAMPLE USER, group DEMOGRP
Resource: DEMO.PAYROLL.DATA (DATASET)
Access: wanted READ, has NONE
Why: INSUFFICIENT ACCESS AUTHORITY
Profile: DEMO.**
DEVSYS · job TSU00000 · log 10:00:03 · date and time of the alert
```

A card about high utilization (disk volume, spool, CPU, storage) shows a bar:

```
[orange]  Volume VOL001 is 90.0% full
VOL001 · WARN
█████████░ 90% of 26.0 GB · 2.6 GB free · alert at 85%
DEVSYS · date and time of the alert
```

When a standing problem goes away, a green card says `Resolved:` and the title of the problem.

## Reports on demand

With `discord.commands` on, the bot shows as online and answers three commands. Each reads the system at that moment.

| Command | Report |
|---|---|
| `/system` | CPU, central storage, auxiliary storage, JES2 spool and the watched tasks |
| `/storage` | disk space by SMS storage group, and each non-SMS volume |
| `/users` | TSO users and UNIX terminal sessions (without their network addresses). Only the person who asked sees it |

The commands take no input. Only server administrators see them until the server owner allows others, and they work only in the alert channels. See [Slash commands](docs/setup.md#slash-commands).

## No spam

| Rule | What happens | Default |
|---|---|---|
| Standing problem | One card when it starts, and one more only if it reaches a new, worse severity | |
| Cleared problem | One `Resolved` card, after the problem has stayed away for several checks | `clear_after`: 3 |
| Short spike | CPU and central storage must stay high for 3 checks in a row | |
| Many problems at first start | A collector with more than 3 standing problems on its first run sends one summary card | |
| Repeated event | The same message again (same ID and text, apart from times) is only counted. One card gives the count later. Symptom dumps with the same code, and UNIX processes ended by the same signal, count as repeats | `repeat_minutes`: 60 |
| Flood | Messages get a limited number of cards an hour for each subject and severity. A card says so as soon as the limit is reached, and another later says how many were held back. Standing problems are never held | `max_per_hour`: 20 |
| Broken collector | One card after it has failed 3 times in a row, resolved after `clear_after` good checks | |

`Resolved` cards are never held back. Cards that are ready at the same time are sent together in as few Discord messages as possible. The three settings are in the `limits` block of the settings file.

## Quick start

You need z/OS with IBM Open Enterprise SDK for Python 3.11, ZOAU, SDSF and SSH, outbound HTTPS to `discord.com`, and someone with RACF authority. The full steps are in [docs/setup.md](docs/setup.md).

1. Create the user IDs and permits ([host/racf-setup.txt](host/racf-setup.txt)).
2. Test and deploy from your workstation:

   ```sh
   python -m unittest discover -s tests -t .
   python scripts/deploy.py ZENTDEV@<host> /u/zentinel/app   # Git Bash: prefix MSYS_NO_PATHCONV=1
   ```

3. On z/OS, do a dry run. It prints the alerts and sends nothing:

   ```sh
   cd /u/zentinel/app
   ZENTINEL_CONFIG=$PWD/config/zentinel.example.json ./host/run.sh --once --dry-run
   ```

4. Create the Discord bot, the settings file and the token file.
5. Copy [host/ZENTINEL.jcl](host/ZENTINEL.jcl) to a PROCLIB as member `ZENTINEL`.

## Start and stop

| Action | How |
|---|---|
| Start | `S ZENTINEL` |
| Stop | create the stop file: `touch /u/zentinel/var/stop` |
| Cancel | `C ZENTINEL` |

Prefer the stop file: the task ends with return code 0, while a cancel ends it with abend S222. `P ZENTINEL` is not handled. See [Operate](docs/setup.md#operate) and [Troubleshoot](docs/setup.md#troubleshoot).

## Security

* The started task runs as `ZENTSTC`, a protected user ID that nobody can log on with.
* The program issues only a fixed list of display commands and read-only programs. Nothing from the settings or from Discord becomes part of a command.
* Slash commands are off unless `discord.commands` is on. The `/system` and `/storage` answers are visible to everyone in the channel.
* The bot token is in a file that only its owner can read. It is never in the source, the JCL or the logs.
* With the example settings, console message text goes to Discord. It holds user IDs and resource names. Set `messages.include_text` to `false` to stop this.
* Cards also carry names from your system, such as job names, volume serials and storage group names.
* Cards cannot ping anyone. HTTPS certificates and host names are verified.
* The RACF permits in the example go to the started task's ID only. They allow all MVS and JES2 display commands, not only the ones Zentinel issues.
* `ZENTDEV` owns the program files. Whoever can use `ZENTDEV` can change what the started task runs, and so can also reach the token. That is acceptable for a development system. For anything else, keep the program in a directory that only a superuser can change.

The rules are listed in [docs/requirements.md](docs/requirements.md#security).

## Documents

| Document | What it holds |
|---|---|
| [docs/setup.md](docs/setup.md) | install, settings, operation, troubleshooting, words used |
| [docs/architecture.md](docs/architecture.md) | how it works and why |
| [docs/requirements.md](docs/requirements.md) | what it shall do |
| [docs/test-cases.md](docs/test-cases.md) | what has been tested, and what has not |
| [docs/tasks.md](docs/tasks.md) | done, next and later |

## Layout

| Path | What |
|---|---|
| `zentinel/` | the program |
| `tests/` | unit tests, standard library only |
| `config/` | example settings |
| `host/` | launcher, started task JCL, Health Checker exec, RACF and SMF notes |
| `scripts/deploy.py` | copies the program to z/OS |
| `docs/` | the documents above |

## License

[MIT](LICENSE).
