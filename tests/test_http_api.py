"""Offline HTTP surface tests over a real TCP socket.

The server runs ThreadingHTTPServer on an ephemeral port with
callbacks injected from the service entry point and no database or
cache configured, so routing, ingestion, poll, stitch, and recovery
behavior are exercised end to end through JSON requests.
"""

import json
import threading
import urllib.error
import urllib.request

from app import http_api, service
from app.cache_gateway import CacheGateway
from app.db_gateway import PostgresGateway


def _call(base, method, path, payload=None):
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        base + path, data=data, method=method,
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(
                response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


def _server():
    callbacks = service.build_callbacks(
        db=PostgresGateway(config=None),
        cache=CacheGateway(config=None))
    server = http_api.build_server("127.0.0.1", 0, callbacks)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, "http://127.0.0.1:%d" % server.server_address[1]


def test_http_health_and_business_flow():
    server, thread, base = _server()
    try:
        status, health = _call(base, "GET", "/health")
        assert status == 200
        assert health["status"] == "ok-local"
        assert health["db_configured"] is False

        status, join = _call(base, "POST", "/rooms/join",
                             {"room_id": "room-http",
                              "home_shard": "shard-2"})
        assert status == 200, join
        assert join["shard"] == "shard-4"

        rows = [
            {"session_id": "s", "student_id": "a", "interval_idx": 0,
             "duration_s": 30},
            {"session_id": "s", "student_id": "a", "interval_idx": 0,
             "duration_s": 30},
            {"session_id": "s", "student_id": "b", "interval_idx": 0,
             "duration_s": -1},
        ]
        status, ingest = _call(base, "POST", "/heartbeats",
                               {"rows": rows})
        assert status == 200
        assert ingest["accepted"] == 1
        assert ingest["duplicates"] == 1
        assert len(ingest["dlq"]) == 1
        assert ingest["lag"] == 0

        status, _created = _call(base, "POST", "/polls",
                                 {"poll_id": "poll-http",
                                  "options": ["A", "B"]})
        assert status == 201
        status, _vote = _call(base, "POST", "/polls/poll-http/vote",
                              {"student_id": "a", "choice": "A"})
        assert status == 200
        status, duplicate = _call(base, "POST", "/polls/poll-http/vote",
                                  {"student_id": "a", "choice": "B"})
        assert status == 409
        status, _closed = _call(base, "POST", "/polls/poll-http/close",
                                {})
        assert status == 200
        status, reopen = _call(base, "POST", "/polls/poll-http/reopen",
                               {})
        assert status == 409
        status, tally = _call(base, "GET", "/polls/poll-http")
        assert status == 200
        assert tally["state"] == "CLOSED"
        assert tally["voters"] == 1

        status, stitched = _call(base, "POST", "/recordings/stitch", {
            "lecture_id": "lec-http",
            "chapters": [{"start_s": 0, "end_s": 600},
                         {"start_s": 1200, "end_s": 1800}],
            "ledger": []})
        assert status == 200
        assert stitched["credits"][0]["credit_s"] == 90
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_http_recover_endpoint_reports_recovered_summary():
    server, thread, base = _server()
    try:
        status, payload = _call(base, "POST", "/recover", {})
        assert status == 200, payload
        assert payload["summary"]["recovered"] is True
        status, cached = _call(base, "GET", "/summary")
        assert status == 200
        assert cached["summary"]["rooms_joined"] == 60
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
