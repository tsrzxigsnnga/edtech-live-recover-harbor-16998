"""Platform module contracts for the supporting backend subsystems.

These suites cover settings, metrics, audit trails, storage rollups,
and reporting helpers that sit beside the four recovery modules.
They describe behavior that holds in the shipped tree and after
either recovery implementation is applied.
"""

import app
from app.attendance_store import AttendanceStore
from app.audit_log import AuditLog
from app.clock import ManualClock, format_iso, parse_iso
from app.concurrency import AtomicCounter, LockRegistry, StripedLocks
from app.config import ServiceSettings, settings_from_env
from app.dlq_store import QuarantineStore
from app.errors import error_for_code, error_response, status_for_code
from app.health import HealthBoard
from app.idempotency import IdempotencyRegistry
from app.ledger_book import LedgerBook, credit_row
from app.metrics import MetricsRegistry
from app.poll_registry import PollCatalog
from app.reporting import format_summary, recovery_report
from app.retry_policy import RetryPolicy, policy_for_operation
from app.serialization import canonical_json, chunked, fingerprint
from app.serialization import redact_mapping, sha256_hex
from app.session_directory import SessionDirectory
from app.shard_registry import ShardRegistry
from app.timeline import ChapterCatalog, gap_report, span_report
from app.validation import chapter_shape, heartbeat_batch_report
from app.validation import heartbeat_shape, poll_options_shape
from seed_live_rooms import dataset_profile, generate_dataset


def test_package_catalog_lists_every_subsystem():
    info = app.package_info()
    assert info["module_count"] >= 12
    for name in ("room_router", "heartbeat_ingestor", "quiz_poll_broker",
                 "recording_stitcher", "service", "metrics"):
        assert name in info["modules"]


def test_settings_bounds_and_env_overrides():
    settings = ServiceSettings()
    assert settings.validate() == []
    assert settings.deadline_ms("join") == 500
    assert settings.deadline_ms("ingest") == 1000
    tuned = settings_from_env({"CLASSROOM_CREDIT_CAP_S": "45",
                               "CLASSROOM_CPU_CAP": "1.5"})
    assert tuned.credit_cap_s == 45
    assert tuned.cpu_cap == 1.5
    try:
        settings.with_overrides(credit_cap_s=0)
        raise AssertionError("zero credit cap must be rejected")
    except ValueError:
        pass
    try:
        settings_from_env({"CLASSROOM_CPU_CAP": "wide"})
        raise AssertionError("non numeric cpu cap must be rejected")
    except ValueError:
        pass


def test_error_codes_render_status_dictionaries():
    assert status_for_code("duplicate_ballot") == 409
    assert status_for_code("unknown_shard") == 404
    err = error_for_code("poll_closed", "poll already closed")
    assert err.as_dict()["status"] == 409
    assert error_response(RuntimeError("boom"))["status"] == 500


def test_manual_clock_deadline_boundaries():
    clock = ManualClock(start_s=1000.0)
    deadline = clock.deadline(500)
    clock.advance_ms(250)
    assert deadline.remaining_ms() == 250
    assert not deadline.expired()
    clock.advance_ms(250)
    assert deadline.expired()
    assert parse_iso(format_iso(1000.0)) == 1000.0


def test_canonical_serialization_is_order_independent():
    left = {"b": 2, "a": [1, {"d": 4, "c": 3}]}
    right = {"a": [1, {"c": 3, "d": 4}], "b": 2}
    assert canonical_json(left) == canonical_json(right)
    assert sha256_hex(left) == sha256_hex(right)
    assert fingerprint("join", "room-1") != fingerprint("join", "room-2")
    assert redact_mapping({"token": "x", "room": "r"}, ["token"]) == \
        {"token": "***", "room": "r"}
    assert list(chunked([1, 2, 3, 4, 5], 2)) == [[1, 2], [3, 4], [5]]


def test_metrics_registry_counters_gauges_histograms():
    registry = MetricsRegistry()
    registry.increment("router.joins.200", 3)
    registry.increment("router.joins.500")
    registry.gauge("ingest.lag").set(0)
    for value in (10, 20, 30, 40):
        registry.observe_ms("join.latency", value)
    snap = registry.snapshot()
    assert snap["counters"]["router.joins.200"] == 3
    assert registry.counter_total("router.joins.") == 4
    assert snap["histograms"]["join.latency"]["count"] == 4
    assert snap["histograms"]["join.latency"]["max"] == 40


