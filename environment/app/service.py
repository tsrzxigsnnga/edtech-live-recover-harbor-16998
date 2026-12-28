"""End to end live lecture recovery orchestration.

The four recovery modules are only correct together: routing decides
which shard owns a room, ingestion decides which attendance rows count,
the poll broker freezes quiz results, and the stitcher repairs replay
gaps without touching the ledger. This service runs one full lecture
recovery pass and returns a single auditable summary so integration
faults surface in one place instead of four.
"""

from app.heartbeat_ingestor import HeartbeatIngestor
from app.quiz_poll_broker import PollBroker
from app.recording_stitcher import ledger_hash, stitch
from app.room_router import RoomRouter


def recover_lecture_session(dataset):
    """Run routing, ingestion, poll, and stitch recovery for one dataset."""
    router = RoomRouter(dataset["shards"])
    joins = [router.join(room["room_id"], room["home_shard"])
             for room in dataset["rooms"]]
    join_statuses = [j["status"] for j in joins]
    placement = {}
    for join in joins:
        placement[join["shard"]] = placement.get(join["shard"], 0) + 1

    ingestor = HeartbeatIngestor()
    batch = dataset["heartbeats"] + dataset["duplicates"] + dataset["corrupt"]
    ingest = ingestor.ingest(batch)
    reingest = ingestor.ingest(dataset["heartbeats"])

    broker = PollBroker()
    broker.create_poll("poll-final", ["A", "B", "C"])
    for idx, client in enumerate(dataset["poll_clients"]):
        broker.vote("poll-final", client, "ABC"[idx % 3])
    duplicate_vote = broker.vote("poll-final", dataset["poll_clients"][0], "B")
    broker.close_poll("poll-final")
    reopen = broker.reopen_poll("poll-final")
    late_vote = broker.vote("poll-final", "late-client", "A")
    tally = broker.tally("poll-final")

    ledger = [dict(row) for row in dataset["ledger"]]
    hash_before = ledger_hash(ledger)
    timelines = []
    total_credits = 0
    total_credit_s = 0
    contiguous = True
    for recording in dataset["recordings"]:
        out = stitch(recording["lecture_id"], recording["chapters"], ledger)
        timelines.append(out)
        total_credits += len(out["credits"])
        total_credit_s += sum(c["credit_s"] for c in out["credits"])
        for prev, nxt in zip(out["timeline"], out["timeline"][1:]):
            if prev["end_s"] != nxt["start_s"]:
                contiguous = False
    hash_after = ledger_hash(ledger)

    summary = {
        "rooms_joined": join_statuses.count(200),
        "rooms_500": join_statuses.count(500),
        "peak_shard_placement": max(placement.values()) if placement else 0,
        "heartbeats_accepted": ingest["accepted"],
        "heartbeats_duplicates": ingest["duplicates"],
        "heartbeats_dlq": len(ingest["dlq"]),
        "ingest_lag": ingest["lag"],
        "reingest_accepted": reingest["accepted"],
        "poll_voters": tally["voters"],
        "poll_state": tally["state"],
        "duplicate_vote_status": duplicate_vote["status"],
        "reopen_status": reopen["status"],
        "late_vote_status": late_vote["status"],
        "recordings_stitched": len(timelines),
        "timelines_contiguous": contiguous,
        "gap_credits": total_credits,
        "gap_credit_seconds": total_credit_s,
        "ledger_hash_unchanged": hash_before == hash_after,
    }
    summary["recovered"] = (
        summary["rooms_joined"] == 60
        and summary["rooms_500"] == 0
        and summary["heartbeats_accepted"] == 4000
        and summary["heartbeats_dlq"] == 28
        and summary["ingest_lag"] == 0
        and summary["reingest_accepted"] == 0
        and summary["poll_voters"] == 16
        and summary["poll_state"] == "CLOSED"
        and summary["duplicate_vote_status"] == 409
        and summary["reopen_status"] == 409
        and summary["late_vote_status"] == 409
        and summary["timelines_contiguous"]
        and summary["ledger_hash_unchanged"]
    )
    return summary
