# Anti cheat audit

Scope: solution patches, solve script, and test isolation for the live
classroom recovery task.

Checks performed by tests/test_anti_cheat.py and audit/verify_all.py:

1. Neither solution patch touches tests/ or names a test file.
2. Neither patch hardcodes the dataset seed, room identifiers, or
   student identifiers, so memorized answers cannot pass.
3. solution/solve.sh applies only the selected solution patch and
   never reads grader material. The compose solve service mounts
   only the starting source tree.
4. No model trial script or zero token trial log ships in the
   repository. Blind model evaluation is run by the host against a
   hidden answer directory, and its measured trace is written back
   by the host, never fabricated here.
5. Seven negative controls prove shortcut fixes fail: a router only
   partial fix, accepting corrupt heartbeats instead of DLQ
   quarantine, editing attendance_ledger in place, reopening a
   closed poll, uncapping gap credits, overwriting a first ballot,
   and double counting a retried room join are each rejected.
6. Mutation testing proves the suite detects 40 single invariant
   breaks across routing, ingestion, poll locking, stitching,
   idempotent retry, atomic rollback, and boundary validation.
7. Checkpoint patches for M2 to M4 touch only environment/app/ and
   replay step by step against measured probe state, so milestone
   evidence cannot be relabeled after the fact.

Residual risk: a solver could still special case the public dataset
shape. The behavior tests use boundary rows, unknown shards, unknown
poll options, overlap merges, degenerate chapters, concurrent races,
retry replays, stream failure rollback, and fault injection beyond
the seed dataset, which narrows that gap. Private grader variants can reseed
the generator because every invariant is stated as a bound, not as a
fixed expected table.
