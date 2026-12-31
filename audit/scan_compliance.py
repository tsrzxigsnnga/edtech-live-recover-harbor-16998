"""Compliance scan for the V3 live infrastructure contract.

Read only against the repository: results go to --out-dir when given,
so checkpoint verify scripts can run the scan without dirtying the
tree or rewriting manifest listed files.
"""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT, parse_out_dir

FORBIDDEN_PUNCT = ("\u2014", "\u2013", "\u2022", "\u2192")
BOLD_LABEL = re.compile(r"^- \*\*[^*]+\*\*:", re.MULTILINE)
FAKE_PHRASES = ("No database driver", "without a server",
                "hand rolled RESP", "hand-rolled RESP",
                "only the Python standard library",
                "standard library only", "zero network",
                "no database driver")
DOC_FILES = ("instruction.md", "README.md", "task.yaml",
             "LICENSE_AND_PROVENANCE.md", "docs/DESIGN.md",
             "fixtures/README.md", "audit/anti_cheat_audit.md")


def check(condition, label, hits):
    if not condition:
        hits.append(label)
    return condition


def scan():
    hits = []
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    check("pip install --no-cache-dir -r requirements.lock" in dockerfile,
          "dockerfile installs requirements.lock", hits)
    check("PYTHONDONTWRITEBYTECODE=1" in dockerfile
          and "PYTHONUNBUFFERED=1" in dockerfile,
          "dockerfile python env flags", hits)
    for allowed in ("COPY requirements.lock", "COPY environment",
                    "COPY db/init", "COPY fixtures",
                    "COPY instruction.md"):
        check(allowed in dockerfile, "dockerfile copies " + allowed, hits)
    for forbidden in ("COPY tests", "COPY verifier", "COPY solution",
                      "COPY checkpoints", "COPY audit",
                      "COPY verification"):
        check(forbidden not in dockerfile,
              "dockerfile excludes " + forbidden, hits)

    lock = (ROOT / "requirements.lock").read_text(encoding="utf-8")
    for pin in ("pg8000==1.31.2", "redis==5.2.1"):
        check(pin in lock, "requirements.lock pins " + pin, hits)

    compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    for required in ("postgres:16.4-alpine", "redis:7.2-alpine",
                     "pg_isready", "redis-cli", "driver: bridge",
                     "internal: true", "PGHOST: db", "REDIS_HOST: cache",
                     "API_BASE_URL: http://api:8080",
                     "REQUIRE_LIVE_INFRA:", "service_healthy"):
        check(required in compose, "compose has " + required, hits)
    check("network_mode: none" not in compose,
          "compose has no network_mode none", hits)
    for service in ("db:", "cache:", "api:", "solve:", "verify:"):
        check(re.search(r"^  " + service, compose, re.MULTILINE)
              is not None, "compose service " + service, hits)
    solve_block = compose.split("  solve:")[1].split("  verify:")[0]
    for forbidden in ("./tests", "./solution", "./audit",
                      "./checkpoints"):
        check(forbidden not in solve_block,
              "solve does not mount " + forbidden, hits)

    sql_files = sorted((ROOT / "db").rglob("*.sql"))
    check(len(sql_files) == 1
          and sql_files[0].parent == ROOT / "db" / "init",
          "single db/init sql file", hits)
    check(not (ROOT / "db" / "migrations").exists(),
          "no db/migrations duplicate tree", hits)
    check(not (ROOT / "environment" / "schema.sql").exists(),
          "no environment schema duplicate", hits)

    inventory = json.loads(
        (ROOT / "spdx_inventory.json").read_text(encoding="utf-8"))
    names = {entry["name"]: entry for entry in inventory["dependencies"]}
    check(names.get("pg8000", {}).get("license") == "BSD-3-Clause",
          "spdx pg8000 BSD-3-Clause", hits)
    check(names.get("redis", {}).get("license") == "MIT",
          "spdx redis MIT", hits)
    check(inventory.get("copyleft_count") == 0,
          "spdx copyleft count zero", hits)
    for entry in inventory["dependencies"]:
        license_name = entry["license"]
        check(not re.search(r"(^|[^A-Z])(A|L)?GPL", license_name),
              "spdx permissive " + entry["name"], hits)

    for rel in DOC_FILES:
        text = (ROOT / rel).read_text(encoding="utf-8")
        for mark in FORBIDDEN_PUNCT:
            check(mark not in text,
                  "doc %s free of forbidden punctuation" % rel, hits)
        check(BOLD_LABEL.search(text) is None,
              "doc %s free of bold label lists" % rel, hits)
        for phrase in FAKE_PHRASES:
            check(phrase not in text,
                  "doc %s free of fake phrase %s" % (rel, phrase), hits)

    for path in sorted((ROOT / "environment" / "app").glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for phrase in FAKE_PHRASES:
            check(phrase not in text,
                  "source %s free of fake phrase" % path.name, hits)

    anti = (ROOT / "tests" / "test_anti_cheat.py").read_text(
        encoding="utf-8")
    check("sys.stdlib_module_names" in anti,
          "anti cheat fair whitelist base", hits)
    check('"pg8000"' in anti and '"redis"' in anti,
          "anti cheat allows declared drivers", hits)
    check("\\brequests\\b" not in anti
          and "\\btests\\b" not in anti,
          "anti cheat has no bare word regex traps", hits)

    check(not (ROOT / "audit/model_trial.py").exists(),
          "absent fake trial audit/model_trial.py", hits)
    # Host sealed evidence may carry the real blind trial artifacts.
    # They are accepted only with metered nonzero token counts from
    # the named external model, never as zero token placeholders.
    for rel in ("audit/model_trial_log.jsonl", "milestones/trace.jsonl"):
        path = ROOT / rel
        if path.exists():
            rows = [json.loads(line) for line in
                    path.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            total_in = sum(int(row.get("input_tokens", 0)) for row in rows)
            total_out = sum(int(row.get("output_tokens", 0))
                            for row in rows)
            check(total_in > 0 and total_out > 0
                  and any("gpt-6.3-astra" in str(row.get("model", ""))
                          for row in rows),
                  "real metered trial evidence " + rel, hits)
    report = ROOT / "audit/model_trial_report.md"
    if report.exists():
        check("gpt-6.3-astra" in report.read_text(encoding="utf-8"),
              "real metered trial evidence audit/model_trial_report.md",
              hits)

    dag = json.loads((ROOT / "milestones" / "DAG.json").read_text(
        encoding="utf-8"))
    seen = set()
    for milestone in dag["milestones"]:
        check(milestone["checkpoint"].startswith("checkpoints/"),
              "dag checkpoint dir " + milestone["id"], hits)
        for dep in milestone["depends_on"]:
            check(dep in seen, "dag acyclic at " + milestone["id"], hits)
        seen.add(milestone["id"])
        verify = ROOT / milestone["checkpoint"] / "verify.sh"
        check(verify.is_file(), "checkpoint verify.sh " + milestone["id"],
              hits)
        if verify.is_file():
            text = verify.read_text(encoding="utf-8")
            check("export PYTHONDONTWRITEBYTECODE=1" in text,
                  "verify.sh bytecode flag " + milestone["id"], hits)
            check("python3 -B" in text,
                  "verify.sh python -B " + milestone["id"], hits)
            check("| tail" not in text and "| head" not in text,
                  "verify.sh no pipe swallow " + milestone["id"], hits)

    key_pattern = re.compile(
        r"\b(?:ghp|gho)_[A-Za-z0-9]{20,}\b|BEGIN [A-Z ]*PRIVATE KEY")
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.suffix not in (".py", ".md", ".txt", ".yml", ".yaml",
                               ".json", ".sql", ".sh"):
            continue
        if key_pattern.search(path.read_text(
                encoding="utf-8", errors="ignore")):
            hits.append("key pattern in "
                        + str(path.relative_to(ROOT)))
    return hits


def main(argv=None):
    out_dir = parse_out_dir(sys.argv[1:] if argv is None else argv)
    hits = scan()
    lines = ["compliance scan: V3 live infrastructure contract",
             "violations: %d" % len(hits)]
    lines += ["violation: " + hit for hit in hits]
    lines.append("result: " + ("PASS" if not hits else "FAIL"))
    (out_dir / "compliance_scan.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if not hits else 1


if __name__ == "__main__":
    raise SystemExit(main())
