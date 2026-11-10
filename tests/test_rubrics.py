"""Plain-assert tests for pipeline.rubrics, the shared rubric format.

Scoring is the part worth guarding. A rubric that loads but scores wrongly is
worse than one that fails to load, because the number it produces looks like
a measurement. The three rules it has to get right:

  - a criterion nobody evaluated is left out of the mean, not counted zero
  - a blocking criterion below full marks fails the case whatever the mean says
  - the version travels with the score, because a score without its ruler
    cannot be compared to anything

Run with: python tests/test_rubrics.py
"""
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import rubrics  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


def _rubric(criteria, threshold=0.8):
    return {
        "rubric": "demo",
        "version": "1.0.0",
        "applies_to": "demo.skill",
        "threshold": {"pass": threshold},
        "criteria": criteria,
    }


def _criterion(cid, weight=1, blocking=False, kind=rubrics.DETERMINISTIC):
    out = {"id": cid, "title": cid.replace("_", " "), "kind": kind, "weight": weight}
    if blocking:
        out["blocking"] = True
    if kind == rubrics.DETERMINISTIC:
        out["check"] = "non_empty"
    else:
        out["question"] = "is it?"
    return out


@contextmanager
def _rubric_dir(files):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for name, body in files.items():
            (root / f"{name}.json").write_text(
                body if isinstance(body, str) else json.dumps(body), encoding="utf-8"
            )
        with _patched(rubrics, "RUBRIC_DIR", root):
            yield root


# --- scoring --------------------------------------------------------------


def test_the_score_is_weighted_not_averaged():
    rubric = _rubric([_criterion("a", weight=3), _criterion("b", weight=1)])
    verdict = rubrics.score(rubric, {"a": 1.0, "b": 0.0})
    assert verdict["score"] == 0.75, verdict["score"]


def test_a_criterion_nobody_evaluated_is_not_a_zero():
    # The whole point of running without --live: skipping the judge must not
    # look like the output failing the judge.
    rubric = _rubric([_criterion("checked"), _criterion("judged", kind=rubrics.JUDGED)])
    verdict = rubrics.score(rubric, {"checked": 1.0})
    assert verdict["score"] == 1.0, verdict["score"]
    assert verdict["passed"] is True
    assert verdict["not_evaluated"] == ["judged"], verdict["not_evaluated"]
    assert verdict["weight_evaluated"] == 0.5, verdict["weight_evaluated"]


def test_a_failed_blocking_criterion_fails_the_case_outright():
    rubric = _rubric(
        [_criterion("contract", weight=1, blocking=True), _criterion("prose", weight=99)]
    )
    verdict = rubrics.score(rubric, {"contract": 0.0, "prose": 1.0})
    assert verdict["score"] > 0.8, verdict["score"]
    assert verdict["passed"] is False
    assert verdict["failed_blocking"] == ["contract"], verdict["failed_blocking"]


def test_a_blocking_criterion_scored_half_still_blocks():
    rubric = _rubric([_criterion("contract", blocking=True)])
    verdict = rubrics.score(rubric, {"contract": 0.5})
    assert verdict["passed"] is False, "half marks cleared a blocking criterion"


def test_scores_outside_the_range_are_clamped_not_trusted():
    rubric = _rubric([_criterion("a")])
    assert rubrics.score(rubric, {"a": 7.0})["score"] == 1.0
    assert rubrics.score(rubric, {"a": -3.0})["score"] == 0.0


def test_a_case_where_nothing_ran_does_not_pass():
    rubric = _rubric([_criterion("a")])
    verdict = rubrics.score(rubric, {})
    assert verdict["passed"] is False, "an empty score sheet passed"
    assert verdict["score"] == 0.0


def test_the_threshold_is_inclusive():
    rubric = _rubric([_criterion("a"), _criterion("b")], threshold=0.5)
    assert rubrics.score(rubric, {"a": 1.0, "b": 0.0})["passed"] is True


# --- graded scales --------------------------------------------------------


