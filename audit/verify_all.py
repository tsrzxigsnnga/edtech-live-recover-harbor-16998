"""End to end verification. Runs every check for real and writes logs.

Local mode needs no Docker: each scenario runs in a fresh temp copy of
the repo with the current Python interpreter. Container mode is the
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
                 "--- pytest tail ---",
                 "\n".join(proc.stdout.strip().splitlines()[-5:])]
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
    The trial applies solve.sh and runs behavior smoke checks.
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
    try:
        start = time.perf_counter()
        proc = subprocess.run(["bash", "solution/solve.sh"], cwd=work,
                              capture_output=True, text=True)
        log("apply_solve_sh", start, proc.returncode == 0,
            "exit %d" % proc.returncode)
        smoke = (
            "import sys; sys.path.insert(0, 'environment')\n"
            "from app.room_router import RoomRouter\n"
            "from app.heartbeat_ingestor import HeartbeatIngestor\n"
            "from seed_live_rooms import generate_dataset\n"
            "data = generate_dataset()\n"
            "router = RoomRouter(data['shards'])\n"
            "codes = [router.join(r['room_id'], r['home_shard'])['status'] for r in data['rooms']]\n"
            "assert codes == [200] * 60, codes\n"
            "batch = data['heartbeats'] + data['duplicates'] + data['corrupt']\n"
            "out = HeartbeatIngestor().ingest(batch)\n"
            "assert out['accepted'] == 4000 and out['lag'] == 0 and len(out['dlq']) == 28\n"
            "print('smoke ok rooms=60 accepted=4000 dlq=28 lag=0')\n"
        )
        start = time.perf_counter()
        proc = subprocess.run([sys.executable, "-c", smoke], cwd=work,
                              capture_output=True, text=True)
        log("behavior_smoke", start, proc.returncode == 0,
            proc.stdout.strip() or proc.stderr.strip()[-200:])
        ok = all(e["ok"] for e in events)
        with open(AUDIT / "model_trial_log.jsonl", "w", encoding="utf-8") as fh:
            for event in events:
                fh.write(json.dumps(event, sort_keys=True) + "\n")
        write_log("model_trial_report.md", [
            "# Isolated trial report",
            "",
            "Trial tree contained only environment/ and solution/.",
            "Tests, audit, and checkpoints were not copied or mounted.",
            "Network was not used. Token count is zero because this is a",
            "deterministic local trial of the solve path, not a model run.",
            "Result: " + ("PASS" if ok else "FAIL"),
            "Steps: " + ", ".join(e["step"] for e in events),
        ])
        print("model_trial", "PASS" if ok else "FAIL")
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
        if rel.startswith(".git/") or rel == "audit/SHA256SUMS":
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
