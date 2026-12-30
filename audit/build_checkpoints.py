"""Rebuild checkpoint metadata from measured milestone states.

Applies checkpoint patches in order in a fresh copy, probes the
measured state after each step, hashes every application module, and
writes checkpoint.json, state.json, README.md, and verify.sh for
each milestone. No trial trace is produced here; blind model
evaluation evidence belongs to the host.
"""

import hashlib
import json
import pathlib
import shutil
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy, offline_env

VERIFY_TEMPLATE = """#!/bin/sh
# Checkpoint {mid} verification. Exit codes are checked explicitly;
# output is redirected to temp files first, never piped.
set -u
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/../.."
tmp_dir=$(mktemp -d)
trap 'rm -rf "$tmp_dir"' EXIT INT TERM
python3 -B audit/milestone_probe.py > "$tmp_dir/probe.json" 2> "$tmp_dir/probe.err"
probe_status=$?
if [ "$probe_status" -ne 0 ]; then
  cat "$tmp_dir/probe.err"
  echo "checkpoint {mid} probe failed with exit $probe_status"
  exit 1
fi
python3 -B -c "import json, sys; measured = json.load(open(sys.argv[1])); expected = json.load(open(sys.argv[2])); sys.exit(0 if measured == expected else 1)" "$tmp_dir/probe.json" checkpoints/{lower}/state.json > "$tmp_dir/compare.out" 2> "$tmp_dir/compare.err"
compare_status=$?
if [ "$compare_status" -ne 0 ]; then
  cat "$tmp_dir/probe.json"
  echo "checkpoint {mid} state mismatch"
  exit 1
fi
python3 -B audit/scan_compliance.py --out-dir "$tmp_dir" > "$tmp_dir/scan.out" 2> "$tmp_dir/scan.err"
scan_status=$?
cat "$tmp_dir/scan.out"
if [ "$scan_status" -ne 0 ]; then
  cat "$tmp_dir/scan.err"
  echo "checkpoint {mid} compliance scan failed"
  exit 1
fi
echo "checkpoint {mid} verified"
"""


def module_hashes(work):
    hashes = {}
    for path in sorted((work / "environment" / "app").glob("*.py")):
        hashes[path.name] = hashlib.sha256(
            path.read_bytes()).hexdigest()
    return hashes


def probe(work):
    proc = subprocess.run(
        [sys.executable, "-B", "audit/milestone_probe.py"], cwd=work,
        capture_output=True, text=True, env=offline_env())
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip()[-500:])
    return json.loads(proc.stdout.strip().splitlines()[-1])


def main():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(
        encoding="utf-8"))
    tmp, work = fresh_copy()
    try:
        for milestone in dag["milestones"]:
            lower = milestone["checkpoint"].split("/")[-1]
            patch_rel = milestone["checkpoint"] + "/patch.diff"
            patched = []
            patch_sha = None
            if (work / patch_rel).is_file():
                patch_bytes = (ROOT / patch_rel).read_bytes()
                patch_sha = hashlib.sha256(patch_bytes).hexdigest()
                patched = sorted({
                    line.split(" b/")[-1]
                    for line in patch_bytes.decode("utf-8").splitlines()
                    if line.startswith("+++ b/")})
                proc = apply_patch(work, patch_rel)
                assert proc.returncode == 0, proc.stderr
            state = probe(work)
            target = ROOT / milestone["checkpoint"]
            record = {
                "milestone": milestone["id"],
                "title": milestone["title"],
                "checkpoint": milestone["checkpoint"],
                "expected_state": state,
                "module_sha256": module_hashes(work),
                "patch_file": patch_rel if patch_sha else None,
                "patch_sha256": patch_sha,
                "patched_files": patched,
                "probe": "audit/milestone_probe.py",
                "verify": milestone["checkpoint"] + "/verify.sh",
            }
            (target / "checkpoint.json").write_text(
                json.dumps(record, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            (target / "state.json").write_text(
                json.dumps(state, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            verify = target / "verify.sh"
            verify.write_text(VERIFY_TEMPLATE.format(
                mid=milestone["id"], lower=lower), encoding="utf-8")
            verify.chmod(0o755)
            legacy = target / "check.sh"
            if legacy.exists():
                legacy.unlink()
            lines = [
                "# Checkpoint " + milestone["id"], "",
                milestone["title"] + ".", "",
                "Replay: start from the shipped baseline, apply the",
                "checkpoint patches for M2 up to this milestone in",
                "order, then run checkpoints/" + lower + "/verify.sh.",
                "The measured probe state must equal state.json and",
                "every module hash must match checkpoint.json.", "",
                "Patch files in this step: "
                + (", ".join(patched) if patched
                   else "none, baseline as shipped"), "",
                "Measured state at build time:", "",
            ]
            for key in sorted(state):
                lines.append("- %s: %s" % (key, state[key]))
            (target / "README.md").write_text(
                "\n".join(lines) + "\n", encoding="utf-8")
            print(milestone["id"], "checkpoint rebuilt",
                  "recovered", state["end_to_end_recovered"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