def _graded(criteria, threshold=3.0, critical_below=None):
    rubric = _rubric(criteria, threshold=threshold)
    rubric["scale"] = {
        "max": 4,
        "anchors": {
            "0": "missing or wrong",
            "1": "major deficiencies",
            "2": "partially meets",
            "3": "meets with minor issues",
            "4": "strong",
        },
    }
    if critical_below is not None:
        rubric["threshold"]["critical_below"] = critical_below
    return rubric


def test_a_rubric_with_no_scale_still_scores_out_of_one():
    assert rubrics.scale_max(_rubric([_criterion("a")])) == 1.0


def test_a_graded_rubric_scores_on_its_own_scale():
    rubric = _graded([_criterion("a", weight=3), _criterion("b", weight=1)])
    verdict = rubrics.score(rubric, {"a": 4, "b": 0})
    assert verdict["score"] == 3.0, verdict["score"]
    assert verdict["scale_max"] == 4
    assert verdict["passed"] is True, "3.0 of 4 should clear a 3.0 threshold"


def test_scores_are_clamped_to_the_declared_scale_not_to_one():
    rubric = _graded([_criterion("a")])
    assert rubrics.score(rubric, {"a": 3})["score"] == 3.0, "a 3 was squashed to 1"
    assert rubrics.score(rubric, {"a": 99})["score"] == 4.0


def test_a_criterion_below_its_minimum_fails_however_good_the_mean():
    # The worked example's rule: weighted >= 3.0 AND objective preservation
    # >= 3. The second clause has to be able to sink a case on its own.
    rubric = _graded(
        [
            {**_criterion("objective_preservation", weight=30), "minimum": 3},
            _criterion("everything_else", weight=70),
        ]
    )
    verdict = rubrics.score(rubric, {"objective_preservation": 2, "everything_else": 4})
    assert verdict["score"] >= 3.0, verdict["score"]
    assert verdict["passed"] is False, "a 2 cleared a minimum of 3"
    assert verdict["failed_blocking"] == ["objective_preservation"]


def test_a_criterion_at_its_minimum_passes():
    rubric = _graded([{**_criterion("a"), "minimum": 3}])
    assert rubrics.score(rubric, {"a": 3})["passed"] is True, "the floor is inclusive"


def test_a_zero_anywhere_is_a_critical_failure():
    rubric = _graded(
        [_criterion("a", weight=99), _criterion("b", weight=1)], critical_below=1
    )
    verdict = rubrics.score(rubric, {"a": 4, "b": 0})
    assert verdict["score"] > 3.0, verdict["score"]
    assert verdict["passed"] is False, "a zero was averaged away"
    assert verdict["critical"] == ["b"], verdict["critical"]


def test_a_one_is_not_a_critical_failure():
    rubric = _graded([_criterion("a")], critical_below=1)
    assert rubrics.score(rubric, {"a": 1})["critical"] == []


def test_blocking_means_full_marks_on_whatever_scale():
    rubric = _graded([_criterion("a", blocking=True)])
    assert rubrics.score(rubric, {"a": 3})["passed"] is False, "3 of 4 cleared blocking"
    assert rubrics.score(rubric, {"a": 4})["passed"] is True


def test_the_anchors_are_handed_over_in_numeric_order():
    rubric = _graded([_criterion("a")])
    lines = rubrics.anchor_lines(rubric)
    assert lines[0].startswith("0 ="), lines
    assert lines[-1].startswith("4 ="), lines


