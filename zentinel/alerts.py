"""Data types shared by the collectors, the pipeline and the sender."""

from dataclasses import dataclass, field

SEVERITIES = ("info", "low", "medium", "high")


@dataclass
class Condition:
    """Something that is wrong right now, such as a full spool or a task that is down.

    The pipeline reports it once when it appears (or gets worse) and once when it clears.
    """

    key: str
    severity: str
    title: str
    fields: dict = field(default_factory=dict)


@dataclass
class Event:
    """Something that happened once, such as a console message."""

    key: str
    severity: str
    title: str
    fields: dict = field(default_factory=dict)


@dataclass
class Alert:
    """What actually leaves the system. Only allow-listed, low-sensitivity values."""

    status: str  # "raised", "cleared" or "event"
    severity: str
    title: str
    fields: dict
    time: str

    def to_dict(self):
        return dict(self.__dict__)

    @classmethod
    def from_dict(cls, data):
        return cls(**data)
