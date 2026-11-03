"""Plain-assert tests for the Idea Screener -- its deterministic half.

The screener is one model call wrapped in deterministic code: Claude scores the
rubric dimensions, and the pipeline (not the model) decides what those numbers
mean, assembles the reviewer-facing assessment, and files it. Everything tested
here is that deterministic half, so these run with no Anthropic API key and no
test framework dependency:

  pipeline/scoring.py       the weighted decision matrix + safety hard gate
  pipeline/steps.py         assess_idea_feasibility's assembly of the verdict
  pipeline/intake.py        screen_idea's save-and-return contract
  pipeline/io.py            output naming
  pipeline/questionnaire.py the intake answers the screener reads

The single model call is stubbed, never invoked. MOCK_MODE is set before the
imports below because pipeline.agent constructs an Anthropic client at import
time otherwise.

Run with: python tests/test_idea_screener.py
"""
import json
import os
import re
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import intake, io, questionnaire, steps  # noqa: E402
from pipeline.schemas import CHECK_DIMENSIONS  # noqa: E402
from pipeline.scoring import (  # noqa: E402
    PASS_THRESHOLD,
    SAFETY_DIMENSION,
    SAFETY_OVERRIDE_CAP,
    VERDICT_BANDS,
    WEIGHTS,
    score_idea_feasibility,
)


def _checks(default: int = 50, **overrides) -> dict:
    """Claude's raw output shape: every rubric dimension scored, with notes.
    All dimensions take `default` unless named explicitly."""
    return {
        dim: {"score": overrides.get(dim, default), "notes": f"why {dim} scored this way"}
        for dim in CHECK_DIMENSIONS
    }


def _passing_safety(default: int = 50, **overrides) -> dict:
    """Same, but safety always clears its gate -- for tests about the weighted
    score, where a safety override would mask what's being measured."""
    overrides.setdefault(SAFETY_DIMENSION, 100)
    return _checks(default, **overrides)


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


# --------------------------------------------------------------------------
# The rubric contract: scoring.py and schemas.py have to agree on the
# dimensions, or the screener silently drops one of them.
# --------------------------------------------------------------------------

def test_weights_sum_to_100():
    # The overall score is only readable as a percentage because of this.
    assert sum(WEIGHTS.values()) == 100, WEIGHTS


def test_weighted_dimensions_plus_safety_cover_the_schema_exactly():
    # Add a dimension to schemas.CHECK_DIMENSIONS without weighting it here and
    # Claude would score it for nothing; drop one and scoring would KeyError.
    assert set(WEIGHTS) | {SAFETY_DIMENSION} == set(CHECK_DIMENSIONS)


def test_safety_is_not_also_a_weighted_dimension():
    # It's a hard gate instead -- double-counting it would let it be averaged away.
    assert SAFETY_DIMENSION not in WEIGHTS


def test_missing_dimension_is_an_error_not_a_silent_zero():
    partial = _checks(80)
    del partial["time_scope_fit"]
    try:
        score_idea_feasibility(partial)
    except KeyError:
        return
    raise AssertionError("a dimension missing from the model's output should raise")


# --------------------------------------------------------------------------
# The overall score
# --------------------------------------------------------------------------

def test_uniform_scores_pass_through_as_the_overall_score():
    # Weights summing to 100 means a flat rubric scores exactly itself.
    for n in (0, 37, 50, 73, 100):
        result = score_idea_feasibility(_passing_safety(n))
        assert result["overall_score"] == n, (n, result["overall_score"])


def test_overall_score_is_the_weighted_mean_not_the_plain_mean():
    # 90*.26 + 70*.20 + 60*.18 + 50*.18 + 40*.13 + 100*.05 = 67.4 -> 67.
    # The plain mean of those six would be 68.3 -> 68. This pins the current
    # weighting; retune WEIGHTS and this number moves with it.
    result = score_idea_feasibility(
        _passing_safety(
            pedagogical_alignment=90,
            materials_feasibility=70,
            instructor_capability=60,
            time_scope_fit=50,
            ai_assistance_value=40,
            grade_level_fit=100,
        )
    )
    assert result["overall_score"] == 67, result["overall_score"]


def test_each_dimension_moves_the_score_by_its_own_weight():
    # Zeroing one dimension out of a perfect rubric should cost exactly its
    # weight -- that's what makes the published weights auditable.
    for dim, weight in WEIGHTS.items():
        result = score_idea_feasibility(_passing_safety(100, **{dim: 0}))
        assert result["overall_score"] == 100 - weight, (dim, result["overall_score"], weight)


def test_overall_score_is_a_whole_number():
    result = score_idea_feasibility(_passing_safety(pedagogical_alignment=73, time_scope_fit=41))
    assert isinstance(result["overall_score"], int), type(result["overall_score"])


