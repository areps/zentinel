"""Turn what collectors see into alerts, without repeating or losing them.

State is one JSON file: active conditions, events already seen, and alerts not
yet delivered.
"""

import json
import os
import time

from .alerts import SEVERITIES, Alert, topic_of

SEEN_SECONDS = 3600  # pcon returns 10 minutes, so an hour is ample
MAX_PENDING = 500


def rank(severity):
    return SEVERITIES.index(severity)


class Pipeline:
    def __init__(self, state_path, clock=time.time):
        self.path = state_path
        self.clock = clock
        self.state = {"active": {}, "seen": {}, "pending": [], "baselined": [], "dropped": 0}
        if os.path.exists(state_path):
            with open(state_path, encoding="utf-8") as handle:
                self.state.update(json.load(handle))

    def save(self):
        temporary = f"{self.path}.new"
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(self.state, handle)
        os.replace(temporary, self.path)

    def _stamp(self):
        # UTC, because a started task's time zone depends on how it was started.
        return time.strftime("%Y-%m-%d %H:%M:%SZ", time.gmtime(self.clock()))

    def _queue(self, source, status, severity, title, fields):
        alert = Alert(status, severity, title, fields, self._stamp(), topic_of(source, fields))
        self.state["pending"].append(alert.to_dict())
        overflow = len(self.state["pending"]) - MAX_PENDING
        if overflow > 0:
            del self.state["pending"][:overflow]
            self.state["dropped"] += overflow
        return alert

    def process(self, source, conditions, events):
        """Record one successful collection from one source. Returns new alerts."""
        new = []
        now = self.clock()
        current = {item.key: item for item in conditions}
        active = self.state["active"]

        # On its first run a source may already have many standing problems (the
        # Health Checker does). Report one summary instead of one alert each.
        first_run = source not in self.state["baselined"]
        if first_run:
            self.state["baselined"].append(source)

        quiet = first_run and len(current) > 5
        for key, item in current.items():
            known = active.get(key)
            if not quiet and (known is None or rank(item.severity) > rank(known["severity"])):
                new.append(self._queue(source, "raised", item.severity, item.title, item.fields))
            worst_so_far = item.severity if known is None else max(known["severity"], item.severity, key=rank)
            active[key] = {"source": source, "severity": worst_so_far, "title": item.title, "fields": item.fields}
        if quiet:
            worst = max((item.severity for item in current.values()), key=rank)
            new.append(self._queue(source, "raised", worst, "Standing problems at start", {"source": source, "count": len(current)}))

        for key in [k for k, v in active.items() if v["source"] == source and k not in current]:
            gone = active.pop(key)
            new.append(self._queue(source, "cleared", "info", gone["title"], gone["fields"]))

        seen = self.state["seen"]
        for key in [k for k, when in seen.items() if now - when > SEEN_SECONDS]:
            del seen[key]
        for event in events:
            if event.key not in seen:
                new.append(self._queue(source, "event", event.severity, event.title, event.fields))
            seen[event.key] = now
        return new

    def source_failed(self, source, reason):
        """A collector that cannot read is itself worth one alert."""
        key = f"collector:{source}"
        if key not in self.state["active"]:
            fields = {"collector": source, "reason": reason}
            self.state["active"][key] = {
                "source": key, "severity": "medium", "title": "Collector is not working", "fields": fields,
            }
            return [self._queue(key, "raised", "medium", "Collector is not working", fields)]
        return []

    def source_recovered(self, source):
        gone = self.state["active"].pop(f"collector:{source}", None)
        if gone:
            return [self._queue(gone["source"], "cleared", "info", gone["title"], gone["fields"])]
        return []

    def pending(self):
        return [Alert.from_dict(item) for item in self.state["pending"]]

    def delivered(self, alerts):
        pending = self.state["pending"]
        for alert in alerts:
            del pending[next(n for n, item in enumerate(pending) if Alert.from_dict(item) == alert)]
