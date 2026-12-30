#!/bin/sh
# Checkpoint M2 verification. Exit codes are checked explicitly;
# output is redirected to temp files first, never piped.
set -u
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/../.."
tmp_dir=$(mktemp -d)
trap 'rm -rf "$tmp_dir"' EXIT INT TERM
python3 -B audit/milestone_probe.py > "$tmp_dir/probe.json" 2> "$tmp_dir/probe.err"
probe_status=$?
if [ "$probe_status" -ne 0 ]; then
  cat "$tmp_dir/probe.err"
  echo "checkpoint M2 probe failed with exit $probe_status"
  exit 1
fi
python3 -B -c "import json, sys; measured = json.load(open(sys.argv[1])); expected = json.load(open(sys.argv[2])); sys.exit(0 if measured == expected else 1)" "$tmp_dir/probe.json" checkpoints/m2/state.json > "$tmp_dir/compare.out" 2> "$tmp_dir/compare.err"
compare_status=$?
if [ "$compare_status" -ne 0 ]; then
  cat "$tmp_dir/probe.json"
  echo "checkpoint M2 state mismatch"
  exit 1
fi
python3 -B audit/scan_compliance.py --out-dir "$tmp_dir" > "$tmp_dir/scan.out" 2> "$tmp_dir/scan.err"
scan_status=$?
cat "$tmp_dir/scan.out"
if [ "$scan_status" -ne 0 ]; then
  cat "$tmp_dir/scan.err"
  echo "checkpoint M2 compliance scan failed"
  exit 1
fi
echo "checkpoint M2 verified"
