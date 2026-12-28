"""Room join routing across media shards (post failover baseline)."""


class RoomRouter:
    """Follow shard redirect pointers exactly as stored after failover."""

    def __init__(self, shards):
        self.shards = {name: dict(cfg) for name, cfg in shards.items()}

    def join(self, room_id, home_shard):
        if home_shard not in self.shards:
            return {"status": 404, "room_id": room_id, "shard": None, "hops": 0}
        current = home_shard
        hops = 0
        while True:
            cfg = self.shards[current]
            nxt = cfg.get("redirect")
            if cfg.get("healthy") and not nxt:
                cfg["load"] = cfg.get("load", 0) + 1
                return {"status": 200, "room_id": room_id, "shard": current,
                        "hops": hops, "recovered": hops > 0}
            if not nxt:
                return {"status": 500, "room_id": room_id, "shard": current, "hops": hops}
            current = nxt
            hops += 1
            if hops > 12:
                return {"status": 500, "room_id": room_id, "shard": current, "hops": hops}
