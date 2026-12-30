"""Replay M1 to M4 checkpoints in a fresh copy and compare state."""

import json
import pathlib
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy, offline_env
from audit_common import parse_out_dir


def probe(work):
    proc = subprocess.run(
        [sys.executable, "-B", "audit/milestone_probe.py"], cwd=work,
        capture_output=True, text=True, env=offline_env())
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-500:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main(argv=None):
    out_dir = parse_out_dir(sys.argv[1:] if argv is None else argv)
    started = time.perf_counter()
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(
        encoding="utf-8"))
    tmp, work = fresh_copy()
    results = []
    try:
        for milestone in dag["milestones"]:
            patch_rel = milestone["checkpoint"] + "/patch.diff"
            if (work / patch_rel).is_file():
                proc = apply_patch(work, patch_rel)
                assert proc.returncode == 0, proc.stderr
            state = probe(work)
            expected = json.loads(
                (ROOT / milestone["checkpoint"] / "state.json")
                .read_text(encoding="utf-8"))
            match = state == expected
            results.append({"milestone": milestone["id"],
                            "checkpoint": milestone["checkpoint"],
                            "state_match": match, "state": state})
            print(milestone["id"], "state_match", match)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    ok = all(entry["state_match"] for entry in results)
    report = {"milestones": results, "all_match": ok,
              "elapsed_s": round(time.perf_counter() - started, 3)}
    (out_dir / "milestones_report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(json.dumps({"milestones_replayed": len(results),
                      "all_match": ok}))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
