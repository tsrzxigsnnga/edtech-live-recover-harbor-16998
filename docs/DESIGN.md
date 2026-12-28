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

## Failure modes covered beyond the seed dataset

1. Unknown shard and fully down fleet return 404 and 503, never 500.
2. Heartbeat duration boundaries 0 and 3600 accepted, 3601, missing
   identity, and non numeric duration quarantined.
3. Unknown poll option returns 422 without consuming the ballot.
4. Overlapping, shuffled, empty, and degenerate chapters stitch safely.
5. A 600 second recording gap earns the 90 second credit cap, not 600.
6. Reingesting 4000 valid heartbeats accepts zero rows.

## Determinism and resource bounds

Seed 716998 fixes rooms, heartbeats, duplicates, invalid rows, poll
clients, recordings, and ledger rows. Dataset SHA-256 is checked twice
in audit/repro_hashes.txt. In process ceilings are 500 ms for 60 joins
and 1000 ms for 4268 heartbeat rows; measured medians are two orders
of magnitude below the ceilings, recorded in audit/perf_report.json.
Compose caps the app at 1.5 GB and 2 vCPU on an internal only network.

## What a shortcut submission loses

Partial fixes, DLQ omission, in place ledger edits, and poll reopening
are each exercised as negative controls and turned away. Twenty six
single invariant mutants are detected by the suite, so weakening any
one bound is visible in grading rather than silently absorbed.
