"""State probe for one milestone tree.

Runs the seeded dataset through routing, ingestion, poll, and stitch
exactly as shipped in the current tree and prints one JSON object.
The same probe runs at M1 (baseline), after each checkpoint patch,
and at M4 (full reference), so checkpoint state is measured behavior,
not a hand written claim. It must not crash on the broken baseline:
every field is read defensively and faults show up as numbers.
"""

import copy
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "environment"))

from app.heartbeat_ingestor import HeartbeatIngestor  # noqa: E402
from app.quiz_poll_broker import PollBroker  # noqa: E402
from app.recording_stitcher import ledger_hash, stitch  # noqa: E402
from app.room_router import RoomRouter  # noqa: E402
from app.service import recover_lecture_session  # noqa: E402
from seed_live_rooms import generate_dataset  # noqa: E402


def probe():
    data = generate_dataset()

    router = RoomRouter(copy.deepcopy(data["shards"]))
    joins = [router.join(room["room_id"], room["home_shard"])
             for room in data["rooms"]]
    placement = {}
    for join in joins:
        if join["shard"] is not None:
            placement[join["shard"]] = placement.get(join["shard"], 0) + 1

    ingestor = HeartbeatIngestor()
    batch = data["heartbeats"] + data["duplicates"] + data["corrupt"]
    ingest = ingestor.ingest(batch)
    reingest = ingestor.ingest(data["heartbeats"])

    broker = PollBroker()
    broker.create_poll("poll-probe", ["A", "B", "C"])
    for idx, client in enumerate(data["poll_clients"]):
        broker.vote("poll-probe", client, "ABC"[idx % 3])
    duplicate = broker.vote("poll-probe", data["poll_clients"][0], "B")
    broker.close_poll("poll-probe")
    reopen = broker.reopen_poll("poll-probe")
    late = broker.vote("poll-probe", "late-client", "A")
    tally = broker.tally("poll-probe")

    ledger = copy.deepcopy(data["ledger"])
    hash_before = ledger_hash(ledger)
    contiguous = True
    gap_credits = 0
    credit_seconds = 0
    for recording in data["recordings"]:
        out = stitch(recording["lecture_id"], recording["chapters"], ledger)
        gap_credits += len(out["credits"])
        credit_seconds += sum(c["credit_s"] for c in out["credits"])
        for prev, nxt in zip(out["timeline"], out["timeline"][1:]):
            if prev["end_s"] != nxt["start_s"]:
                contiguous = False
    hash_after = ledger_hash(ledger)

    summary = recover_lecture_session(generate_dataset())
    return {
        "rooms_joined": sum(1 for j in joins if j["status"] == 200),
        "rooms_500": sum(1 for j in joins if j["status"] == 500),
        "rooms_503": sum(1 for j in joins if j["status"] == 503),
        "peak_shard_placement": max(placement.values()) if placement else 0,
        "heartbeats_accepted": ingest["accepted"],
        "heartbeats_duplicates": ingest["duplicates"],
        "heartbeats_dlq": len(ingest["dlq"]),
        "ingest_lag": ingest["lag"],
        "reingest_accepted": reingest["accepted"],
        "poll_voters": tally["voters"],
        "poll_state": tally["state"],
        "duplicate_vote_status": duplicate["status"],
        "reopen_status": reopen["status"],
        "late_vote_status": late["status"],
        "timelines_contiguous": contiguous,
        "gap_credits": gap_credits,
        "gap_credit_seconds": credit_seconds,
        "ledger_hash_unchanged": hash_before == hash_after,
        "end_to_end_recovered": summary["recovered"],
    }


if __name__ == "__main__":
    print(json.dumps(probe(), sort_keys=True))
