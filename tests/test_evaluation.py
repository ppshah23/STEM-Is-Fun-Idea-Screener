"""Plain-assert tests for pipeline.evaluation, the rubric runner.

Two things to protect. First the checks themselves: each one is a claim about
an artifact, and a check that silently passes bad output is worse than no
check, so every one is tested against something it should catch as well as
something it should not.

Second, the runner's honesty. Without --live the judged criteria must come
back *not evaluated* rather than zero, a case that cannot be set up must be
reported rather than skipped, and a case marked `expect: fail` must count as
correct behaviour when it fails. A suite that always says everything is fine
is the failure mode this whole framework exists to avoid.

Nothing here calls a model: the judge is stubbed, and the deterministic
checks never could.

Run with: python tests/test_evaluation.py
"""
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import evaluation, rubrics  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


def _run(check, output, **args):
    return evaluation.CHECKS[check](output, args, {})


# --- the checks -----------------------------------------------------------


def test_required_fields_names_what_is_missing():
    score, evidence = _run("required_fields", {"a": 1}, fields=["a", "b.c"])
    assert score == 0.0
    assert "b.c" in evidence, evidence


def test_required_fields_reads_dotted_paths():
    score, _ = _run("required_fields", {"b": {"c": 1}}, fields=["b.c"])
    assert score == 1.0


def test_non_empty_rejects_whitespace():
    assert _run("non_empty", {"s": "   "}, path="s")[0] == 0.0
    assert _run("non_empty", {"s": "x"}, path="s")[0] == 1.0


def test_non_empty_rejects_an_empty_list():
    assert _run("non_empty", {"xs": []}, path="xs")[0] == 0.0


def test_min_items_counts():
    assert _run("min_items", {"xs": [1, 2]}, path="xs", count=3)[0] == 0.0
    assert _run("min_items", {"xs": [1, 2, 3]}, path="xs", count=3)[0] == 1.0


def test_enum_reports_the_value_it_found():
    score, evidence = _run("enum", {"v": "maybe"}, path="v", values=["yes", "no"])
    assert score == 0.0
    assert "maybe" in evidence, evidence


def test_in_range_rejects_a_boolean_dressed_as_a_number():
    # bool is an int in Python, so a naive check passes True as a score of 1.
    assert _run("in_range", {"n": True}, path="n", min=0, max=100)[0] == 0.0


def test_in_range_bounds_both_ends():
    assert _run("in_range", {"n": -1}, path="n", min=0, max=100)[0] == 0.0
    assert _run("in_range", {"n": 101}, path="n", min=0, max=100)[0] == 0.0
    assert _run("in_range", {"n": 50}, path="n", min=0, max=100)[0] == 1.0


def test_counts_match_catches_a_plan_that_disagrees_with_itself():
    output = {"total": 5, "days": [1, 2, 3]}
    score, evidence = _run("counts_match", output, list_path="days", count_path="total")
    assert score == 0.0
    assert "5" in evidence and "3" in evidence, evidence


def test_counts_match_passes_when_they_agree():
    output = {"total": 3, "days": [1, 2, 3]}
    assert _run("counts_match", output, list_path="days", count_path="total")[0] == 1.0


def test_all_items_have_finds_the_gap_and_says_which_item():
    output = {"xs": [{"a": 1, "b": 2}, {"a": 3}]}
    score, evidence = _run("all_items_have", output, path="xs", fields=["a", "b"])
    assert score == 0.0
    assert "[1]" in evidence, evidence


def test_all_items_have_treats_an_empty_string_as_a_gap():
    output = {"xs": [{"a": ""}]}
    assert _run("all_items_have", output, path="xs", fields=["a"])[0] == 0.0


def test_no_placeholder_finds_mock_text_anywhere_in_the_tree():
    output = {"a": {"b": ["fine", "[MOCK_MODE] placeholder text -- no API call was made."]}}
    score, evidence = _run("no_placeholder", output)
    assert score == 0.0
    assert "MOCK_MODE" in evidence, evidence


def test_no_placeholder_passes_real_output():
    assert _run("no_placeholder", {"a": "a real sentence"})[0] == 1.0


def test_distinct_catches_the_same_day_twice():
    output = {"days": [{"title": "Build"}, {"title": "Build"}, {"title": "Race"}]}
    score, evidence = _run("distinct", output, path="days", key="title")
    assert score == 0.0
    assert "Build" in evidence, evidence


def test_distinct_passes_when_they_differ():
    output = {"days": [{"title": "Build"}, {"title": "Race"}]}
    assert _run("distinct", output, path="days", key="title")[0] == 1.0


def test_schema_check_reports_the_path_of_each_violation():
    schema = {"type": "object", "required": ["a"], "properties": {"a": {"type": "integer"}}}
    score, evidence = evaluation.CHECKS["schema"]({"a": "no"}, {}, {"output_schema": schema})
    assert score == 0.0
    assert "a:" in evidence, evidence


