"""Plain-assert tests for app.py -- the FastAPI layer the web frontend calls.

The endpoints are thin, but "thin" is where the quiet mistakes live: dropping
the intake answers on the way to the pipeline, forwarding them to the one
endpoint that must not see them, or saving a roadmap under the
interview-enriched text instead of the teacher's original idea.

The endpoint functions are called directly rather than over HTTP: they take
Pydantic models and return dicts, so there's nothing the transport layer would
add here except a dependency on httpx. The pipeline functions underneath are
stubbed -- no model calls, no writes to output/.

Run with: python tests/test_app.py
"""
import os
import sys
from contextlib import ExitStack, contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

import app as web_app  # noqa: E402
from pipeline import questionnaire  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


class _Recorder:
    """Stands in for a pipeline function, recording how the endpoint called it."""

    def __init__(self, result):
        self.result = result
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.result

    @property
    def call(self):
        assert len(self.calls) == 1, f"expected exactly one call, got {len(self.calls)}"
        return self.calls[0]


@contextmanager
def _stub(**targets):
    """Patch several names on the app module at once."""
    with ExitStack() as stack:
        recorders = {}
        for name, result in targets.items():
            recorder = _Recorder(result)
            recorders[name] = recorder
            stack.enter_context(_patched(web_app, name, recorder))
        yield recorders


ASSESSMENT = {"verdict": "feasible", "overall_score": 88}
CLASSIFICATION = {"level": "level_1", "level_label": "Guided"}
REVIEW = {"summary": "solid unit plan"}
TURN = {"status": "asking", "message": "How many students?", "suggested_answers": ["20"]}
# Every field schemas.CURRICULUM_ROADMAP requires. Completed when the
# endpoints moved behind pipeline.executor: the output contract is enforced on
# every run now, so a stub that omits required fields no longer stands in for
# what draft_curriculum_roadmap actually returns.
ROADMAP = {
    "title": "Self-Watering Planter",
    "total_sessions": 5,
    "session_length_minutes": 45,
    "duration_summary": "one week of daily 45-minute sessions",
    "days": [],
    "open_questions": [],
    "shopping_list": [],
}

INTAKE = {"idea_text": "a self-watering plant", "grade_band": "6-8"}


# --------------------------------------------------------------------------
# /api/questionnaire -- the single source of truth for the intake form
# --------------------------------------------------------------------------

def test_the_questionnaire_endpoint_serves_the_pipelines_own_bank():
    # The frontend fetches this rather than keeping its own copy, so the form
    # can't drift from the context the pipeline reads answers from.
    assert web_app.questionnaire_endpoint() == questionnaire.bank()


def test_the_served_bank_has_sections_and_questions():
    bank = web_app.questionnaire_endpoint()
    assert bank["sections"], bank
    assert bank["questions"], bank


def test_every_served_question_is_renderable_by_a_frontend():
    for question in web_app.questionnaire_endpoint()["questions"]:
        assert question["id"], question
        assert question["question"], question
        assert question["type"] in ("text", "one", "many"), question
        if question["type"] in ("one", "many"):
            assert question.get("options"), f"{question['id']} is a chip question with no options"
        else:
            assert "options" not in question, question["id"]


def test_served_question_ids_are_unique_and_match_the_lookup_table():
    questions = web_app.questionnaire_endpoint()["questions"]
    ids = [q["id"] for q in questions]
    assert len(ids) == len(set(ids)), ids
    assert set(ids) == set(questionnaire.QUESTIONS_BY_ID)


def test_every_question_belongs_to_a_section_that_exists():
    bank = web_app.questionnaire_endpoint()
    section_keys = {section["key"] for section in bank["sections"]}
    for question in bank["questions"]:
        assert question["section"] in section_keys, question["id"]


def test_the_form_opens_with_the_idea_itself():
    # The screener has nothing to screen without it, so it can't be buried.
    assert web_app.questionnaire_endpoint()["questions"][0]["id"] == "idea_text"


def test_the_form_stays_short_enough_that_a_teacher_will_finish_it():
    # The module's own design constraint: five questions up front, the rest in
    # the chat. If this grows, FOLLOW_UP_TOPICS is where it should go instead.
    assert len(web_app.questionnaire_endpoint()["questions"]) <= 5


def test_the_follow_up_agenda_is_grouped_and_non_empty():
    topics = questionnaire.follow_up_topics()
    assert topics
    for group, questions in topics.items():
        assert isinstance(group, str) and group, group
        assert questions, group


