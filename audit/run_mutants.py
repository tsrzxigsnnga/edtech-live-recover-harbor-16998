"""Semantic mutation testing against the behavior suite.

Each mutant is a single targeted edit to the reference fixed code.
A mutant is killed when the test suite fails on the mutated tree.
The report is written to audit/mutation_report.json by verify_all,
or printed when run standalone.
"""

import json
import pathlib
import shutil
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, apply_patch, fresh_copy, run_pytest

# (id, file, old, new)
MUTANTS = [
    ("router_max_load", "room_router.py",
     "target = min(healthy", "target = max(healthy"),
    ("router_all_down_200", "room_router.py",
     "return {\"status\": 503,", "return {\"status\": 200,"),
    ("router_no_load_increment", "room_router.py",
     "self.shards[target][\"load\"] = self.shards[target].get(\"load\", 0) + 1",
     "self.shards[target][\"load\"] = self.shards[target].get(\"load\", 0) + 0"),
    ("router_recovered_false", "room_router.py",
     "\"hops\": hops, \"recovered\": True}", "\"hops\": hops, \"recovered\": False}"),
    ("router_unknown_200", "room_router.py",
     "return {\"status\": 404, \"room_id\": room_id, \"shard\": None, \"hops\": 0}",
     "return {\"status\": 200, \"room_id\": room_id, \"shard\": None, \"hops\": 0}"),
    ("router_place_on_unhealthy", "room_router.py",
     "return [n for n, c in self.shards.items() if c.get(\"healthy\")]",
     "return [n for n, c in self.shards.items()]"),
    ("hb_negative_accepted", "heartbeat_ingestor.py",
     "if duration < 0:", "if duration < -10000:"),
    ("hb_oversize_accepted", "heartbeat_ingestor.py",
     "if duration > MAX_DURATION_S:", "if duration > MAX_DURATION_S * 100:"),
    ("hb_no_dedup", "heartbeat_ingestor.py",
     "if key in self.keys:", "if False:"),
    ("hb_lag_nonzero", "heartbeat_ingestor.py",
     "\"lag\": 0,", "\"lag\": duplicates,"),
    ("hb_dlq_not_recorded", "heartbeat_ingestor.py",
     "batch_dlq.append(row)", "pass"),
    ("hb_missing_field_accepted", "heartbeat_ingestor.py",
     "if ev.get(field) is None:", "if False:"),
    ("hb_duplicate_count_zero", "heartbeat_ingestor.py",
     "duplicates += 1", "duplicates += 0"),
    ("poll_duplicate_allowed", "quiz_poll_broker.py",
     "if student_id in poll[\"ballots\"]:", "if False:"),
    ("poll_closed_vote_allowed", "quiz_poll_broker.py",
     "if poll[\"state\"] != \"OPEN\":", "if False:"),
    ("poll_reopen_allowed", "quiz_poll_broker.py",
     "return {\"status\": 409, \"poll_id\": poll_id, \"reason\": \"monotonic_close\"}",
     "poll[\"state\"] = \"OPEN\"\n            return {\"status\": 200, \"poll_id\": poll_id, \"state\": \"OPEN\"}"),
    ("poll_unknown_option_allowed", "quiz_poll_broker.py",
     "if choice not in poll[\"options\"]:", "if False:"),
    ("poll_close_noop", "quiz_poll_broker.py",
     "poll[\"state\"] = \"CLOSED\"", "pass"),
    ("poll_tally_off_by_one", "quiz_poll_broker.py",
     "counts[choice] += 1", "counts[choice] += 2"),
    ("stitch_credit_uncapped", "recording_stitcher.py",
     "min(gap_s, CREDIT_CAP_S)", "gap_s"),
    ("stitch_no_gap_segment", "recording_stitcher.py",
     "timeline.append({\"kind\": \"gap_credit\", \"start_s\": gap_start, \"end_s\": gap_end})",
     "pass"),
    ("stitch_unsorted", "recording_stitcher.py",
     "ordered = sorted(chapters, key=lambda ch: (ch[\"start_s\"], ch[\"end_s\"]))",
     "ordered = list(chapters)"),
    ("stitch_no_overlap_merge", "recording_stitcher.py",
     "if merged and ch[\"start_s\"] <= merged[-1][\"end_s\"]:", "if False:"),
    ("stitch_ledger_mutated", "recording_stitcher.py",
     "assert ledger == snapshot, \"attendance_ledger must stay immutable\"",
     "ledger.append({\"lecture_id\": lecture_id})"),
    ("stitch_gap_not_recorded", "recording_stitcher.py",
     "gaps.append({\"start_s\": gap_start, \"end_s\": gap_end, \"gap_s\": gap_s})",
     "pass"),
    ("stitch_credit_zero", "recording_stitcher.py",
     "\"credit_s\": min(gap_s, CREDIT_CAP_S),", "\"credit_s\": 0,"),
]


def main():
    results = []
    for mutant_id, fname, old, new in MUTANTS:
        tmp, work = fresh_copy()
        try:
            proc = apply_patch(work, "solution/reference.patch")
            assert proc.returncode == 0, proc.stderr
            target = work / "environment" / "app" / fname
            text = target.read_text(encoding="utf-8")
            assert old in text, mutant_id
            target.write_text(text.replace(old, new, 1), encoding="utf-8")
            proc, elapsed = run_pytest(work)
            killed = proc.returncode != 0
            results.append({"mutant": mutant_id, "killed": killed,
                            "pytest_exit": proc.returncode,
                            "elapsed_s": round(elapsed, 3)})
            print(mutant_id, "killed" if killed else "SURVIVED")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    killed = sum(1 for r in results if r["killed"])
    report = {"mutants_total": len(results), "killed": killed,
              "kill_rate": round(killed / len(results), 4) if results else 0,
              "results": results}
    out = ROOT / "audit" / "mutation_report.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mutants_total": len(results), "killed": killed,
                      "kill_rate": report["kill_rate"]}))
    return 0 if report["kill_rate"] >= 0.85 else 1


if __name__ == "__main__":
    raise SystemExit(main())
