"""Data types shared by the collectors, the pipeline and the sender."""

from dataclasses import dataclass, field

SEVERITIES = ("info", "low", "medium", "high")
TOPICS = ("security", "health", "performance")  # each can have its own channel


def topic_of(source, fields):
    """Which subject an alert belongs to, from its collector and message ID."""
    if source in ("spool", "resources", "dasd"):
        return "performance"
    message_id = fields.get("message_id", "")
    if message_id.startswith(("ICH", "IRR")):
        return "security"  # RACF
    if message_id.startswith("IRA") or message_id == "$HASP050":
        return "performance"  # storage and JES2 resource shortages
    return "health"


@dataclass
class Condition:
    """Something that is wrong right now, such as a full spool or a task that is down.

    The pipeline reports it once when it appears (or gets worse) and once when it clears.
    """

    key: str
    severity: str
    title: str
    fields: dict = field(default_factory=dict)
    raise_after: int = 1  # passes in a row before it is reported


@dataclass
class Event:
    """Something that happened once, such as a console message."""

    key: str
    severity: str
    title: str
    fields: dict = field(default_factory=dict)
    group: str = ""  # events with the same group count as repeats of each other


@dataclass
class Alert:
    """One notification.

    With messages.include_text on, fields also hold console message text, which has
    user IDs and resource names.
    """

    status: str  # "raised", "cleared" or "event"
    severity: str
    title: str
    fields: dict
    time: str
    topic: str = "health"

    def to_dict(self):
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)
