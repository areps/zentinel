# Requirements

## Functional

| ID | The agent shall |
|---|---|
| F1 | alert when JES2 spool use passes a warning or high threshold |
| F2 | alert when a started task on the watch list is not active |
| F3 | alert on new or worse Health Checker exceptions, and when they clear |
| F4 | alert on listed console message IDs |
| F5 | alert when CPU, central storage or auxiliary storage use is high |
| F6 | alert on selected RACF events from SMF (later) |
| F7 | send alerts as a Discord bot, to a channel per subject: security, health, performance |
| F8 | run as a started task that an operator can start and stop (later for `P`) |

## Behaviour

| ID | The agent shall |
|---|---|
| B1 | report a standing problem once, and report when it clears |
| B2 | on first run, summarise many standing problems in one alert |
| B3 | keep unsent alerts and retry them |
| B4 | keep running when one collector fails, and say which one failed |
| B5 | never treat unreadable output as "all is well" |
| B6 | keep a local alert log, because Discord is only a notification |

## Security

| ID | Rule |
|---|---|
| S1 | run under its own user ID without `SPECIAL`, `OPERATIONS` or `AUDITOR` |
| S2 | issue only display commands from a fixed list in code |
| S3 | keep the bot token in a file readable by its owner only; never in source, JCL or logs |
| S4 | send no message text, user IDs, data set names or raw SMF outside |
| S5 | use HTTPS with certificate and host name verification |
| S6 | open no inbound port |
| S7 | never ping users or roles from alert text |

## Out of scope

Production use, high availability, more than one system, changing anything on z/OS.
