"""Semantic mutation testing against the behavior suite.

Each mutant is a single targeted edit to the reference fixed code,
breaking one recovery invariant: placement, dedup, DLQ quarantine,
ballot monotonicity, credit caps, idempotent retry, atomic rollback,
or boundary validation. A mutant is detected when the test suite
fails on the mutated tree, and caught mutants are reported by name in
the mutation report. The gate is strict: every mutant must be
detected, so a weakened bound cannot pass silently.
"""

import json
import pathlib
import shutil
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import apply_patch, fresh_copy, parse_out_dir
from audit_common import run_pytest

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
    ("router_retry_double_place", "room_router.py",
     "cached = self._placements.get(room_id)", "cached = None"),
    ("router_failed_join_cached", "room_router.py",
     "if result[\"status\"] == 200:", "if True:"),
    ("router_malformed_room_accepted", "room_router.py",
     "if not isinstance(room_id, str) or not room_id:", "if False:"),
    ("hb_negative_accepted", "heartbeat_ingestor.py",
     "if duration < 0:", "if duration < -10000:"),
    ("hb_oversize_accepted", "heartbeat_ingestor.py",
     "if duration > MAX_DURATION_S:", "if duration > MAX_DURATION_S * 100:"),
    ("hb_no_dedup", "heartbeat_ingestor.py",
     "if key in self.keys or key in staged_keys:", "if False:"),
    ("hb_lag_nonzero", "heartbeat_ingestor.py",
     "\"lag\": 0,", "\"lag\": duplicates,"),
    ("hb_dlq_not_committed", "heartbeat_ingestor.py",
     "self.dlq.extend(staged_dlq)", "pass"),
    ("hb_missing_field_accepted", "heartbeat_ingestor.py",
     "if ev.get(field) is None:", "if False:"),
    ("hb_duplicate_count_zero", "heartbeat_ingestor.py",
     "if key in self.keys or key in staged_keys:\n                    duplicates += 1",
     "if key in self.keys or key in staged_keys:\n                    duplicates += 0"),
    ("hb_bool_duration_accepted", "heartbeat_ingestor.py",
     "if not isinstance(duration, (int, float)) or isinstance(duration, bool):",
     "if not isinstance(duration, (int, float)):"),
    ("hb_negative_interval_accepted", "heartbeat_ingestor.py",
     "if isinstance(interval, bool) or not isinstance(interval, int) or interval < 0:",
     "if isinstance(interval, bool) or not isinstance(interval, int):"),
    ("hb_dlq_retry_duplicated", "heartbeat_ingestor.py",
     "if marker in self._dlq_keys or marker in staged_dlq_keys:",
     "if False:"),
    ("hb_partial_commit_on_stream_failure", "heartbeat_ingestor.py",
     "staged_rows.append(dict(ev))",
     "staged_rows.append(dict(ev))\n                self.stored.append(dict(ev))"),
    ("poll_duplicate_allowed", "quiz_poll_broker.py",
     "prior = poll[\"ballots\"].get(student_id)", "prior = None"),
    ("poll_closed_vote_allowed", "quiz_poll_broker.py",
     "if poll[\"state\"] != \"OPEN\":", "if False:"),
    ("poll_reopen_allowed", "quiz_poll_broker.py",
     "return {\"status\": 409, \"poll_id\": poll_id,\n                        \"reason\": \"monotonic_close\"}",
     "poll[\"state\"] = \"OPEN\"\n                return {\"status\": 200, \"poll_id\": poll_id, \"state\": \"OPEN\"}"),
    ("poll_unknown_option_allowed", "quiz_poll_broker.py",
     "if choice not in poll[\"options\"]:", "if False:"),
    ("poll_close_noop", "quiz_poll_broker.py",
     "poll[\"state\"] = \"CLOSED\"", "pass"),
    ("poll_tally_off_by_one", "quiz_poll_broker.py",
     "counts[choice] += 1", "counts[choice] += 2"),
    ("poll_same_choice_retry_conflict", "quiz_poll_broker.py",
     "if prior == choice:", "if False:"),
    ("poll_create_retry_conflict", "quiz_poll_broker.py",
     "if existing[\"options\"] == list(options):", "if False:"),
    ("poll_invalid_options_accepted", "quiz_poll_broker.py",
     "if not self._valid_options(options):", "if False:"),
    ("poll_tally_unknown_200", "quiz_poll_broker.py",
     "return {\"status\": 404, \"state\": None, \"counts\": {}, \"voters\": 0}",
     "return {\"status\": 200, \"state\": None, \"counts\": {}, \"voters\": 0}"),
    ("stitch_credit_uncapped", "recording_stitcher.py",
     "min(gap_s, CREDIT_CAP_S)", "gap_s"),
    ("stitch_gap_segment_mislabeled", "recording_stitcher.py",
     "timeline.append({\"kind\": \"gap_credit\", \"start_s\": gap_start,",
     "timeline.append({\"kind\": \"chapter\", \"start_s\": gap_start,"),
    ("stitch_unsorted", "recording_stitcher.py",
     "ordered = sorted(_validated_spans(chapters),\n                     key=lambda ch: (ch[\"start_s\"], ch[\"end_s\"]))",
     "ordered = _validated_spans(chapters)"),
    ("stitch_no_overlap_merge", "recording_stitcher.py",
     "if merged and ch[\"start_s\"] <= merged[-1][\"end_s\"]:", "if False:"),
    ("stitch_ledger_mutated", "recording_stitcher.py",
     "assert ledger == snapshot, \"attendance_ledger must stay immutable\"",
     "ledger.append({\"lecture_id\": lecture_id})"),
    ("stitch_gaps_not_reported", "recording_stitcher.py",
     "return {\"lecture_id\": lecture_id, \"timeline\": timeline, \"gaps\": gaps,",
     "return {\"lecture_id\": lecture_id, \"timeline\": timeline, \"gaps\": [],"),
    ("stitch_credit_zero", "recording_stitcher.py",
     "\"credit_s\": min(gap_s, CREDIT_CAP_S),", "\"credit_s\": 0,"),
    ("stitch_invalid_chapter_accepted", "recording_stitcher.py",
     "if end < start:", "if False:"),
    ("stitch_negative_start_accepted", "recording_stitcher.py",
     "if start < 0:", "if False:"),
    ("stitch_credit_gap_bounds_wrong", "recording_stitcher.py",
     "\"gap_start_s\": gap_start,", "\"gap_start_s\": gap_end,"),
]


def main(argv=None):
    out_dir = parse_out_dir(sys.argv[1:] if argv is None else argv)
    started = time.perf_counter()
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
            detected = proc.returncode != 0
            results.append({"mutant": mutant_id, "detected": detected,
                            "pytest_exit": proc.returncode,
                            "elapsed_s": round(elapsed, 3)})
            print(mutant_id, "detected" if detected else "SURVIVED")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    detected = sum(1 for r in results if r["detected"])
    report = {"mutants_total": len(results), "detected": detected,
              "caught": detected,
              "detection_rate": round(detected / len(results), 4) if results else 0,
              "kill_rate": round(detected / len(results), 4) if results else 0,
              "elapsed_s": round(time.perf_counter() - started, 3),
              "results": results}
    out = out_dir / "mutation_report.json"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"mutants_total": len(results), "detected": detected,
                      "detection_rate": report["detection_rate"],
                      "elapsed_s": report["elapsed_s"]}))
    return 0 if detected == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