def test_the_form_and_the_follow_up_agenda_do_not_ask_the_same_thing():
    asked = {q["question"] for q in questionnaire.QUESTIONS}
    deferred = {q for group in questionnaire.FOLLOW_UP_TOPICS.values() for q in group}
    assert not asked & deferred, asked & deferred


# --------------------------------------------------------------------------
# /api/screen-idea
# --------------------------------------------------------------------------

def test_screening_forwards_both_the_idea_and_the_intake():
    with _stub(screen_idea=(ASSESSMENT, Path("saved.json"))) as stubs:
        result = web_app.screen_idea_endpoint(
            web_app.IdeaRequest(idea="a self-watering plant", intake=INTAKE)
        )
    assert result == ASSESSMENT
    args, _ = stubs["screen_idea"].call
    assert args == ("a self-watering plant", INTAKE)


def test_screening_returns_the_assessment_without_the_server_side_path():
    # The saved path is a local filesystem detail; it has no business in an
    # HTTP response.
    with _stub(screen_idea=(ASSESSMENT, Path("/srv/output/ideas/x.json"))):
        result = web_app.screen_idea_endpoint(web_app.IdeaRequest(idea="an idea"))
    assert result == ASSESSMENT
    assert "/srv" not in str(result)


def test_screening_works_with_no_intake_at_all():
    with _stub(screen_idea=(ASSESSMENT, Path("x.json"))) as stubs:
        web_app.screen_idea_endpoint(web_app.IdeaRequest(idea="an idea"))
    args, _ = stubs["screen_idea"].call
    assert args == ("an idea", None)


def test_the_intake_field_accepts_both_free_text_and_chip_lists():
    request = web_app.IdeaRequest(
        idea="an idea",
        intake={"idea_text": "a plant", "materials_on_hand": ["Craft supplies", "A 3D printer"]},
    )
    assert request.intake["materials_on_hand"] == ["Craft supplies", "A 3D printer"]


# --------------------------------------------------------------------------
# /api/classify-level -- deliberately does NOT see the form answers
# --------------------------------------------------------------------------

def test_level_classification_is_given_the_idea_text_only():
    # The matrix is calibrated on how a prompter writes unprompted; form
    # answers would skew goal_clarity and decision_ownership. This is the
    # endpoint's documented reason for ignoring req.intake.
    with _stub(classify_level=(CLASSIFICATION, Path("x.json"))) as stubs:
        result = web_app.classify_level_endpoint(
            web_app.IdeaRequest(idea="a self-watering plant", intake=INTAKE)
        )
    assert result == CLASSIFICATION
    args, kwargs = stubs["classify_level"].call
    assert args == ("a self-watering plant",)
    assert not kwargs, kwargs
    assert INTAKE not in args


# --------------------------------------------------------------------------
# /api/review-curriculum
# --------------------------------------------------------------------------

def test_reviewing_forwards_the_curriculum_and_its_constraints():
    with _stub(review_curriculum=(REVIEW, Path("x.json"))) as stubs:
        result = web_app.review_curriculum_endpoint(
            web_app.ReviewRequest(curriculum_text="my unit plan", constraints="45-minute periods")
        )
    assert result == REVIEW
    args, _ = stubs["review_curriculum"].call
    assert args == ("my unit plan", "45-minute periods")


def test_constraints_are_optional_on_a_review():
    with _stub(review_curriculum=(REVIEW, Path("x.json"))) as stubs:
        web_app.review_curriculum_endpoint(web_app.ReviewRequest(curriculum_text="my unit plan"))
    args, _ = stubs["review_curriculum"].call
    assert args == ("my unit plan", None)


# --------------------------------------------------------------------------
# /api/interview-turn
# --------------------------------------------------------------------------

def test_an_interview_turn_hands_the_transcript_over_as_plain_dicts():
    # steps.interview_turn puts the transcript straight into the model context,
    # where a Pydantic model would not serialise the way the skill expects.
    request = web_app.InterviewRequest(
        idea="a self-watering plant",
        transcript=[
            {"role": "ai", "message": "How many students?"},
            {"role": "prompter", "message": "About 20."},
        ],
        level="level_1",
        intake=INTAKE,
    )
    recorder = _Recorder(TURN)
    with _patched(web_app.steps, "interview_turn", recorder):
        result = web_app.interview_turn_endpoint(request)
    assert result == TURN
    args, _ = recorder.call
    idea, transcript, level, intake = args
    assert idea == "a self-watering plant"
    assert transcript == [
        {"role": "ai", "message": "How many students?"},
        {"role": "prompter", "message": "About 20."},
    ]
    assert all(isinstance(turn, dict) for turn in transcript)
    assert level == "level_1"
    assert intake == INTAKE


