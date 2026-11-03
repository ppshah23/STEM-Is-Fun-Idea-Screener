from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from pipeline import executor, io, library, questionnaire, runlog, steps
from pipeline.intake import classify_level, review_curriculum, screen_idea

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Questionnaire answers keyed by question id (see pipeline/questionnaire.py).
# Chip questions answer with a list, free-text ones with a string.
Intake = dict[str, str | list[str]] | None


class IdeaRequest(BaseModel):
    idea: str
    intake: Intake = None


class ReviewRequest(BaseModel):
    curriculum_text: str
    constraints: str | None = None


class InterviewTurn(BaseModel):
    role: str
    message: str


class InterviewRequest(BaseModel):
    idea: str
    transcript: list[InterviewTurn] = []
    level: str | None = None
    intake: Intake = None


@app.get("/api/questionnaire")
def questionnaire_endpoint() -> dict:
    """The intake question bank, so the frontend renders the same questions
    the pipeline reads answers from instead of keeping its own copy."""
    return questionnaire.bank()


@app.get("/api/projects")
def projects_endpoint() -> dict:
    """Everything saved: Architect projects with stages, and screened ideas.

    pipeline.flow_map is imported here rather than at module scope on purpose:
    it reaches into the curriculum_developer_tool_v2 checkout, and a missing
    sibling repo should cost the Architect half of this list rather than the
    whole endpoint. The catch is broad for the same reason -- anything that
    goes wrong over there is reported as a note beside a list that still works.
    """
    projects: list[dict] = []
    engine_error: str | None = None
    try:
        from pipeline import flow_map

        projects = flow_map.project_summaries()
    except Exception as exc:  # noqa: BLE001 -- optional half of the response
        engine_error = f"{type(exc).__name__}: {exc}"

    return {"projects": projects, "ideas": library.entries(), "engine_error": engine_error}


@app.post("/api/screen-idea")
def screen_idea_endpoint(req: IdeaRequest) -> dict:
    assessment, _ = screen_idea(req.idea, req.intake)
    return assessment


@app.post("/api/classify-level")
def classify_level_endpoint(req: IdeaRequest) -> dict:
    # Deliberately reads the idea text only: the level matrix is calibrated on
    # how a prompter writes about their idea unprompted, and form answers would
    # skew signals like goal_clarity and decision_ownership.
    classification, _ = classify_level(req.idea)
    return classification


@app.post("/api/review-curriculum")
def review_curriculum_endpoint(req: ReviewRequest) -> dict:
    review, _ = review_curriculum(req.curriculum_text, req.constraints)
    return review


@app.post("/api/interview-turn")
def interview_turn_endpoint(req: InterviewRequest) -> dict:
    transcript = [turn.model_dump() for turn in req.transcript]
    return executor.execute_or_raise(
        "curriculum.interview_turn",
        {
            "idea_text": req.idea,
            "transcript": transcript,
            "level": req.level,
            "intake": req.intake,
        },
    )


@app.post("/api/generate-roadmap")
def generate_roadmap_endpoint(req: InterviewRequest) -> dict:
    transcript = [turn.model_dump() for turn in req.transcript]
    enriched_idea = steps.enrich_idea_with_interview(req.idea, transcript)

    # Saved under the original idea, not the interview-enriched text.
    name = io.timestamped_name(req.idea)

    def save(roadmap: dict) -> list[str]:
        return [runlog.relative_ref(io.save_roadmap(name, req.idea, roadmap))]

    return executor.execute_or_raise(
        "curriculum.roadmap",
        {"idea_text": enriched_idea, "level": req.level, "intake": req.intake},
        artifact_hook=save,
    )