def test_schema_check_says_so_when_there_is_no_contract():
    # Six skills have no output contract (ARCHITECTURE_FINDINGS 1.2). The
    # rubric must not score that as a violation, or it would punish a skill
    # for a gap in the registry.
    score, evidence = evaluation.CHECKS["schema"]({"a": 1}, {}, {"output_schema": None})
    assert score == 1.0
    assert "no output contract" in evidence, evidence


def test_dig_reports_absence_rather_than_raising():
    assert evaluation.dig({"a": 1}, "b") is evaluation._MISSING
    assert evaluation.dig({"a": {"b": [10, 20]}}, "a.b.1") == 20


# --- the runner -----------------------------------------------------------


REFERENCE = {
    "roadmap": {
        "total_sessions": 2,
        "days": [{"title": "One"}, {"title": "Two"}],
    }
}

RUBRIC = {
    "rubric": "demo",
    "version": "1.0.0",
    "applies_to": "curriculum.roadmap",
    "threshold": {"pass": 0.8},
    "criteria": [
        {
            "id": "counts",
            "title": "Counts agree",
            "kind": "deterministic",
            "check": "counts_match",
            "args": {"list_path": "days", "count_path": "total_sessions"},
            "weight": 1,
            "blocking": True,
        },
        {
            "id": "readable",
            "title": "Reads well",
            "kind": "judged",
            "question": "Does it?",
            "weight": 1,
        },
    ],
}


@contextmanager
def _case_on_disk(payload=REFERENCE, expect="pass"):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "case.json").write_text(json.dumps(payload), encoding="utf-8")
        case = {
            "id": "demo-case",
            "skill": "curriculum.roadmap",
            "rubric": "demo",
            "expect": expect,
            "source": {"kind": "inline", "path": "case.json", "output_path": "roadmap"},
        }
        with _patched(evaluation, "CASE_DIR", root):
            yield case, root / "results"


def test_without_live_the_judged_criteria_are_unevaluated_not_failed():
    with _case_on_disk() as (case, out):
        result = evaluation.evaluate_case(case, RUBRIC, live=False, directory=out)
    assert result["verdict"]["not_evaluated"] == ["readable"], result["verdict"]
    assert result["verdict"]["passed"] is True, "a skipped judge sank a good case"
    row = next(r for r in result["criteria"] if r["id"] == "readable")
    assert row["score"] is None, row
    assert "--live" in row["evidence"], row["evidence"]


def test_with_live_the_judge_is_asked_and_its_evidence_is_kept():
    def _stub(output, criteria, *, skill_id, rubric):
        return {
            "criteria": [
                {"id": c["id"], "score": 0.5, "evidence": "quoted bit", "issue": "tighten it"}
                for c in criteria
            ]
        }

    with _case_on_disk() as (case, out):
        with _patched(evaluation, "judge", _stub):
            result = evaluation.evaluate_case(case, RUBRIC, live=True, directory=out)
    row = next(r for r in result["criteria"] if r["id"] == "readable")
    assert row["score"] == 0.5, row
    assert row["evidence"] == "quoted bit", row
    assert "tighten it" in result["findings"][0], result["findings"]


def test_a_judge_that_blows_up_is_a_finding_not_a_crash():
    def _explode(output, criteria, *, skill_id, rubric):
        raise RuntimeError("429 overloaded")

    with _case_on_disk() as (case, out):
        with _patched(evaluation, "judge", _explode):
            result = evaluation.evaluate_case(case, RUBRIC, live=True, directory=out)
    assert "429 overloaded" in result["judge_note"], result["judge_note"]
    assert result["verdict"]["not_evaluated"] == ["readable"], result["verdict"]


def test_a_flawed_case_failing_counts_as_correct_behaviour():
    broken = {"roadmap": {"total_sessions": 5, "days": [{"title": "One"}]}}
    with _case_on_disk(payload=broken, expect="fail") as (case, out):
        result = evaluation.evaluate_case(case, RUBRIC, live=False, directory=out)
    assert result["verdict"]["passed"] is False
    assert result["met_expectation"] is True, "a caught flaw was recorded as a miss"


def test_a_flawed_case_passing_is_reported_as_a_broken_rubric():
    with _case_on_disk(expect="fail") as (case, out):
        result = evaluation.evaluate_case(case, RUBRIC, live=False, directory=out)
    assert result["verdict"]["passed"] is True
    assert result["met_expectation"] is False, "a rubric that missed its flaw looked fine"


def test_an_unknown_check_is_reported_not_scored():
    rubric = json.loads(json.dumps(RUBRIC))
    rubric["criteria"][0]["check"] = "telepathy"
    with _case_on_disk() as (case, out):
        result = evaluation.evaluate_case(case, rubric, live=False, directory=out)
    row = next(r for r in result["criteria"] if r["id"] == "counts")
    assert row["score"] is None, row
    assert "telepathy" in row["evidence"], row["evidence"]
    assert "counts" in result["verdict"]["not_evaluated"], result["verdict"]


def test_the_result_records_which_ruler_was_used():
    with _case_on_disk() as (case, out):
        result = evaluation.evaluate_case(case, RUBRIC, live=False, directory=out)
    assert result["rubric"] == "demo@1.0.0", result["rubric"]
    assert result["skill_version"], result
    assert result["skill_fingerprint"], result


