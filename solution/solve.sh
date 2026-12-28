#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
if git apply --check -p1 solution/reference.patch 2>/dev/null; then
  git apply -p1 solution/reference.patch
else
  patch -p1 < solution/reference.patch
fi
echo "reference recovery patch applied"
