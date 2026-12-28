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


# Concurrency, idempotent retry, rollback boundaries, and fault
# injection. Every assertion below is a behavior bound both the
# reference design and the alternative design must satisfy, and the
# unmodified failover baseline must violate.

import random
import threading
from concurrent.futures import ThreadPoolExecutor


def _run_concurrently(workers):
    """Run callables released together behind one barrier."""
    barrier = threading.Barrier(len(workers))

    def guarded(fn):
        barrier.wait(timeout=10)
        return fn()

    with ThreadPoolExecutor(max_workers=len(workers)) as pool:
        return list(pool.map(guarded, workers))


def test_concurrent_room_joins_stay_balanced_and_accounted():
    data = generate_dataset()
    router = RoomRouter(copy.deepcopy(data["shards"]))
    initial_load = sum(router.load_snapshot().values())
    workers = [
        (lambda room=room: router.join(room["room_id"], room["home_shard"]))
        for room in data["rooms"]
    ]
    results = _run_concurrently(workers)
    assert all(r["status"] == 200 for r in results)
    assert not any(r["status"] == 500 for r in results)
    placement = {}
    for result in results:
        placement[result["shard"]] = placement.get(result["shard"], 0) + 1
    assert max(placement.values()) <= 28, placement
    assert sum(router.load_snapshot().values()) == initial_load + 60


def test_concurrent_retry_of_same_room_places_once():
    router = RoomRouter(generate_dataset()["shards"])
    initial_load = sum(router.load_snapshot().values())
    workers = [lambda: router.join("room-retry", "shard-2") for _ in range(32)]
    results = _run_concurrently(workers)
    assert all(r["status"] == 200 for r in results)
    assert len({r["shard"] for r in results}) == 1
    assert sum(router.load_snapshot().values()) == initial_load + 1
    replay = router.join("room-retry", "shard-2")
    assert replay["shard"] == results[0]["shard"]
    assert sum(router.load_snapshot().values()) == initial_load + 1


def test_failed_join_rolls_back_and_retry_after_recovery_works():
    router = RoomRouter({
        "shard-a": {"healthy": False, "load": 3, "redirect": "shard-a"},
        "shard-b": {"healthy": False, "load": 4, "redirect": None},
    })
    assert router.join("room-later", "shard-a")["status"] == 503
    assert router.join("", "shard-a")["status"] == 422
    assert router.join("room-later", "shard-ghost")["status"] == 404
    assert router.load_snapshot() == {"shard-a": 3, "shard-b": 4}
    router.shards["shard-b"]["healthy"] = True
    recovered = router.join("room-later", "shard-a")
    assert recovered["status"] == 200
    assert recovered["shard"] == "shard-b"
    assert router.load_snapshot() == {"shard-a": 3, "shard-b": 5}


def test_router_chain_self_loop_and_dangling_redirect():
    chain = RoomRouter({
        "shard-a": {"healthy": False, "load": 0, "redirect": "shard-b"},
        "shard-b": {"healthy": False, "load": 0, "redirect": "shard-c"},
        "shard-c": {"healthy": True, "load": 2, "redirect": None},
    })
    joined = chain.join("room-chain", "shard-a")
    assert joined["status"] == 200 and joined["shard"] == "shard-c"
    loop = RoomRouter({
        "shard-a": {"healthy": True, "load": 5, "redirect": "shard-a"},
        "shard-b": {"healthy": True, "load": 1, "redirect": None},
        "shard-c": {"healthy": True, "load": 2, "redirect": None},
    })
    assert loop.join("room-loop", "shard-a")["shard"] == "shard-b"
    dangling = RoomRouter({
        "shard-a": {"healthy": False, "load": 0, "redirect": "shard-ghost"},
        "shard-b": {"healthy": True, "load": 1, "redirect": None},
        "shard-c": {"healthy": True, "load": 0, "redirect": None},
    })
    result = dangling.join("room-dangle", "shard-a")
    assert result["status"] == 200 and result["shard"] == "shard-c"


