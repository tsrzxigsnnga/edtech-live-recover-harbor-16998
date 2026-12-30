"""End to end offline verification with measured logs.

Scenarios run in fresh copies with live infra environment removed,
so live integration tests skip offline and run only in the compose
verify service. Logs go to --out-dir when given. No model trial is
performed or fabricated here; blind evaluation belongs to the host.
"""

import difflib
import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy, offline_env
from audit_common import parse_out_dir, run_pytest

OUT_DIR = ROOT / "audit"


def write_log(name, lines):
    (OUT_DIR / name).write_text("\n".join(lines) + "\n",
                                encoding="utf-8")


def scenario(name, patch_rel, expect_pass):
    tmp, work = fresh_copy()
    try:
        if patch_rel:
            proc = apply_patch(work, patch_rel)
            assert proc.returncode == 0, proc.stderr
        proc, elapsed = run_pytest(work)
        passed = proc.returncode == 0
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-5:]
        lines = ["scenario: " + name,
                 "patch: " + (patch_rel or "none (nop baseline)"),
                 "pytest_exit: %d" % proc.returncode,
                 "elapsed_s: %.3f" % elapsed,
                 "expected: " + ("pass" if expect_pass else "fail"),
                 "result: " + ("PASS" if passed == expect_pass else "FAIL"),
                 "--- test runner tail ---"] + tail
        write_log(name + "_result.txt", lines)
        print("\n".join(lines[:6]))
        return passed == expect_pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_script(rel, log_name, extra_args=()):
    start = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-B", rel, "--out-dir", str(OUT_DIR)]
        + list(extra_args),
        cwd=ROOT, capture_output=True, text=True, env=offline_env())
    elapsed = time.perf_counter() - start
    lines = ["script: " + rel, "exit: %d" % proc.returncode,
             "elapsed_s: %.3f" % elapsed, "--- stdout ---",
             proc.stdout.strip(), "--- stderr tail ---",
             "\n".join(proc.stderr.strip().splitlines()[-5:])]
    write_log(log_name, lines)
    print(rel, "exit", proc.returncode, "elapsed_s %.3f" % elapsed)
    return proc.returncode == 0


def patch_checks():
    reference = (ROOT / "solution" / "reference.patch").read_text(
        encoding="utf-8")
    alternative = (ROOT / "solution" / "alt_impl.patch").read_text(
        encoding="utf-8")
    similarity = difflib.SequenceMatcher(
        None, reference.splitlines(), alternative.splitlines()).ratio()
    results = {}
    for name in ("reference.patch", "alt_impl.patch"):
        proc = subprocess.run(
            ["git", "apply", "--check", "solution/" + name],
            cwd=ROOT, capture_output=True, text=True)
        results[name] = proc.returncode
    lines = ["reference_apply_check_exit: %d" % results["reference.patch"],
             "alt_apply_check_exit: %d" % results["alt_impl.patch"],
             "patch_similarity: %.4f" % similarity,
             "result: " + ("PASS" if similarity < 0.45
                           and all(code == 0 for code in results.values())
                           else "FAIL")]
    write_log("patch_checks.txt", lines)
    print("\n".join(lines))
    return similarity < 0.45 and all(
        code == 0 for code in results.values()), similarity


def repro_hashes():
    sys.path.insert(0, str(ROOT / "environment"))
    from seed_live_rooms import dataset_hash, generate_dataset
    first = dataset_hash(generate_dataset())
    second = dataset_hash(generate_dataset())
    fixture = ROOT / "fixtures" / "failover_dump.jsonl"
    fixture_hash = hashlib.sha256(fixture.read_bytes()).hexdigest()
    rows = len(fixture.read_text(encoding="utf-8").splitlines())
    lines = ["dataset_sha256_run1: " + first,
             "dataset_sha256_run2: " + second,
             "fixture_sha256: " + fixture_hash,
             "fixture_rows: %d" % rows,
             "result: " + ("PASS" if first == second and rows == 4268
                           else "FAIL")]
    write_log("repro_hashes.txt", lines)
    print("\n".join(lines))
    return first == second and rows == 4268


def main(argv=None):
    global OUT_DIR
    OUT_DIR = parse_out_dir(sys.argv[1:] if argv is None else argv)
    started = time.perf_counter()
    stamp = datetime.now(timezone.utc).isoformat()
    checks = []
    checks.append(("nop_baseline_fails",
                   scenario("nop", None, expect_pass=False)))
    checks.append(("oracle_passes",
                   scenario("oracle", "solution/reference.patch",
                            expect_pass=True)))
    checks.append(("alt_passes",
                   scenario("alt_impl", "solution/alt_impl.patch",
                            expect_pass=True)))
    patch_ok, similarity = patch_checks()
    checks.append(("patch_checks", patch_ok))
    checks.append(("mutants", run_script(
        "audit/run_mutants.py", "mutation_run.txt")))
    checks.append(("negative_controls", run_script(
        "audit/run_negative_controls.py", "negative_controls.txt")))
    checks.append(("milestones", run_script(
        "audit/verify_milestones.py", "milestones_run.txt")))
    checks.append(("compliance", run_script(
        "audit/scan_compliance.py", "compliance_run.txt")))
    checks.append(("call_graph", run_script(
        "audit/call_graph.py", "call_graph.txt")))
    checks.append(("perf", run_script(
        "audit/perf_bench.py", "perf_run.txt")))
    checks.append(("repro_hashes", repro_hashes()))
    summary = {
        "version": "3.0.0",
        "generated_at": stamp,
        "elapsed_s": round(time.perf_counter() - started, 3),
        "patch_similarity": round(similarity, 4),
        "checks": {name: bool(ok) for name, ok in checks},
        "all_pass": all(ok for _name, ok in checks),
        "live_compose": "not run by offline harness; compose verify "
                        "service runs live integration",
    }
    (OUT_DIR / "verify_summary.json").write_text(
        json.dumps(summary, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(json.dumps(summary, sort_keys=True))
    return 0 if summary["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
