# Recover the live classroom backend after media shard failover

## Bottleneck profile and measurable targets

A mid lecture failover of media shard-2 left four coupled faults in the
signaling, attendance, quiz, and recording path. Recovery is judged by
behavior bounds, not by matching a reference diff:

1. Routing: all 60 rooms join with HTTP 200. Zero HTTP 500 responses.
   Placement is deterministic for a fixed load snapshot, and 60 joins
   complete in under 0.5 seconds in process.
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
is synthetic and deterministic with seed 716998. No network access is
needed or permitted during solving.

## Fault symptoms in the shipped baseline

1. environment/app/room_router.py follows stale redirect pointers.
   Shard-2 redirects to shard-3 and shard-3 redirects back to shard-2,
   so joins from half the rooms loop and return HTTP 500.
2. environment/app/heartbeat_ingestor.py stores duplicates and corrupt
   packets, so attendance is inflated and lag never reaches zero.
3. environment/app/quiz_poll_broker.py lets failover reopen closed
   polls and accepts repeat ballots, so closed poll results change.
4. environment/app/recording_stitcher.py leaves replay gaps and patches
   attendance_ledger in place, breaking ledger hash audits.

## Your task

Fix the four modules in environment/app/ so every bound above holds.
Keep the public class and function signatures. Do not edit tests.
The schema contract lives in environment/schema.sql: unique heartbeat
keys, unique ballots, a DLQ table, and an append only
attendance_gap_credits table capped at 90 seconds per row.

## Data

environment/seed_live_rooms.py generates the full synthetic dataset.
environment/failover_dump.jsonl holds the 4268 heartbeat rows from the
reconnect storm. Identifiers are synthetic. There is no real student
data, no access keys, and no production endpoint anywhere in the task.

## Grading rubric

rubric.json weights routing 25, ingestion 25, poll monotonicity 20,
stitch and ledger integrity 20, and integration plus reproducibility
10. environment/app/service.py runs one full recovery pass across all
four modules; its summary must report recovered true. Design rationale,
the reference versus alternative architecture split, and failure
modes beyond the seed dataset are in docs/DESIGN.md. Milestone
checkpoints replay step by step: apply checkpoints/m2/patch.diff,
then m3, then m4, running audit/milestone_probe.py after each step
and comparing with the recorded expected state.
