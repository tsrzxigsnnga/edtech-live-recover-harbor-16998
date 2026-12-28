"""Attendance heartbeat ingestion (post failover baseline)."""


class HeartbeatIngestor:
    """Store every packet that arrives, duplicates and corrupt alike."""

    def __init__(self):
        self.stored = []
        self.keys = set()

    def ingest(self, events):
        accepted = 0
        duplicates = 0
        corrupt = 0
        for ev in events:
            key = (ev.get("session_id"), ev.get("student_id"), ev.get("interval_idx"))
            if key in self.keys:
                duplicates += 1
            if not isinstance(ev.get("duration_s"), (int, float)) or ev["duration_s"] < 0:
                corrupt += 1
            self.keys.add(key)
            self.stored.append(dict(ev))
            accepted += 1
        return {"accepted": accepted, "duplicates": duplicates, "dlq": [],
                "lag": duplicates + corrupt, "stored_total": len(self.stored)}