def test_the_output_is_saved_beside_the_result():
    with _case_on_disk() as (case, out):
        result = evaluation.evaluate_case(case, RUBRIC, live=False, directory=out)
        ref = Path(result["output_ref"])
        saved = ref if ref.is_absolute() else Path(evaluation.REPO) / ref
        assert saved.is_file(), result["output_ref"]
        assert json.loads(saved.read_text(encoding="utf-8"))["total_sessions"] == 2


def test_a_missing_case_file_is_an_error_naming_the_case():
    with _case_on_disk() as (case, out):
        case["source"]["path"] = "nope.json"
        try:
            evaluation.evaluate_case(case, RUBRIC, live=False, directory=out)
        except evaluation.EvaluationError as exc:
            assert "demo-case" in str(exc), str(exc)
        else:
            raise AssertionError("a missing case file ran anyway")


def test_a_run_case_will_not_call_the_model_without_live():
    case = {
        "id": "live-only",
        "skill": "curriculum.roadmap",
        "rubric": "demo",
        "source": {"kind": "run", "inputs": {}},
    }
    try:
        evaluation.load_case_payload(case, live=False)
    except evaluation.EvaluationError as exc:
        assert "--live" in str(exc), str(exc)
    else:
        raise AssertionError("a 'run' case was about to spend money")


# --- the suite actually shipped ------------------------------------------


def test_every_shipped_suite_loads_and_names_real_rubrics():
    names = evaluation.available_suites()
    assert names, "no suites in config/eval_suites/"
    for name in names:
        suite = evaluation.load_suite(name)
        for case in suite["cases"]:
            rubrics.load(case["rubric"])


def test_the_shipped_suite_includes_something_expected_to_fail():
    # A suite of cases that all pass has not been shown to detect anything.
    flawed = [
        case
        for name in evaluation.available_suites()
        for case in evaluation.load_suite(name)["cases"]
        if case.get("expect") == "fail"
    ]
    assert flawed, "no suite carries a deliberately flawed case"


def test_live_refuses_to_run_the_judge_in_mock_mode():
    # The tests set MOCK_MODE=1 at import, so this is the real condition:
    # asking for a judged run while mocked must fail loudly, not write a
    # result whose scores were invented by pipeline/mock.py.
    from pipeline import agent

    assert agent.MOCK_MODE, "this test needs MOCK_MODE to be set"
    try:
        evaluation.run_suite("idea-screener-core", live=True)
    except evaluation.EvaluationError as exc:
        assert "MOCK_MODE" in str(exc), str(exc)
    else:
        raise AssertionError("a mocked run was accepted as a live judged run")


def test_no_flawed_case_is_caught_by_its_contract():
    # The claim the whole suite rests on: a schema cannot see these defects.
    # A flawed case caught by its contract is testing the contract layer
    # instead of the rubric and needs rewriting -- which is exactly what
    # happened to the soldering-lamp case once already.
    #
    # "none" (the skill declares no contract at all, finding §1.2) is fine
    # here. It makes the point more sharply, not less: nothing but the rubric
    # is looking at that output.
    for name in evaluation.available_suites():
        suite = evaluation.load_suite(name)
        flawed = {c["id"] for c in suite["cases"] if c.get("expect") == "fail"}
        for row in evaluation.contract_check(name):
            if row["case"] in flawed:
                assert row["contract"] in ("pass", "none"), (
                    f"{row['case']} is caught by its contract, so it no longer "
                    f"demonstrates what the rubric adds: {row['detail']}"
                )


def test_every_shipped_rubrics_checks_can_actually_run():
    # The bug this guards has happened twice: a criterion whose args name the
    # wrong key reads nothing, finds nothing wrong, and reports full marks.
    # A criterion that always passes is worse than no criterion, and it is
    # invisible in every report.
    for name in rubrics.available():
        problems = evaluation.check_errors(rubrics.load(name))
        assert not problems, "; ".join(problems)


def test_a_check_given_no_arguments_refuses_rather_than_passing():
    for check, args in (("required_fields", {}), ("non_empty", {})):
        try:
            evaluation.CHECKS[check]({"anything": 1}, args, {})
        except (KeyError, ValueError):
            continue
        raise AssertionError(f"{check} with no args scored instead of refusing")


def test_a_criterion_that_cannot_be_checked_fails_the_whole_suite():
    # Fail at load, before any case is scored against a rubric nobody should
    # be trusting.
    broken = {
        "rubric": "demo",
        "version": "1.0.0",
        "applies_to": "idea.feasibility",
        "threshold": {"pass": 0.8},
        "criteria": [
            {
                "id": "vacuous",
                "title": "names the wrong arg key",
                "kind": "deterministic",
                "weight": 1,
                "blocking": True,
                "check": "required_fields",
                "args": {"paths": ["summary"]},
            }
        ],
    }
    problems = evaluation.check_errors(broken)
    assert problems, "a criterion naming the wrong arg key was accepted"
    assert "fields" in problems[0], problems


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
