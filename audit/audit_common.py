"""Shared helpers for audit scripts."""

import importlib.util
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent

OFFLINE_ENV_DROP = ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER",
                    "PGPASSWORD", "REDIS_HOST", "REDIS_PORT",
                    "REQUIRE_LIVE_INFRA", "API_BASE_URL")


def offline_env():
    env = dict(os.environ)
    for key in OFFLINE_ENV_DROP:
        env.pop(key, None)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def fresh_copy():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="harbor16998_"))
    work = tmp / "repo"
    shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(
        ".git", ".venv", "venv", "__pycache__", ".pytest_cache",
        ".ruff_cache", "*.pyc"))
    return tmp, work


def _apply_unified_diff(work, patch):
    """Apply a modify only unified diff with the standard library."""
    files = []
    current = None
    hunk = None
    for line in patch.read_text(encoding="utf-8").splitlines():
        if line.startswith("diff --git "):
            current = {"path": None, "hunks": []}
            files.append(current)
            hunk = None
        elif line.startswith("+++ b/") and current is not None:
            current["path"] = line[6:]
        elif line.startswith("@@ ") and current is not None:
            match = re.match(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", line)
            if not match:
                raise ValueError("unparsable hunk header: " + line)
            hunk = {"start": int(match.group(1)), "old": [], "new": []}
            current["hunks"].append(hunk)
        elif hunk is not None and line[:1] in (" ", "-", "+"):
            tag, body = line[0], line[1:]
            if tag in (" ", "-"):
                hunk["old"].append(body)
            if tag in (" ", "+"):
                hunk["new"].append(body)
    for entry in files:
        rel = entry["path"]
        if not rel or rel.startswith("/") or ".." in pathlib.Path(rel).parts:
            raise ValueError("unsafe patch path: %r" % rel)
        destination = work / rel
        updated = destination.read_text(encoding="utf-8").splitlines()
        offset = 0
        for hunk in entry["hunks"]:
            start = hunk["start"] - 1 + offset
            if updated[start:start + len(hunk["old"])] != hunk["old"]:
                raise ValueError("patch context mismatch in " + rel)
            updated[start:start + len(hunk["old"])] = hunk["new"]
            offset += len(hunk["new"]) - len(hunk["old"])
        destination.write_text("\n".join(updated) + "\n",
                               encoding="utf-8")
    return len(files)


def apply_patch(work, patch_rel):
    patch = work / patch_rel
    proc = subprocess.run(["git", "apply", "-p1", str(patch)], cwd=work,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        try:
            count = _apply_unified_diff(work, patch)
            proc = subprocess.CompletedProcess(
                proc.args, 0, stdout="applied %d file patches" % count,
                stderr="")
        except Exception as exc:
            proc = subprocess.CompletedProcess(
                proc.args, 1, stdout="", stderr=str(exc))
    return proc


def run_pytest(work, extra=None):
    """Run the suite offline; live tests skip without infra env."""
    if importlib.util.find_spec("pytest") is not None:
        cmd = [sys.executable, "-B", "-m", "pytest", "tests/", "-q",
               "-p", "no:cacheprovider"]
        if extra:
            cmd += extra
    else:
        cmd = [sys.executable, "-B", "audit/run_tests_stdlib.py"]
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True,
                          env=offline_env())
    elapsed = time.perf_counter() - start
    return proc, elapsed


def parse_out_dir(argv, default_name="audit"):
    """Resolve --out-dir <dir> so scans can stay read only."""
    out = None
    args = list(argv)
    while args:
        arg = args.pop(0)
        if arg == "--out-dir" and args:
            out = pathlib.Path(args.pop(0))
        elif arg.startswith("--out-dir="):
            out = pathlib.Path(arg.split("=", 1)[1])
    if out is None:
        out = ROOT / default_name
    out.mkdir(parents=True, exist_ok=True)
    return out
