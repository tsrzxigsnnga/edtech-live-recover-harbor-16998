"""Shared helpers for audit scripts. Standard library only."""

import pathlib
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent


def fresh_copy():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="harbor16998_"))
    work = tmp / "repo"
    shutil.copytree(ROOT, work, ignore=shutil.ignore_patterns(
        ".git", "__pycache__", ".pytest_cache", "*.pyc"))
    return tmp, work


def apply_patch(work, patch_rel):
    patch = work / patch_rel
    proc = subprocess.run(["git", "apply", "-p1", str(patch)], cwd=work,
                          capture_output=True, text=True)
    if proc.returncode != 0:
        proc = subprocess.run(["patch", "-p1", "-i", str(patch)], cwd=work,
                              capture_output=True, text=True)
    return proc


def run_pytest(work, extra=None):
    cmd = [sys.executable, "-m", "pytest", "tests/", "-q"]
    if extra:
        cmd += extra
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    elapsed = time.perf_counter() - start
    return proc, elapsed
