# Live classroom failover recovery (Harbor task)

Original Harbor style task environment for online education fault
diagnosis and recovery, version 3.0.0. A media shard failover left
the signaling, attendance, quiz, and recording path outside its
bounds. The solver repairs the recovery behavior so that 60 rooms
join with zero HTTP 500, 4268 heartbeat rows drain to lag 0 with 28
DLQ rows, 16 poll clients vote exactly once under monotonic close,
and 36 recordings stitch gap free with append only credits capped
at 90 seconds while attendance ledger hashes stay unchanged.

Layout: task.yaml and instruction.md define the task. environment/
holds the baseline backend (30 app modules covering routing,
ingestion, polls, stitching, settings, metrics, audit trails,
health, validation reports, storage rollups, the pg8000 database
gateway, the redis-py cache gateway, the ThreadingHTTPServer front
end, live persistence sync, the service entry point, and the process
main) plus the seeded dataset generator. db/init/ holds the single
PostgreSQL 16.4 init script. fixtures/ holds the 4268 row heartbeat
dump. requirements.lock pins pg8000==1.31.2, redis==5.2.1, their
transitive dependencies, and the test runner. solution/ holds
solve.sh plus reference and alternative patches with genuinely
different mechanisms; solve.sh applies the reference patch by
default, the alternative with ALT=1, and either to an explicit
target directory passed as its first argument. tests/ holds
behavior, platform module, HTTP surface, anti cheat, and live
integration suites with an executable tests/test.sh entry point.
milestones/ and checkpoints/ hold the M1 to M4 dependency graph and
replayable checkpoints, each checkpoint directory carrying an
executable verify.sh probe that cannot swallow a failing exit code.
audit/ holds the verification harness and measured logs.

Verify offline with the locked drivers installed:

    bash audit/verify_all.sh
    python3 audit/validate_rework.py

The offline harness runs the unmodified baseline (must fail), the
reference patch, and the alternative patch in fresh copies, plus
mutation testing, negative controls, milestone replay, compliance
scanning, call graph coverage, and performance bounds. Live
integration tests skip offline and run for real in compose.

Containerized run: docker compose up --build db cache api, then
docker compose run --rm verify. Compose defines db
(postgres:16.4-alpine, pg_isready healthcheck), cache
(redis:7.2-alpine, redis-cli ping healthcheck), api (ThreadingHTTP
Server on port 8080, /health probes SELECT 1 and PING), solve
(starting source mount only), and verify (full suite with
REQUIRE_LIVE_INFRA=1, gated on db, cache, and api health), all on
one internal bridge network. The Dockerfile installs
requirements.lock and packages only requirements.lock, environment/,
db/init/, fixtures/, and instruction.md. After applying a solution
patch on the host, rebuild api before running verify so the HTTP
service runs the patched code.

License: MIT, with an explicit AI training and evaluation grant in
LICENSE_AND_PROVENANCE.md. The machine readable dependency
inventory is spdx_inventory.json; every declared dependency is
permissive with zero copyleft.
