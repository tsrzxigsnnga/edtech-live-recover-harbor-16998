"""Live integration against real Postgres, Redis, and HTTP.

The suite runs when REQUIRE_LIVE_INFRA=1 or PGHOST is present, which
is exactly the compose verify service configuration. It talks to the
database with native pg8000, to the cache with native redis, and to
the api service with urllib over TCP, independent of application
gateway code, so a paper component cannot satisfy it.
"""

import json
import os
import urllib.error
import urllib.request
import uuid

LIVE = os.environ.get("REQUIRE_LIVE_INFRA") == "1" or bool(
    os.environ.get("PGHOST"))


def _skip():
    try:
        import pytest
    except ImportError:
        import unittest
        raise unittest.SkipTest("live infra not configured")
    pytest.skip("live infra not configured")


def _api(method, path, payload=None):
    base = os.environ.get("API_BASE_URL", "http://api:8080")
    data = None
    headers = {"Content-Type": "application/json"}
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        base + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return response.status, json.loads(
                response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _pg():
    import pg8000.dbapi
    return pg8000.dbapi.connect(
        host=os.environ["PGHOST"],
        port=int(os.environ.get("PGPORT", "5432")),
        database=os.environ.get("PGDATABASE", "classroom"),
        user=os.environ.get("PGUSER", "classroom"),
        password=os.environ.get("PGPASSWORD", "classroom"))


def _scalar(cursor, sql, params=()):
    cursor.execute(sql, params)
    return cursor.fetchone()[0]


def _redis():
    import redis
    return redis.Redis(
        host=os.environ["REDIS_HOST"],
        port=int(os.environ.get("REDIS_PORT", "6379")),
        decode_responses=True, socket_connect_timeout=5,
        socket_timeout=5)


def test_live_recovery_lands_in_postgres_redis_and_http():
    if not LIVE:
        _skip()
    suffix = uuid.uuid4().hex[:8]
    client = _redis()
    try:
        assert client.ping() is True
        commands_before = int(
            client.info("stats")["total_commands_processed"])
    finally:
        client.close()

    status, health = _api("GET", "/health")
    assert status == 200, health
    assert health["postgres"] is True
    assert health["redis"] is True

    status, recovered = _api("POST", "/recover", {})
    assert status == 200, recovered
    summary = recovered["summary"]
    assert summary["recovered"] is True, summary
    assert summary["rooms_joined"] == 60
    assert summary["rooms_500"] == 0
    assert summary["heartbeats_accepted"] == 4000
    assert summary["heartbeats_dlq"] == 28
    assert summary["ingest_lag"] == 0
    assert summary["poll_voters"] == 16
    assert summary["poll_state"] == "CLOSED"
    assert summary["gap_credits"] == 72
    assert summary["ledger_hash_unchanged"] is True

    conn = _pg()
    try:
        cursor = conn.cursor()
        try:
            assert _scalar(cursor, "SELECT 1") == 1
            assert _scalar(
                cursor, "SELECT count(*) FROM live_rooms"
                " WHERE join_status = 200") >= 60
            assert _scalar(
                cursor, "SELECT count(*) FROM attendance_heartbeats"
                " WHERE session_id ~ '^sess-[0-9][0-9]$'") == 4000
            assert _scalar(
                cursor, "SELECT count(*) FROM heartbeat_dlq") >= 28
            assert _scalar(
                cursor, "SELECT count(*) FROM quiz_ballots"
                " WHERE poll_id = 'poll-final'") == 16
            assert _scalar(
                cursor, "SELECT state FROM quiz_polls"
                " WHERE poll_id = 'poll-final'") == "CLOSED"
            assert _scalar(
                cursor, "SELECT count(*) FROM attendance_gap_credits"
                " WHERE lecture_id ~ '^lec-[0-9][0-9]$'") == 72
            assert _scalar(
                cursor, "SELECT max(credit_s)"
                " FROM attendance_gap_credits") <= 90
            assert _scalar(
                cursor, "SELECT count(*) FROM attendance_ledger") >= 36
            cursor.execute(
                "SELECT column_name FROM information_schema.columns"
                " WHERE table_schema = 'public'"
                " AND table_name = 'attendance_heartbeats'")
            columns = {row[0] for row in cursor.fetchall()}
            assert {"session_id", "student_id", "interval_idx",
                    "duration_s"} <= columns
            cursor.execute(
                "SELECT summary FROM recovery_runs"
                " WHERE run_id = 'latest'")
            stored_summary = cursor.fetchone()[0]
            if isinstance(stored_summary, str):
                stored_summary = json.loads(stored_summary)
            assert stored_summary["recovered"] is True
        finally:
            cursor.close()
    finally:
        conn.close()

    client = _redis()
    try:
        raw = client.get("classroom:recovery:summary")
        assert raw is not None
        assert json.loads(raw)["recovered"] is True
        ttl = client.ttl("classroom:recovery:summary")
        assert 0 < ttl <= 3600
        assert client.scard("classroom:rooms:placed") >= 60
        poll_raw = client.get("classroom:poll:poll-final")
        assert json.loads(poll_raw)["state"] == "CLOSED"
        probe_key = "classroom:live-probe:" + suffix
        assert client.setex(probe_key, 60, "ok") is True
        assert client.get(probe_key) == "ok"
        assert 0 < client.ttl(probe_key) <= 60
        assert client.sadd(probe_key + ":set", "member") == 1
        assert client.delete(probe_key) == 1
        commands_after = int(
            client.info("stats")["total_commands_processed"])
        assert commands_after > commands_before
    finally:
        client.close()


def test_live_http_business_endpoints_round_trip():
    if not LIVE:
        _skip()
    suffix = uuid.uuid4().hex[:8]
    room_id = "room-live-" + suffix
    status, join = _api("POST", "/rooms/join",
                        {"room_id": room_id, "home_shard": "shard-2"})
    assert status == 200, join
    assert join["shard"] in ("shard-1", "shard-3", "shard-4")

    session_id = "sess-live-" + suffix
    rows = [
        {"session_id": session_id, "student_id": "a",
         "interval_idx": 0, "duration_s": 30},
        {"session_id": session_id, "student_id": "a",
         "interval_idx": 0, "duration_s": 30},
        {"session_id": session_id, "student_id": "b",
         "interval_idx": 0, "duration_s": -5},
    ]
    status, ingest = _api("POST", "/heartbeats", {"rows": rows})
    assert status == 200, ingest
    assert ingest["accepted"] == 1
    assert ingest["duplicates"] == 1
    assert len(ingest["dlq"]) == 1
    assert ingest["lag"] == 0

    poll_id = "poll-live-" + suffix
    status, created = _api("POST", "/polls",
                           {"poll_id": poll_id, "options": ["A", "B"]})
    assert status == 201, created
    status, vote = _api("POST", "/polls/" + poll_id + "/vote",
                        {"student_id": "a", "choice": "A"})
    assert status == 200, vote
    status, duplicate = _api("POST", "/polls/" + poll_id + "/vote",
                             {"student_id": "a", "choice": "B"})
    assert status == 409, duplicate
    status, closed = _api("POST", "/polls/" + poll_id + "/close", {})
    assert status == 200, closed
    status, reopen = _api("POST", "/polls/" + poll_id + "/reopen", {})
    assert status == 409, reopen
    status, late = _api("POST", "/polls/" + poll_id + "/vote",
                        {"student_id": "late", "choice": "A"})
    assert status == 409, late
    status, tally = _api("GET", "/polls/" + poll_id)
    assert status == 200, tally
    assert tally["state"] == "CLOSED"
    assert tally["voters"] == 1

    lecture_id = "lec-live-" + suffix
    status, stitched = _api("POST", "/recordings/stitch", {
        "lecture_id": lecture_id,
        "chapters": [{"start_s": 0, "end_s": 600},
                     {"start_s": 1200, "end_s": 1800}],
        "ledger": []})
    assert status == 200, stitched
    assert stitched["credits"][0]["credit_s"] == 90
    timeline = stitched["timeline"]
    for prev, nxt in zip(timeline, timeline[1:]):
        assert prev["end_s"] == nxt["start_s"]

    conn = _pg()
    try:
        cursor = conn.cursor()
        try:
            assert _scalar(
                cursor, "SELECT count(*) FROM live_rooms"
                " WHERE room_id = %s", (room_id,)) == 1
            assert _scalar(
                cursor, "SELECT count(*) FROM attendance_heartbeats"
                " WHERE session_id = %s", (session_id,)) == 1
            assert _scalar(
                cursor, "SELECT count(*) FROM quiz_ballots"
                " WHERE poll_id = %s", (poll_id,)) == 1
            assert _scalar(
                cursor, "SELECT credit_s FROM attendance_gap_credits"
                " WHERE lecture_id = %s", (lecture_id,)) == 90
        finally:
            cursor.close()
    finally:
        conn.close()

    client = _redis()
    try:
        assert client.get("classroom:room:" + room_id) is not None
        assert client.sismember("classroom:rooms:placed", room_id)
        assert client.sismember(
            "classroom:poll:" + poll_id + ":voters", "a")
    finally:
        client.close()