def test_audit_log_hash_chain_verifies_and_tails():
    log = AuditLog()
    log.append("routing_phase", {"joins": 60})
    log.append("ingest_phase", {"accepted": 4000})
    log.append("poll_phase", {"voters": 16})
    assert len(log) == 3
    assert log.verify_chain()
    assert log.kinds() == {"ingest_phase": 1, "poll_phase": 1,
                           "routing_phase": 1}
    assert [entry.kind for entry in log.tail(2)] == \
        ["ingest_phase", "poll_phase"]
    assert log.head_hash() == log.entries()[-1].entry_hash


def test_concurrency_helpers_stripe_and_count():
    stripes = StripedLocks(stripes=8)
    assert stripes.lock_for("room-1") is stripes.lock_for("room-1")
    assert sum(stripes.distribution(["a", "b", "c", "d"])) == 4
    registry = LockRegistry()
    with registry.locked("polls"):
        assert registry.names() == ["polls"]
    counter = AtomicCounter(5)
    assert counter.add(2) == 7
    assert counter.compare_and_set(7, 9)
    assert not counter.compare_and_set(7, 10)


def test_idempotency_registry_replay_and_conflict():
    registry = IdempotencyRegistry(capacity=2)
    result, replayed = registry.execute("k1", "fp-a", lambda: {"ok": 1})
    assert result == {"ok": 1} and not replayed
    again, replayed = registry.execute("k1", "fp-a", lambda: {"ok": 2})
    assert again == {"ok": 1} and replayed
    state, _stored = registry.check("k1", "fp-b")
    assert state == "conflict"
    assert registry.snapshot()["conflicts"] == 1


def test_retry_policy_schedule_is_deterministic_and_capped():
    policy = RetryPolicy(max_attempts=4, base_ms=50, cap_ms=300)
    assert policy.delays_ms() == policy.delays_ms()
    assert all(delay <= 300 for delay in policy.delays_ms())
    assert policy.should_retry(503, 0)
    assert not policy.should_retry(409, 0)
    assert policy_for_operation("ingest").max_attempts == 5
    schedule = policy.schedule()
    assert schedule[-1]["elapsed_ms"] == policy.total_budget_ms()


def test_validation_shape_reports_group_issue_codes():
    rows = [
        {"session_id": "s", "student_id": "a", "interval_idx": 0,
         "duration_s": 30},
        {"session_id": "s", "student_id": "", "interval_idx": -1,
         "duration_s": -5},
        "not-a-row",
    ]
    assert heartbeat_shape(rows[0]) == []
    report = heartbeat_batch_report(rows)
    assert report["clean_rows"] == 1
    assert report["issue_counts"]["malformed_event"] == 1
    assert poll_options_shape(["A", "A"]) == ["duplicate_option"]
    assert chapter_shape({"start_s": 10, "end_s": 5}) == \
        ["chapter_end_before_start"]


def test_shard_registry_reports_load_and_redirects():
    registry = ShardRegistry(generate_dataset()["shards"])
    assert registry.healthy_names() == ["shard-1", "shard-3", "shard-4"]
    assert registry.total_load() == 37
    assert registry.least_loaded() == "shard-4"
    assert registry.redirect_chain("shard-2") == ["shard-2", "shard-3"]
    assert sum(registry.balanced_spread(30).values()) == 30
    assert registry.describe("shard-99") is None


def test_attendance_and_quarantine_store_rollups():
    store = AttendanceStore()
    store.add_rows([
        {"session_id": "s1", "student_id": "a", "interval_idx": 0,
         "duration_s": 30},
        {"session_id": "s1", "student_id": "b", "interval_idx": 0,
         "duration_s": 30},
        {"session_id": "s2", "student_id": "a", "interval_idx": 1,
         "duration_s": 45},
    ])
    assert store.session_counts() == {"s1": 2, "s2": 1}
    assert store.duration_total("s1") == 60
    assert store.student_totals()["a"] == 75
    quarantine = QuarantineStore()
    event = {"session_id": "s1", "student_id": "x", "duration_s": -1}
    assert quarantine.add(event, "negative_duration")
    assert not quarantine.add(event, "negative_duration")
    assert quarantine.reason_counts() == {"negative_duration": 1}


def test_poll_catalog_turnout_and_leading_option():
    catalog = PollCatalog()
    assert catalog.register("poll-1", ["A", "B", "C"])
    assert not catalog.register("poll-1", ["A", "B"])
    catalog.note_ballot("poll-1")
    report = catalog.turnout("poll-1", voters=12, enrolled=16)
    assert report["turnout_ratio"] == 0.75
    assert catalog.leading_option({"A": 5, "B": 9, "C": 2}) == "B"
    assert catalog.option_spread({"A": 1, "B": 3}) == \
        {"A": 0.25, "B": 0.75}


