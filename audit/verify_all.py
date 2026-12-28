"""End to end verification. Runs every check for real and writes logs.

Local mode needs no Docker and no package install: each scenario runs
in a fresh temp copy of the repo with the current Python interpreter,
using pytest when installed and the stdlib runner in
audit/run_tests_stdlib.py otherwise. Container mode is the
same script inside the image defined by Dockerfile and
docker-compose.yml. Timings in the logs are measured, never estimated.
"""

import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy, run_pytest

AUDIT = ROOT / "audit"


def write_log(name, lines):
    (AUDIT / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def scenario(name, patch_rel, expect_pass):
    tmp, work = fresh_copy()
    try:
        if patch_rel:
            proc = apply_patch(work, patch_rel)
            assert proc.returncode == 0, proc.stderr
        proc, elapsed = run_pytest(work)
        passed = proc.returncode == 0
        lines = ["scenario: " + name,
                 "patch: " + (patch_rel or "none (nop baseline)"),
                 "pytest_exit: %d" % proc.returncode,
                 "elapsed_s: %.3f" % elapsed,
                 "expected: " + ("pass" if expect_pass else "fail"),
                 "result: " + ("PASS" if passed == expect_pass else "FAIL"),
                 "--- test runner tail ---",
                 "\n".join((proc.stdout + proc.stderr).strip()
                           .splitlines()[-5:])]
        write_log(name + "_result.txt", lines)
        print("\n".join(lines[:6]))
        return passed == expect_pass, elapsed
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_script(rel, log_name):
    start = time.perf_counter()
    proc = subprocess.run([sys.executable, rel], cwd=ROOT,
                          capture_output=True, text=True)
    elapsed = time.perf_counter() - start
    write_log(log_name, ["script: " + rel, "exit: %d" % proc.returncode,
                         "elapsed_s: %.3f" % elapsed, "--- stdout ---",
                         proc.stdout.strip(), "--- stderr tail ---",
                         "\n".join(proc.stderr.strip().splitlines()[-5:])])
    print(rel, "exit", proc.returncode, "elapsed_s %.3f" % elapsed)
    return proc.returncode == 0


def model_trial():
    """Isolated trial: only environment and solution are copied.

    Tests, audit, and checkpoints are absent from the trial tree, which
    mirrors a Harbor solve container with no grader material mounted.
    The trial records the baseline symptoms first, applies solve.sh,
    then probes routing, ingestion, poll, stitch, and the end to end
    summary, including concurrent and retry behavior. Every step is
    a real subprocess run with measured duration in the JSONL log.
    """
    import tempfile
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="trial16998_"))
    work = tmp / "trial"
    work.mkdir()
    shutil.copytree(ROOT / "environment", work / "environment")
    shutil.copytree(ROOT / "solution", work / "solution")
    events = []

    def log(step, started, ok, detail):
        events.append({"step": step,
                       "ts": datetime.now(timezone.utc).isoformat(),
                       "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                       "ok": ok, "detail": detail, "tokens": 0,
                       "network": "none", "tests_mounted": False})

    def run_probe(step, code):
        start = time.perf_counter()
        proc = subprocess.run([sys.executable, "-c", code], cwd=work,
                              capture_output=True, text=True)
        detail = (proc.stdout.strip().splitlines() or [""])[-1]
        if proc.returncode != 0:
            detail = proc.stderr.strip()[-300:]
        log(step, start, proc.returncode == 0, detail)
        return proc.returncode == 0

    header = "import sys; sys.path.insert(0, 'environment')\n"
    try:
        start = time.perf_counter()
        present = sorted(entry.name for entry in work.iterdir())
        isolated = present == ["environment", "solution"]
        log("isolation_check", start, isolated,
            "trial tree entries: " + ", ".join(present))
        run_probe("baseline_symptom_probe", header + (
            "from app.room_router import RoomRouter\n"
            "from app.heartbeat_ingestor import HeartbeatIngestor\n"
            "from seed_live_rooms import generate_dataset\n"
            "data = generate_dataset()\n"
            "router = RoomRouter(data['shards'])\n"
            "codes = [router.join(r['room_id'], r['home_shard'])['status']"
            " for r in data['rooms']]\n"
            "batch = data['heartbeats'] + data['duplicates'] + data['corrupt']\n"
            "out = HeartbeatIngestor().ingest(batch)\n"
            "assert codes.count(500) == 30, codes\n"
            "assert out['lag'] == 268 and out['dlq'] == [], out\n"
            "print('baseline symptoms rooms_500=30 lag=268 dlq=0')\n"
        ))
        start = time.perf_counter()
        proc = subprocess.run(["bash", "solution/solve.sh"], cwd=work,
                              capture_output=True, text=True)
        log("apply_solve_sh", start, proc.returncode == 0,
            "exit %d" % proc.returncode)
        run_probe("routing_concurrent_probe", header + (
            "import threading\n"
            "from concurrent.futures import ThreadPoolExecutor\n"
            "from app.room_router import RoomRouter\n"
            "from seed_live_rooms import generate_dataset\n"
            "data = generate_dataset()\n"
            "router = RoomRouter(data['shards'])\n"
            "before = sum(router.load_snapshot().values())\n"
            "barrier = threading.Barrier(60)\n"
            "def join(room):\n"
            "    barrier.wait(timeout=10)\n"
            "    return router.join(room['room_id'], room['home_shard'])\n"
            "with ThreadPoolExecutor(max_workers=60) as pool:\n"
            "    results = list(pool.map(join, data['rooms']))\n"
            "assert all(r['status'] == 200 for r in results)\n"
            "retry = router.join(data['rooms'][1]['room_id'], 'shard-2')\n"
            "assert retry['status'] == 200\n"
            "after = sum(router.load_snapshot().values())\n"
            "assert after == before + 60, (before, after)\n"
            "print('routing concurrent joins=60 ok=60 retry_no_extra_load')\n"
        ))
        run_probe("heartbeat_retry_rollback_probe", header + (
            "from app.heartbeat_ingestor import HeartbeatIngestor\n"
            "from seed_live_rooms import generate_dataset\n"
            "data = generate_dataset()\n"
            "batch = data['heartbeats'] + data['duplicates'] + data['corrupt']\n"
            "ingestor = HeartbeatIngestor()\n"
            "out = ingestor.ingest(batch)\n"
            "assert out['accepted'] == 4000 and out['duplicates'] == 240\n"
            "assert len(out['dlq']) == 28 and out['lag'] == 0\n"
            "replay = ingestor.ingest(batch)\n"
            "assert replay['accepted'] == 0 and replay['dlq'] == []\n"
            "assert replay['dlq_total'] == 28\n"
            "fresh = HeartbeatIngestor()\n"
            "def broken():\n"
            "    yield from data['heartbeats'][:10]\n"
            "    raise RuntimeError('dropped')\n"
            "try:\n"
            "    fresh.ingest(broken())\n"
            "    raise SystemExit('stream failure must propagate')\n"
            "except RuntimeError:\n"
            "    pass\n"
            "assert fresh.stored == [] and fresh.dlq == []\n"
            "print('heartbeat accepted=4000 dlq=28 lag=0 replay_noop rollback_ok')\n"
        ))
        run_probe("poll_concurrent_close_probe", header + (
            "import threading\n"
            "from concurrent.futures import ThreadPoolExecutor\n"
            "from app.quiz_poll_broker import PollBroker\n"
            "broker = PollBroker()\n"
            "assert broker.create_poll('poll-trial', ['A', 'B'])['status'] == 201\n"
            "for i in range(16):\n"
            "    assert broker.vote('poll-trial', 'seed-%02d' % i, 'AB'[i % 2])['status'] == 200\n"
            "barrier = threading.Barrier(17)\n"
            "def vote(i):\n"
            "    barrier.wait(timeout=10)\n"
            "    return broker.vote('poll-trial', 'voter-%02d' % i, 'AB'[i % 2])\n"
            "def close():\n"
            "    barrier.wait(timeout=10)\n"
            "    return broker.close_poll('poll-trial')\n"
            "with ThreadPoolExecutor(max_workers=17) as pool:\n"
            "    futures = [pool.submit(vote, i) for i in range(16, 32)]\n"
            "    futures.append(pool.submit(close))\n"
            "    results = [f.result() for f in futures]\n"
            "accepted = sum(1 for r in results[:-1] if r['status'] == 200)\n"
            "tally = broker.tally('poll-trial')\n"
            "assert tally['state'] == 'CLOSED' and tally['voters'] == accepted + 16\n"
            "assert broker.reopen_poll('poll-trial')['status'] == 409\n"
            "assert broker.close_poll('poll-trial')['status'] == 200\n"
            "print('poll close race voters=%d tally_consistent reopen=409' % tally['voters'])\n"
        ))
        run_probe("stitch_ledger_probe", header + (
            "import copy\n"
            "from app.recording_stitcher import ledger_hash, stitch\n"
            "from seed_live_rooms import generate_dataset\n"
            "data = generate_dataset()\n"
            "ledger = copy.deepcopy(data['ledger'])\n"
            "before = ledger_hash(ledger)\n"
            "credits = 0\n"
            "for rec in data['recordings']:\n"
            "    out = stitch(rec['lecture_id'], rec['chapters'], ledger)\n"
            "    credits += len(out['credits'])\n"
            "    for prev, nxt in zip(out['timeline'], out['timeline'][1:]):\n"
            "        assert prev['end_s'] == nxt['start_s']\n"
            "assert credits == 72 and ledger_hash(ledger) == before\n"
            "try:\n"
            "    stitch('lec-bad', [{'start_s': 10, 'end_s': 5}], ledger)\n"
            "    raise SystemExit('invalid chapter must raise')\n"
            "except ValueError:\n"
            "    pass\n"
            "assert ledger_hash(ledger) == before\n"
            "print('stitch recordings=36 credits=72 ledger_hash_unchanged')\n"
        ))
        run_probe("end_to_end_probe", header + (
            "from app.service import recover_lecture_session\n"
            "from seed_live_rooms import generate_dataset\n"
            "summary = recover_lecture_session(generate_dataset())\n"
            "assert summary['recovered'] is True, summary\n"
            "assert summary['rooms_joined'] == 60 and summary['rooms_500'] == 0\n"
            "assert summary['gap_credit_seconds'] == 6480\n"
            "print('end to end recovered rooms=60 credits=72 credit_s=6480')\n"
        ))
        ok = all(e["ok"] for e in events)
        with open(AUDIT / "model_trial_log.jsonl", "w", encoding="utf-8") as fh:
            for event in events:
                fh.write(json.dumps(event, sort_keys=True) + "\n")
        lines = [
            "# Isolated trial report",
            "",
            "Trial tree contained only environment/ and solution/.",
            "Tests, audit, and checkpoints were not copied or mounted.",
            "Network was not used. Token count is zero because this is a",
            "deterministic local trial of the solve path, not a model run.",
            "Result: " + ("PASS" if ok else "FAIL"),
            "",
            "Steps in order, each a real subprocess run with measured",
            "duration recorded in audit/model_trial_log.jsonl:",
            "",
        ]
        for event in events:
            lines.append("- %s: %s (%.1f ms) %s" % (
                event["step"], "ok" if event["ok"] else "FAILED",
                event["duration_ms"], event["detail"]))
        write_log("model_trial_report.md", lines)
        print("model_trial", "PASS" if ok else "FAIL",
              "steps", len(events))
        return ok
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def repro_hashes():
    lines = []
    for attempt in (1, 2):
        proc = subprocess.run(
            [sys.executable, "-c",
             "import sys; sys.path.insert(0, 'environment');"
             "from seed_live_rooms import generate_dataset, dataset_hash;"
             "print(dataset_hash(generate_dataset()))"],
            cwd=ROOT, capture_output=True, text=True)
        digest = proc.stdout.strip()
        lines.append("build_attempt_%d dataset_sha256 %s" % (attempt, digest))
    lines.append("identical: " + str(lines[0].split()[-1] == lines[1].split()[-1]))
    lines.append("note: dataset generation runs locally; Docker image "
                 "build was not run in this sandbox (no daemon).")
    write_log("repro_hashes.txt", lines)
    print("\n".join(lines))
    return lines[-2].endswith("True")


