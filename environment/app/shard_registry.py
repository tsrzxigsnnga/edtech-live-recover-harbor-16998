"""Media shard inventory, load accounting, and health reporting.

The registry wraps the shard map the router was constructed with and
answers reporting questions over it: which shards report healthy,
where load currently sits, how redirect pointers are stored, and how
placement would spread across the fleet. It never moves a room; the
router owns placement decisions and load increments."""


class ShardRegistry:
    def __init__(self, shards):
        self._shards = shards

    def names(self):
        return sorted(self._shards)

    def describe(self, name):
        cfg = self._shards.get(name)
        if cfg is None:
            return None
        return {"shard": name, "healthy": bool(cfg.get("healthy")),
                "load": cfg.get("load", 0),
                "redirect": cfg.get("redirect")}

    def healthy_names(self):
        return [name for name in self.names()
                if self._shards[name].get("healthy")]

    def unhealthy_names(self):
        return [name for name in self.names()
                if not self._shards[name].get("healthy")]

    def load_snapshot(self):
        return {name: self._shards[name].get("load", 0)
                for name in self.names()}

    def total_load(self):
        return sum(self.load_snapshot().values())

    def peak_load(self):
        loads = self.load_snapshot()
        if not loads:
            return {"shard": None, "load": 0}
        name = max(sorted(loads), key=lambda item: loads[item])
        return {"shard": name, "load": loads[name]}

    def load_share(self):
        total = self.total_load()
        snapshot = self.load_snapshot()
        if total == 0:
            return {name: 0.0 for name in snapshot}
        return {name: round(snapshot[name] / total, 4) for name in snapshot}

    def redirect_map(self):
        return {name: self._shards[name].get("redirect")
                for name in self.names()
                if self._shards[name].get("redirect")}

    def redirect_chain(self, start, limit=32):
        """Stored pointer chain from a shard, for operator reporting."""
        chain = []
        seen = set()
        current = start
        while current in self._shards and current not in seen \
                and len(chain) < limit:
            chain.append(current)
            seen.add(current)
            current = self._shards[current].get("redirect")
        return chain

    def health_report(self):
        healthy = self.healthy_names()
        return {"shards": len(self._shards), "healthy": len(healthy),
                "unhealthy": len(self._shards) - len(healthy),
                "healthy_names": healthy,
                "total_load": self.total_load(),
                "peak": self.peak_load(),
                "redirects": self.redirect_map()}

    def least_loaded(self, candidates=None):
        pool = candidates if candidates is not None else self.healthy_names()
        pool = [name for name in pool if name in self._shards]
        if not pool:
            return None
        return min(pool, key=lambda name: (
            self._shards[name].get("load", 0), name))

    def balanced_spread(self, rooms):
        """Placement counts if rooms spread over healthy shards evenly."""
        healthy = self.healthy_names()
        if not healthy:
            return {}
        counts = {name: 0 for name in healthy}
        ordered = sorted(healthy, key=lambda name: (
            self._shards[name].get("load", 0), name))
        for index in range(rooms):
            counts[ordered[index % len(ordered)]] += 1
        return counts
