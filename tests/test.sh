#!/bin/sh
set -eu
export PYTHONDONTWRITEBYTECODE=1
cd "$(dirname "$0")/.."
if python3 -B -c "import pytest" 2>/dev/null; then
  python3 -B -m pytest tests/ -q -p no:cacheprovider
else
  python3 -B audit/run_tests_stdlib.py
fi
