# Setup

## 1. User IDs (TSO, by someone with RACF authority)

Work through `host/racf-setup.txt` one command at a time.

Afterwards `ZENTDEV` owns `/u/zentinel`, so deploy as `ZENTDEV` over SSH:

```sh
python scripts/deploy.py ZENTDEV@<host> /u/zentinel/app -i ~/.ssh/zentinel_dev
```

The deploy needs key logon without a prompt, because `sftp -b` cannot ask for a password or passphrase (use `ssh-agent` if the key has one). Put the public key in `/u/zentinel/.ssh/authorized_keys`, owned by `ZENTDEV`, mode 600 in a mode 700 directory.

## 2. Discord bot

1. <https://discord.com/developers/applications>: **New Application**, then **Bot**. Turn **Public Bot** off. If it refuses to save, first set **Installation > Install Link** to **None**. Leave all privileged intents off.
2. **Reset Token** and copy it. Do not paste it into a chat, an e-mail or a file on the workstation.
3. Invite it: `https://discord.com/oauth2/authorize?client_id=<APPLICATION_ID>&scope=bot&permissions=3072` (View Channel and Send Messages).
4. Create a private channel and add the bot to it. For separate subjects, create one channel each, for example `#racf`, `#health` and `#performance`.
5. Discord **Settings > Advanced > Developer Mode** on, then right-click the channel, **Copy Channel ID**.

## 3. On z/OS

Log on with `ssh` in your own terminal, as a user who can use `su`. The `secrets` and `var` directories belong to `ZENTSTC`, which nobody can log on as.

```sh
su                                                     # these files are not yours
cd /u/zentinel
cp -p app/config/zentinel.example.json zentinel.json   # -p keeps the encoding tag
vi zentinel.json                                       # set channel_id and the watch list
sh app/host/set-token.sh                               # paste the token at the hidden prompt
chown ZENTSTC:ZENTGRP secrets/discord.token
exit
```

If `vi` shows unreadable characters, quit with `:q!` and check `ls -T zentinel.json`. It should say `ISO8859-1`; if not, run `chtag -tc ISO8859-1 zentinel.json`.

Do not run `run.sh --once` without `--dry-run` as a superuser: it creates files in `var` that the started task cannot read. The first real send is the started task.

To test sending as `ZENTDEV` instead, use a separate copy and leave `zentinel.json` alone:

```sh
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

`no matching mac found` means another `ssh` is first on your `PATH` (terminal emulators often install one). Use the full path as above, or for `deploy.py` put the Windows OpenSSH folder first.

The bot shows as offline in Discord. That is expected: Zentinel only posts messages and keeps no connection open.

## 4. Started task

Copy `host/ZENTINEL.jcl` to your site PROCLIB as member `ZENTINEL`, then `S ZENTINEL`. To stop it:

```sh
touch /u/zentinel/var/stop
```

## Channels

`discord.channel_id` is the default. `discord.channels` can send a subject elsewhere; leave a subject out to use the default, and give two subjects the same ID to share a channel.

| Subject | What goes there |
|---|---|
| `security` | RACF console messages (`ICH`, `IRR`) |
| `health` | started tasks, Health Checker (including its RACF checks), other messages, collector failures |
| `performance` | spool, CPU, central and auxiliary storage, `IRA` messages, `$HASP050` |

The bot must be a member of every channel used. In `zentinel.json`:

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

## Health Checker alerts

Off by default, because a system can have many standing exceptions. To turn them on, set `collectors.health.enabled` to `true` and permit the `CK` panel (step 5 in `host/racf-setup.txt`).

## Watch lists

In `zentinel.json`:

* `collectors.tasks.watch`: tasks that must always be running. You are alerted when one is not.
* `collectors.messages.message_ids`: console messages you want forwarded, each with a severity. Only the ID, job ID and time are sent.

| ID | Meaning |
|---|---|
| `ICH408I` | RACF refused access |
| `IEF450I` | a job or task abended |
| `IEA995I` | a symptom dump was taken |
| `IRA200E`, `IRA201E` | auxiliary storage shortage |
| `$HASP050` | JES2 resource shortage |
| `IEC030I` | data set ran out of space (abend B37) |

## Removing it

Stop the task, delete the PROCLIB member, run the undo lines in `host/racf-setup.txt`, and delete the data set behind `/u/zentinel`.
