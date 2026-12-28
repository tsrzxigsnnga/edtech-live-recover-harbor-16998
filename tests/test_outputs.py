"""Behavior tests for the live classroom recovery contract.

Every test exercises public behavior only. The unmodified failover
baseline must fail these tests; the reference patch and the alternative
implementation must both pass them.
"""

import copy
import time

from app.heartbeat_ingestor import HeartbeatIngestor
from app.quiz_poll_broker import PollBroker
from app.recording_stitcher import ledger_hash, stitch
from app.room_router import RoomRouter
from seed_live_rooms import dataset_hash, generate_dataset


def test_seed_dataset_is_deterministic():
    first = generate_dataset()
    second = generate_dataset()
    assert dataset_hash(first) == dataset_hash(second)
    assert len(first["rooms"]) == 60
    assert len(first["heartbeats"]) == 4000
    assert len(first["corrupt"]) == 28
    assert len(first["recordings"]) == 36


def test_all_60_rooms_join_with_zero_500():
    data = generate_dataset()
    router = RoomRouter(data["shards"])
    results = [router.join(r["room_id"], r["home_shard"]) for r in data["rooms"]]
    assert all(r["status"] == 200 for r in results)
    assert not any(r["status"] == 500 for r in results)
    assert all(r["shard"] in ("shard-1", "shard-3", "shard-4") for r in results)


def test_redirect_cycle_recovers_to_healthy_shard():
    router = RoomRouter(generate_dataset()["shards"])
    result = router.join("room-x", "shard-2")
    assert result["status"] == 200
    assert result["recovered"] is True
    assert result["shard"] == "shard-4"


def test_healthy_home_shard_stays_put():
    router = RoomRouter(generate_dataset()["shards"])
    result = router.join("room-y", "shard-1")
    assert result["status"] == 200
    assert result["shard"] == "shard-1"
    assert result["recovered"] is False


def test_unknown_shard_is_404_and_all_down_is_503():
    router = RoomRouter(generate_dataset()["shards"])
    assert router.join("room-z", "shard-99")["status"] == 404
    down = RoomRouter({"shard-1": {"healthy": False, "load": 0, "redirect": "shard-1"}})
    assert down.join("room-z", "shard-1")["status"] == 503


def test_room_placement_is_deterministic_and_balanced():
    data = generate_dataset()
    runs = []
    for _ in range(2):
        router = RoomRouter(copy.deepcopy(data["shards"]))
        runs.append([router.join(r["room_id"], r["home_shard"])["shard"]
                     for r in data["rooms"]])
    assert runs[0] == runs[1]
    counts = {name: runs[0].count(name) for name in set(runs[0])}
    assert max(counts.values()) <= 28, counts


def test_heartbeat_storm_dedups_and_quarantines():
    data = generate_dataset()
    ingestor = HeartbeatIngestor()
    batch = data["heartbeats"] + data["duplicates"] + data["corrupt"]
    result = ingestor.ingest(batch)
    assert result["accepted"] == 4000
    assert result["duplicates"] == 240
    assert len(result["dlq"]) == 28
    assert result["lag"] == 0
    assert result["stored_total"] == 4000
    assert all(row["reason"] == "negative_duration" for row in result["dlq"])


def test_heartbeat_reingest_is_idempotent():
    data = generate_dataset()
    ingestor = HeartbeatIngestor()
    ingestor.ingest(data["heartbeats"])
    again = ingestor.ingest(data["heartbeats"])
    assert again["accepted"] == 0
    assert again["duplicates"] == 4000
    assert again["lag"] == 0


def test_heartbeat_validation_boundaries():
    ingestor = HeartbeatIngestor()
    rows = [
        {"session_id": "s", "student_id": "a", "interval_idx": 0, "duration_s": 0},
        {"session_id": "s", "student_id": "b", "interval_idx": 0, "duration_s": 3600},
        {"session_id": "s", "student_id": "c", "interval_idx": 0, "duration_s": 3601},
        {"session_id": "s", "student_id": None, "interval_idx": 0, "duration_s": 30},
        {"session_id": "s", "student_id": "d", "interval_idx": 0, "duration_s": "30"},
    ]
    result = ingestor.ingest(rows)
    assert result["accepted"] == 2
    assert len(result["dlq"]) == 3
    assert result["lag"] == 0


