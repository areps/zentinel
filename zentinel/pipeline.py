"""Turn what collectors see into alerts, without repeating, flooding or losing them.

* A standing problem is reported when it starts or gets worse, and once when it
  has stayed away for "clear_after" passes.
* The same event again within "repeat_minutes" is only counted. One card gives
  the count when that time is over.
* Events get at most "max_per_hour" cards an hour for each subject and severity,
  so a flood of minor ones cannot hide an important one. The rest are counted,
  and one card says how many were held back. Standing problems are never held.

process() returns everything that happened, for the local log. Only what is
"pending" goes to Discord.

State is one JSON file: active conditions, events already seen, counters, and
alerts not yet delivered.
"""

import json
import os
import time

from .alerts import SEVERITIES, Alert, topic_of

SEEN_SECONDS = 3600  # pcon returns 10 minutes, so an hour is ample
MAX_PENDING = 500
LIMITS = {"repeat_minutes": 60, "clear_after": 3, "max_per_hour": 20}
FAILURES_BEFORE_ALERT = 3


def rank(severity):
    return SEVERITIES.index(severity)


class Pipeline:
    def __init__(self, state_path, clock=time.time, limits=None, immediate=False):
        self.immediate = immediate  # do not wait for a problem to last
        self.reports = []  # "held back" cards made during the current pass
        self.path = state_path
        self.clock = clock
        self.limits = dict(LIMITS, **(limits or {}))
        self.state = {"active": {}, "seen": {}, "pending": [], "baselined": [], "dropped": 0,
                      "waiting": {}, "groups": {}, "rate": {}}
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

    def _append(self, alert):
        self.state["pending"].append(alert.to_dict())
        overflow = len(self.state["pending"]) - MAX_PENDING
        if overflow > 0:
            del self.state["pending"][:overflow]
            self.state["dropped"] += overflow

    def _bucket(self, name):
        """This hour's event counter. Reports what the last hour held back."""
        now = self.clock()
        bucket = self.state["rate"].get(name)
        if bucket is None or now - bucket["since"] >= 3600:
            if bucket and bucket["held"]:
                topic, severity = name.split("/")
                fields = {"full_list": "alerts.log on the mainframe"}
                title = f"{bucket['held']} more alerts were held back"
                report = Alert("raised", severity, title, fields, self._stamp(), topic)
                self._append(report)
                self.reports.append(report)
            bucket = self.state["rate"][name] = {"since": now, "sent": 0, "held": 0}
        return bucket

    def _alert(self, source, status, severity, title, fields):
        return Alert(status, severity, title, fields, self._stamp(), topic_of(source, fields))

    def _queue(self, source, status, severity, title, fields):
        """Queue one alert for Discord. Events count against the hourly limit."""
        alert = self._alert(source, status, severity, title, fields)
        if status == "event":
            bucket = self._bucket(f"{alert.topic}/{severity}")
            if bucket["sent"] >= self.limits["max_per_hour"]:
                if not bucket["held"]:
                    fields = {"first_held": title, "full_list": "alerts.log on the mainframe"}
                    notice = Alert("raised", severity, "Hourly limit reached, alerts are being held back",
                                   fields, self._stamp(), alert.topic)
                    self._append(notice)
                    self.reports.append(notice)
                bucket["held"] += 1
                return alert
            bucket["sent"] += 1
        self._append(alert)
        return alert

    def process(self, source, conditions, events):
        """Record one successful collection from one source. Returns new alerts."""
        self.reports = []
        for name in list(self.state["rate"]):
            self._bucket(name)
        new = self._conditions(source, conditions) + self._events(source, events)
        return self.reports + new

    def _conditions(self, source, conditions):
        new = []
        current = {item.key: item for item in conditions}
        active, waiting = self.state["active"], self.state["waiting"]

        # On its first run a source may already have many standing problems (the
        # Health Checker does). Report one summary instead of one alert each.
        first_run = source not in self.state["baselined"]
        if first_run:
            self.state["baselined"].append(source)

        for key in [k for k, v in waiting.items() if v["source"] == source and k not in current]:
            del waiting[key]
        # Only problems that are reported now belong in the summary.
        due = {key: item for key, item in current.items() if item.raise_after <= 1 or self.immediate}
        quiet = first_run and len(due) > 3
        for key, item in current.items():
            known = active.get(key)
            if known is None and item.raise_after > 1 and not self.immediate:  # ignore short spikes
                passes = waiting.get(key, {}).get("passes", 0) + 1
                if passes < item.raise_after:
                    waiting[key] = {"source": source, "passes": passes}
                    continue
            waiting.pop(key, None)
            if not quiet and (known is None or rank(item.severity) > rank(known["severity"])):
                new.append(self._queue(source, "raised", item.severity, item.title, item.fields))
            if known is not None and rank(item.severity) < rank(known["severity"]):
                # Keep what was last shown, so that "Resolved" names it.
                known.pop("absent", None)
                continue
            active[key] = {"source": source, "severity": item.severity, "title": item.title, "fields": item.fields}
        if quiet:
            worst = max((item.severity for item in due.values()), key=rank)
            ordered = sorted(due.values(), key=lambda item: -rank(item.severity))
            # Utilisation problems are drawn as bars, the others listed by title.
            bars = [[i.fields["subject"], i.fields["percent"], i.severity] for i in ordered[:15] if "percent" in i.fields]
            titles = [item.title for item in ordered[:15] if "percent" not in item.fields]
            if len(ordered) > 15:
                titles.append(f"and {len(ordered) - 15} more, see alerts.log")
            fields = {"source": source, "count": len(due)}
            if bars:
                fields["gauges"] = bars
            if titles:
                fields["text"] = "\n".join(titles)
            new += [self._alert(source, "raised", item.severity, item.title, item.fields) for item in ordered]
            new.append(self._queue(source, "raised", worst, "Standing problems at start", fields))

        for key in [k for k, v in active.items() if v["source"] == source and k not in current]:
            active[key]["absent"] = active[key].get("absent", 0) + 1
            if active[key]["absent"] >= self.limits["clear_after"]:
                gone = active.pop(key)
                new.append(self._queue(source, "cleared", "info", gone["title"], gone["fields"]))
        return new

    def _events(self, source, events):
        new = []
        now = self.clock()
        window = self.limits["repeat_minutes"] * 60
        seen, groups = self.state["seen"], self.state["groups"]
        for key in [k for k, when in seen.items() if now - when > SEEN_SECONDS]:
            del seen[key]
        for name, group in list(groups.items()):
            if group["source"] != source or now - group["since"] < window:
                continue
            if group["count"]:
                title = f"{group['title']} ({group['count']} more in {self.limits['repeat_minutes']} min)"
                new.append(self._queue(source, "event", group["severity"], title, group["fields"]))
                group.update(since=now, count=0)
            else:
                del groups[name]

        for event in events:
            fresh = event.key not in seen
            seen[event.key] = now
            if not fresh:
                continue
            name = f"{source}:{event.group or event.key}"
            group = groups.get(name)
            if group and rank(event.severity) <= rank(group["severity"]):
                group.update(count=group["count"] + 1, title=event.title, fields=event.fields)
                new.append(self._alert(source, "event", event.severity, event.title, event.fields))  # log only
                continue
            groups[name] = {"source": source, "since": now, "count": 0, "severity": event.severity,
                            "title": event.title, "fields": event.fields}
            new.append(self._queue(source, "event", event.severity, event.title, event.fields))
        return new

    def source_failed(self, source, reason):
        """A collector that cannot read is itself worth one alert, if it keeps failing."""
        key = f"collector:{source}"
        if key in self.state["active"]:
            self.state["active"][key]["good"] = 0
            return []
        passes = self.state["waiting"].get(key, {}).get("passes", 0) + 1
        if passes < FAILURES_BEFORE_ALERT and not self.immediate:
            self.state["waiting"][key] = {"source": key, "passes": passes}
            return []
        self.state["waiting"].pop(key, None)
        title = f"Collector {source} is not working"
        fields = {"collector": source, "reason": reason}
        self.state["active"][key] = {"source": key, "severity": "medium", "title": title, "fields": fields}
        return [self._queue(key, "raised", "medium", title, fields)]

    def source_recovered(self, source):
        key = f"collector:{source}"
        self.state["waiting"].pop(key, None)
        entry = self.state["active"].get(key)
        if not entry:
            return []
        entry["good"] = entry.get("good", 0) + 1
        if entry["good"] < self.limits["clear_after"]:
            return []
        del self.state["active"][key]
        return [self._queue(key, "cleared", "info", entry["title"], entry["fields"])]

    def pending(self):
        return [Alert.from_dict(item) for item in self.state["pending"]]

    def delivered(self, alerts):
        pending = self.state["pending"]
        for alert in alerts:
            del pending[next(n for n, item in enumerate(pending) if Alert.from_dict(item) == alert)]
