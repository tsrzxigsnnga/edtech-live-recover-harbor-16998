# Recover the live classroom backend after media shard failover

## Bottleneck profile and measurable targets

A mid lecture failover of media shard-2 left the signaling,
attendance, quiz, and recording path in a state that must be brought
back inside measurable bounds. Recovery is judged by behavior, not by
matching a reference diff:

1. Routing: all 60 rooms join with HTTP 200. Zero HTTP 500 responses.
   Placement is deterministic for a fixed load snapshot, balanced so
   no shard takes more than 28 of the 60 rooms, and 60 joins complete
   in under 0.5 seconds in process.
2. Attendance ingestion: a 4268 row reconnect storm (4000 valid rows,
   240 duplicates, 28 corrupt negative duration packets) drains to
   lag exactly 0 in under 1 second in process. Corrupt rows land in
   the DLQ with a reason. Valid rows are stored once per
   (session_id, student_id, interval_idx).
3. Quiz polls: 16 clients vote once each. Poll state moves OPEN to
   CLOSED monotonically, reopening returns 409, duplicate ballots and
   post close ballots return 409, and the first ballot wins.
4. Recording stitch: 36 split lectures replay as contiguous timelines
   with explicit gap segments. Attendance repair is append only gap
   credits capped at 90 seconds per gap. The attendance_ledger rows
   are never mutated, so their SHA-256 hash is unchanged.
5. Concurrency, retry, and rollback: concurrent joins, heartbeat
   batches, and ballots must keep every bound above. Retrying a join,
   a committed heartbeat batch, the identical ballot, a poll create
   with identical options, or a poll close is an idempotent no op.
   A heartbeat stream that fails midway commits nothing, a rejected
   poll create or ballot records nothing, a failed join consumes no
   load, and a malformed recording chapter raises ValueError with
   both inputs left intact for a corrected retry.

Memory cap for the containerized run is 1.5 GB and 2 vCPU. The dataset
is synthetic and deterministic with seed 716998.

## Runtime contract

The backend is a real service, not an in-process sketch:

1. PostgreSQL 16.4 holds the schema in db/init/001_schema.sql, the
   single database init script. The application connects with the
   pg8000 DB-API driver (pg8000==1.31.2 in requirements.lock) whenever
   PGHOST is set, executes parameterized SQL in transactions, and
   closes every cursor and connection in a finally block.
2. Redis 7.2 holds recovery summary, room placement, poll tally, and
   counter keys. The application connects with redis-py
   (redis==5.2.1 in requirements.lock) whenever REDIS_HOST is set and
   runs ping, setex, get, delete, and sadd over TCP. A small memory
   store exists only for offline unit runs with no REDIS_HOST set.
3. The HTTP API listens on a TCP port through ThreadingHTTPServer.
   GET /health runs a real SELECT 1 against Postgres and a real PING
   against Redis when those hosts are configured. POST /recover runs
   one full recovery pass and persists rows and cache keys.
   POST /rooms/join, POST /heartbeats, POST /polls,
   POST /polls/{poll_id}/vote, POST /polls/{poll_id}/close,
   POST /polls/{poll_id}/reopen, GET /polls/{poll_id},
   POST /recordings/stitch, and GET /summary expose the same recovery
   objects through JSON. The HTTP layer receives its callbacks from
   the service entry point, so HTTP behavior and library behavior
   cannot drift apart.
4. docker-compose.yml defines five services on one internal bridge
   network: db (postgres:16.4-alpine with a pg_isready healthcheck),
   cache (redis:7.2-alpine with a redis-cli ping healthcheck), api
   (the HTTP service with a /health healthcheck), solve (starting
   source only, for the solver), and verify (the full test suite
   including live integration, gated on db, cache, and api health).

## Your task

Repair the recovery behavior in environment/app/ so every bound above
holds in process, over HTTP, and against live Postgres and Redis.
Keep the public class and function signatures. Supporting platform
modules in the same package may be reused. Do not edit tests. The
schema contract lives in db/init/001_schema.sql: unique heartbeat
keys, unique ballots, a DLQ table, and an append only
attendance_gap_credits table capped at 90 seconds per row.

## Data

environment/seed_live_rooms.py generates the full synthetic dataset.
fixtures/failover_dump.jsonl holds the 4268 heartbeat rows from the
reconnect storm. Identifiers are synthetic. There is no real student
data, no access keys, and no production endpoint anywhere in the task.

## Grading rubric

rubric.json weights routing 25, ingestion 25, poll monotonicity 20,
stitch and ledger integrity 20, and integration plus reproducibility
10. environment/app/service.py runs one full recovery pass across all
four subsystems; its summary must report recovered true. The live
suite in tests/test_live_integration.py independently checks landed
Postgres rows, Redis keys and TTL, command counter growth, and HTTP
round trips when REQUIRE_LIVE_INFRA=1. Milestone checkpoints replay
step by step: apply checkpoints/m2/patch.diff, then m3, then m4,
running audit/milestone_probe.py after each step and comparing with
the recorded expected state.