def test_safety_score_is_excluded_from_the_weighted_total():
    # Once safety clears its gate, how far it clears by must not sway the score.
    at_threshold = score_idea_feasibility(_checks(100, safety=PASS_THRESHOLD))
    perfect = score_idea_feasibility(_checks(100, safety=100))
    assert at_threshold["overall_score"] == perfect["overall_score"] == 100


# --------------------------------------------------------------------------
# Verdict bands -- what the number is allowed to mean
# --------------------------------------------------------------------------

def test_verdict_band_floors_are_inclusive():
    for floor, verdict in VERDICT_BANDS:
        result = score_idea_feasibility(_passing_safety(floor))
        assert result["verdict"] == verdict, (floor, verdict, result["verdict"])


def test_one_point_below_a_band_floor_drops_to_the_band_below():
    expected_below = {85: "feasible_with_changes", 65: "needs_more_info", 40: "not_feasible"}
    for floor, verdict in expected_below.items():
        result = score_idea_feasibility(_passing_safety(floor - 1))
        assert result["verdict"] == verdict, (floor - 1, verdict, result["verdict"])


def test_every_score_lands_in_some_band():
    for n in range(0, 101):
        result = score_idea_feasibility(_passing_safety(n))
        assert result["verdict"] in {v for _, v in VERDICT_BANDS}, (n, result["verdict"])


def test_per_dimension_pass_flag_is_inclusive_at_the_threshold():
    below = score_idea_feasibility(_passing_safety(PASS_THRESHOLD - 1))
    at = score_idea_feasibility(_passing_safety(PASS_THRESHOLD))
    for dim in WEIGHTS:
        assert below["checks"][dim]["pass"] is False, dim
        assert at["checks"][dim]["pass"] is True, dim


def test_checks_carry_their_weight_and_the_models_notes_through():
    result = score_idea_feasibility(_passing_safety(80))
    for dim, weight in WEIGHTS.items():
        assert result["checks"][dim]["weight"] == weight, dim
        assert result["checks"][dim]["notes"] == f"why {dim} scored this way", dim
    # Safety carries no weight -- a reviewer reading the breakdown should see
    # that it isn't part of the average.
    assert result["checks"][SAFETY_DIMENSION]["weight"] is None


# --------------------------------------------------------------------------
# Safety: a hard gate, not a weighted input
# --------------------------------------------------------------------------

def test_safety_failure_caps_the_score_and_forces_not_feasible():
    result = score_idea_feasibility(_checks(100, safety=0))
    assert result["safety_override"] is True
    assert result["verdict"] == "not_feasible", result["verdict"]
    assert result["overall_score"] <= SAFETY_OVERRIDE_CAP, result["overall_score"]


def test_safety_failure_cannot_be_outvoted_by_every_other_dimension_passing():
    # The whole point of the gate: 100 on all six weighted dimensions still
    # can't carry an unsafe idea.
    unsafe = score_idea_feasibility(_checks(100, safety=PASS_THRESHOLD - 1))
    assert unsafe["verdict"] == "not_feasible"
    assert unsafe["overall_score"] == SAFETY_OVERRIDE_CAP, unsafe["overall_score"]


def test_safety_at_the_threshold_does_not_override():
    result = score_idea_feasibility(_checks(100, safety=PASS_THRESHOLD))
    assert result["safety_override"] is False
    assert result["verdict"] == "feasible", result["verdict"]
    assert result["overall_score"] == 100


def test_safety_override_caps_the_score_without_ever_raising_it():
    # min(), not assignment -- an idea that fails everything stays at 0 rather
    # than being lifted to the cap.
    result = score_idea_feasibility(_checks(0))
    assert result["safety_override"] is True
    assert result["overall_score"] == 0, result["overall_score"]


def test_a_passing_rubric_reports_no_override():
    result = score_idea_feasibility(_passing_safety(90))
    assert result["safety_override"] is False
    assert result["checks"][SAFETY_DIMENSION]["pass"] is True


# --------------------------------------------------------------------------
# steps.assess_idea_feasibility -- assembling the reviewer-facing assessment
# around the one model call (stubbed here).
# --------------------------------------------------------------------------

RAW_MODEL_OUTPUT = {
    "summary": "A self-watering planter, scoped for one week.",
    "checks": _checks(90, safety=95),
    "blocking_issues": ["No budget confirmed"],
    "open_questions": ["How many students?"],
    "suggested_changes": ["Pre-cut the tubing"],
    "suggested_parts": [
        {"name": "Soil moisture sensor", "url": "https://example.com", "note": "x3"}
    ],
}


@contextmanager
def _stub_model(raw: dict):
    """Stand in for the single run_skill call, recording how it was invoked."""
    calls = []

    def fake_run_skill(**kwargs):
        calls.append(kwargs)
        return raw

    with _patched(steps, "run_skill", fake_run_skill):
        yield calls


