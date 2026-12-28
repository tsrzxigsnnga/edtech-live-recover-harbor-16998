# Checkpoint M4

Monotonic poll lock plus stitch and gap credits.

Replay: start from the shipped baseline, apply the
checkpoint patches for M2 up to this milestone in order,
then run python3 audit/milestone_probe.py. The measured
state must equal expected_state in checkpoint.json and
every module hash must match module_sha256.

Patch files in this step: environment/app/quiz_poll_broker.py, environment/app/recording_stitcher.py

Measured state at build time:

- duplicate_vote_status: 409
- end_to_end_recovered: True
- gap_credit_seconds: 6480
- gap_credits: 72
- heartbeats_accepted: 4000
- heartbeats_dlq: 28
- heartbeats_duplicates: 240
- ingest_lag: 0
- late_vote_status: 409
- ledger_hash_unchanged: True
- peak_shard_placement: 24
- poll_state: CLOSED
- poll_voters: 16
- reingest_accepted: 0
- reopen_status: 409
- rooms_500: 0
- rooms_503: 0
- rooms_joined: 60
- timelines_contiguous: True
