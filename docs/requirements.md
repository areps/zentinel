# Requirements

## Functional

| ID | The agent shall |
|---|---|
| F1 | alert when JES2 spool use passes a warning or high limit |
| F2 | alert when a started task on the watch list is not active |
| F3 | alert on new or worse Health Checker exceptions, and when they clear |
| F4 | alert on listed console message IDs |
| F5 | alert when CPU, central storage or auxiliary storage use is high |
| F6 | alert on selected RACF events from SMF (later) |
| F7 | send alerts as a Discord bot, to a channel per subject: security, health, performance |
| F8 | run as a started task that an operator can start and stop (later for `P`) |
| F9 | alert when an online disk volume, SMS or non-SMS, passes a warning or high limit |
| F10 | answer slash commands with a report of system status, disk space or logged-on users, when turned on |

## Behaviour

| ID | The agent shall |
|---|---|
| B1 | report a standing problem once, again only if it gets worse, and report when it clears |
| B2 | on first run, summarise many standing problems in one alert |
| B3 | keep unsent alerts and retry them |
| B4 | keep running when one collector fails, and say which one failed |
| B5 | never treat unreadable output as "all is well" |
| B6 | keep a local alert log, because Discord is only a notification |
| B7 | count repeated events instead of sending each one |
| B8 | limit message cards per hour for each subject and severity, say how many were held back, and never hold back a standing problem or "Resolved" |
| B9 | ignore short CPU and central storage spikes |

## Security

| ID | Rule |
|---|---|
| S1 | run under its own user ID without `SPECIAL`, `OPERATIONS` or `AUDITOR` |
| S2 | issue only display commands from a fixed list in code, and run only fixed programs that read |
| S3 | keep the bot token in a file readable by its owner only; never in source, JCL or logs |
| S4 | send no raw SMF outside; send console message text (which holds user IDs and resource names) only when `messages.include_text` is on, as chosen for this system |
| S5 | use HTTPS with certificate and host name verification |
| S6 | open no inbound port |
| S7 | never ping users or roles from alert text |
| S8 | take no input from Discord into any command; offer commands only to those allowed, and only in the alert channels |

## Out of scope

Production use, high availability, more than one system, changing anything on z/OS.
