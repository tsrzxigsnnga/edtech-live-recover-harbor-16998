# Anti cheat audit

Scope: solution patches, solve script, and test isolation for the live
classroom recovery task.

Checks performed by tests/test_anti_cheat.py and audit/verify_all.py:

1. Neither solution patch touches tests/ or names a test file.
2. Neither patch hardcodes the dataset seed, room identifiers, or
   student identifiers, so memorized answers cannot pass.
3. solution/solve.sh applies only solution/reference.patch and never
   reads tests, audit, or checkpoints.
4. The isolated trial copies only environment/ and solution/ into the
   trial tree. Tests, audit, and checkpoints are absent, mirroring a
   solve container with no grader material mounted and no network.
5. Negative controls prove shortcut fixes fail: a router only partial
   fix, accepting corrupt heartbeats instead of DLQ quarantine,
   editing attendance_ledger in place, and reopening a closed poll
   are each rejected by the behavior suite.
6. Mutation testing proves the suite detects single invariant breaks
   across routing, ingestion, poll locking, and stitching.

Residual risk: a solver could still special case the public dataset
shape. The behavior tests use boundary rows, unknown shards, unknown
poll options, overlap merges, and degenerate chapters beyond the seed
dataset, which narrows that gap. Private grader variants can reseed
the generator because every invariant is stated as a bound, not as a
fixed expected table.
