"""TCP HTTP front end built on ThreadingHTTPServer.

The handler never imports recovery modules directly. The service
entry point injects callbacks at server construction time, and each
request dispatches through those callbacks, so the HTTP surface
always exercises the same in-process recovery objects as the library
entry point.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse


def _json_bytes(payload):
    return json.dumps(payload, sort_keys=True).encode("utf-8")


def make_handler(callbacks):
    """Build a request handler class bound to injected callbacks."""

    class ClassroomHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "ClassroomRecovery/3.0"

        def log_message(self, fmt, *args):
            pass

        def _send(self, status, payload):
            body = _json_bytes(payload)
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))

        def _dispatch(self, method):
            path = urlparse(self.path).path.rstrip("/") or "/"
            parts = [part for part in path.split("/") if part]
            try:
                body = self._body() if method == "POST" else {}
                if method == "GET" and path == "/health":
                    result = callbacks["health"]()
                    status = 200 if result.get("status") in (
                        "ok", "ok-local") else 503
                    self._send(status, result)
                elif method == "GET" and path == "/summary":
                    self._send(200, callbacks["summary"]())
                elif method == "POST" and path == "/recover":
                    result = callbacks["recover"]()
                    self._send(200, result)
                elif method == "POST" and path == "/rooms/join":
                    result = callbacks["join_room"](
                        body.get("room_id"), body.get("home_shard"))
                    self._send(int(result.get("status", 200)), result)
                elif method == "POST" and path == "/heartbeats":
                    result = callbacks["ingest"](body.get("rows", []))
                    self._send(200, result)
                elif method == "POST" and path == "/polls":
                    result = callbacks["create_poll"](
                        body.get("poll_id"), body.get("options", []))
                    self._send(int(result.get("status", 201)), result)
                elif (method == "POST" and len(parts) == 3
                        and parts[0] == "polls" and parts[2] == "vote"):
                    result = callbacks["vote"](
                        parts[1], body.get("student_id"),
                        body.get("choice"))
                    self._send(int(result.get("status", 200)), result)
                elif (method == "POST" and len(parts) == 3
                        and parts[0] == "polls"
                        and parts[2] in ("close", "reopen")):
                    result = callbacks[parts[2] + "_poll"](parts[1])
                    self._send(int(result.get("status", 200)), result)
                elif (method == "GET" and len(parts) == 2
                        and parts[0] == "polls"):
                    result = callbacks["tally"](parts[1])
                    self._send(int(result.get("status", 200)), result)
                elif method == "POST" and path == "/recordings/stitch":
                    result = callbacks["stitch_recording"](
                        body.get("lecture_id"), body.get("chapters", []),
                        body.get("ledger", []))
                    self._send(200, result)
                else:
                    self._send(404, {"status": 404, "error": "not_found",
                                     "path": path})
            except ValueError as exc:
                self._send(422, {"status": 422, "error": str(exc)})
            except Exception as exc:  # surfaced, never hidden
                self._send(500, {"status": 500,
                                 "error": type(exc).__name__,
                                 "detail": str(exc)[:300]})

        def do_GET(self):
            self._dispatch("GET")

        def do_POST(self):
            self._dispatch("POST")

    return ClassroomHandler


def build_server(host, port, callbacks):
    """Create a ThreadingHTTPServer bound to host and port."""
    server = ThreadingHTTPServer((host, int(port)),
                                 make_handler(callbacks))
    server.daemon_threads = True
    return server


def serve(host, port, callbacks):
    server = build_server(host, port, callbacks)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        server.server_close()
    return 0
