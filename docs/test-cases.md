# Test cases

## Automated (`python -m unittest discover -s tests -t .`)

Command allow-list, each parser, spoofed messages, token file checks, thresholds, unreadable output, state transitions, restart, collector isolation, Discord request shape, rate limit, bad token, message size, configuration checks.

## On z/OS

| ID | Steps | Expected | Result |
|---|---|---|---|
| Z1 | Run the unit tests in `/u/zentinel/app` | all pass | pass (development ID not yet created) |
| Z2 | Dry run with the example settings | exit code 0, no "Collector is not working" | pass |
| Z3 | Add a task that does not exist to the watch list | one "not active" alert for it only | pass |
| Z4 | Set very low thresholds | spool and resource alerts | pass |
| Z5 | `env -i ./host/run.sh --once --dry-run` | runs without the login profile | pass |
| Z6 | Store a fake token with `set-token.sh` | mode 600, Python reads it back | pass |
| Z7 | TLS handshake with the sender's settings | verified, TLS 1.2 or later | pass |
| Z7a | Parse a day of real SYSLOG, including `*` and `+` flagged lines | flagged messages are read | pass (`*` sits one column left of the text; covered by a unit test) |
| Z8 | Repeat Z2 to Z4 as `ZENTDEV` | same results | open |
| Z9 | Send one alert with a real token | appears in the channel, pings nobody | open |
| Z10 | `S ZENTINEL`, then create the stop file | starts, ends with return code 0 | open |
| Z11 | Stop a harmless watched task, then start it | one "raised", one "cleared" | open |
| Z12 | Cause a failed logon with a test ID | one `ICH408I` alert without the user ID | open |
