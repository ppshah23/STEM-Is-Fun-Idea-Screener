from fastapi import FastAPI, HTTPException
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


class ProjectRequest(BaseModel):
    project: str


class ApproveRequest(BaseModel):
    project: str
    run_id: str


def _architect():
    """Import the Architect service layer, or say why it is unavailable.

    Imported per request rather than at module scope because it reaches into
    the curriculum_developer_tool_v2 checkout: a missing sibling repo should
    cost the Architect endpoints, not the whole app.
    """
    from pipeline import architect

    return architect


@app.get("/api/projects")
def projects_endpoint() -> dict:
    """Everything saved: Architect projects with stages, and screened ideas.

    Projects are read from the workspace when one has been built, because
    that is the root runs are written to and so the only one whose state is
    current. Without a workspace this falls back to the read-only checkout
    and reports `advanceable: false`, so the page still lists what exists but
    never offers a button that would write where it must not.
    """
    projects: list[dict] = []
    adoptable: list[str] = []
    advanceable = False
    workspace_info: dict | None = None
    engine_error: str | None = None
    try:
        from pipeline import flow_map

        architect = _architect()
        workspace_info = architect.overview()
        advanceable = architect.use_workspace()
        adoptable = workspace_info["adoptable"] if advanceable else []
        projects = flow_map.project_summaries()
        # Why a stage cannot be run travels with the project, so the UI can
        # explain the wall instead of offering a button that always fails.
        for project in projects:
            project["blocked"] = architect.UNRUNNABLE.get(project["next_stage"])
    except Exception as exc:  # noqa: BLE001 -- optional half of the response
        engine_error = f"{type(exc).__name__}: {exc}"

    return {
        "projects": projects,
        "ideas": library.entries(),
        "engine_error": engine_error,
        "advanceable": advanceable,
        "adoptable": adoptable,
        "workspace": workspace_info,
    }


@app.post("/api/architect/adopt")
def architect_adopt_endpoint(req: ProjectRequest) -> dict:
    """Copy a project out of the read-only checkout so it can be advanced."""
    architect = _architect()
    try:
        return architect.adopt(req.project)
    except architect.ArchitectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/architect/advance")
def architect_advance_endpoint(req: ProjectRequest) -> dict:
    """Run whatever stage comes next and leave it pending for a human.

    This does not approve the run. v2 gates each stage on a human reading the
    output, and an endpoint that ran and approved in one call would erase
    that distinction from the only place it is enforced.
    """
    architect = _architect()
    try:
        return architect.advance(req.project)
    except architect.ArchitectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/architect/approve")
def architect_approve_endpoint(req: ApproveRequest) -> dict:
    architect = _architect()
    try:
        return architect.approve(req.project, req.run_id)
    except architect.ArchitectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/architect/reject")
def architect_reject_endpoint(req: ApproveRequest) -> dict:
    architect = _architect()
    try:
        return architect.reject(req.project, req.run_id)
    except architect.ArchitectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/architect/runs")
def architect_runs_endpoint(project: str) -> dict:
    architect = _architect()
    try:
        return {"project": project, "runs": architect.runs(project)}
    except architect.ArchitectError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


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
