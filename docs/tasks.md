# Tasks

## Done

- [x] Collectors: spool, tasks, health, messages, resources, disk volumes
- [x] Pipeline, local log, retry queue
- [x] Repeat limits, with unit tests
- [x] Discord sender, used with a real token
- [x] Unit tests pass on the workstation and on z/OS
- [x] Deploy to `/u/zentinel/app`; dry run on z/OS
- [x] Create the two user IDs and the `STARTED` profile (`host/racf-setup.txt`)
- [x] Dry run as `ZENTDEV` with no failed collector and no `ICH408I`
- [x] Create the Discord bot; store the development token; send real alerts
- [x] Install the procedure (`host/ZENTINEL.jcl`) and start it as a started task
- [x] Disk volume alerts in the started task
- [x] Stop the started task with the stop file
- [x] Utilization bars, slash commands `/system`, `/storage`, `/users`

## Next

- [ ] Try each slash command from Discord
- [ ] Check the repeat limits inside the started task
- [ ] Heartbeat message, so that silence can be told apart from "all is well"

## Later

- [ ] Operator `P` and `F` commands: a small C program that calls `__console2()`
- [ ] RACF events: SMF real-time reader in C (`host/smf-realtime.txt`)
