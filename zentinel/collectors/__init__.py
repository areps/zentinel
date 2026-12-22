"""One module per data source.

Each has collect(settings) returning (conditions, events). A collector raises
when it cannot read its source, so that a broken source is never mistaken for
"all is well".
"""

from . import dasd, health, messages, resources, spool, tasks

ALL = {
    "spool": spool.collect,
    "dasd": dasd.collect,
    "tasks": tasks.collect,
    "health": health.collect,
    "messages": messages.collect,
    "resources": resources.collect,
}