def test_assessment_exposes_everything_a_reviewer_needs():
    with _stub_model(RAW_MODEL_OUTPUT):
        assessment = steps.assess_idea_feasibility("a self-watering plant")
    expected = {
        "summary",
        "verdict",
        "overall_score",
        "safety_override",
        "checks",
        "blocking_issues",
        "open_questions",
        "suggested_changes",
        "suggested_parts",
        "mock",
    }
    assert set(assessment) == expected, set(assessment) ^ expected


def test_assessment_scores_the_rubric_rather_than_echoing_the_model():
    with _stub_model(RAW_MODEL_OUTPUT):
        assessment = steps.assess_idea_feasibility("a self-watering plant")
    scored = score_idea_feasibility(RAW_MODEL_OUTPUT["checks"])
    assert assessment["verdict"] == scored["verdict"] == "feasible"
    assert assessment["overall_score"] == scored["overall_score"] == 90
    assert assessment["checks"] == scored["checks"]


def test_a_verdict_volunteered_by_the_model_is_ignored():
    # schemas.IDEA_FEASIBILITY doesn't ask for a verdict, and if one shows up
    # anyway the pipeline's own verdict has to win.
    raw = dict(RAW_MODEL_OUTPUT, verdict="feasible", overall_score=99)
    raw["checks"] = _checks(30, safety=95)
    with _stub_model(raw):
        assessment = steps.assess_idea_feasibility("an unscoped idea")
    assert assessment["verdict"] == "not_feasible", assessment["verdict"]
    assert assessment["overall_score"] == 30, assessment["overall_score"]


def test_the_models_prose_fields_pass_through_untouched():
    with _stub_model(RAW_MODEL_OUTPUT):
        assessment = steps.assess_idea_feasibility("a self-watering plant")
    for field in (
        "summary",
        "blocking_issues",
        "open_questions",
        "suggested_changes",
        "suggested_parts",
    ):
        assert assessment[field] == RAW_MODEL_OUTPUT[field], field


def test_the_idea_and_the_formatted_intake_both_reach_the_model():
    answers = {"idea_text": "a self-watering plant", "grade_band": "6-8"}
    with _stub_model(RAW_MODEL_OUTPUT) as calls:
        steps.assess_idea_feasibility("a self-watering plant", answers)
    context = calls[0]["context"]
    assert context["idea"] == "a self-watering plant"
    assert context["intake_answers"] == questionnaire.format_answers(answers)
    assert "6-8" in context["intake_answers"]
    # Safety is a hard gate and materials carry weight 20, so the screener has
    # to be allowed to look real parts up rather than guess at them.
    assert calls[0]["web_search"] is True


def test_no_intake_leaves_the_model_without_an_intake_section():
    with _stub_model(RAW_MODEL_OUTPUT) as calls:
        steps.assess_idea_feasibility("a self-watering plant")
    assert calls[0]["context"]["intake_answers"] is None


# --------------------------------------------------------------------------
# intake.screen_idea -- the audit trail
# --------------------------------------------------------------------------

# Every field steps.assess_idea_feasibility actually returns -- the model's
# IDEA_FEASIBILITY output plus what pipeline.scoring adds. Completed when
# screen_idea moved behind pipeline.executor: the output contract is enforced
# on every run now, so a three-field stub no longer stands in for the real
# return value.
SCORED_ASSESSMENT = {
    "summary": "ok",
    "verdict": "feasible_with_changes",
    "overall_score": 72,
    "safety_override": False,
    "checks": {
        dim: {
            "score": 72,
            "pass": True,
            "notes": "stubbed",
            "weight": None if dim == "safety" else 10,
        }
        for dim in (
            "grade_level_fit",
            "materials_feasibility",
            "instructor_capability",
            "ai_assistance_value",
            "time_scope_fit",
            "safety",
            "pedagogical_alignment",
        )
    },
    "blocking_issues": [],
    "open_questions": [],
    "suggested_changes": [],
    "suggested_parts": [],
    "mock": True,
}


@contextmanager
def _screener(assessment: dict):
    """screen_idea with the model step stubbed and output/ redirected to a tmpdir."""
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "ideas").mkdir()
        with _patched(io, "OUTPUT_DIR", Path(tmp)), _patched(
            steps, "assess_idea_feasibility", lambda *a, **kw: assessment
        ):
            yield Path(tmp)


def test_screen_idea_returns_the_assessment_and_the_path_it_was_filed_at():
    with _screener(SCORED_ASSESSMENT) as tmp:
        assessment, path = intake.screen_idea("a self-watering plant")
    assert assessment == SCORED_ASSESSMENT
    assert path.parent == tmp / "ideas", path
    assert path.suffix == ".json"


