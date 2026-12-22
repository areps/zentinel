# Test cases

## Automated (`python -m unittest discover -s tests -t .`)

Command allow-list, each parser, spoofed messages, message summaries, SMS and non-SMS volume records, limits, unreadable output, state transitions, repeat counting, flickering problems, spikes, hourly limit, restart, collector isolation, token file checks, Discord request shape, card layout, channel routing, rate limit, bad token, message size, configuration checks.

## On z/OS

The repeat limits and disk volume alerts are covered by unit tests. They have not yet run inside the started task.

| ID | Steps | Expected | Result |
|---|---|---|---|
| Z1 | Run the unit tests in `/u/zentinel/app` | all pass | pass as `ZENTDEV` |
| Z2 | Dry run with the example settings | exit code 0, no failed collector | pass |
| Z2a | Compare the `CK` panel list with `F HZSPROC,DISPLAY,CHECKS,EXCEPTIONS` | same checks and severities | pass (36 of 36) |
| Z3 | Add a task that does not exist to the watch list | one "not active" alert for it only | pass |
| Z4 | Set very low limits | spool and resource alerts | pass |
| Z5 | `env -i ./host/run.sh --once --dry-run` | runs without the login profile | pass |
| Z6 | Store a fake token with `set-token.sh` | mode 600, Python reads it back | pass |
| Z7 | TLS handshake with the sender's settings | verified, TLS 1.2 or later | pass |
| Z7a | Parse a day of real SYSLOG, including `*` and `+` flagged lines | flagged messages are read | pass (`*` sits one column left of the text; covered by a unit test) |
| Z8 | Repeat Z2 to Z4 as `ZENTDEV` | same results | pass |
| Z9 | Send real alerts with a real token to subject channels | each appears in its subject's channel, pings nobody | partly: real `security` alerts sent; the other channel has had a test message only |
| Z10 | `S ZENTINEL`, then create the stop file | starts, ends with return code 0 | partly: starts and runs under `ZENTSTC`; the stop file has not been tried |
| Z11 | Stop a harmless watched task, then start it | one "raised", one "cleared" | open |
| Z12 | Cause a refused access with a test ID | one `ICH408I` alert; the user ID and resource appear only when `include_text` is on | pass (refused command, and refused directory listing) |
| Z13 | Run `DCOLLECT` through `mvscmdauth` as a restricted development user | volume records for SMS and non-SMS volumes | pass (26 volumes, about 7 seconds) |
