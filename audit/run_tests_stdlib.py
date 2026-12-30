"""Standard library test runner for the suites in tests/.

The suites are plain no argument test functions, so they run
identically under pytest and under this runner. Live integration
tests raise a skip exception when no infra is configured, which this
runner reports as skipped rather than passed or failed.
"""

import importlib.util
import inspect
import pathlib
import sys
import time
import traceback
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent


def load_module(path):
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    return module


def main():
    sys.path.insert(0, str(ROOT / "environment"))
    sys.path.insert(0, str(ROOT))
    started = time.perf_counter()
    passed = 0
    skipped = 0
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
            except unittest.SkipTest:
                skipped += 1
            except BaseException:
                # pytest.skip raises a Skipped exception class that is
                # not unittest.SkipTest; recognize it by name.
                if type(sys.exc_info()[1]).__name__ == "Skipped":
                    skipped += 1
                else:
                    failures.append(
                        (path.name, name,
                         traceback.format_exc(limit=3).strip()))
            else:
                passed += 1
    elapsed = time.perf_counter() - started
    for file_name, name, detail in failures:
        print("FAILED tests/%s::%s" % (file_name, name))
        print(detail)
    total = passed + skipped + len(failures)
    if total == 0:
        print("no tests collected")
        return 2
    if failures:
        print("%d failed, %d passed, %d skipped in %.2fs"
              % (len(failures), passed, skipped, elapsed))
        return 1
    print("%d passed, %d skipped in %.2fs" % (passed, skipped, elapsed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
