"""PostgreSQL access through the pg8000 DB-API driver.

When PGHOST is present every operation opens a real TCP connection
with pg8000.dbapi, executes parameterized SQL inside a transaction,
and closes cursor and connection in a finally block. When PGHOST is
absent the gateway reports itself unconfigured and performs no
storage, which keeps offline unit runs honest about what they cover.
"""

import json
import os

try:
    import pg8000.dbapi
except ImportError:  # pragma: no cover - driver ships in the image
    pg8000 = None


def pg_config_from_env(env=None):
    """Return connection settings, or None when PGHOST is unset."""
    env = os.environ if env is None else env
    host = env.get("PGHOST")
    if not host:
        return None
    return {
        "host": host,
        "port": int(env.get("PGPORT", "5432")),
        "database": env.get("PGDATABASE", "classroom"),
        "user": env.get("PGUSER", "classroom"),
        "password": env.get("PGPASSWORD", "classroom"),
    }


_FROM_ENV = object()


class PostgresGateway:
    """Transactional writes and reads against the classroom schema.

    No argument reads PGHOST from the environment. An explicit
    config=None means unconfigured, even when PGHOST is present, so
    offline probes stay offline inside a live deployment.
    """

    def __init__(self, config=_FROM_ENV):
        self.config = pg_config_from_env() if config is _FROM_ENV else config

    @property
    def configured(self):
        return self.config is not None

    def _connect(self):
        if pg8000 is None:
            raise RuntimeError("pg8000 driver is not installed")
        return pg8000.dbapi.connect(
            host=self.config["host"], port=self.config["port"],
            database=self.config["database"], user=self.config["user"],
            password=self.config["password"])

    def ping(self):
        """Run SELECT 1 over a real connection when configured."""
        if not self.configured:
            return False
        conn = self._connect()
        try:
            cursor = conn.cursor()
            try:
                cursor.execute("SELECT 1")
                row = cursor.fetchone()
                return bool(row and row[0] == 1)
            finally:
                cursor.close()
        finally:
            conn.close()

    def _transact(self, work):
        conn = self._connect()
        try:
            cursor = conn.cursor()
            try:
                result = work(cursor)
                conn.commit()
                return result
            except Exception:
                conn.rollback()
                raise
            finally:
                cursor.close()
        finally:
            conn.close()

    def _query(self, sql, params=()):
        conn = self._connect()
        try:
            cursor = conn.cursor()
            try:
                cursor.execute(sql, params)
                return cursor.fetchall()
            finally:
                cursor.close()
        finally:
            conn.close()

    def upsert_shards(self, shards):
        if not self.configured:
            return {"configured": False, "shards": 0}
        def work(cursor):
            for name in sorted(shards):
                cfg = shards[name]
                cursor.execute(
                    "INSERT INTO media_shards"
                    " (shard_id, healthy, load_rooms, redirect_to)"
                    " VALUES (%s, %s, %s, NULL)"
                    " ON CONFLICT (shard_id) DO UPDATE SET"
                    " healthy = EXCLUDED.healthy,"
                    " load_rooms = EXCLUDED.load_rooms",
                    (name, bool(cfg.get("healthy")),
                     int(cfg.get("load", 0))))
            for name in sorted(shards):
                redirect = shards[name].get("redirect")
                cursor.execute(
                    "UPDATE media_shards SET redirect_to = %s"
                    " WHERE shard_id = %s", (redirect, name))
            return {"configured": True, "shards": len(shards)}
        return self._transact(work)

    def store_recovery(self, dataset, joins, stored_rows, dlq_rows,
                       poll_id, poll_options, poll_state, ballots,
                       credits, summary):
        """Persist one recovery pass in a single transaction."""
        if not self.configured:
            return {"configured": False}
        homes = {room["room_id"]: room["home_shard"]
                 for room in dataset["rooms"]}

        def work(cursor):
            for name in sorted(dataset["shards"]):
                cfg = dataset["shards"][name]
                cursor.execute(
                    "INSERT INTO media_shards"
                    " (shard_id, healthy, load_rooms, redirect_to)"
                    " VALUES (%s, %s, %s, NULL)"
                    " ON CONFLICT (shard_id) DO UPDATE SET"
                    " healthy = EXCLUDED.healthy,"
                    " load_rooms = EXCLUDED.load_rooms",
                    (name, bool(cfg.get("healthy")),
                     int(cfg.get("load", 0))))
            for name in sorted(dataset["shards"]):
                cursor.execute(
                    "UPDATE media_shards SET redirect_to = %s"
                    " WHERE shard_id = %s",
                    (dataset["shards"][name].get("redirect"), name))
            for join in joins:
                cursor.execute(
                    "INSERT INTO live_rooms"
                    " (room_id, home_shard, placed_shard, join_status,"
                    " joined_at) VALUES (%s, %s, %s, %s, now())"
                    " ON CONFLICT (room_id) DO UPDATE SET"
                    " placed_shard = EXCLUDED.placed_shard,"
                    " join_status = EXCLUDED.join_status,"
                    " joined_at = now()",
                    (join["room_id"], homes[join["room_id"]],
                     join.get("shard"), int(join["status"])))
            self._insert_heartbeats(cursor, stored_rows)
            self._insert_dlq(cursor, dlq_rows)
            cursor.execute(
                "INSERT INTO quiz_polls (poll_id, state, options)"
                " VALUES (%s, %s, %s::jsonb)"
                " ON CONFLICT (poll_id) DO UPDATE SET"
                " state = EXCLUDED.state, options = EXCLUDED.options",
                (poll_id, poll_state, json.dumps(list(poll_options))))
            for student_id, choice in ballots:
                cursor.execute(
                    "INSERT INTO quiz_ballots"
                    " (poll_id, student_id, choice) VALUES (%s, %s, %s)"
                    " ON CONFLICT (poll_id, student_id) DO NOTHING",
                    (poll_id, student_id, choice))
            for row in dataset["ledger"]:
                cursor.execute(
                    "INSERT INTO attendance_ledger"
                    " (lecture_id, student_id, attended_s)"
                    " VALUES (%s, %s, %s)"
                    " ON CONFLICT (lecture_id, student_id) DO NOTHING",
                    (row["lecture_id"], row["student_id"],
                     int(row["attended_s"])))
            for recording in dataset["recordings"]:
                chapters = recording["chapters"]
                media_s = sum(ch["end_s"] - ch["start_s"]
                              for ch in chapters)
                cursor.execute(
                    "INSERT INTO recordings"
                    " (lecture_id, chapter_count, media_s, stitched_at)"
                    " VALUES (%s, %s, %s, now())"
                    " ON CONFLICT (lecture_id) DO UPDATE SET"
                    " chapter_count = EXCLUDED.chapter_count,"
                    " media_s = EXCLUDED.media_s, stitched_at = now()",
                    (recording["lecture_id"], len(chapters), media_s))
                for idx, chapter in enumerate(chapters):
                    cursor.execute(
                        "INSERT INTO recording_chapters"
                        " (lecture_id, chapter_idx, start_s, end_s)"
                        " VALUES (%s, %s, %s, %s)"
                        " ON CONFLICT (lecture_id, chapter_idx)"
                        " DO UPDATE SET start_s = EXCLUDED.start_s,"
                        " end_s = EXCLUDED.end_s",
                        (recording["lecture_id"], idx,
                         int(chapter["start_s"]), int(chapter["end_s"])))
            self._insert_credits(cursor, credits)
            cursor.execute(
                "INSERT INTO recovery_runs (run_id, recovered, summary)"
                " VALUES (%s, %s, %s::jsonb)"
                " ON CONFLICT (run_id) DO UPDATE SET"
                " recovered = EXCLUDED.recovered,"
                " summary = EXCLUDED.summary, created_at = now()",
                ("latest", bool(summary.get("recovered")),
                 json.dumps(summary, sort_keys=True)))
            return {"configured": True, "rooms": len(joins),
                    "heartbeats": len(stored_rows),
                    "dlq": len(dlq_rows), "credits": len(credits)}
        return self._transact(work)

    @staticmethod
    def _insert_heartbeats(cursor, rows):
        for row in rows:
            cursor.execute(
                "INSERT INTO attendance_heartbeats"
                " (session_id, student_id, interval_idx, duration_s)"
                " VALUES (%s, %s, %s, %s)"
                " ON CONFLICT (session_id, student_id, interval_idx)"
                " DO NOTHING",
                (row["session_id"], row["student_id"],
                 int(row["interval_idx"]), int(row["duration_s"])))

    @staticmethod
    def _insert_dlq(cursor, rows):
        for row in rows:
            payload = row.get("event", row)
            reason = row.get("reason", "quarantined")
            dedup = json.dumps(payload, sort_keys=True) + "|" + reason
            cursor.execute(
                "INSERT INTO heartbeat_dlq (payload, reason, dedup_key)"
                " VALUES (%s::jsonb, %s, %s)"
                " ON CONFLICT (dedup_key) DO NOTHING",
                (json.dumps(payload, sort_keys=True), reason, dedup))

    @staticmethod
    def _insert_credits(cursor, credits):
        for credit in credits:
            cursor.execute(
                "INSERT INTO attendance_gap_credits"
                " (lecture_id, credit_s, gap_start_s, gap_end_s)"
                " VALUES (%s, %s, %s, %s)"
                " ON CONFLICT (lecture_id, gap_start_s, gap_end_s)"
                " DO NOTHING",
                (credit["lecture_id"], int(credit["credit_s"]),
                 int(credit["gap_start_s"]), int(credit["gap_end_s"])))

    def store_join(self, room_id, home_shard, result):
        if not self.configured:
            return {"configured": False}
        def work(cursor):
            cursor.execute(
                "INSERT INTO media_shards"
                " (shard_id, healthy, load_rooms) VALUES (%s, TRUE, 0)"
                " ON CONFLICT (shard_id) DO NOTHING", (home_shard,))
            if result.get("shard"):
                cursor.execute(
                    "INSERT INTO media_shards"
                    " (shard_id, healthy, load_rooms) VALUES (%s, TRUE, 0)"
                    " ON CONFLICT (shard_id) DO NOTHING",
                    (result["shard"],))
            cursor.execute(
                "INSERT INTO live_rooms"
                " (room_id, home_shard, placed_shard, join_status,"
                " joined_at) VALUES (%s, %s, %s, %s, now())"
                " ON CONFLICT (room_id) DO UPDATE SET"
                " placed_shard = EXCLUDED.placed_shard,"
                " join_status = EXCLUDED.join_status, joined_at = now()",
                (room_id, home_shard, result.get("shard"),
                 int(result["status"])))
            return {"configured": True}
        return self._transact(work)

    def store_heartbeat_batch(self, stored_rows, dlq_rows):
        if not self.configured:
            return {"configured": False}
        def work(cursor):
            self._insert_heartbeats(cursor, stored_rows)
            self._insert_dlq(cursor, dlq_rows)
            return {"configured": True, "stored": len(stored_rows),
                    "dlq": len(dlq_rows)}
        return self._transact(work)

    def store_poll(self, poll_id, options, state):
        if not self.configured:
            return {"configured": False}
        def work(cursor):
            cursor.execute(
                "INSERT INTO quiz_polls (poll_id, state, options)"
                " VALUES (%s, %s, %s::jsonb)"
                " ON CONFLICT (poll_id) DO UPDATE SET"
                " state = EXCLUDED.state, options = EXCLUDED.options",
                (poll_id, state, json.dumps(list(options))))
            return {"configured": True}
        return self._transact(work)

    def store_ballot(self, poll_id, student_id, choice):
        if not self.configured:
            return {"configured": False}
        def work(cursor):
            cursor.execute(
                "INSERT INTO quiz_ballots (poll_id, student_id, choice)"
                " VALUES (%s, %s, %s)"
                " ON CONFLICT (poll_id, student_id) DO NOTHING",
                (poll_id, student_id, choice))
            return {"configured": True}
        return self._transact(work)

    def store_credits(self, credits):
        if not self.configured:
            return {"configured": False}
        def work(cursor):
            for credit in credits:
                cursor.execute(
                    "INSERT INTO recordings (lecture_id, chapter_count,"
                    " media_s, stitched_at) VALUES (%s, 0, 0, now())"
                    " ON CONFLICT (lecture_id) DO NOTHING",
                    (credit["lecture_id"],))
            self._insert_credits(cursor, credits)
            return {"configured": True, "credits": len(credits)}
        return self._transact(work)

    def counts(self):
        """Row counts for the tables the recovery pass maintains."""
        if not self.configured:
            return {"configured": False}
        tables = ("media_shards", "live_rooms", "attendance_heartbeats",
                  "heartbeat_dlq", "quiz_polls", "quiz_ballots",
                  "attendance_ledger", "attendance_gap_credits",
                  "recordings", "recording_chapters", "recovery_runs")
        out = {"configured": True}
        for table in tables:
            rows = self._query("SELECT count(*) FROM " + table)
            out[table] = int(rows[0][0])
        return out

    def table_columns(self, table):
        if not self.configured:
            return []
        rows = self._query(
            "SELECT column_name FROM information_schema.columns"
            " WHERE table_schema = 'public' AND table_name = %s"
            " ORDER BY ordinal_position", (table,))
        return [row[0] for row in rows]
