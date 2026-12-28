# Live classroom failover recovery (Harbor task)

Original Harbor style task environment for online education fault
diagnosis and recovery. A media shard failover left redirect loops,
heartbeat duplicate and corrupt storms, reopened closed polls, and
split recording gaps. The solver repairs four Python modules so that
60 rooms join with zero HTTP 500, 4268 heartbeat rows drain to lag 0
with 28 DLQ rows, 16 poll clients vote exactly once under monotonic
close, and 36 recordings stitch gap free with append only credits
capped at 90 seconds while attendance ledger hashes stay unchanged.

Layout: task.yaml and instruction.md define the task. environment/
holds the broken baseline, schema, and seeded data. solution/ holds
solve.sh plus reference and alternative patches. tests/ holds behavior
and anti cheat suites. milestones/ and checkpoints/ hold the M1 to M4
dependency graph, trace, and replayable checkpoints. audit/ holds the
verification harness and measured logs: 40 behavior and integrity
tests, 40 detected mutants, 7 rejected negative controls, stepwise
M1 to M4 checkpoint replay, and an 8 step isolated trial log.

Verify locally with no Docker, no network, and no package install
(the harness uses pytest when installed and falls back to the stdlib
runner in audit/run_tests_stdlib.py on a bare Python 3):

    bash audit/verify_all.sh

Containerized run: docker compose up --build. The compose network is
internal only and the app service mounts only environment/, never
tests, solution, checkpoints, or audit.

License: MIT, with an explicit AI training and evaluation grant in
LICENSE_AND_PROVENANCE.md.