def test_concurrent_heartbeat_batches_store_each_key_once():
    shared = [{"session_id": "sess-c", "student_id": "stu-c-%03d" % i,
               "interval_idx": i % 10, "duration_s": 30} for i in range(400)]
    ingestor = HeartbeatIngestor()

    def make_worker(worker_idx):
        unique = [{"session_id": "sess-c",
                   "student_id": "stu-w%d-%02d" % (worker_idx, i),
                   "interval_idx": i, "duration_s": 30} for i in range(50)]
        return lambda: ingestor.ingest(shared + unique)

    results = _run_concurrently([make_worker(i) for i in range(8)])
    assert sum(r["accepted"] for r in results) == 800
    assert sum(r["duplicates"] for r in results) == 8 * 450 - 800
    assert all(r["lag"] == 0 for r in results)
    assert ingestor.ingest(shared)["accepted"] == 0


def test_heartbeat_stream_failure_rolls_back_then_retry_commits():
    ingestor = HeartbeatIngestor()
    good = [{"session_id": "sess-r", "student_id": "stu-r-%d" % i,
             "interval_idx": i, "duration_s": 30} for i in range(10)]
    corrupt = {"session_id": "sess-r", "student_id": "stu-bad",
               "interval_idx": 99, "duration_s": -1}

    def broken_stream():
        yield from good
        yield corrupt
        raise RuntimeError("connection dropped mid batch")

    try:
        ingestor.ingest(broken_stream())
        raise AssertionError("stream failure must propagate")
    except RuntimeError:
        pass
    assert ingestor.stored == []
    assert ingestor.dlq == []
    committed = ingestor.ingest(good + [corrupt])
    assert committed["accepted"] == 10
    assert len(committed["dlq"]) == 1
    assert committed["lag"] == 0
    replay = ingestor.ingest(good + [corrupt])
    assert replay["accepted"] == 0
    assert replay["duplicates"] == 11
    assert replay["dlq"] == []
    assert replay["dlq_total"] == 1
    assert replay["stored_total"] == 10


def test_heartbeat_validation_reason_matrix():
    ingestor = HeartbeatIngestor()
    rows = [
        {"session_id": "s", "student_id": "a", "interval_idx": 0,
         "duration_s": True},
        {"session_id": "s", "student_id": "b", "interval_idx": -1,
         "duration_s": 30},
        {"session_id": "s", "student_id": "", "interval_idx": 0,
         "duration_s": 30},
        {"student_id": "c", "interval_idx": 0, "duration_s": 30},
        "not-a-row",
        {"session_id": "s", "student_id": "d", "interval_idx": 0,
         "duration_s": 30},
    ]
    result = ingestor.ingest(rows)
    assert result["accepted"] == 1
    assert {row["reason"] for row in result["dlq"]} == {
        "duration_not_numeric", "invalid_interval_idx",
        "empty_student_id", "missing_session_id", "malformed_event",
    }
    assert result["lag"] == 0


def test_heartbeat_totals_are_order_independent():
    data = generate_dataset()
    batch = data["heartbeats"] + data["duplicates"] + data["corrupt"]
    shuffled = list(batch)
    random.Random(16998).shuffle(shuffled)
    first = HeartbeatIngestor()
    second = HeartbeatIngestor()
    out_first = first.ingest(batch)
    out_second = second.ingest(shuffled)
    for field in ("accepted", "duplicates", "lag", "stored_total"):
        assert out_first[field] == out_second[field]
    assert len(out_first["dlq"]) == len(out_second["dlq"]) == 28
    keys_first = {(r["session_id"], r["student_id"], r["interval_idx"])
                  for r in first.stored}
    keys_second = {(r["session_id"], r["student_id"], r["interval_idx"])
                   for r in second.stored}
    assert keys_first == keys_second
    assert len(keys_first) == 4000


