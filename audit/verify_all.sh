#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/.."
tmp_out=$(mktemp)
trap 'rm -f "$tmp_out"' EXIT INT TERM
if python3 -B audit/verify_all.py "$@" > "$tmp_out" 2>&1; then
  cat "$tmp_out"
else
  status=$?
  cat "$tmp_out"
  exit "$status"
fi
