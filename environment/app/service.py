"""End to end live lecture recovery orchestration.

The four subsystems are exercised together in one pass: routing
decides which shard owns each room, ingestion decides which
attendance rows are stored, the poll broker tallies quiz ballots,
and the stitcher builds replay timelines with repair credits. The
pass returns one flat summary dictionary so integration outcomes are
visible in a single record, and it records component health, audit
entries, and metrics along the way for operator reporting."""

import json
import os
import threading

import app as _package
from app import attendance_store, audit_log, cache_gateway, clock
from app import concurrency, config, db_gateway, dlq_store, errors
from app import health as health_module
from app import heartbeat_ingestor, http_api, idempotency, ledger_book
from app import live_sync, metrics as metrics_module, poll_registry
from app import quiz_poll_broker, recording_stitcher, reporting
from app import retry_policy, room_router, serialization
from app import session_directory, shard_registry, timeline, validation
from app.audit_log import AuditLog
from app.cache_gateway import CacheGateway
from app.config import DEFAULT_SETTINGS, settings_from_env
from app.db_gateway import PostgresGateway
from app.health import HealthBoard
from app.heartbeat_ingestor import HeartbeatIngestor
from app.ledger_book import LedgerBook
from app.metrics import MetricsRegistry
from app.quiz_poll_broker import PollBroker
from app.recording_stitcher import ledger_hash, stitch
from app.reporting import ingest_report, placement_report, poll_report
from app.room_router import RoomRouter
from app.session_directory import SessionDirectory
from app.timeline import ChapterCatalog

ALL_MODULES = (
    attendance_store, audit_log, cache_gateway, clock, concurrency,
    config, db_gateway, dlq_store, errors, health_module,
    heartbeat_ingestor, http_api, idempotency, ledger_book, live_sync,
    metrics_module, poll_registry, quiz_poll_broker,
    recording_stitcher, reporting, retry_policy, room_router,
    serialization, session_directory, shard_registry, timeline,
    validation,
)


def _routing_phase(dataset, audit, health, metrics):
    router = RoomRouter(dataset["shards"])
    directory = SessionDirectory()
    joins = []
    for room in dataset["rooms"]:
        directory.register_room(room["room_id"], room["home_shard"])
        outcome = router.join(room["room_id"], room["home_shard"])
        directory.note_placement(room["room_id"], outcome["shard"],
                                 outcome["status"])
        joins.append(outcome)
    report = placement_report(joins)
    audit.append("routing_phase", {
        "joins": report["joins"], "peak": report["peak_placement"],
        "directory_placed": directory.directory_snapshot()["placed_rooms"]})
    health.mark_from_counts(
        "routing", report["statuses"].get("200", 0),
        report["joins"] - report["statuses"].get("200", 0))
    metrics.increment("service.routing.joins", report["joins"])
    return joins, report


def _ingest_phase(dataset, audit, health, metrics):
    ingestor = HeartbeatIngestor()
    batch = dataset["heartbeats"] + dataset["duplicates"] \
        + dataset["corrupt"]
    ingest = ingestor.ingest(batch)
    reingest = ingestor.ingest(dataset["heartbeats"])
    report = ingest_report(ingest)
    audit.append("ingest_phase", report)
    health.mark_from_counts("ingestion", report["accepted"],
                            report["lag"])
    metrics.increment("service.ingest.accepted", report["accepted"])
    return ingest, reingest, ingestor


def _poll_phase(dataset, audit, health, metrics):
    broker = PollBroker()
    broker.create_poll("poll-final", ["A", "B", "C"])
    for idx, client in enumerate(dataset["poll_clients"]):
        broker.vote("poll-final", client, "ABC"[idx % 3])
    duplicate_vote = broker.vote(
        "poll-final", dataset["poll_clients"][0], "B")
    broker.close_poll("poll-final")
    reopen = broker.reopen_poll("poll-final")
    late_vote = broker.vote("poll-final", "late-client", "A")
    tally = broker.tally("poll-final")
    report = poll_report(tally, enrolled=len(dataset["poll_clients"]))
    audit.append("poll_phase", {"voters": report["voters"],
                                "state": report["state"]})
    health.mark("polls", "ok" if report["state"] == "CLOSED"
                else "degraded", {"voters": report["voters"]})
    metrics.increment("service.poll.voters", report["voters"])
    return duplicate_vote, reopen, late_vote, tally, broker


