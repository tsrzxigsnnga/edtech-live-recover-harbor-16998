"""Materialize M1 to M4 checkpoints by real stepwise replay.

The reference patch is split into one patch per milestone step
(M2 router, M3 ingestor, M4 poll broker plus stitcher). Starting from
a fresh copy of the shipped baseline, each patch is applied in order
and audit/milestone_probe.py measures the behavior state after every
step. Checkpoint files record the patch hash, every module hash after
the step, and the measured expected state. milestones/trace.jsonl is
the timestamped log of this replay run. Re-running this script after
a reference change regenerates every checkpoint from evidence.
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
from audit_common import ROOT, fresh_copy  # noqa: E402

STEPS = [
    ("M1", "Broken failover baseline and seeded dataset", []),
    ("M2", "Cycle safe shard routing", ["environment/app/room_router.py"]),
    ("M3", "Heartbeat DLQ and dedup to lag zero",
     ["environment/app/heartbeat_ingestor.py"]),
    ("M4", "Monotonic poll lock plus stitch and gap credits",
     ["environment/app/quiz_poll_broker.py",
      "environment/app/recording_stitcher.py"]),
]

STATE_SQL = {
    "M1": [
        "-- Baseline state: one shard down, stale redirect cycle stored.",
        "SELECT count(*) FROM media_shards WHERE NOT healthy;",
        "SELECT shard_id, redirect_to FROM media_shards ORDER BY shard_id;",
        "SELECT count(*) FROM attendance_heartbeats;",
    ],
    "M2": [
        "-- After routing recovery: every room on a healthy shard.",
        "SELECT shard_id, load_rooms FROM media_shards ORDER BY load_rooms, shard_id;",
        "SELECT max(load_rooms) FROM media_shards WHERE healthy;",
    ],
    "M3": [
        "-- After ingestion recovery: corrupt rows quarantined, lag zero.",
        "SELECT reason, count(*) FROM heartbeat_dlq GROUP BY reason;",
        "SELECT count(*) FROM attendance_heartbeats;",
    ],
    "M4": [
        "-- After poll and stitch recovery: frozen ballots, capped credits.",
        "SELECT state, count(*) FROM quiz_polls GROUP BY state;",
        "SELECT count(*) FROM attendance_gap_credits WHERE credit_s <= 90;",
        "SELECT count(*) FROM attendance_ledger;",
    ],
}


def sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def split_reference_patch():
    text = (ROOT / "solution" / "reference.patch").read_text(encoding="utf-8")
    sections = {}
    current_path = None
    current_lines = []
    for line in text.splitlines(keepends=True):
        if line.startswith("diff --git "):
            if current_path is not None:
                sections[current_path] = "".join(current_lines)
            parts = line.split()
            current_path = parts[3][2:] if parts[3].startswith("b/") else parts[3]
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_path is not None:
        sections[current_path] = "".join(current_lines)
    return sections


def run_probe(work):
    proc = subprocess.run(
        [sys.executable, "audit/milestone_probe.py"], cwd=work,
        capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout.strip())


def module_hashes(work):
    return {p.name: sha256_bytes(p.read_bytes())
            for p in sorted((work / "environment" / "app").glob("*.py"))}


def main():
    sections = split_reference_patch()
    tmp, work = fresh_copy()
    trace = []
    try:
        for milestone, title, files in STEPS:
            started = datetime.now(timezone.utc)
            start = time.perf_counter()
            patch_text = "".join(sections[f] for f in files)
            patch_rel = None
            patch_sha = None
            steps = 1
            if files:
                patch_file = work / ("checkpoint_%s.diff" % milestone.lower())
                patch_file.write_text(patch_text, encoding="utf-8")
                proc = subprocess.run(
                    ["git", "apply", "-p1", str(patch_file)], cwd=work,
                    capture_output=True, text=True)
                assert proc.returncode == 0, (milestone, proc.stderr)
                patch_file.unlink()
                patch_rel = "checkpoints/%s/patch.diff" % milestone.lower()
                patch_sha = sha256_bytes(patch_text.encode("utf-8"))
                steps = 2
            state = run_probe(work)
            hashes = module_hashes(work)
            duration_ms = round((time.perf_counter() - start) * 1000, 1)
            finished = datetime.now(timezone.utc)

            ckpt_dir = ROOT / "checkpoints" / milestone.lower()
            ckpt_dir.mkdir(parents=True, exist_ok=True)
            if files:
                (ckpt_dir / "patch.diff").write_text(patch_text,
                                                     encoding="utf-8")
            elif (ckpt_dir / "patch.diff").exists():
                (ckpt_dir / "patch.diff").unlink()
            checkpoint = {
                "milestone": milestone,
                "title": title,
                "patch_file": patch_rel,
                "patch_sha256": patch_sha,
                "patched_files": files,
                "module_sha256": hashes,
                "expected_state": state,
                "probe": "audit/milestone_probe.py",
            }
            (ckpt_dir / "checkpoint.json").write_text(
                json.dumps(checkpoint, indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            (ckpt_dir / "state.json").write_text(
                json.dumps({"milestone": milestone, "state": state},
                           indent=2, sort_keys=True) + "\n",
                encoding="utf-8")
            (ckpt_dir / "state.sql").write_text(
                "\n".join(STATE_SQL[milestone]) + "\n", encoding="utf-8")
            readme = [
                "# Checkpoint " + milestone,
                "",
                title + ".",
                "",
                "Replay: start from the shipped baseline, apply the",
                "checkpoint patches for M2 up to this milestone in order,",
                "then run python3 audit/milestone_probe.py. The measured",
                "state must equal expected_state in checkpoint.json and",
                "every module hash must match module_sha256.",
                "",
                "Patch files in this step: "
                + (", ".join(files) if files else "none, baseline as shipped"),
                "",
                "Measured state at build time:",
                "",
            ]
            for key in sorted(state):
                readme.append("- %s: %s" % (key, state[key]))
            (ckpt_dir / "README.md").write_text(
                "\n".join(readme) + "\n", encoding="utf-8")
            trace.append({
                "milestone": milestone,
                "started_at": started.isoformat(),
                "finished_at": finished.isoformat(),
                "duration_ms": duration_ms,
                "wait_ms": 0,
                "tokens": 0,
                "steps": steps,
                "patch_sha256": patch_sha,
                "state": state,
                "note": "stepwise replay probe measured in sandbox",
            })
            print(milestone, json.dumps(state, sort_keys=True))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    with open(ROOT / "milestones" / "trace.jsonl", "w", encoding="utf-8") as fh:
        for entry in trace:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
    print("checkpoints rebuilt: M1 M2 M3 M4")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