def test_timeline_catalog_and_ledger_book_reports():
    chapters = [{"start_s": 0, "end_s": 600},
                {"start_s": 690, "end_s": 1200}]
    assert span_report(chapters)["media_s"] == 1110
    assert gap_report(chapters)[0]["gap_s"] == 90
    catalog = ChapterCatalog()
    catalog.register("lec-1", chapters)
    assert catalog.snapshot()["chapters"] == 2
    book = LedgerBook([{"lecture_id": "lec-1", "student_id": "a",
                        "attended_s": 1000}])
    digest_before = book.digest()
    book.append_credit(credit_row("lec-1", 600, 900))
    assert book.digest() == digest_before
    assert book.credit_seconds() == 90
    assert book.totals_by_lecture() == {"lec-1": 1000}


def test_health_board_folds_component_status():
    board = HealthBoard()
    board.mark_from_counts("routing", good=60, bad=0)
    board.mark_from_counts("ingestion", good=4000, bad=28)
    assert board.overall() == "degraded"
    board.mark("polls", "down")
    assert board.overall() == "down"
    assert board.counts() == {"ok": 1, "degraded": 1, "down": 1}


def test_reporting_and_dataset_profile_shapes():
    summary = {
        "recovered": True, "rooms_joined": 60, "rooms_500": 0,
        "peak_shard_placement": 24, "heartbeats_accepted": 4000,
        "heartbeats_duplicates": 240, "heartbeats_dlq": 28,
        "ingest_lag": 0, "poll_voters": 16, "poll_state": "CLOSED",
        "recordings_stitched": 36, "timelines_contiguous": True,
        "gap_credits": 72, "gap_credit_seconds": 6480,
        "ledger_hash_unchanged": True,
    }
    report = recovery_report(summary)
    assert report["routing"]["joined"] == 60
    assert "rooms joined: 60" in format_summary(summary)
    profile = dataset_profile(generate_dataset())
    assert profile["rooms"] == 60
    assert profile["heartbeat_rows"] == 4268
    assert profile["recording_gaps"]["chapter_gaps"] == 72


def test_session_directory_tracks_rooms_and_rosters():
    directory = SessionDirectory()
    assert directory.register_room("room-1", "shard-2")
    assert not directory.register_room("room-1", "shard-2")
    directory.note_placement("room-1", "shard-4", 200)
    directory.register_room("room-2", "shard-1")
    directory.note_placement("room-2", "shard-1", 200)
    assert directory.rooms_on_shard("shard-4") == ["room-1"]
    assert directory.placement_by_shard() == {"shard-1": 1, "shard-4": 1}
    assert directory.enroll("sess-1", "stu-a")
    assert not directory.enroll("sess-1", "stu-a")
    assert directory.roster("sess-1") == ["stu-a"]
    snap = directory.directory_snapshot()
    assert snap["placed_rooms"] == 2
    assert snap["enrolled_students"] == 1


def test_gateway_fallbacks_are_explicit_when_unconfigured():
    from app.cache_gateway import CacheGateway
    from app.db_gateway import PostgresGateway, pg_config_from_env
    from app.cache_gateway import redis_config_from_env

    assert pg_config_from_env({}) is None
    assert redis_config_from_env({}) is None
    db = PostgresGateway(config=None)
    assert db.configured is False
    assert db.ping() is False
    assert db.counts() == {"configured": False}
    cache = CacheGateway(config=None)
    assert cache.configured is False
    assert cache.ping() is False
    assert cache.setex("k", 60, "v") is True
    assert cache.get("k") == "v"
    assert 0 < cache.ttl("k") <= 60
    assert cache.sadd("s", "m") == 1
    assert cache.sadd("s", "m") == 0
    assert cache.smembers("s") == ["m"]
    assert cache.delete("k") == 1
    assert cache.get("k") is None
    assert cache.info_stats()["total_commands_processed"] >= 7


def test_runtime_probe_exercises_every_module():
    from app import main, service

    result = main.probe()
    expected = set(app.package_info()["modules"])
    assert expected - {"main", "service"} <= set(
        result["modules_exercised"])
    assert set(result["entry_modules"]) == expected - {"main"}
    assert result["http_health"]["status"] == "ok-local"
    assert result["audit_chain"] is True
    assert service.ALL_MODULES
