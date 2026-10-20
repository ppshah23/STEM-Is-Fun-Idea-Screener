"""Plain-assert tests for the rest of pipeline.steps.

One function per agentic step, each assembling a skill + task + context for
run_skill. The model call is stubbed, so what's actually under test is the
wiring: that each step loads its own playbook, hands the model the context the
playbook expects, asks for the right schema, and spends the right effort.

Those are easy things to get subtly wrong -- a step pointing at the wrong
skill file, an intake dict that never reaches the prompt, or a schema-less
call that was meant to be schema-enforced -- and none of it shows up until a
real run produces quietly worse output.

assess_idea_feasibility is covered in test_idea_screener.py and isn't repeated
here.

Run with: python tests/test_steps.py
"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import agent, level_matrix, questionnaire, schemas, steps  # noqa: E402
from pipeline.skills import SKILLS_DIR, load_skill  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def _stub_model(raw):
    """Replace the single run_skill call, recording how each step invoked it."""
    calls = []

    def fake_run_skill(**kwargs):
        calls.append(kwargs)
        return raw

    with _patched(steps, "run_skill", fake_run_skill):
        yield calls


ANY_OUTPUT = {"anything": True}

SIGNAL_OUTPUT = {
    "summary": "A prompter with a finished unit plan.",
    "signals": {
        dim: {"score": 90 if dim == "existing_artifact" else 50, "notes": "n"}
        for dim in schemas.LEVEL_SIGNAL_DIMENSIONS
    },
}


# --------------------------------------------------------------------------
# Every step has to point at a playbook that exists.
# --------------------------------------------------------------------------

SKILL_PER_STEP = {
    "assess_idea_feasibility": "idea-feasibility",
    "draft_curriculum_roadmap": "curriculum-roadmap",
    "interview_turn": "curriculum-interview",
    "classify_idea_level": "idea-level-classification",
    "review_curriculum": "curriculum-review",
    "analyze_course": "curriculum-analysis",
    "adapt_content": "grade-level-adaptation",
    "plan_lessons": "lesson-planning",
    "build_slide_outline": "slide-storytelling",
    "build_worksheet": "worksheet-generation",
    "evaluate_curriculum": "curriculum-evaluation",
}


def test_every_skill_a_step_loads_exists_on_disk():
    # load_skill reads the file eagerly, so a typo here is an immediate crash
    # mid-pipeline rather than a degraded result.
    for step, skill in SKILL_PER_STEP.items():
        assert (SKILLS_DIR / f"{skill}.md").is_file(), f"{step} -> skills/{skill}.md"


def test_each_step_loads_its_own_playbook_and_no_other():
    runners = {
        "draft_curriculum_roadmap": lambda: steps.draft_curriculum_roadmap("idea"),
        "interview_turn": lambda: steps.interview_turn("idea", []),
        "classify_idea_level": lambda: steps.classify_idea_level("idea"),
        "review_curriculum": lambda: steps.review_curriculum("text"),
        "analyze_course": lambda: steps.analyze_course({}, {}, {}),
        "adapt_content": lambda: steps.adapt_content({}, {}),
        "plan_lessons": lambda: steps.plan_lessons({}),
        "build_slide_outline": lambda: steps.build_slide_outline({}),
        "build_worksheet": lambda: steps.build_worksheet({}),
        "evaluate_curriculum": lambda: steps.evaluate_curriculum({}, {}, {}),
    }
    for step, run in runners.items():
        with _stub_model(SIGNAL_OUTPUT if step == "classify_idea_level" else ANY_OUTPUT) as calls:
            run()
        assert calls[0]["skill_text"] == load_skill(SKILL_PER_STEP[step]), step


def test_a_skill_file_that_is_missing_raises_rather_than_running_blind():
    try:
        load_skill("no-such-playbook")
    except FileNotFoundError:
        return
    raise AssertionError("expected FileNotFoundError")


# --------------------------------------------------------------------------
# draft_curriculum_roadmap
# --------------------------------------------------------------------------

def test_the_roadmap_step_asks_for_the_roadmap_schema_and_can_search():
    # Real purchase links are part of the roadmap's deliverable (shopping_list).
    with _stub_model(ANY_OUTPUT) as calls:
        steps.draft_curriculum_roadmap("a self-watering plant")
    assert calls[0]["output_schema"] is schemas.CURRICULUM_ROADMAP
    assert calls[0]["web_search"] is True


def test_the_roadmap_step_plans_inside_the_prompters_own_constraints():
    answers = {"total_time": "About a week", "grade_band": "6-8"}
    with _stub_model(ANY_OUTPUT) as calls:
        steps.draft_curriculum_roadmap(
            "a self-watering plant",
            feasibility_notes={"verdict": "feasible"},
            level="level_1",
            intake=answers,
        )
    context = calls[0]["context"]
    assert context["idea"] == "a self-watering plant"
    assert context["feasibility_notes"] == {"verdict": "feasible"}
    assert context["level"] == "level_1"
    assert context["intake_answers"] == questionnaire.format_answers(answers)
    assert "About a week" in context["intake_answers"]


def test_the_roadmap_step_works_with_nothing_but_an_idea():
    with _stub_model(ANY_OUTPUT) as calls:
        steps.draft_curriculum_roadmap("a self-watering plant")
    context = calls[0]["context"]
    assert context["feasibility_notes"] is None
    assert context["level"] is None
    assert context["intake_answers"] is None


# --------------------------------------------------------------------------
# interview_turn
# --------------------------------------------------------------------------

def test_the_interview_runs_at_medium_effort():
    # It's one conversational question per turn, not a judgment call -- paying
    # for high effort on every turn of a chat would be waste.
    with _stub_model(ANY_OUTPUT) as calls:
        steps.interview_turn("an idea", [])
    assert calls[0]["effort"] == "medium"
    assert calls[0]["output_schema"] is schemas.CURRICULUM_INTERVIEW_TURN


def test_the_interview_receives_the_transcript_so_far():
    transcript = [
        {"role": "ai", "message": "How many students?"},
        {"role": "prompter", "message": "About 20."},
    ]
    with _stub_model(ANY_OUTPUT) as calls:
        steps.interview_turn("an idea", transcript)
    assert calls[0]["context"]["transcript"] == transcript


def test_the_interview_gets_the_follow_up_agenda_the_form_skipped():
    # The form asks five questions; everything else is the interview's agenda.
    with _stub_model(ANY_OUTPUT) as calls:
        steps.interview_turn("an idea", [])
    assert calls[0]["context"]["follow_up_topics"] == questionnaire.FOLLOW_UP_TOPICS


def test_the_interview_sees_what_the_form_already_settled():
    # So it doesn't re-ask a question the teacher just answered on the form.
    answers = {"grade_band": "6-8", "total_time": "About a week"}
    with _stub_model(ANY_OUTPUT) as calls:
        steps.interview_turn("an idea", [], intake=answers)
    assert calls[0]["context"]["intake_answers"] == questionnaire.format_answers(answers)


# --------------------------------------------------------------------------
# classify_idea_level
# --------------------------------------------------------------------------

def test_level_classification_routes_through_the_pugh_matrix():
    with _stub_model(SIGNAL_OUTPUT):
        result = steps.classify_idea_level("here is my finished unit plan")
    expected = level_matrix.classify_level(SIGNAL_OUTPUT["signals"])
    assert result["level"] == expected["level"] == "level_3"
    assert result["matrix"] == expected["matrix"]
    assert result["existing_artifact_override"] is True


def test_level_classification_keeps_the_models_summary_and_flags_mock_runs():
    with _stub_model(SIGNAL_OUTPUT):
        result = steps.classify_idea_level("an idea")
    assert result["summary"] == SIGNAL_OUTPUT["summary"]
    assert result["mock"] is agent.MOCK_MODE


def test_level_classification_reads_the_idea_text_only():
    # app.py deliberately withholds the form answers here: the matrix is
    # calibrated on unprompted writing, and form answers would skew
    # goal_clarity and decision_ownership.
    with _stub_model(SIGNAL_OUTPUT) as calls:
        steps.classify_idea_level("an idea")
    assert calls[0]["context"] == {"idea": "an idea"}
    assert calls[0]["effort"] == "medium"


def test_level_classification_does_not_let_the_model_pick_the_level():
    # Same guard as the screener's verdict: a level in the raw output must not
    # override what the matrix computed.
    raw = dict(SIGNAL_OUTPUT, level="level_1", level_label="Guided")
    with _stub_model(raw):
        result = steps.classify_idea_level("here is my finished unit plan")
    assert result["level"] == "level_3", result["level"]
    assert result["level_label"] == "Review", result["level_label"]


# --------------------------------------------------------------------------
# review_curriculum (the Level-3 flow)
# --------------------------------------------------------------------------

def test_the_review_step_asks_for_the_review_schema():
    with _stub_model(ANY_OUTPUT) as calls:
        steps.review_curriculum("my existing unit plan", constraints="45-minute periods")
    assert calls[0]["output_schema"] is schemas.CURRICULUM_REVIEW
    assert calls[0]["context"] == {
        "curriculum": "my existing unit plan",
        "constraints": "45-minute periods",
    }


def test_the_review_step_is_told_not_to_rewrite_the_material():
    # The Level-3 promise: pointers on what to add, cut or adjust -- never a
    # rewrite of someone else's curriculum.
    with _stub_model(ANY_OUTPUT) as calls:
        steps.review_curriculum("my existing unit plan")
    assert "Do not rewrite" in calls[0]["task"], calls[0]["task"]


# --------------------------------------------------------------------------
# enrich_idea_with_interview -- pure string work, no model call
# --------------------------------------------------------------------------

def test_an_empty_transcript_leaves_the_idea_untouched():
    assert steps.enrich_idea_with_interview("an idea", []) == "an idea"


def test_a_transcript_is_folded_into_the_idea_text():
    enriched = steps.enrich_idea_with_interview(
        "a self-watering plant",
        [
            {"role": "ai", "message": "How many students?"},
            {"role": "prompter", "message": "About 20."},
        ],
    )
    assert enriched.startswith("a self-watering plant")
    assert "Clarifying conversation:" in enriched
    assert "ai: How many students?" in enriched
    assert "prompter: About 20." in enriched


def test_folding_keeps_the_turns_in_order():
    enriched = steps.enrich_idea_with_interview(
        "idea",
        [
            {"role": "ai", "message": "first"},
            {"role": "prompter", "message": "second"},
            {"role": "ai", "message": "third"},
        ],
    )
    assert enriched.index("first") < enriched.index("second") < enriched.index("third")


# --------------------------------------------------------------------------
# The original course-authoring chain. These steps predate the schemas and
# deliberately run schema-less (best-effort JSON) -- pinned so that staying
# schema-less is a visible choice rather than an oversight.
# --------------------------------------------------------------------------

def test_the_authoring_chain_steps_run_without_a_schema():
    runners = (
        lambda: steps.analyze_course({"id": "c"}, {"id": "p"}, {"style": "x"}),
        lambda: steps.adapt_content({"id": "c"}, {"finding": "y"}),
        lambda: steps.plan_lessons({"id": "c"}),
        lambda: steps.build_slide_outline({"lesson": 1}),
        lambda: steps.build_worksheet({"lesson": 1}),
    )
    for run in runners:
        with _stub_model(ANY_OUTPUT) as calls:
            run()
        assert "output_schema" not in calls[0], calls[0].keys()


def test_analyze_course_passes_course_persona_and_pedagogy():
    with _stub_model(ANY_OUTPUT) as calls:
        steps.analyze_course({"id": "c"}, {"id": "p"}, {"style": "direct"})
    assert calls[0]["context"] == {
        "course": {"id": "c"},
        "persona": {"id": "p"},
        "pedagogy": {"style": "direct"},
    }


def test_evaluate_curriculum_merges_the_rubric_context_alongside_the_artifacts():
    with _stub_model(ANY_OUTPUT) as calls:
        steps.evaluate_curriculum(
            {"lesson": 1}, {"slides": 2}, {"rubric": "stem-is-fun", "principles": ["struggle"]}
        )
    assert calls[0]["context"] == {
        "lesson_plan": {"lesson": 1},
        "slide_outline": {"slides": 2},
        "rubric": "stem-is-fun",
        "principles": ["struggle"],
    }


def test_evaluate_curriculum_is_told_to_protect_productive_struggle():
    with _stub_model(ANY_OUTPUT) as calls:
        steps.evaluate_curriculum({}, {}, {})
    assert "productive struggle" in calls[0]["task"]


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
