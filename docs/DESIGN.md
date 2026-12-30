# Coupling analysis and failure mode design

## Why the four faults must be graded together

Routing recovery changes shard load, and load decides the next placement,
so a router that ignores load increments passes a single join test and
fails the 60 room balance bound. Ingestion dedup decides attendance
totals, and stitch credits repair attendance for recording gaps, so a
stitcher that edits the ledger can mask an ingestion error while
breaking hash audits. Poll closing freezes a result set that failover
disturbed, so reopen allowance invalidates every earlier ballot check.
The end to end service summary in environment/app/service.py exists to
make these interactions observable in one auditable record.

## Reference and alternative architectures

The two verified implementations share no mechanism, only the
behavior contract, so the suite grades invariants rather than one
blessed diff:

1. Routing: reference walks redirect pointers with a visited set and
   places on the least loaded healthy shard. Alternative never
   follows pointers; it hands out round robin leases from a ring of
   healthy shards sorted by load at construction. Both replay a
   retried join from a placement ledger under a lock, and a failed
   join consumes neither load nor a lease.
2. Ingestion: reference validates and dedups incrementally into
   staged lists. Alternative stable sorts the batch by identity key,
   evaluates a validation rule table, and accumulates staging dicts.
   Both materialize the stream first and commit at one point, so a
   mid stream failure rolls back stored rows, dedup keys, and DLQ
   rows together, and a replayed batch counts as duplicates with no
   second DLQ entry.
3. Polls: reference keeps a ballots dict and a state field.
   Alternative appends ballots to a list with a voter index and
   freezes a frozenset snapshot plus version stamp at close. Both
   serialize voters against close under a lock, replay the identical
   ballot as a no op, and reject changed or post close ballots.
4. Stitch: reference sorts and merges chapter intervals, then emits
   gaps. Alternative sweeps one cursor across boundaries emitting
   chapter and gap spans alternately with tuple credit accumulation.
   Both are pure functions: inputs are never mutated, malformed
   bounds raise ValueError before output, and replay is identical.

## Failure modes covered beyond the seed dataset

1. Unknown shard and fully down fleet return 404 and 503, never 500.
2. Heartbeat duration boundaries 0 and 3600 accepted, 3601, missing
   identity, and non numeric duration quarantined.
3. Unknown poll option returns 422 without consuming the ballot.
4. Overlapping, shuffled, empty, and degenerate chapters stitch safely.
5. A 600 second recording gap earns the 90 second credit cap, not 600.
6. Reingesting 4000 valid heartbeats accepts zero rows, and
   replaying the full 4268 row storm adds no second DLQ entry.
7. Sixty concurrent joins and 64 concurrent ballots keep placement
   balance, load accounting, and tally consistency; a close racing
   32 voters freezes exactly the accepted ballots.
8. A heartbeat stream that raises midway commits nothing; the
   corrected retry then commits exactly once.
9. Gap boundaries of 1, 90, and 91 seconds credit 1, 90, and 90;
   adjacent chapters credit nothing; invalid chapters roll back.

## Determinism and resource bounds

Seed 716998 fixes rooms, heartbeats, duplicates, invalid rows, poll
clients, recordings, and ledger rows. Dataset SHA-256 is checked twice
in audit/repro_hashes.txt. In process ceilings are 500 ms for 60 joins
and 1000 ms for 4268 heartbeat rows; measured medians are two orders
of magnitude below the ceilings, recorded in audit/perf_report.json.
Compose caps the api at 1.5 GB and 2 vCPU on an internal bridge network.

## What a shortcut submission loses

Seven shortcut shapes are exercised as negative controls and turned
away: router only partial fix, DLQ omission, in place ledger edit,
poll reopening, uncapped gap credit, duplicate ballot overwrite, and
a retried join double counting room load. Forty single invariant
mutants, spanning placement, dedup, quarantine, ballot monotonicity,
credit caps, idempotent retry, atomic rollback, and boundary
validation, must all be detected by the suite, so weakening any one
bound is visible in grading rather than silently absorbed.

## Supporting platform modules

The baseline backend carries the supporting subsystems a production
classroom service needs beside the four recovery modules: settings
with validated bounds, domain errors, clocks and deadlines,
canonical serialization, metrics, a hash chained audit log, lock
striping, idempotency keys, deterministic retry schedules, field
shape reports, shard and poll registries, attendance and quarantine
stores, chapter catalogs, ledger books, health reporting, session
directory, and summary reporting. The service pass wires these into
routing, ingestion, poll, and stitch phases. Both recovery
implementations reuse the supporting modules while keeping their
own placement, intake, ballot, and stitch mechanisms distinct, and
the platform suites in tests/test_platform_modules.py pin the
supporting contracts independently of either implementation.

The solve entry point applies the reference patch by default, the
alternative patch under ALT=1, and either patch to an explicit
target directory, using a small diff applier so it runs in a bare
offline container. Compose runs PostgreSQL 16.4 and Redis 7.2
beside the api service on one internal bridge network with
healthchecks on db, cache, and api. The application writes through
pg8000 and redis-py, locked in requirements.lock, and serves HTTP
through ThreadingHTTPServer with callbacks injected from the service
entry point, so the alternative implementation changes HTTP behavior
exactly as it changes library behavior. The image packages only
requirements.lock, environment/, db/init/, fixtures/, and
instruction.md. The verify service mounts the grader material read
only and runs the full suite with REQUIRE_LIVE_INFRA=1, where the
live integration tests check landed Postgres rows, Redis keys and
TTL, command counter growth, and HTTP round trips with native
drivers, independent of application gateway code.
