"""Quarantine store for heartbeat packets held out of attendance.

Each quarantined packet keeps its payload and the reason code that
held it back, mirroring the heartbeat_dlq table in the schema. The
store groups entries by reason for operator reports and remembers
payload fingerprints so the same packet is not recorded twice when a
batch is replayed after a reconnect."""


from .serialization import fingerprint


class QuarantineStore:
    def __init__(self):
        self._entries = []
        self._markers = set()

    @staticmethod
    def marker_for(event, reason):
        return fingerprint(reason, event)

    def add(self, event, reason):
        marker = self.marker_for(event, reason)
        if marker in self._markers:
            return False
        self._markers.add(marker)
        payload = dict(event) if isinstance(event, dict) else event
        self._entries.append({"event": payload, "reason": reason})
        return True

    def add_many(self, entries):
        added = 0
        for entry in entries:
            if self.add(entry.get("event"), entry.get("reason")):
                added += 1
        return added

    def entries(self):
        return [{"event": entry["event"], "reason": entry["reason"]}
                for entry in self._entries]

    def total(self):
        return len(self._entries)

    def reason_counts(self):
        counts = {}
        for entry in self.entries():
            counts[entry["reason"]] = counts.get(entry["reason"], 0) + 1
        return {name: counts[name] for name in sorted(counts)}

    def entries_for_reason(self, reason):
        return [entry for entry in self.entries()
                if entry["reason"] == reason]

    def contains(self, event, reason):
        return self.marker_for(event, reason) in self._markers

    def snapshot(self):
        return {"quarantined": self.total(),
                "reasons": self.reason_counts()}
