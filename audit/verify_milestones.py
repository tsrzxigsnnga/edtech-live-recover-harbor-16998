"""Verify milestone DAG and replay checkpoints step by step.

A fresh copy of the shipped baseline is patched one milestone at a
time with checkpoints/m2/patch.diff, then m3, then m4. After every
step the behavior probe state and all module hashes must equal the
values recorded in that checkpoint, so a checkpoint is a replayable
patch plus measured state, not a label. The trace log timestamps,
durations, wait, token, and step fields are validated as well.
"""

import hashlib
import json
import pathlib
import shutil
import subprocess
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, fresh_copy


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_dag():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in dag["milestones"]}
    assert set(nodes) == {"M1", "M2", "M3", "M4"}, nodes.keys()
    indegree = {mid: 0 for mid in nodes}
    children = {}
    for node in dag["milestones"]:
        for dep in node["depends_on"]:
            assert dep in nodes
            indegree[node["id"]] += 1
            children.setdefault(dep, []).append(node["id"])
    queue = [mid for mid, deg in indegree.items() if deg == 0]
    seen = 0
    while queue:
        cur = queue.pop()
        seen += 1
        for child in children.get(cur, []):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    assert seen == len(nodes), "milestone DAG has a cycle"
    return nodes


def run_probe(work):
    proc = subprocess.run(
        [sys.executable, "audit/milestone_probe.py"], cwd=work,
        capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip())


def main():
    nodes = check_dag()
    replay = []
    tmp, work = fresh_copy()
    try:
        for milestone in ("M1", "M2", "M3", "M4"):
            start = time.perf_counter()
            ckpt_dir = ROOT / "checkpoints" / milestone.lower()
            ckpt = json.loads((ckpt_dir / "checkpoint.json").read_text(
                encoding="utf-8"))
            assert ckpt["milestone"] == milestone
            if ckpt["patch_file"]:
                patch_path = ROOT / ckpt["patch_file"]
                assert sha256(patch_path) == ckpt["patch_sha256"], milestone
                proc = subprocess.run(
                    ["git", "apply", "-p1", str(patch_path)], cwd=work,
                    capture_output=True, text=True)
                assert proc.returncode == 0, (milestone, proc.stderr)
            state = run_probe(work)
            assert state == ckpt["expected_state"], (milestone, state)
            recorded = json.loads((ckpt_dir / "state.json").read_text(
                encoding="utf-8"))
            assert recorded["state"] == state, milestone
            hashes = {p.name: sha256(p)
                      for p in sorted((work / "environment" / "app").glob("*.py"))}
            assert hashes == ckpt["module_sha256"], milestone
            replay.append({
                "milestone": milestone,
                "patch_file": ckpt["patch_file"],
                "patch_sha256": ckpt["patch_sha256"],
                "modules_checked": len(hashes),
                "state": state,
                "replay": "pass",
                "duration_ms": round((time.perf_counter() - start) * 1000, 1),
            })
            print(milestone, "replay pass",
                  "rooms_joined", state["rooms_joined"],
                  "lag", state["ingest_lag"],
                  "recovered", state["end_to_end_recovered"])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    trace = [json.loads(line) for line in
             (ROOT / "milestones" / "trace.jsonl").read_text(
                 encoding="utf-8").splitlines() if line.strip()]
    assert [t["milestone"] for t in trace] == ["M1", "M2", "M3", "M4"]
    stamps = [t["finished_at"] for t in trace]
    assert stamps == sorted(stamps), "trace timestamps must be monotonic"
    for entry, step in zip(trace, replay):
        assert entry["duration_ms"] >= 0
        assert "wait_ms" in entry and "tokens" in entry and "steps" in entry
        assert entry["state"] == step["state"], entry["milestone"]
        assert entry["patch_sha256"] == step["patch_sha256"]
    report = {"dag_acyclic": True, "milestones": sorted(nodes),
              "checkpoint_replay": replay, "trace_entries": len(trace),
              "trace_monotonic": True,
              "replay_mode": "stepwise patch plus behavior probe per step"}
    (ROOT / "audit" / "milestones_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"dag_acyclic": True, "trace_entries": len(trace),
                      "replay": [r["milestone"] + ":" + r["replay"]
                                 for r in replay]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