def test_screen_idea_files_the_idea_intake_and_assessment_together():
    # The docstring's promise: a reviewer can see what the scores were based on.
    answers = {"idea_text": "a self-watering plant", "total_time": "About a week"}
    with _screener(SCORED_ASSESSMENT):
        _, path = intake.screen_idea("a self-watering plant", answers)
        saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved == {
        "idea": "a self-watering plant",
        "intake": answers,
        "assessment": SCORED_ASSESSMENT,
    }


def test_screen_idea_records_a_missing_intake_as_missing():
    with _screener(SCORED_ASSESSMENT):
        _, path = intake.screen_idea("a self-watering plant")
        saved = json.loads(path.read_text(encoding="utf-8"))
    assert saved["intake"] is None


def test_two_screenings_of_the_same_idea_land_in_separate_files():
    with _screener(SCORED_ASSESSMENT):
        _, first = intake.screen_idea("a self-watering plant")
        # Same idea text, a second later -- the timestamp is what separates them.
        with _patched(io, "timestamped_name", lambda text: "20260101T000001Z_a-self-watering-plant"):
            _, second = intake.screen_idea("a self-watering plant")
    assert first != second


# --------------------------------------------------------------------------
# io -- how a screening gets named on disk
# --------------------------------------------------------------------------

def test_slug_is_lowercase_words_from_the_idea():
    assert io.slugify("Build A Robot that sorts LEGO") == "build-a-robot-that-sorts-lego"


def test_slug_drops_punctuation_and_keeps_digits():
    assert io.slugify("Arduino 2 LEDs -- blink!") == "arduino-2-leds-blink"


def test_slug_is_capped_at_six_words():
    assert io.slugify("one two three four five six seven eight") == "one-two-three-four-five-six"


def test_slug_falls_back_rather_than_producing_an_empty_filename():
    for text in ("", "   ", "!!!", "---"):
        assert io.slugify(text) == "idea", repr(text)


def test_timestamped_name_is_a_sortable_utc_stem():
    name = io.timestamped_name("Build a robot!")
    assert re.fullmatch(r"\d{8}T\d{6}Z_[a-z0-9-]+", name), name
    assert name.endswith("_build-a-robot")


# --------------------------------------------------------------------------
# questionnaire -- the intake answers the screener reads. Weights 20 and 18 of
# the rubric ride on these, so an answer being dropped or misread matters.
# --------------------------------------------------------------------------

def test_no_answers_render_as_none_rather_than_an_empty_heading():
    assert questionnaire.format_answers(None) is None
    assert questionnaire.format_answers({}) is None


def test_non_answers_count_as_unanswered():
    assert questionnaire.answered_ids({"grade_band": "idk"}) == []
    assert questionnaire.answered_ids({"total_time": "Not sure yet"}) == []
    assert questionnaire.format_answers({"grade_band": "idk"}) is None


def test_answered_ids_are_returned_in_bank_order():
    answers = {
        "teach_or_learn": "I know this area well",
        "idea_text": "a plant",
        "grade_band": "6-8",
    }
    assert questionnaire.answered_ids(answers) == ["idea_text", "grade_band", "teach_or_learn"]


def test_chip_answers_arrive_as_a_list_and_render_joined():
    rendered = questionnaire.format_answers(
        {"materials_on_hand": ["Craft supplies", "Tablets or laptops"]}
    )
    assert "Craft supplies, Tablets or laptops" in rendered, rendered


def test_skipped_questions_are_listed_as_still_open():
    rendered = questionnaire.format_answers({"idea_text": "a plant", "grade_band": "idk"})
    assert "Skipped or unsure (still open):" in rendered
    # grade_band was a non-answer, so it belongs in the open list, not answered.
    open_section = rendered.split("still open):")[1]
    assert "What grade or age are your students?" in open_section, rendered


def test_a_fully_answered_form_has_no_open_list():
    answers = {
        "idea_text": "a self-watering plant",
        "grade_band": "6-8",
        "total_time": "About a week",
        "materials_on_hand": ["Arduino or robotics kits"],
        "teach_or_learn": "Somewhere in between",
    }
    rendered = questionnaire.format_answers(answers)
    assert "still open" not in rendered, rendered
    assert len(rendered.splitlines()) == len(questionnaire.QUESTIONS), rendered


def test_the_idea_text_question_is_the_one_the_screener_screens():
    assert (
        questionnaire.idea_text({"idea_text": "  a self-watering plant  "})
        == "a self-watering plant"
    )
    assert questionnaire.idea_text(None) == ""


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:  # keep going so one break doesn't hide the rest
            failures.append((test.__name__, exc))
            print(f"FAIL: {test.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS: {test.__name__}")

    print(f"\n{len(tests) - len(failures)}/{len(tests)} tests passed.")
    if failures:
        print(f"{len(failures)} failed: " + ", ".join(name for name, _ in failures))
        sys.exit(1)
