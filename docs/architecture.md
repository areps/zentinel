# Architecture

```
started task ZENTINEL -> BPXBATSL -> host/run.sh -> python3 -m zentinel

every interval:
  collectors (spool, tasks, health, messages, resources)
        | conditions (true now)      | events (happened once)
        v                            v
  pipeline: compare with state.json, decide what is new or cleared
        v
  alerts.log (record)  ->  pending queue  ->  Discord (HTTPS out)
```

## Modules

| File | Job |
|---|---|
| `zos.py` | the only place that runs commands; holds the allowed list and the one REXX exec |
| `collectors/*.py` | read one source, parse it, apply thresholds |
| `pipeline.py` | de-duplicate, detect cleared problems, queue |
| `discord.py` | format, batch, send, handle rate limits |
| `config.py` | load and check the JSON settings |
| `__main__.py` | the loop, stop handling, dry run |

A collector is one function: `collect(settings)` returns `(conditions, events)` or raises.

## Choices and why

| Choice | Why |
|---|---|
| Standard library only | nothing to install on z/OS |
| `opercmd` and `pcon` from ZOAU | simplest supported way to run commands and read SYSLOG from USS |
| Commands run with an argument list, not a shell | a shell would expand `$D` |
| Health results from the SDSF `CK` panel | READ is enough; `F HZSPROC,DISPLAY` needs `UPDATE`, which also allows changing checks |
| `D A,ALL`, not `D A,L` | `D A,L` omits system address spaces such as `HZSPROC` |
| Python files UTF-8, settings ISO8859-1, shell scripts EBCDIC | a UTF-8 shell script fails under the z/OS shell |
| UTC timestamps | a started task may have no time zone set |
| CPU and storage from control blocks | no command returns CPU percent; each block is checked before use |

## Limits

* One cycle takes about 30 seconds, mostly in `opercmd` and `pcon` (about 6 seconds each).
* Each cycle's commands appear in SYSLOG.
* `pcon -r` covers 10 minutes. With an interval near that, or after a long stop, messages can be missed.
* The CPU figure is the system resource manager's view, not an RMF report.
* A program can write a message that looks like a system message. Those with the `+` marker are labelled unverified; absence of the marker is not proof.
