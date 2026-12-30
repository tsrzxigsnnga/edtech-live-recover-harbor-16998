"""Persistence fan-out for one recovery pass.

The database write happens first in a single transaction. Cache keys
are written once each after the transaction commits, so a repeated
recovery pass refreshes the same keys instead of stacking duplicate
writes, and readers never see cache state for rows that rolled back.
"""

import json

SUMMARY_KEY = "classroom:recovery:summary"
ROOMS_KEY = "classroom:rooms:placed"
POLL_KEY = "classroom:poll:poll-final"
COUNTERS_KEY = "classroom:recovery:counters"
SUMMARY_TTL_S = 3600


def persist_recovery(db, cache, dataset, details, summary):
    """Store recovery rows in Postgres and refresh Redis keys once."""
    stored = db.store_recovery(
        dataset, details["joins"], details["stored_rows"],
        details["dlq_rows"], "poll-final", ["A", "B", "C"],
        details["tally"]["state"], details["ballots"],
        details["credits"], summary)
    cache.setex(SUMMARY_KEY, SUMMARY_TTL_S,
                json.dumps(summary, sort_keys=True))
    for join in details["joins"]:
        if join.get("status") == 200 and join.get("shard"):
            cache.sadd(ROOMS_KEY, join["room_id"])
    cache.setex(POLL_KEY, SUMMARY_TTL_S,
                json.dumps(details["tally"], sort_keys=True))
    cache.setex(COUNTERS_KEY, SUMMARY_TTL_S, json.dumps({
        "rooms_joined": summary["rooms_joined"],
        "heartbeats_accepted": summary["heartbeats_accepted"],
        "heartbeats_dlq": summary["heartbeats_dlq"],
        "gap_credits": summary["gap_credits"],
    }, sort_keys=True))
    return {"database": stored, "cache_summary_key": SUMMARY_KEY,
            "cache_rooms_key": ROOMS_KEY, "cache_poll_key": POLL_KEY}


def read_cached_summary(cache):
    raw = cache.get(SUMMARY_KEY)
    if raw is None:
        return {"status": 404, "error": "no_recovery_summary"}
    return {"status": 200, "summary": json.loads(raw),
            "ttl_s": cache.ttl(SUMMARY_KEY),
            "placed_rooms": len(cache.smembers(ROOMS_KEY))}