def _stitch_phase(dataset, audit, health, metrics):
    ledger = [dict(row) for row in dataset["ledger"]]
    book = LedgerBook(ledger)
    catalog = ChapterCatalog()
    hash_before = ledger_hash(ledger)
    timelines = []
    total_credits = 0
    total_credit_s = 0
    contiguous = True
    for recording in dataset["recordings"]:
        catalog.register(recording["lecture_id"], recording["chapters"])
        out = stitch(recording["lecture_id"], recording["chapters"], ledger)
        timelines.append(out)
        book.append_credits(out["credits"])
        total_credits += len(out["credits"])
        total_credit_s += sum(c["credit_s"] for c in out["credits"])
        for prev, nxt in zip(out["timeline"], out["timeline"][1:]):
            if prev["end_s"] != nxt["start_s"]:
                contiguous = False
    hash_after = ledger_hash(ledger)
    audit.append("stitch_phase", {
        "recordings": len(timelines), "credits": total_credits,
        "catalog_chapters": catalog.snapshot()["chapters"]})
    health.mark("stitching", "ok" if contiguous else "degraded",
                {"credits": total_credits})
    metrics.increment("service.stitch.credits", total_credits)
    credits = []
    for out in timelines:
        credits.extend(out["credits"])
    return timelines, total_credits, total_credit_s, contiguous, \
        hash_before, hash_after, credits


