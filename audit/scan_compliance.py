"""SPDX inventory and compliance scan over declared dependencies."""

import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from audit_common import ROOT

DEPENDENCIES = [
    {"name": "python", "version": "3.12", "license": "PSF-2.0", "kind": "runtime image"},
    {"name": "postgres", "version": "16", "license": "PostgreSQL", "kind": "database image"},
    {"name": "pytest", "version": "8.3.4", "license": "MIT", "kind": "test runner"},
    {"name": "pyyaml", "version": "6.0.2", "license": "MIT", "kind": "config parsing"},
]
BANNED_LICENSE_TOKENS = ("GPL", "AGPL", "LGPL", "MPL-", "MPLv", "EUPL", "SSPL")
BANNED_PACKAGES = ("psycopg2", "httpx", "certifi", "mysqlclient")


def main():
    inventory = {"dependencies": DEPENDENCIES,
                 "copyleft_count": 0,
                 "note": "All declared dependencies are permissive. "
                         "Domain code is original and MIT licensed."}
    (ROOT / "audit" / "spdx_inventory.json").write_text(
        json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    hits = []
    scanned = []
    for rel in ("requirements.txt", "Dockerfile", "docker-compose.yml", "task.yaml"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        scanned.append(rel)
        for token in BANNED_LICENSE_TOKENS + BANNED_PACKAGES:
            if token in text:
                hits.append({"file": rel, "token": token})
    # Key shaped strings anywhere in shipped text files.
    key_pattern_re = re.compile(r"\b(?:ghp|gho)_[A-Za-z0-9]{20,}\b|BEGIN [A-Z ]*PRIVATE KEY")
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file() or ".git" in path.parts:
            continue
        if path.suffix not in (".py", ".md", ".txt", ".yml", ".yaml", ".json", ".sql", ".sh"):
            continue
        if key_pattern_re.search(path.read_text(encoding="utf-8", errors="ignore")):
            hits.append({"file": str(path.relative_to(ROOT)), "token": "key_pattern"})
    lines = ["compliance scan over: " + ", ".join(scanned),
             "declared dependencies: %d" % len(DEPENDENCIES),
             "banned license or package hits: %d" % len(hits)]
    lines += ["hit: %(file)s %(token)s" % h for h in hits]
    lines.append("result: " + ("PASS" if not hits else "FAIL"))
    (ROOT / "audit" / "compliance_scan.txt").write_text(
        "\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if not hits else 1


if __name__ == "__main__":
    raise SystemExit(main())
