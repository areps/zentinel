# Tasks

## Done

- [x] Collectors: spool, tasks, health, messages, resources
- [x] Pipeline, local log, retry queue
- [x] Discord sender (not yet used with a real token)
- [x] Unit tests pass on the workstation and on z/OS
- [x] Deploy to `/u/zentinel/app`; dry run on z/OS

## Next

- [ ] Create the two user IDs and the `STARTED` profile (`host/racf-setup.txt`)
- [ ] Rerun the dry run as `ZENTDEV`; add only the permits that `ICH408I` asks for
- [ ] Create the Discord bot; store the token; send one test alert
- [ ] Start as a started task (`host/ZENTINEL.jcl`); stop with the stop file
- [ ] Heartbeat message, so that silence can be told apart from "all is well"

## Later

- [ ] Operator `P` and `F` commands: a small C program that calls `__console2()`
- [ ] RACF events: SMF real-time reader in C (`host/smf-realtime.txt`)
