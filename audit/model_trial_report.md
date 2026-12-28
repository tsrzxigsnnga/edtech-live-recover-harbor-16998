# Isolated trial report

Trial tree contained only environment/ and solution/.
Tests, audit, and checkpoints were not copied or mounted.
Network was not used. Token count is zero because this is a
deterministic local trial of the solve path, not a model run.
Result: PASS

Steps in order, each a real subprocess run with measured
duration recorded in audit/model_trial_log.jsonl:

- isolation_check: ok (0.1 ms) trial tree entries: environment, solution
- baseline_symptom_probe: ok (49.0 ms) baseline symptoms rooms_500=30 lag=268 dlq=0
- apply_solve_sh: ok (25.8 ms) exit 0
- routing_concurrent_probe: ok (81.4 ms) routing concurrent joins=60 ok=60 retry_no_extra_load
- heartbeat_retry_rollback_probe: ok (119.5 ms) heartbeat accepted=4000 dlq=28 lag=0 replay_noop rollback_ok
- poll_concurrent_close_probe: ok (57.3 ms) poll close race voters=16 tally_consistent reopen=409
- stitch_ledger_probe: ok (51.6 ms) stitch recordings=36 credits=72 ledger_hash_unchanged
- end_to_end_probe: ok (63.5 ms) end to end recovered rooms=60 credits=72 credit_s=6480
