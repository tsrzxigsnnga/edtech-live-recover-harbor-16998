"""Standard library test runner for the behavior and integrity suites.

The suites in tests/ are plain no argument test functions with no
fixtures, so they run identically under pytest and under this runner.
audit_common prefers pytest when it is installed for the current
interpreter and falls back to this runner otherwise, which keeps
``bash audit/verify_all.sh`` working on a bare Python 3 install with
no network and no package install step. Every test function is really
executed; a failure prints the test id and the exception, and the exit
code is nonzero when any test fails or none are collected.
"""

import importlib.util
import inspect
import pathlib
import sys
import time
import traceback

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    return module


def main():
    # Mirror tests/conftest.py: environment/ holds the app package and
    # the seed module the suites import.
    sys.path.insert(0, str(ROOT / "environment"))
    sys.path.insert(0, str(ROOT))
    started = time.perf_counter()
    passed = 0
    failures = []
    for path in sorted((ROOT / "tests").glob("test_*.py")):
        module = load_module(path)
        for name, obj in vars(module).items():
            if not name.startswith("test_") or not callable(obj):
                continue
            if getattr(obj, "__module__", None) != module.__name__:
                continue
            if inspect.signature(obj).parameters:
                failures.append((path.name, name,
                                 "test takes arguments; needs pytest"))
                continue
            try:
                obj()
            except BaseException:  # noqa: BLE001 - report, then continue
                failures.append((path.name, name,
                                 traceback.format_exc(limit=3).strip()))
            else:
                passed += 1
    elapsed = time.perf_counter() - started
    for file_name, name, detail in failures:
        print("FAILED tests/%s::%s" % (file_name, name))
        print(detail)
    total = passed + len(failures)
    if total == 0:
        print("no tests collected")
        return 2
    if failures:
        print("%d failed, %d passed in %.2fs"
              % (len(failures), passed, elapsed))
        return 1
    print("%d passed in %.2fs" % (passed, elapsed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
