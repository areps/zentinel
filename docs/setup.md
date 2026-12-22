# Setup, operation and troubleshooting

* Install: [before you start](#before-you-start), [user IDs](#1-user-ids-and-deploy), [dry run](#2-dry-run), [Discord bot](#3-discord-bot), [settings and token](#4-settings-and-token), [started task](#5-started-task), [slash commands](#slash-commands)
* Use: [operate](#operate), [settings](#settings), [troubleshoot](#troubleshoot), [remove](#removing-it), [words used here](#words-used-here)

## Before you start

On z/OS you need:

* z/OS UNIX with SSH.
* IBM Open Enterprise SDK for Python 3.11 in `/usr/lpp/IBM/cyp/v3r11/pyz`, and ZOAU in `/usr/lpp/IBM/zoautil`. If they are elsewhere, change the paths in `host/run.sh` before you deploy.
* SDSF.
* A CA certificate file (the example uses `/etc/cacert.pem`) and outbound HTTPS to `discord.com`.
* A directory `/u/zentinel`, best as its own zFS file system. How you create it depends on your site.
* Someone with RACF authority, and someone with superuser authority.

On your workstation you need Python, `ssh`, `sftp` and a copy of this repository.

## 1. User IDs and deploy

Work through [`host/racf-setup.txt`](../host/racf-setup.txt) one command at a time. Read each line before you run it. It does this:

| Step | What it creates |
|---|---|
| 1 | group `ZENTGRP`, user `ZENTDEV` to develop, protected user `ZENTSTC` to run |
| 2 | a `STARTED` profile, so that the task `ZENTINEL` runs as `ZENTSTC` |
| 3, 4 | permits for operator consoles, SDSF and display commands. The permits are on `ZENTSTC` only |
| 5 | permits for the Health Checker results. Needed only if you turn that collector on |
| 6 | owners and modes of the files in `/u/zentinel` (run in a USS shell as superuser) |

The display permits are wide: they allow all MVS and JES2 displays. The file has no permit made only for the disk checks.

Set up SSH key logon for `ZENTDEV`: put the public key in `/u/zentinel/.ssh/authorized_keys`, owned by `ZENTDEV`, mode 600 in a mode 700 directory. The deploy needs a logon without a prompt, because `sftp -b` cannot ask for a password or passphrase (use `ssh-agent` if the key has one).

`ZENTDEV` owns `/u/zentinel/app`, so deploy as `ZENTDEV`:

```sh
python scripts/deploy.py ZENTDEV@<host> /u/zentinel/app -i ~/.ssh/zentinel_dev
```

In Git Bash, put `MSYS_NO_PATHCONV=1` in front. The script converts the files to the encodings that z/OS needs, and refuses a target outside `/u/zentinel/`.

## 2. Dry run

A dry run prints the alerts. It sends nothing and remembers nothing. On z/OS, as `ZENTDEV`:

```sh
cd /u/zentinel/app
ZENTINEL_CONFIG=$PWD/config/zentinel.example.json ./host/run.sh --once --dry-run
```

It is good when:

* there is no line `WARNING collector ... failed`,
* the last lines include `dry run: N alerts, nothing sent`,
* SYSLOG shows no `ICH408I` for `ZENTDEV`. If it does, permit exactly what it names.

One pass never shows a CPU or central storage alert, because they need 3 checks in a row. The coloured marks may show as codes such as `\U0001f534`.

## 3. Discord bot

1. <https://discord.com/developers/applications>: **New Application**, then **Bot**. Turn **Public Bot** off. If it refuses to save, first set **Installation > Install Link** to **None**. Leave all privileged intents off.
2. **Reset Token** and copy it. Do not paste it into a chat, an e-mail or a file on the workstation.
3. Invite it: `https://discord.com/oauth2/authorize?client_id=<APPLICATION_ID>&scope=bot%20applications.commands&permissions=3072` (View Channel, Send Messages and slash commands).
4. Create a private channel and add the bot to it. For separate subjects, create one channel each, for example `#racf`, `#health` and `#performance`.
5. Discord **Settings > Advanced > Developer Mode** on, then right-click the channel, **Copy Channel ID**.

The bot shows as offline in Discord unless [slash commands](#slash-commands) are on: without them, Zentinel only posts messages and keeps no connection open.

## 4. Settings and token

Log on with `ssh` in your own terminal, as a user who can use `su`. The `secrets` and `var` directories belong to `ZENTSTC`, which nobody can log on as.

```sh
su                                                     # these files are not yours
cd /u/zentinel
cp -p app/config/zentinel.example.json zentinel.json   # -p keeps the encoding tag
vi zentinel.json                                       # set system_alias, channel_id, watch list
cp app/host/set-token.sh secrets/                      # ZENTDEV owns app/: read the copy first
cat secrets/set-token.sh
sh secrets/set-token.sh                                # paste the token at the hidden prompt
rm secrets/set-token.sh
chown ZENTSTC:ZENTGRP secrets/discord.token
exit
```

The token goes to `/u/zentinel/secrets/discord.token`, mode 600. Never run a script from `app/` as a superuser without reading it: whoever can use `ZENTDEV` can change it. See [Settings](#settings) for what else you can change.

If `vi` shows unreadable characters, quit with `:q!` and check `ls -T zentinel.json`. It should say `ISO8859-1`. If not, run `chtag -tc ISO8859-1 zentinel.json`.

Do not run `run.sh --once` without `--dry-run` as a superuser: it creates files in `var` that the started task cannot read. The first real send is the started task.

### Optional: test sending as ZENTDEV

Use a separate copy and leave `zentinel.json` alone. This sends real messages.

```sh
cd /u/zentinel
mkdir -p dev/var
cp -p zentinel.json dev/            # in the copy, set state_dir to /u/zentinel/dev/var
                                    # and token_file to /u/zentinel/dev/discord.token
sh app/host/set-token.sh /u/zentinel/dev/discord.token
ZENTINEL_CONFIG=/u/zentinel/dev/zentinel.json app/host/run.sh --once
```

From a Windows PC with key logon as `ZENTDEV`, the development token can be stored without `su` or `vi`:

```powershell
& "$env:SystemRoot\System32\OpenSSH\ssh.exe" -t -i $HOME\.ssh\zentinel_dev ZENTDEV@<host> "sh /u/zentinel/app/host/set-token.sh /u/zentinel/dev/discord.token"
```

Use a separate bot token for development where you can, and give the started task its own with the steps above. Delete the development token file when you have finished testing.

A dry run or test send as `ZENTDEV` needs the RACF permits of step 3 and 4 of `host/racf-setup.txt` for `ZENTDEV` too. Delete them again afterwards.

## 5. Started task

1. Copy [`host/ZENTINEL.jcl`](../host/ZENTINEL.jcl) to a PROCLIB of your site as member `ZENTINEL`.
2. Enter `S ZENTINEL`.
3. Check that it runs under `ZENTSTC` (`D A,ZENTINEL` or SDSF `DA`), and that its `STDOUT` shows `started`.

On its first run it reports what is wrong now. After that it reports changes. No card can simply mean that nothing is wrong.

## Slash commands

Set `discord.commands` to `true` and restart the task. Zentinel then keeps one outbound connection to the Discord Gateway (`gateway.discord.gg`, port 443), shows as online, and registers `/system`, `/storage` and `/users` in the server of the default channel. The job log says `discord: online`.

* **Who can use them.** At first only server administrators. To allow others, use **Server Settings > Integrations > your bot**. To limit them further on the z/OS side, list user IDs in `discord.command_users`.
* **Where.** Only in the channels named in the settings. A command anywhere else is refused.
* **What they run.** The fixed display commands of the monitoring, plus `D TS,L` and `who`. They take no input. One report runs at a time.
* **Who can read the answer.** `/system` and `/storage`: everyone who can read that channel. `/users`: only the person who asked, because it holds user IDs. `messages.include_text` does not change this.
* **One connection.** Only the running agent connects. `--once` and `--dry-run` do not. Do not run two long-running agents with the same bot token: both would answer.

## Operate

| Task | How |
|---|---|
| Start | `S ZENTINEL` |
| Stop | `touch /u/zentinel/var/stop` (a member of `ZENTGRP`, or a superuser) |
| Cancel | `C ZENTINEL` |
| Is it running? | `D A,ZENTINEL` or SDSF `DA` |
| Program messages | the `STDOUT` DD of the started task, times in UTC |
| Crash details | the `STDERR` DD |
| Alert history | `/u/zentinel/var/alerts.log`, readable by `ZENTSTC` and superusers |

* **Stop file.** Zentinel looks for it while it waits between cycles. During a cycle, it stops after that cycle. A stop file left from before is removed at start. On the started task it ends with return code 0, so prefer it to a cancel.
* **`P ZENTINEL`** is not handled.
* **Cancel.** State is saved in each cycle. If you cancel while cards are being sent, a card can arrive twice.
* **Change settings.** Settings are read at start only. Stop, edit, start.
* **Update the program.** Deploy again, then stop and start. `state.json` is kept. Compare your `zentinel.json` with the new example: a collector that is not listed does not run. For example, without a `dasd` block there are no disk volume alerts.
* **Report everything again.** Stop, delete `state.json`, start. Alerts that were not yet sent are lost.
* **`alerts.log` grows.** Nothing trims it. Empty it from time to time while the task is stopped.

## Settings

The file is JSON. The started task reads `/u/zentinel/zentinel.json`. Start from [`config/zentinel.example.json`](../config/zentinel.example.json).

| Setting | Meaning |
|---|---|
| `system_alias` | the system name shown on cards. Required |
| `interval_seconds` | wait between cycles, a whole number, at least 30. Required |
| `state_dir` | where state, log and stop file are. Required |
| `limits.repeat_minutes` | how long repeats of an event are only counted. 60 if left out |
| `limits.clear_after` | checks without the problem before `Resolved`. 3 if left out |
| `limits.max_per_hour` | message cards per hour for each subject and severity. 20 if left out |
| `discord.channel_id` | the default channel. Required |
| `discord.channels` | other channels per subject, see below |
| `discord.commands` | `true` turns the slash commands on. Off if left out |
| `discord.command_users` | Discord user IDs, in quotes, that may use the commands. Empty or left out: whoever Discord lets use them |
| `discord.token_file` | path of the token file. Required. Never put the token itself in the settings |
| `discord.ca_file` | CA certificates for HTTPS |
| `collectors.<name>.enabled` | `false` turns a collector off. A collector that is not listed does not run |

| Collector | Its settings |
|---|---|
| `spool` | `warn_percent`, `high_percent` |
| `dasd` | `warn_percent`, `high_percent`, `ignore` (volume names or patterns such as `"SPL*"`) |
| `tasks` | `watch` (job names of tasks that must always run) |
| `messages` | `message_ids` (each with `info`, `low`, `medium` or `high`), `include_text` |
| `resources` | `cpu_percent`, `central_percent`, `aux_percent` |
| `health` | `severities` |

If you remove a task from `watch`, or add a volume to `ignore`, an open alert for it is reported as resolved.

### Channels

`discord.channel_id` is the default. Leave a subject out to use the default, and give two subjects the same ID to share a channel.

| Subject | What goes there |
|---|---|
| `security` | RACF console messages (`ICH`, `IRR`) |
| `health` | started tasks, Health Checker (including its RACF checks), other messages, collector failures |
| `performance` | spool, disk volumes, CPU, central and auxiliary storage, `IRA` messages, `$HASP050` |

The bot must be a member of every channel used.

```json
"discord": {
  "channel_id": "<default channel ID>",
  "channels": {
    "security": "<racf channel ID>",
    "health": "<health channel ID>",
    "performance": "<performance channel ID>"
  },
  "token_file": "/u/zentinel/secrets/discord.token",
  "ca_file": "/etc/cacert.pem"
}
```

### Console messages

`message_ids` lists the messages you want. The example has these:

| ID | Meaning |
|---|---|
| `ICH408I` | RACF refused access |
| `IEF450I` | a job or task abended |
| `IEA995I` | a symptom dump was taken |
| `IRA200E`, `IRA201E` | auxiliary storage shortage |
| `$HASP050` | JES2 resource shortage |
| `IEC030I` | data set ran out of space (abend B37) |

`include_text` is `true` in the example and `false` if left out.

* `true`: cards hold message details, including user IDs and resource names. `ICH408I` and `IEF450I` get a short summary, and `IEA995I` shows only its completion code. Other messages show their text. `alerts.log` keeps the text.
* `false`: cards hold a title, message ID, job ID and time. No message text is kept. A message ID that you add yourself shows only as `Console message`.

### Health Checker alerts

Off in the example, because a system can have many standing exceptions. To turn them on, set `collectors.health.enabled` to `true` and run step 5 in `host/racf-setup.txt`.

## Troubleshoot

Look at the `STDOUT` DD first.

| What you see | Likely cause | What to do |
|---|---|---|
| `configuration: ...`, exit code 12 | the settings file is missing, is not valid JSON, or has a wrong value | the line names the problem. Fix it and start again |
| `discord: ...` at start, exit code 8 | token file missing, not readable by `ZENTSTC`, readable by others, empty or not one plain line; `channel_id` not a number; `ca_file` missing | check the file, its owner and mode 600 |
| `Discord refused the request with HTTP 401`, `403` or `404`, exit code 8 | 401: wrong or reset token. 403: the bot may not post in that channel. 404: wrong channel ID | fix it and start again. Unsent alerts stay queued |
| `delivery failed; N alerts stay queued` | network, TLS, Discord or its rate limit | check outbound HTTPS and `ca_file`. It is tried again each cycle |
| `collector X failed: ...`, or a card `Collector X is not working` | that collector cannot read its source | see the next table |
| A Python traceback in `STDERR` | for example a damaged `state.json`, or `state_dir` not writable | read the last line of the traceback |
| No cards | the task is not running, nothing is wrong, or the problem was already reported | check that it runs; see [No spam](../README.md#no-spam) |
| Only one card `Standing problems at start` | more than 3 problems on the first run | this is expected. Later changes are reported one by one |
| `N more alerts were held back` | the hourly limit was reached | read `alerts.log` |
| A console message has no card | it is not in `message_ids`, it was a counted repeat, or it is older than the 10 minutes that `pcon -r` returns | look in SYSLOG |
| A card says `written by a program, not verified` | an ordinary program wrote the message | check in SYSLOG who wrote it before you act |
| The bot is offline, or the commands are missing | `discord.commands` is not `true`; no outbound connection to `gateway.discord.gg`; the bot was invited without `applications.commands` | read the job log for `discord gateway` lines. Restart Discord to reload the command list |
| `The application did not respond` | the task is not running or not connected | check the task and the job log |
| The stop file does nothing | wrong path, or a cycle is still running | the file is `stop` in `state_dir`. Wait, or use `C ZENTINEL` |
| `missing closing quote` | a shell script is tagged UTF-8 | copy the files with `scripts/deploy.py` |
| `no matching mac found` on the workstation | another `ssh` is first on your `PATH` (terminal emulators often install one) | use the full path of the Windows OpenSSH, or for `deploy.py` put its folder first |

For a failed collector:

| Collector or text | Check |
|---|---|
| `spool`, `tasks`, `resources` | `ICH408I` in SYSLOG; steps 3 and 4 of `host/racf-setup.txt` |
| `messages` | `ICH408I` in SYSLOG; whether `pcon -r` works for that user |
| `dasd` | `ICH408I` in SYSLOG; whether ZOAU `mvscmdauth` works for that user; space in `/tmp` |
| `health` | step 5 of `host/racf-setup.txt`; the SDSF `CK` panel must have a `STATUS` column |
| `FileNotFoundError` | the ZOAU path in `host/run.sh` |
| `python3` not found in the job output, and the program never starts | `PYTHON_HOME` in `host/run.sh` |
| `KeyError` | a setting is missing in that collector's block |
| `ValueError` | the output did not look as expected; run the command yourself and compare |

## Removing it

Stop the task, delete the PROCLIB member, run the undo lines in `host/racf-setup.txt`, and delete the data set behind `/u/zentinel`.

## Words used here

| Word | Meaning |
|---|---|
| z/OS UNIX (USS) | the UNIX part of z/OS, with shells and files |
| TSO | the classic z/OS command environment |
| Started task | a background program that an operator starts with `S` |
| PROCLIB | a library that holds the JCL of started tasks |
| JCL | the language that tells z/OS how to run a job |
| RACF | the z/OS security product: users, groups and permits |
| SDSF | the panels to look at jobs, output and Health Checker results |
| SYSLOG | the log of console messages |
| JES2 spool | the disk space for job input and output |
| SMS | the z/OS storage management. A volume is SMS-managed or not |
| DCOLLECT | an IBM utility function that reports on disk space |
| Page data set | disk space that backs virtual storage |
| ZOAU | IBM Z Open Automation Utilities: commands such as `opercmd` and `pcon` |
| File tag | a mark on a USS file that names its encoding |