def test_concurrent_poll_votes_and_same_student_race():
    broker = PollBroker()
    assert broker.create_poll("poll-race", ["A", "B", "C"])["status"] == 201
    workers = [
        (lambda i=i: broker.vote("poll-race", "voter-%02d" % i, "ABC"[i % 3]))
        for i in range(64)
    ]
    results = _run_concurrently(workers)
    assert all(r["status"] == 200 for r in results)
    tally = broker.tally("poll-race")
    assert tally["voters"] == 64
    assert sum(tally["counts"].values()) == 64
    racers = [
        (lambda i=i: broker.vote("poll-race", "voter-late", "AB"[i % 2]))
        for i in range(16)
    ]
    raced = _run_concurrently(racers)
    assert any(r["status"] == 200 for r in raced)
    assert all(r["status"] in (200, 409) for r in raced)
    final = broker.tally("poll-race")
    assert final["voters"] == 65
    assert sum(final["counts"].values()) == 65


def test_concurrent_close_race_keeps_tally_consistent():
    broker = PollBroker()
    broker.create_poll("poll-close", ["A", "B"])
    for i in range(8):
        assert broker.vote("poll-close", "seed-%d" % i, "AB"[i % 2])["status"] == 200
    workers = [
        (lambda i=i: broker.vote("poll-close", "closer-%02d" % i, "AB"[i % 2]))
        for i in range(32)
    ]
    workers.append(lambda: broker.close_poll("poll-close"))
    results = _run_concurrently(workers)
    vote_results, close_result = results[:-1], results[-1]
    assert close_result["status"] == 200
    accepted = sum(1 for r in vote_results if r["status"] == 200)
    assert all(r["status"] in (200, 409) for r in vote_results)
    tally = broker.tally("poll-close")
    assert tally["state"] == "CLOSED"
    assert tally["voters"] == accepted + 8
    assert sum(tally["counts"].values()) == accepted + 8
    assert broker.vote("poll-close", "after-close", "A")["status"] == 409
    assert broker.reopen_poll("poll-close")["status"] == 409
    assert broker.close_poll("poll-close")["status"] == 200
    assert broker.tally("poll-close")["voters"] == accepted + 8


def test_poll_retry_and_rejected_create_rollback():
    broker = PollBroker()
    assert broker.create_poll("poll-x", ["A"])["status"] == 422
    assert broker.create_poll("poll-x", ["A", "A"])["status"] == 422
    assert broker.tally("poll-x")["status"] == 404
    assert broker.create_poll("poll-x", ["A", "B"])["status"] == 201
    assert broker.create_poll("poll-x", ["A", "B"])["status"] == 200
    assert broker.create_poll("poll-x", ["A", "C"])["status"] == 409
    assert broker.vote("poll-x", "stu-1", "A")["status"] == 200
    replay = broker.vote("poll-x", "stu-1", "A")
    assert replay["status"] == 200 and replay["idempotent"] is True
    assert broker.vote("poll-x", "stu-1", "B")["status"] == 409
    assert broker.tally("poll-x")["voters"] == 1
    assert broker.close_poll("poll-x")["status"] == 200
    assert broker.close_poll("poll-x")["status"] == 200
    assert broker.create_poll("poll-x", ["A", "B"])["state"] == "CLOSED"
    assert broker.tally("poll-x")["counts"] == {"A": 1, "B": 0}
    assert broker.close_poll("missing")["status"] == 404
    assert broker.reopen_poll("missing")["status"] == 404


