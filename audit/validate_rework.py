"""Measured V3 rework validation against the shipped tree.

Every number is computed from files on disk at run time. The report
goes to --out-dir when given, otherwise to audit/.
"""

import difflib
import json
import pathlib
import re
import subprocess
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, parse_out_dir
import call_graph
import scan_compliance

SPOILER_WORDS = re.compile(
    r"\b(bug|defect|broken|stale redirect|must fix|todo|fixme)\b",
    re.IGNORECASE)


def main(argv=None):
    out_dir = parse_out_dir(sys.argv[1:] if argv is None else argv)
    graph = call_graph.report()
    compliance_hits = scan_compliance.scan()
    reference = (ROOT / "solution" / "reference.patch").read_text(
        encoding="utf-8")
    alternative = (ROOT / "solution" / "alt_impl.patch").read_text(
        encoding="utf-8")
    similarity = difflib.SequenceMatcher(
        None, reference.splitlines(), alternative.splitlines()).ratio()
    apply_exits = {}
    for name in ("reference.patch", "alt_impl.patch"):
        proc = subprocess.run(
            ["git", "apply", "--check", "solution/" + name],
            cwd=ROOT, capture_output=True, text=True)
        apply_exits[name] = proc.returncode
    spoiler_hits = []
    for path in sorted((ROOT / "environment" / "app").glob("*.py")):
        if SPOILER_WORDS.search(path.read_text(encoding="utf-8")):
            spoiler_hits.append(path.name)
    sql_files = [str(path.relative_to(ROOT))
                 for path in sorted((ROOT / "db").rglob("*.sql"))]
    checks = {
        "src_files_at_least_14": graph["src_files"] >= 14,
        "src_bytes_at_least_55000": graph["src_bytes"] >= 55000,
        "duplicate_line_rate_at_most_020":
            graph["duplicate_line_rate"] <= 0.20,
        "zero_orphan_modules": graph["orphan_count"] == 0,
        "runtime_coverage_complete": not graph["unexecuted_modules"],
        "zero_duplicate_files": not graph["duplicate_files"],
        "compliance_clean": not compliance_hits,
        "patch_similarity_below_045": similarity < 0.45,
        "patches_apply_clean": all(
            code == 0 for code in apply_exits.values()),
        "zero_spoiler_hits": not spoiler_hits,
        "single_db_init_sql": sql_files == ["db/init/001_schema.sql"],
        "live_integration_present":
            (ROOT / "tests" / "test_live_integration.py").is_file(),
        # Real host sealed trial evidence is metered and checked by
        # the compliance scan; the fake trial script must stay absent.
        "no_fake_trial_artifacts":
            not (ROOT / "audit/model_trial.py").exists()
            and not (ROOT / "model_trial.py").exists(),
    }
    report = {
        "version": "3.0.0",
        "src_files": graph["src_files"],
        "src_bytes": graph["src_bytes"],
        "duplicate_line_rate": graph["duplicate_line_rate"],
        "orphan_modules": graph["orphan_modules"],
        "unexecuted_modules": graph["unexecuted_modules"],
        "duplicate_files": graph["duplicate_files"],
        "compliance_violations": compliance_hits,
        "patch_similarity": round(similarity, 4),
        "patch_apply_check_exits": apply_exits,
        "spoiler_hits": spoiler_hits,
        "sql_files": sql_files,
        "checks": checks,
        "checks_passed": sum(1 for ok in checks.values() if ok),
        "checks_total": len(checks),
        "all_pass": all(checks.values()),
    }
    (out_dir / "rework_validation.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    lines = ["rework validation version 3.0.0",
             "src_files: %d" % report["src_files"],
             "src_bytes: %d" % report["src_bytes"],
             "duplicate_line_rate: %.4f" % report["duplicate_line_rate"],
             "orphan_modules: %d" % len(report["orphan_modules"]),
             "patch_similarity: %.4f" % report["patch_similarity"],
             "checks: %d/%d" % (report["checks_passed"],
                                report["checks_total"]),
             "result: " + ("PASS" if report["all_pass"] else "FAIL")]
    (out_dir / "rework_validation.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if report["all_pass"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
