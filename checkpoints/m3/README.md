# Checkpoint M3

Heartbeat DLQ and dedup to lag zero.

Replay: start from the shipped baseline, apply the
checkpoint patches for M2 up to this milestone in order,
then run python3 audit/milestone_probe.py. The measured
state must equal expected_state in checkpoint.json and
every module hash must match module_sha256.

Patch files in this step: environment/app/heartbeat_ingestor.py

Measured state at build time:

- duplicate_vote_status: 200
- end_to_end_recovered: False
- gap_credit_seconds: 7560
- gap_credits: 72
- heartbeats_accepted: 4000
- heartbeats_dlq: 28
- heartbeats_duplicates: 240
- ingest_lag: 0
- late_vote_status: 200
- ledger_hash_unchanged: False
- peak_shard_placement: 24
- poll_state: OPEN
- poll_voters: 18
- reingest_accepted: 0
- reopen_status: 200
- rooms_500: 0
- rooms_503: 0
- rooms_joined: 60
- timelines_contiguous: False
