"""Component health board for the recovery service.

Each subsystem reports a coarse status during a recovery pass:
routing, ingestion, polls, and stitching. The board folds those
reports into one overall status for operators, keeping the per
component detail that explains how the overall status was reached."""


STATUSES = ("ok", "degraded", "down")
_RANK = {"ok": 0, "degraded": 1, "down": 2}


class HealthBoard:
    def __init__(self):
        self._components = {}

    def mark(self, component, status, detail=None):
        if status not in STATUSES:
            raise ValueError("unknown health status: " + str(status))
        self._components[component] = {
            "status": status, "detail": dict(detail or {})}
        return status

    def status_of(self, component):
        entry = self._components.get(component)
        return entry["status"] if entry else None

    def overall(self):
        statuses = [entry["status"]
                    for entry in self._components.values()]
        if not statuses:
            return "ok"
        return max(statuses, key=lambda status: _RANK[status])

    def counts(self):
        tally = {status: 0 for status in STATUSES}
        for entry in self._components.values():
            tally[entry["status"]] += 1
        return tally

    def snapshot(self):
        components = {name: {"status": entry["status"],
                             "detail": dict(entry["detail"])}
                      for name, entry in sorted(
                          self._components.items())}
        return {"overall": self.overall(), "counts": self.counts(),
                "components": components}

    def mark_from_counts(self, component, good, bad, detail=None):
        """Derive a status from good and bad outcome counts."""
        if good == 0 and bad > 0:
            status = "down"
        elif bad > 0:
            status = "degraded"
        else:
            status = "ok"
        payload = dict(detail or {})
        payload.update({"good": good, "bad": bad})
        return self.mark(component, status, payload)