def test_stitch_gap_boundaries_and_adjacent_chapters():
    ledger = [{"lecture_id": "lec-b", "student_id": "stu-1", "attended_s": 10}]
    chapters = [
        {"start_s": 0, "end_s": 100},
        {"start_s": 101, "end_s": 200},
        {"start_s": 290, "end_s": 400},
        {"start_s": 491, "end_s": 600},
        {"start_s": 600, "end_s": 700},
    ]
    out = stitch("lec-b", chapters, ledger)
    assert [g["gap_s"] for g in out["gaps"]] == [1, 90, 91]
    assert [c["credit_s"] for c in out["credits"]] == [1, 90, 90]
    assert [(c["gap_start_s"], c["gap_end_s"]) for c in out["credits"]] == [
        (100, 101), (200, 290), (400, 491)]
    assert all(c["lecture_id"] == "lec-b" for c in out["credits"])
    for prev, nxt in zip(out["timeline"], out["timeline"][1:]):
        assert prev["end_s"] == nxt["start_s"]
    assert out["timeline"][-1] == {"kind": "chapter", "start_s": 491,
                                   "end_s": 700}
    assert out["ledger_hash_before"] == out["ledger_hash_after"]


def test_stitch_invalid_chapter_rolls_back_inputs():
    ledger = [{"lecture_id": "lec-c", "student_id": "stu-1", "attended_s": 10}]
    bad_inputs = [
        [{"start_s": 100, "end_s": 50}],
        [{"start_s": -5, "end_s": 50}],
        [{"start_s": True, "end_s": 50}],
        [{"start_s": 0}],
        ["not-a-chapter"],
    ]
    for chapters in bad_inputs:
        chapters_before = copy.deepcopy(chapters)
        ledger_before = copy.deepcopy(ledger)
        try:
            stitch("lec-c", chapters, ledger)
            raise AssertionError("malformed chapter must raise ValueError")
        except ValueError:
            pass
        assert chapters == chapters_before
        assert ledger == ledger_before
    fixed = stitch("lec-c", [{"start_s": 0, "end_s": 50},
                             {"start_s": 80, "end_s": 120}], ledger)
    assert fixed["credits"][0]["credit_s"] == 30


def test_stitch_replay_is_idempotent_and_inputs_immutable():
    chapters = [
        {"start_s": 900, "end_s": 1500},
        {"start_s": 0, "end_s": 1000},
        {"start_s": 1400, "end_s": 2000},
        {"start_s": 2100, "end_s": 2400},
    ]
    ledger = [{"lecture_id": "lec-d", "student_id": "stu-1", "attended_s": 10}]
    chapters_before = copy.deepcopy(chapters)
    ledger_before = copy.deepcopy(ledger)
    first = stitch("lec-d", chapters, ledger)
    second = stitch("lec-d", chapters, ledger)
    assert first == second
    assert chapters == chapters_before
    assert ledger == ledger_before
    assert first["timeline"] == [
        {"kind": "chapter", "start_s": 0, "end_s": 2000},
        {"kind": "gap_credit", "start_s": 2000, "end_s": 2100},
        {"kind": "chapter", "start_s": 2100, "end_s": 2400},
    ]


def test_end_to_end_all_shards_down_never_500():
    from app.service import recover_lecture_session
    data = generate_dataset()
    for cfg in data["shards"].values():
        cfg["healthy"] = False
    summary = recover_lecture_session(data)
    assert summary["recovered"] is False
    assert summary["rooms_joined"] == 0
    assert summary["rooms_500"] == 0
    assert summary["heartbeats_accepted"] == 4000
    assert summary["ingest_lag"] == 0
    assert summary["poll_voters"] == 16
    assert summary["gap_credits"] == 72
    assert summary["ledger_hash_unchanged"] is True


def test_end_to_end_reversed_rooms_and_concurrent_recovery():
    from app.service import recover_lecture_session
    data = generate_dataset()
    data["rooms"] = list(reversed(data["rooms"]))
    summary = recover_lecture_session(data)
    assert summary["recovered"] is True
    assert summary["peak_shard_placement"] <= 28
    workers = [lambda: recover_lecture_session(generate_dataset())
               for _ in range(4)]
    summaries = _run_concurrently(workers)
    assert all(s["recovered"] is True for s in summaries)
    assert all(s == summaries[0] for s in summaries)