def test_poll_monotonic_close_and_unique_ballots():
    data = generate_dataset()
    broker = PollBroker()
    assert broker.create_poll("poll-1", ["A", "B", "C"])["status"] == 201
    for idx, client in enumerate(data["poll_clients"]):
        assert broker.vote("poll-1", client, "ABC"[idx % 3])["status"] == 200
    assert broker.vote("poll-1", data["poll_clients"][0], "B")["status"] == 409
    assert broker.close_poll("poll-1")["status"] == 200
    assert broker.reopen_poll("poll-1")["status"] == 409
    assert broker.vote("poll-1", "late-client", "A")["status"] == 409
    tally = broker.tally("poll-1")
    assert tally["state"] == "CLOSED"
    assert tally["voters"] == 16
    assert sum(tally["counts"].values()) == 16


def test_poll_first_ballot_wins_and_unknown_option_rejected():
    broker = PollBroker()
    broker.create_poll("poll-2", ["A", "B"])
    assert broker.vote("poll-2", "stu-1", "Z")["status"] == 422
    assert broker.vote("poll-2", "stu-1", "A")["status"] == 200
    assert broker.vote("poll-2", "stu-1", "B")["status"] == 409
    assert broker.tally("poll-2")["counts"] == {"A": 1, "B": 0}
    assert broker.vote("missing", "stu-1", "A")["status"] == 404


def test_recording_stitch_gap_free_and_ledger_immutable():
    data = generate_dataset()
    ledger = copy.deepcopy(data["ledger"])
    before_hash = ledger_hash(ledger)
    total_credits = 0
    for rec in data["recordings"]:
        out = stitch(rec["lecture_id"], rec["chapters"], ledger)
        timeline = out["timeline"]
        for prev, nxt in zip(timeline, timeline[1:]):
            assert prev["end_s"] == nxt["start_s"]
        assert len(out["gaps"]) == 2
        assert out["ledger_hash_before"] == before_hash
        assert out["ledger_hash_after"] == before_hash
        total_credits += len(out["credits"])
    assert ledger == data["ledger"]
    assert total_credits == 72


def test_gap_credit_capped_at_90_seconds():
    ledger = [{"lecture_id": "lec-x", "student_id": "stu-1", "attended_s": 100}]
    chapters = [{"start_s": 0, "end_s": 600}, {"start_s": 1200, "end_s": 1800}]
    out = stitch("lec-x", chapters, ledger)
    assert out["gaps"][0]["gap_s"] == 600
    assert out["credits"][0]["credit_s"] == 90
    assert out["ledger_hash_before"] == out["ledger_hash_after"]


def test_stitch_merges_overlaps_and_sorts():
    ledger = []
    chapters = [{"start_s": 900, "end_s": 1500},
                {"start_s": 0, "end_s": 1000},
                {"start_s": 1400, "end_s": 2000}]
    out = stitch("lec-y", chapters, ledger)
    assert out["timeline"] == [{"kind": "chapter", "start_s": 0, "end_s": 2000}]
    assert out["gaps"] == []
    assert out["credits"] == []


def test_stitch_empty_and_degenerate_chapters():
    out = stitch("lec-z", [], [])
    assert out["timeline"] == []
    out = stitch("lec-z", [{"start_s": 10, "end_s": 10}], [])
    assert out["timeline"] == []


def test_perf_bounds_ingest_and_routing():
    data = generate_dataset()
    batch = data["heartbeats"] + data["duplicates"] + data["corrupt"]
    start = time.perf_counter()
    result = HeartbeatIngestor().ingest(batch)
    ingest_s = time.perf_counter() - start
    assert result["lag"] == 0
    assert ingest_s < 1.0, "ingest of 4268 rows must stay under 1s in process"
    router = RoomRouter(data["shards"])
    start = time.perf_counter()
    for room in data["rooms"]:
        router.join(room["room_id"], room["home_shard"])
    route_s = time.perf_counter() - start
    assert route_s < 0.5, "60 room joins must stay under 0.5s in process"


def test_end_to_end_lecture_recovery_summary():
    from app.service import recover_lecture_session
    summary = recover_lecture_session(generate_dataset())
    assert summary["recovered"] is True
    assert summary["rooms_joined"] == 60
    assert summary["rooms_500"] == 0
    assert summary["peak_shard_placement"] <= 28
    assert summary["gap_credits"] == 72
    assert summary["ledger_hash_unchanged"] is True


def test_end_to_end_recovery_is_repeatable():
    from app.service import recover_lecture_session
    first = recover_lecture_session(generate_dataset())
    second = recover_lecture_session(generate_dataset())
    assert first == second


def test_end_to_end_credit_seconds_match_gap_caps():
    from app.service import recover_lecture_session
    summary = recover_lecture_session(generate_dataset())
    # Each of 36 lectures has gaps of 90 s and 120 s, credited 90 plus 90.
    assert summary["gap_credit_seconds"] == 36 * 180
    assert summary["recordings_stitched"] == 36
