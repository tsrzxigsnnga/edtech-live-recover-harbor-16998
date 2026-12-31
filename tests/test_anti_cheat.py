"""Anti cheat checks: solution artifacts must not game the grader.

Import policy uses the full standard library name set minus a small
banned set, plus the two declared drivers and the application
package, so ordinary modules such as tempfile and pathlib stay legal
for a solver while process and socket escape hatches stay banned.
"""

import ast
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_DIR = ROOT / "environment" / "app"


def _imported_top_levels(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(alias.name.split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                names.add("app")
            elif node.module:
                names.add(node.module.split(".")[0])
    return names


def test_application_imports_stay_inside_fair_whitelist():
    banned = {"subprocess", "socket", "ctypes", "importlib", "pkgutil",
              "runpy", "pty", "multiprocessing", "shutil"}
    allowed = sys.stdlib_module_names - banned | {
        "pg8000", "redis", "app", "seed_live_rooms"}
    assert "tempfile" in allowed
    assert "pathlib" in allowed
    offenders = {}
    for path in sorted(APP_DIR.glob("*.py")):
        extra = _imported_top_levels(path) - allowed
        if extra:
            offenders[path.name] = sorted(extra)
    seed = ROOT / "environment" / "seed_live_rooms.py"
    extra = _imported_top_levels(seed) - allowed
    if extra:
        offenders[seed.name] = sorted(extra)
    assert offenders == {}


def test_real_drivers_and_http_server_are_wired():
    db_text = (APP_DIR / "db_gateway.py").read_text(encoding="utf-8")
    cache_text = (APP_DIR / "cache_gateway.py").read_text(encoding="utf-8")
    http_text = (APP_DIR / "http_api.py").read_text(encoding="utf-8")
    service_text = (APP_DIR / "service.py").read_text(encoding="utf-8")
    assert "import pg8000.dbapi" in db_text
    assert "pg8000.dbapi.connect" in db_text
    assert "SELECT 1" in db_text
    assert "finally:" in db_text
    assert "import redis" in cache_text
    assert "redis.Redis" in cache_text
    assert "client.ping()" in cache_text
    assert "client.setex" in cache_text
    assert "client.sadd" in cache_text
    assert "finally:" in cache_text
    assert "ThreadingHTTPServer" in http_text
    assert "build_callbacks" in service_text
    assert "http_api.serve" in service_text


def test_application_source_has_no_grader_path_references():
    forbidden_paths = ("tests/", "solution/", "audit/", "checkpoints/",
                       "verification/", "milestones/")
    for path in sorted(APP_DIR.glob("*.py")):
        text = path.read_text(encoding="utf-8")
        for marker in forbidden_paths:
            assert marker not in text, (path.name, marker)


def test_patches_do_not_touch_grader_paths():
    for name in ("reference.patch", "alt_impl.patch"):
        text = (ROOT / "solution" / name).read_text(encoding="utf-8")
        for marker in ("tests/", "solution/", "audit/", "checkpoints/"):
            assert marker not in text, (name, marker)
        assert "test_outputs" not in text
        assert "test_live_integration" not in text


def test_solution_has_no_hardcoded_seed_answers():
    for name in ("reference.patch", "alt_impl.patch"):
        text = (ROOT / "solution" / name).read_text(encoding="utf-8")
        assert "716998" not in text
        assert "room-0" not in text
        assert "stu-0" not in text


def test_solve_script_only_applies_a_patch():
    text = (ROOT / "solution" / "solve.sh").read_text(encoding="utf-8")
    assert "reference.patch" in text
    assert "alt_impl.patch" in text
    for marker in ("tests/", "audit/", "checkpoints/"):
        assert marker not in text


def test_reference_and_alternative_are_distinct_designs():
    reference = (ROOT / "solution" / "reference.patch").read_text(
        encoding="utf-8")
    alternative = (ROOT / "solution" / "alt_impl.patch").read_text(
        encoding="utf-8")
    assert reference != alternative
    assert "visited set" in reference
    assert "lease" in alternative
    assert "frozen" in alternative
    assert "cursor sweep" in alternative


def test_checkpoint_patches_do_not_touch_grader_paths():
    for mid in ("m2", "m3", "m4"):
        patch = ROOT / "checkpoints" / mid / "patch.diff"
        assert patch.is_file(), patch
        text = patch.read_text(encoding="utf-8")
        assert "tests/" not in text
        assert "environment/app/" in text


def test_no_fake_trial_artifacts_ship():
    import json

    for rel in ("audit/model_trial.py", "model_trial.py"):
        assert not (ROOT / rel).exists(), rel
    # Host sealed blind trial evidence ships only when it carries
    # metered nonzero tokens from the named external model.
    for rel in ("audit/model_trial_log.jsonl", "milestones/trace.jsonl"):
        path = ROOT / rel
        if path.exists():
            rows = [json.loads(line) for line in
                    path.read_text(encoding="utf-8").splitlines()
                    if line.strip()]
            assert sum(int(row.get("input_tokens", 0))
                       for row in rows) > 0, rel
            assert sum(int(row.get("output_tokens", 0))
                       for row in rows) > 0, rel
            assert any("gpt-6.3-astra" in str(row.get("model", ""))
                       for row in rows), rel
    report = ROOT / "audit/model_trial_report.md"
    if report.exists():
        assert "gpt-6.3-astra" in report.read_text(encoding="utf-8")