def test_an_interview_can_start_with_an_empty_transcript():
    recorder = _Recorder(TURN)
    with _patched(web_app.steps, "interview_turn", recorder):
        web_app.interview_turn_endpoint(web_app.InterviewRequest(idea="an idea"))
    args, _ = recorder.call
    assert args == ("an idea", [], None, None)


# --------------------------------------------------------------------------
# /api/generate-roadmap
# --------------------------------------------------------------------------

def test_the_roadmap_is_drafted_from_the_interview_enriched_idea():
    request = web_app.InterviewRequest(
        idea="a self-watering plant",
        transcript=[{"role": "prompter", "message": "20 students, 45-minute periods."}],
        level="level_1",
        intake=INTAKE,
    )
    draft = _Recorder(ROADMAP)
    with ExitStack() as stack:
        stack.enter_context(_patched(web_app.steps, "draft_curriculum_roadmap", draft))
        stack.enter_context(_patched(web_app.io, "save_roadmap", _Recorder(Path("x.md"))))
        result = web_app.generate_roadmap_endpoint(request)

    assert result == ROADMAP
    args, kwargs = draft.call
    enriched = args[0]
    assert enriched.startswith("a self-watering plant")
    assert "20 students, 45-minute periods." in enriched
    assert kwargs["level"] == "level_1"
    assert kwargs["intake"] == INTAKE


def test_the_roadmap_is_filed_under_the_original_idea_not_the_enriched_text():
    # The whole interview transcript would otherwise end up in the filename
    # slug and in the saved "idea" field, burying the teacher's own words.
    request = web_app.InterviewRequest(
        idea="a self-watering plant",
        transcript=[{"role": "prompter", "message": "20 students in a lab with sinks."}],
    )
    save = _Recorder(Path("x.md"))
    with ExitStack() as stack:
        stack.enter_context(
            _patched(web_app.steps, "draft_curriculum_roadmap", _Recorder(ROADMAP))
        )
        stack.enter_context(_patched(web_app.io, "save_roadmap", save))
        web_app.generate_roadmap_endpoint(request)

    args, _ = save.call
    name, idea_text, roadmap = args
    assert idea_text == "a self-watering plant"
    assert "20 students" not in idea_text
    assert "20 students" not in name
    assert roadmap == ROADMAP


def test_generating_a_roadmap_still_saves_when_there_was_no_interview():
    save = _Recorder(Path("x.md"))
    with ExitStack() as stack:
        stack.enter_context(
            _patched(web_app.steps, "draft_curriculum_roadmap", _Recorder(ROADMAP))
        )
        stack.enter_context(_patched(web_app.io, "save_roadmap", save))
        web_app.generate_roadmap_endpoint(web_app.InterviewRequest(idea="an idea"))
    assert len(save.calls) == 1


# --------------------------------------------------------------------------
# App wiring
# --------------------------------------------------------------------------

def test_every_endpoint_the_frontend_calls_is_routed():
    paths = {route.path for route in web_app.app.routes}
    for expected in (
        "/api/questionnaire",
        "/api/screen-idea",
        "/api/classify-level",
        "/api/review-curriculum",
        "/api/interview-turn",
        "/api/generate-roadmap",
    ):
        assert expected in paths, expected


def test_the_questionnaire_is_a_get_and_the_pipeline_calls_are_posts():
    methods = {route.path: route.methods for route in web_app.app.routes if hasattr(route, "methods")}
    assert "GET" in methods["/api/questionnaire"]
    for path in ("/api/screen-idea", "/api/classify-level", "/api/generate-roadmap"):
        assert "POST" in methods[path], path


def test_the_dev_frontend_origin_is_allowed_through_cors():
    # The Next.js dev server runs on :3000; without this the browser blocks
    # every call and the failure looks like a backend outage.
    origins = [
        origin
        for middleware in web_app.app.user_middleware
        for origin in (middleware.kwargs.get("allow_origins") or [])
    ]
    assert "http://localhost:3000" in origins, origins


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