def test_a_threshold_above_the_scale_is_refused():
    with _rubric_dir({"broken": _graded([_criterion("a")], threshold=9)}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "nothing could ever pass" in str(exc), str(exc)
        else:
            raise AssertionError("a rubric nothing could pass loaded")


def test_a_minimum_above_the_scale_is_refused():
    rubric = _graded([{**_criterion("a"), "minimum": 7}])
    with _rubric_dir({"broken": rubric}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "tops out" in str(exc), str(exc)
        else:
            raise AssertionError("an unreachable minimum loaded")


def test_blocking_and_minimum_together_are_refused():
    rubric = _graded([{**_criterion("a", blocking=True), "minimum": 2}])
    with _rubric_dir({"broken": rubric}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "both blocking and minimum" in str(exc), str(exc)
        else:
            raise AssertionError("a criterion with two conflicting floors loaded")


def test_a_non_numeric_anchor_is_refused():
    rubric = _graded([_criterion("a")])
    rubric["scale"]["anchors"]["excellent"] = "very good indeed"
    with _rubric_dir({"broken": rubric}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "not a number" in str(exc), str(exc)
        else:
            raise AssertionError("an unscoreable anchor loaded")


# --- the format -----------------------------------------------------------


def test_the_stamp_carries_the_version():
    assert rubrics.stamp(_rubric([_criterion("a")])) == "demo@1.0.0"


def test_a_rubric_missing_its_version_is_refused():
    broken = _rubric([_criterion("a")])
    del broken["version"]
    with _rubric_dir({"broken": broken}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "version" in str(exc), str(exc)
        else:
            raise AssertionError("an unversioned rubric loaded")


def test_two_criteria_cannot_share_an_id():
    broken = _rubric([_criterion("a"), _criterion("a")])
    with _rubric_dir({"broken": broken}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "share the id" in str(exc), str(exc)
        else:
            raise AssertionError("duplicate criterion ids loaded")


def test_a_deterministic_criterion_without_a_check_is_refused():
    criterion = _criterion("a")
    del criterion["check"]
    with _rubric_dir({"broken": _rubric([criterion])}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "names no check" in str(exc), str(exc)
        else:
            raise AssertionError("a checkless deterministic criterion loaded")


def test_a_judged_criterion_without_a_question_is_refused():
    criterion = _criterion("a", kind=rubrics.JUDGED)
    del criterion["question"]
    with _rubric_dir({"broken": _rubric([criterion])}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "asks no question" in str(exc), str(exc)
        else:
            raise AssertionError("a questionless judged criterion loaded")


def test_a_criterion_cannot_be_both_kinds():
    criterion = _criterion("a", kind=rubrics.JUDGED)
    criterion["check"] = "non_empty"
    with _rubric_dir({"broken": _rubric([criterion])}):
        try:
            rubrics.load("broken")
        except rubrics.RubricError as exc:
            assert "pick one kind" in str(exc), str(exc)
        else:
            raise AssertionError("a criterion loaded as both kinds")


def test_an_unknown_rubric_names_the_ones_that_exist():
    with _rubric_dir({"real": _rubric([_criterion("a")])}):
        try:
            rubrics.load("imaginary")
        except rubrics.RubricError as exc:
            assert "real" in str(exc), str(exc)
        else:
            raise AssertionError("an unknown rubric loaded")


# --- the rubrics actually shipped ----------------------------------------


def test_every_shipped_rubric_loads():
    names = rubrics.available()
    assert names, "no rubrics in config/rubrics/"
    for name in names:
        rubric = rubrics.load(name)
        assert rubric["criteria"], name


def test_every_shipped_rubric_can_fail_a_case_on_its_own():
    # A rubric whose only route to failure is the weighted mean can be passed
    # by averaging over a contract violation, which is not a judgement anyone
    # should ship. There are three legitimate routes -- a blocking criterion,
    # an explicit per-criterion minimum, or a critical-failure floor -- and a
    # rubric has to have at least one.
    for name in rubrics.available():
        rubric = rubrics.load(name)
        floors = [
            c["id"]
            for c in rubric["criteria"]
            if rubrics.minimum_for(c, rubric) is not None
        ]
        critical = rubric["threshold"].get("critical_below") is not None
        assert floors or critical, (
            f"{name} can only fail on the weighted mean: no blocking criterion, "
            "no minimum, no critical_below"
        )


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:
            failures.append((test.__name__, exc))
            print(f"FAIL: {test.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS: {test.__name__}")

    print(f"\n{len(tests) - len(failures)}/{len(tests)} tests passed.")
    if failures:
        print(f"{len(failures)} failed: " + ", ".join(name for name, _ in failures))
        sys.exit(1)
