"""Shared helpers for audit scripts. Standard library only."""

import importlib.util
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
        ".git", ".venv", "venv", "__pycache__", ".pytest_cache", "*.pyc"))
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
    # Prefer pytest when installed for this interpreter. On a bare
    # Python install (no venv, no network) fall back to the stdlib
    # runner, which executes the same plain test functions for real.
    # Without this, a missing pytest made every scenario exit 1:
    # reference and alt_impl looked broken and nop, mutants, and
    # negative controls passed for the wrong reason.
    if importlib.util.find_spec("pytest") is not None:
        cmd = [sys.executable, "-m", "pytest", "tests/", "-q"]
        if extra:
            cmd += extra
    else:
        cmd = [sys.executable, "audit/run_tests_stdlib.py"]
    start = time.perf_counter()
    proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True)
    elapsed = time.perf_counter() - start
    return proc, elapsed
