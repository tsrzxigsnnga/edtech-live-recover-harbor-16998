#!/usr/bin/env bash
set -euo pipefail
script_dir="$(cd "$(dirname "$0")" && pwd)"
repo_root="$(cd "$script_dir/.." && pwd)"
target_root="${1:-$repo_root}"
if [ "${ALT:-0}" = "1" ]; then
  patch_file="$script_dir/alt_impl.patch"
  label="alt_impl"
else
  patch_file="$script_dir/reference.patch"
  label="reference"
fi
PATCH_FILE="$patch_file" TARGET_ROOT="$target_root" python3 - <<'PYEOF'
import os
import pathlib
import re
import sys

patch_path = pathlib.Path(os.environ["PATCH_FILE"])
target = pathlib.Path(os.environ["TARGET_ROOT"]).resolve()
lines = patch_path.read_text(encoding="utf-8").splitlines()
files = []
current = None
hunk = None
for line in lines:
    if line.startswith("diff --git "):
        current = {"path": None, "hunks": []}
        files.append(current)
        hunk = None
    elif line.startswith("+++ b/") and current is not None:
        current["path"] = line[6:]
    elif line.startswith("@@ ") and current is not None:
        match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
        if not match:
            sys.exit("unparsable hunk header: " + line)
        hunk = {"start": int(match.group(1)), "old": [], "new": []}
        current["hunks"].append(hunk)
    elif hunk is not None and line[:1] in (" ", "-", "+"):
        tag, body = line[0], line[1:]
        if tag in (" ", "-"):
            hunk["old"].append(body)
        if tag in (" ", "+"):
            hunk["new"].append(body)
    elif line.startswith("\\"):
        continue

for entry in files:
    rel = entry["path"]
    if not rel or rel.startswith("/") or ".." in pathlib.Path(rel).parts:
        sys.exit("unsafe patch path: %r" % rel)
    destination = target / rel
    original = destination.read_text(encoding="utf-8").splitlines()
    updated = list(original)
    offset = 0
    for hunk in entry["hunks"]:
        start = hunk["start"] - 1 + offset
        segment = updated[start:start + len(hunk["old"])]
        if segment != hunk["old"]:
            sys.exit("patch context mismatch in " + rel)
        updated[start:start + len(hunk["old"])] = hunk["new"]
        offset += len(hunk["new"]) - len(hunk["old"])
    destination.write_text("\n".join(updated) + "\n", encoding="utf-8")
print("applied %d file patches" % len(files))
PYEOF
echo "$label recovery patch applied to $target_root"
