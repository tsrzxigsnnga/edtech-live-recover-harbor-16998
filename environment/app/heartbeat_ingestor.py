"""Attendance heartbeat ingestion.

Clients stream heartbeat rows keyed by session, student, and
interval. The ingestor stores arriving rows, keeps an index of keys
seen so far, mirrors rows into the attendance store for rollups, and
records field shape telemetry for each batch it processes."""

from .attendance_store import AttendanceStore
from .metrics import MetricsRegistry
from .validation import heartbeat_shape


class HeartbeatIngestor:
    """Store heartbeat rows and report batch counters."""

    def __init__(self):
        self.stored = []
        self.keys = set()
        self.dlq = []
        self.store = AttendanceStore()
        self.metrics = MetricsRegistry()
        self.shape_issue_counts = {}
        self.batches_seen = 0

    def _note_shape(self, event):
        for code in heartbeat_shape(event):
            self.shape_issue_counts[code] = \
                self.shape_issue_counts.get(code, 0) + 1
            self.metrics.increment("ingest.shape." + code)

    def stats(self):
        return {"stored_total": len(self.stored),
                "keys_seen": len(self.keys),
                "batches_seen": self.batches_seen,
                "shape_issue_counts": {
                    code: self.shape_issue_counts[code]
                    for code in sorted(self.shape_issue_counts)},
                "store": self.store.snapshot()}

    def ingest(self, events):
        self.batches_seen += 1
        accepted = 0
        duplicates = 0
        corrupt = 0
        for ev in events:
            self._note_shape(ev)
            if not isinstance(ev, dict):
                corrupt += 1
                self.stored.append({"raw": repr(ev)})
                accepted += 1
                continue
            key = (ev.get("session_id"), ev.get("student_id"),
                   ev.get("interval_idx"))
            if key in self.keys:
                duplicates += 1
            duration = ev.get("duration_s")
            if not isinstance(duration, (int, float)) \
                    or isinstance(duration, bool) or duration < 0:
                corrupt += 1
            self.keys.add(key)
            self.stored.append(dict(ev))
            self.store.add_row(ev)
            accepted += 1
        self.metrics.increment("ingest.rows", accepted)
        return {"accepted": accepted, "duplicates": duplicates, "dlq": [],
                "lag": duplicates + corrupt,
                "stored_total": len(self.stored)}