def recover_with_details(dataset, settings=DEFAULT_SETTINGS):
    """Run one recovery pass and keep the rows behind the summary."""
    settings.require_valid()
    audit = AuditLog()
    health = HealthBoard()
    metrics = MetricsRegistry()
    joins, placement = _routing_phase(dataset, audit, health, metrics)
    join_statuses = [join["status"] for join in joins]
    ingest, reingest, ingestor = _ingest_phase(
        dataset, audit, health, metrics)
    duplicate_vote, reopen, late_vote, tally, broker = _poll_phase(
        dataset, audit, health, metrics)
    timelines, total_credits, total_credit_s, contiguous, \
        hash_before, hash_after, credits = _stitch_phase(
            dataset, audit, health, metrics)
    audit.append("recovery_pass", {"health": health.overall(),
                                   "entries": len(audit)})
    summary = {
        "rooms_joined": join_statuses.count(200),
        "rooms_500": join_statuses.count(500),
        "peak_shard_placement": placement["peak_placement"]
        if placement["placement"] else 0,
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
    ballots = [(client, "ABC"[idx % 3])
               for idx, client in enumerate(dataset["poll_clients"])]
    details = {
        "joins": joins, "stored_rows": list(ingestor.stored),
        "dlq_rows": list(ingestor.dlq), "tally": tally,
        "ballots": ballots, "credits": credits,
        "timelines": timelines, "broker_polls": sorted(broker.polls),
        "audit_entries": len(audit), "health": health.overall(),
        "metrics": metrics.snapshot()["counters"],
    }
    return summary, details


def recover_lecture_session(dataset, settings=DEFAULT_SETTINGS):
    """Run routing, ingestion, poll, and stitch recovery for one dataset."""
    summary, _details = recover_with_details(dataset, settings)
    return summary


def runtime_probe():
    """Exercise every package module once and report what ran.

    The probe is deliberately small and deterministic. It gives the
    audit harness a runtime call graph to compare against the static
    import graph, so a module that is imported but never executed is
    visible immediately.
    """
    settings = settings_from_env({})
    manual = clock.ManualClock(start_s=1000.0)
    manual.advance_ms(250)
    stripes = concurrency.StripedLocks(stripes=4)
    registry = concurrency.LockRegistry()
    with registry.locked("probe"):
        locked_names = registry.names()
    counter = concurrency.AtomicCounter(2)
    counter.add(3)
    store = attendance_store.AttendanceStore()
    store.add_row({"session_id": "probe", "student_id": "a",
                   "interval_idx": 0, "duration_s": 30})
    quarantine = dlq_store.QuarantineStore()
    quarantine.add({"session_id": "probe", "duration_s": -1},
                   "negative_duration")
    catalog = poll_registry.PollCatalog()
    catalog.register("probe-poll", ["A", "B"])
    catalog.note_ballot("probe-poll")
    book = ledger_book.LedgerBook(
        [{"lecture_id": "probe", "student_id": "a", "attended_s": 60}])
    book.append_credit(ledger_book.credit_row("probe", 0, 120))
    directory = session_directory.SessionDirectory()
    directory.register_room("probe-room", "shard-1")
    directory.note_placement("probe-room", "shard-1", 200)
    directory.enroll("probe-session", "a")
    shards = shard_registry.ShardRegistry({
        "shard-1": {"healthy": True, "load": 1, "redirect": None},
        "shard-2": {"healthy": False, "load": 0, "redirect": "shard-1"},
    })
    chapters = [{"start_s": 0, "end_s": 100},
                {"start_s": 160, "end_s": 300}]
    chapter_catalog = timeline.ChapterCatalog()
    chapter_catalog.register("probe-lecture", chapters)
    idem = idempotency.IdempotencyRegistry(capacity=4)
    idem.execute("probe-key", "fp", lambda: {"ok": True})
    policy = retry_policy.policy_for_operation("ingest")
    board = health_module.HealthBoard()
    board.mark("probe", "ok", {})
    audit = audit_log.AuditLog()
    audit.append("probe", {"rooms": 1})
    metrics = metrics_module.MetricsRegistry()
    metrics.increment("probe.calls")
    metrics.gauge("probe.lag").set(0)
    metrics.observe_ms("probe.latency", 5)
    router = room_router.RoomRouter({
        "shard-1": {"healthy": True, "load": 0, "redirect": None}})
    join = router.join("probe-room", "shard-1")
    ingestor = heartbeat_ingestor.HeartbeatIngestor()
    ingest = ingestor.ingest([
        {"session_id": "probe", "student_id": "a", "interval_idx": 0,
         "duration_s": 30}])
    broker = quiz_poll_broker.PollBroker()
    broker.create_poll("probe-poll", ["A", "B"])
    broker.vote("probe-poll", "a", "A")
    broker.close_poll("probe-poll")
    stitched = recording_stitcher.stitch("probe-lecture", chapters, [])
    db = db_gateway.PostgresGateway(config=None)
    cache = cache_gateway.CacheGateway(config=None)
    cache.setex("probe:key", 60, "value")
    cache.sadd("probe:set", "member")
    summary = {"rooms_joined": 1, "heartbeats_accepted": 1,
               "heartbeats_dlq": 0, "gap_credits": len(stitched["credits"]),
               "recovered": True}
    details = {"joins": [join], "stored_rows": list(ingestor.stored),
               "dlq_rows": [], "tally": broker.tally("probe-poll"),
               "ballots": [("a", "A")],
               "credits": [dict(c, lecture_id="probe-lecture")
                           for c in stitched["credits"]
                           if "gap_start_s" in c],
               "timelines": [stitched]}
    dataset = {"shards": {"shard-1": {"healthy": True, "load": 0,
                                      "redirect": None}},
               "rooms": [{"room_id": "probe-room",
                          "home_shard": "shard-1"}],
               "ledger": [], "recordings": [
                   {"lecture_id": "probe-lecture",
                    "chapters": chapters}]}
    synced = live_sync.persist_recovery(db, cache, dataset, details,
                                        summary)
    cached = live_sync.read_cached_summary(cache)
    callbacks = build_callbacks(db=db, cache=cache)
    server = http_api.build_server("127.0.0.1", 0, callbacks)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        import urllib.request
        port = server.server_address[1]
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/health" % port, timeout=5) as resp:
            http_health = json.loads(resp.read().decode("utf-8"))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
    return {
        "package": _package.package_info(),
        "modules_exercised": sorted(
            module.__name__.split(".")[-1] for module in ALL_MODULES),
        "settings_valid": settings.validate() == [],
        "clock_iso": clock.format_iso(clock.parse_iso(manual.iso_now())),
        "stripe_same": stripes.lock_for("room") is stripes.lock_for("room"),
        "locked_names": locked_names,
        "counter": counter.value(),
        "attendance_sessions": store.session_counts(),
        "quarantine": quarantine.reason_counts(),
        "poll_turnout": catalog.turnout("probe-poll", 1, 2),
        "ledger_credit_seconds": book.credit_seconds(),
        "directory": directory.directory_snapshot(),
        "shard_healthy": shards.healthy_names(),
        "timeline_span": timeline.span_report(chapters),
        "timeline_gaps": timeline.gap_report(chapters),
        "idempotency": idem.snapshot(),
        "retry_delays": policy.delays_ms(),
        "health": board.overall(),
        "audit_chain": audit.verify_chain(),
        "metrics": metrics.snapshot()["counters"],
        "join_status": join["status"],
        "ingest_accepted": ingest["accepted"],
        "poll_tally": broker.tally("probe-poll"),
        "stitched_gaps": len(stitched["gaps"]),
        "error_status": errors.status_for_code("duplicate_ballot"),
        "error_body": errors.error_response(
            errors.error_for_code("poll_closed", "closed")),
        "validation": validation.heartbeat_shape(
            {"session_id": "s", "student_id": "a", "interval_idx": 0,
             "duration_s": 30}),
        "serialization": serialization.fingerprint("probe", "room"),
        "reporting": reporting.format_summary({
            "recovered": True, "rooms_joined": 60, "rooms_500": 0,
            "peak_shard_placement": 24, "heartbeats_accepted": 4000,
            "heartbeats_duplicates": 240, "heartbeats_dlq": 28,
            "ingest_lag": 0, "poll_voters": 16, "poll_state": "CLOSED",
            "recordings_stitched": 36, "timelines_contiguous": True,
            "gap_credits": 72, "gap_credit_seconds": 6480,
            "ledger_hash_unchanged": True}).splitlines()[0],
        "db_configured": db.configured,
        "db_ping": db.ping(),
        "cache_value": cache.get("probe:key"),
        "cache_members": cache.smembers("probe:set"),
        "cache_ttl_positive": cache.ttl("probe:key") > 0,
        "cache_deleted": cache.delete("probe:key"),
        "cache_commands": cache.info_stats()["total_commands_processed"],
        "synced": synced["database"]["configured"],
        "cached_summary_status": cached["status"],
        "http_health": http_health,
    }


def build_callbacks(db=None, cache=None, dataset_factory=None):
    """Stateful HTTP callbacks injected into the HTTP front end.

    Router, ingestor, and broker instances live in this closure and
    are constructed lazily from the current module classes, so the
    HTTP surface always runs the same code as the library entry.
    """
    db = PostgresGateway() if db is None else db
    cache = CacheGateway() if cache is None else cache
    state = {"router": None, "ingestor": HeartbeatIngestor(),
             "broker": PollBroker(), "poll_options": {},
             "last_summary": None}
    lock = threading.Lock()

    def load_dataset():
        if dataset_factory is not None:
            return dataset_factory()
        from seed_live_rooms import generate_dataset
        return generate_dataset()

    def health():
        postgres_ok = False
        redis_ok = False
        detail = {}
        if db.configured:
            try:
                postgres_ok = db.ping()
            except Exception as exc:
                detail["postgres_error"] = type(exc).__name__
        if cache.configured:
            try:
                redis_ok = cache.ping()
            except Exception as exc:
                detail["redis_error"] = type(exc).__name__
        if db.configured or cache.configured:
            status = "ok" if postgres_ok and redis_ok else "degraded"
        else:
            status = "ok-local"
        return {"status": status, "postgres": postgres_ok,
                "redis": redis_ok, "db_configured": db.configured,
                "cache_configured": cache.configured, "detail": detail}

    def recover():
        with lock:
            dataset = load_dataset()
            summary, details = recover_with_details(dataset)
            synced = live_sync.persist_recovery(
                db, cache, dataset, details, summary)
            state["last_summary"] = summary
            return {"status": 200, "summary": summary, "sync": synced}

    def summary():
        cached = live_sync.read_cached_summary(cache)
        if cached.get("status") == 200:
            return cached
        if state["last_summary"] is not None:
            return {"status": 200, "summary": state["last_summary"]}
        return cached

    def join_room(room_id, home_shard):
        with lock:
            if state["router"] is None:
                state["router"] = RoomRouter(load_dataset()["shards"])
            result = state["router"].join(room_id, home_shard)
            if result.get("status") == 200:
                db.store_join(room_id, home_shard, result)
                cache.setex("classroom:room:" + str(room_id), 3600,
                            json.dumps(result, sort_keys=True))
                cache.sadd(live_sync.ROOMS_KEY, room_id)
            return result

    def ingest(rows):
        with lock:
            before = len(state["ingestor"].stored)
            result = state["ingestor"].ingest(rows)
            new_rows = state["ingestor"].stored[before:]
            db.store_heartbeat_batch(new_rows, result.get("dlq", []))
            cache.setex("classroom:ingest:latest", 3600, json.dumps(
                {k: result[k] for k in
                 ("accepted", "duplicates", "lag", "stored_total")},
                sort_keys=True))
            return result

    def create_poll(poll_id, options):
        with lock:
            result = state["broker"].create_poll(poll_id, options)
            if result.get("status") in (200, 201):
                state["poll_options"][poll_id] = list(options)
                tally = state["broker"].tally(poll_id)
                db.store_poll(poll_id, options, tally["state"])
                cache.setex("classroom:poll:" + str(poll_id), 3600,
                            json.dumps(tally, sort_keys=True))
            return result

    def vote(poll_id, student_id, choice):
        with lock:
            result = state["broker"].vote(poll_id, student_id, choice)
            if result.get("status") == 200:
                db.store_ballot(poll_id, student_id, choice)
                cache.sadd("classroom:poll:" + str(poll_id) + ":voters",
                           student_id)
            return result

    def close_poll(poll_id):
        with lock:
            result = state["broker"].close_poll(poll_id)
            if result.get("status") == 200:
                options = state["poll_options"].get(poll_id, ["A", "B"])
                db.store_poll(poll_id, options, "CLOSED")
                cache.setex("classroom:poll:" + str(poll_id), 3600,
                            json.dumps(state["broker"].tally(poll_id),
                                       sort_keys=True))
            return result

    def reopen_poll(poll_id):
        with lock:
            return state["broker"].reopen_poll(poll_id)

    def tally(poll_id):
        with lock:
            result = state["broker"].tally(poll_id)
            if "status" not in result:
                result = dict(result, status=200, poll_id=poll_id)
            return result

    def stitch_recording(lecture_id, chapters, ledger):
        with lock:
            result = stitch(lecture_id, chapters, ledger)
            credits = [c for c in result["credits"]
                       if "gap_start_s" in c]
            if credits:
                db.store_credits(credits)
            cache.setex("classroom:recording:" + str(lecture_id), 3600,
                        json.dumps({"gaps": result["gaps"],
                                    "credits": result["credits"]},
                                   sort_keys=True))
            return result

    return {"health": health, "recover": recover, "summary": summary,
            "join_room": join_room, "ingest": ingest,
            "create_poll": create_poll, "vote": vote,
            "close_poll": close_poll, "reopen_poll": reopen_poll,
            "tally": tally, "stitch_recording": stitch_recording}


def serve_api(host=None, port=None):
    """Serve the HTTP API with callbacks from this entry point."""
    host = host or os.environ.get("API_HOST", "0.0.0.0")
    port = int(port or os.environ.get("API_PORT", "8080"))
    return http_api.serve(host, port, build_callbacks())
