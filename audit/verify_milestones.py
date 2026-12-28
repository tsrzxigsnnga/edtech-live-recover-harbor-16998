"""Verify milestone DAG, checkpoint hashes, and trace log."""

import hashlib
import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(encoding="utf-8"))
    nodes = {n["id"]: n for n in dag["milestones"]}
    assert set(nodes) == {"M1", "M2", "M3", "M4"}, nodes.keys()
    # Acyclicity via Kahn topological sort.
    indegree = {mid: 0 for mid in nodes}
    for node in dag["milestones"]:
        for dep in node["depends_on"]:
            assert dep in nodes
            indegree[node["id"]] += 1
    queue = [mid for mid, deg in indegree.items() if deg == 0]
    seen = 0
    children = {}
    for node in dag["milestones"]:
        for dep in node["depends_on"]:
            children.setdefault(dep, []).append(node["id"])
    while queue:
        cur = queue.pop()
        seen += 1
        for child in children.get(cur, []):
            indegree[child] -= 1
            if indegree[child] == 0:
                queue.append(child)
    assert seen == len(nodes), "milestone DAG has a cycle"

    # Checkpoint replay: M1 hashes match the shipped baseline modules,
    # M2 to M4 hashes match modules after the reference patch.
    tmp, work = fresh_copy()
    try:
        proc = apply_patch(work, "solution/reference.patch")
        assert proc.returncode == 0, proc.stderr
        patched = {p.name: sha256(p)
                   for p in (work / "environment" / "app").glob("*.py")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    baseline = {p.name: sha256(p)
                for p in (ROOT / "environment" / "app").glob("*.py")}
    replay = []
    for mid in ("M1", "M2", "M3", "M4"):
        ckpt = json.loads((ROOT / "checkpoints" / mid.lower() / "checkpoint.json")
                          .read_text(encoding="utf-8"))
        source = baseline if mid == "M1" else patched
        for fname, digest in ckpt["module_sha256"].items():
            assert source[fname] == digest, (mid, fname)
        replay.append({"milestone": mid, "modules_checked": len(ckpt["module_sha256"]),
                       "replay": "pass"})

    trace = [json.loads(line) for line in
             (ROOT / "milestones" / "trace.jsonl").read_text(encoding="utf-8").splitlines()
             if line.strip()]
    assert [t["milestone"] for t in trace] == ["M1", "M2", "M3", "M4"]
    stamps = [t["finished_at"] for t in trace]
    assert stamps == sorted(stamps), "trace timestamps must be monotonic"
    for entry in trace:
        assert entry["duration_ms"] >= 0
        assert "wait_ms" in entry and "tokens" in entry and "steps" in entry
    report = {"dag_acyclic": True, "milestones": sorted(nodes),
              "checkpoint_replay": replay, "trace_entries": len(trace),
              "trace_monotonic": True}
    (ROOT / "audit" / "milestones_report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