def sha256sums():
    entries = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT).as_posix()
        if rel.startswith((".git/", ".venv/", "venv/")) \
                or rel == "audit/SHA256SUMS":
            continue
        if "__pycache__" in rel or ".pytest_cache" in rel:
            continue
        entries.append("%s  %s" % (hashlib.sha256(path.read_bytes()).hexdigest(), rel))
    (AUDIT / "SHA256SUMS").write_text("\n".join(entries) + "\n", encoding="utf-8")
    proc = subprocess.run(["sha256sum", "-c", "audit/SHA256SUMS"], cwd=ROOT,
                          capture_output=True, text=True)
    ok = proc.returncode == 0
    print("sha256sum -c audit/SHA256SUMS files=%d result=%s"
          % (len(entries), "PASS" if ok else "FAIL"))
    return ok


def main():
    AUDIT.mkdir(exist_ok=True)
    checks = []
    checks.append(("repro", repro_hashes()))
    ok, _ = scenario("nop", None, expect_pass=False)
    checks.append(("nop_fails", ok))
    ok, _ = scenario("oracle", "solution/reference.patch", expect_pass=True)
    checks.append(("reference_passes", ok))
    ok, _ = scenario("alt_impl", "solution/alt_impl.patch", expect_pass=True)
    checks.append(("alt_impl_passes", ok))
    checks.append(("negative_controls",
                   run_script("audit/run_negative_controls.py", "negative_controls.txt")))
    checks.append(("mutants",
                   run_script("audit/run_mutants.py", "mutation_run.txt")))
    checks.append(("milestones",
                   run_script("audit/verify_milestones.py", "milestones_run.txt")))
    checks.append(("compliance",
                   run_script("audit/scan_compliance.py", "compliance_run.txt")))
    checks.append(("perf_bench",
                   run_script("audit/perf_bench.py", "perf_run.txt")))
    checks.append(("model_trial", model_trial()))
    checks.append(("sha256sums", sha256sums()))
    summary = {"checks": dict(checks), "all_pass": all(v for _k, v in checks),
               "finished_at": datetime.now(timezone.utc).isoformat()}
    write_log("verify_summary.json", [json.dumps(summary, indent=2)])
    # Refresh sums so the summary file itself is covered, then recheck.
    checks.append(("sha256sums_final", sha256sums()))
    print(json.dumps(summary))
    return 0 if summary["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
