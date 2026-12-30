"""Negative controls: partial or shortcut fixes must be rejected.

Each control starts from the reference fixed tree, then breaks one
recovery invariant the way a shortcut submission might: fixing only
the router, dropping DLQ quarantine, editing the ledger in place,
reopening a closed poll, uncapping gap credits, letting a changed
ballot overwrite the first, or double placing a retried room join.
The behavior suite must fail for every control.
"""

import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import apply_patch, fresh_copy, parse_out_dir
from audit_common import run_pytest

CONTROLS = [
    ("partial_fix_router_only",
     "environment/app/heartbeat_ingestor.py", None),
    ("drop_dlq_accept_corrupt",
     "environment/app/heartbeat_ingestor.py",
     ("if reason is not None:", "if False:")),
    ("edit_ledger_in_place",
     "environment/app/recording_stitcher.py",
     ("assert ledger == snapshot, \"attendance_ledger must stay immutable\"",
      "ledger.append({\"lecture_id\": lecture_id, \"kind\": \"gap_patch\"})")),
    ("reopen_closed_poll",
     "environment/app/quiz_poll_broker.py",
     ("if poll[\"state\"] == \"CLOSED\":\n                return {\"status\": 409, \"poll_id\": poll_id,\n                        \"reason\": \"monotonic_close\"}",
      "if poll[\"state\"] == \"CLOSED\":\n                poll[\"state\"] = \"OPEN\"\n                return {\"status\": 200, \"poll_id\": poll_id, \"state\": \"OPEN\"}")),
    ("uncapped_gap_credit",
     "environment/app/recording_stitcher.py",
     ("min(gap_s, CREDIT_CAP_S)", "gap_s")),
    ("duplicate_ballot_overwrite",
     "environment/app/quiz_poll_broker.py",
     ("prior = poll[\"ballots\"].get(student_id)", "prior = None")),
    ("retry_double_counts_room",
     "environment/app/room_router.py",
     ("cached = self._placements.get(room_id)", "cached = None")),
]


def main(argv=None):
    out_dir = parse_out_dir(sys.argv[1:] if argv is None else argv)
    results = []
    tmp0, work0 = fresh_copy()
    baseline = (work0 / "environment/app/heartbeat_ingestor.py").read_text(
        encoding="utf-8")
    shutil.rmtree(tmp0)
    for name, rel, edit in CONTROLS:
        tmp, work = fresh_copy()
        try:
            proc = apply_patch(work, "solution/reference.patch")
            assert proc.returncode == 0, proc.stderr
            target = work / rel
            text = target.read_text(encoding="utf-8")
            if edit is None:
                target.write_text(baseline, encoding="utf-8")
            else:
                old, new = edit
                assert old in text, name
                target.write_text(text.replace(old, new, 1), encoding="utf-8")
            proc, elapsed = run_pytest(work)
            rejected = proc.returncode != 0
            results.append({"control": name, "rejected": rejected,
                            "pytest_exit": proc.returncode,
                            "elapsed_s": round(elapsed, 3)})
            print(name, "rejected" if rejected else "NOT_REJECTED",
                  "exit", proc.returncode)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    ok = all(r["rejected"] for r in results)
    report = {"negative_controls": results, "all_rejected": ok,
              "controls_total": len(results),
              "rejected": sum(1 for r in results if r["rejected"])}
    (out_dir / "negative_controls.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print(json.dumps(report))
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
