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


def test_reference_and_alternative_are_distinct_designs():
    reference = (ROOT / "solution" / "reference.patch").read_text(encoding="utf-8")
    alternative = (ROOT / "solution" / "alt_impl.patch").read_text(encoding="utf-8")
    assert reference != alternative
    # Each design names its own mechanism in its module docstrings.
    assert "visited set" in reference
    assert "lease" in alternative
    assert "frozen" in alternative
    assert "cursor sweep" in alternative


def test_checkpoint_patches_do_not_touch_tests():
    for mid in ("m2", "m3", "m4"):
        patch = ROOT / "checkpoints" / mid / "patch.diff"
        assert patch.is_file(), patch
        text = patch.read_text(encoding="utf-8")
        assert "tests/" not in text
        assert "environment/app/" in text
