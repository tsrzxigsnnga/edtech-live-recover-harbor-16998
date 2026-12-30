"""Room join routing across media shards.

A join request names a room and its home shard. The router walks
the redirect map stored for the fleet, records each placement in an
audit trail, and keeps per shard load counters current so operator
reports can describe where rooms landed during a lecture."""

from .audit_log import AuditLog
from .metrics import MetricsRegistry
from .shard_registry import ShardRegistry

MAX_REDIRECT_HOPS = 12


class RoomRouter:
    """Place rooms on media shards using the stored redirect map."""

    def __init__(self, shards):
        self.shards = {name: dict(cfg) for name, cfg in shards.items()}
        self.registry = ShardRegistry(self.shards)
        self.metrics = MetricsRegistry()
        self.audit = AuditLog()
        self.join_log = []

    def load_snapshot(self):
        return self.registry.load_snapshot()

    def shard_report(self):
        report = self.registry.health_report()
        report["joins_logged"] = len(self.join_log)
        report["metrics"] = self.metrics.snapshot()["counters"]
        return report

    def placement_counts(self):
        counts = {}
        for entry in self.join_log:
            if entry["status"] == 200 and entry["shard"] is not None:
                counts[entry["shard"]] = counts.get(entry["shard"], 0) + 1
        return {name: counts[name] for name in sorted(counts)}

    def _record(self, result):
        self.join_log.append(dict(result))
        self.metrics.increment("router.joins.%d" % result["status"])
        self.audit.append("room_join", {
            "room_id": result["room_id"], "status": result["status"],
            "shard": result["shard"], "hops": result["hops"]})
        return result

    def join(self, room_id, home_shard):
        if home_shard not in self.shards:
            return self._record({"status": 404, "room_id": room_id,
                                 "shard": None, "hops": 0})
        current = home_shard
        hops = 0
        while True:
            cfg = self.shards[current]
            nxt = cfg.get("redirect")
            if cfg.get("healthy") and not nxt:
                cfg["load"] = cfg.get("load", 0) + 1
                return self._record({
                    "status": 200, "room_id": room_id, "shard": current,
                    "hops": hops, "recovered": hops > 0})
            if not nxt:
                return self._record({"status": 500, "room_id": room_id,
                                     "shard": current, "hops": hops})
            current = nxt
            hops += 1
            if hops > MAX_REDIRECT_HOPS:
                return self._record({"status": 500, "room_id": room_id,
                                     "shard": current, "hops": hops})
