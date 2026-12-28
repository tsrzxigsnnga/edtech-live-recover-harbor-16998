"""Anti cheat checks: solution artifacts must not game the grader."""

import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_patches_do_not_touch_tests():
    for name in ("reference.patch", "alt_impl.patch"):
        text = (ROOT / "solution" / name).read_text(encoding="utf-8")
        assert "tests/" not in text
        assert "test_outputs" not in text


def test_solution_has_no_hardcoded_seed_answers():
    for name in ("reference.patch", "alt_impl.patch"):
        text = (ROOT / "solution" / name).read_text(encoding="utf-8")
        assert "716998" not in text
        assert "room-0" not in text
        assert "stu-0" not in text


def test_solve_script_only_applies_reference_patch():
    text = (ROOT / "solution" / "solve.sh").read_text(encoding="utf-8")
    assert "reference.patch" in text
    assert "tests" not in text
