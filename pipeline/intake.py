import sys
from pathlib import Path

from . import executor, io, runlog


def screen_idea(idea_text: str, intake: dict | None = None) -> tuple[dict, Path]:
    """Assess a raw idea and save the assessment. Shared by the CLI and the web API.
    `intake` is the teacher's questionnaire answers, saved alongside so a
    reviewer can see what the scores were actually based on.

    Runs through pipeline.executor rather than calling pipeline.steps directly,
    so the inputs are contract-checked before the model call and the run lands
    in output/executions/ with its own execution id. The saved file, its name,
    and this function's signature are unchanged."""
    name = io.timestamped_name(idea_text)
    saved: dict[str, Path] = {}

    def save(assessment: dict) -> list[str]:
        saved["path"] = io.save_idea_assessment(
            name, {"idea": idea_text, "intake": intake, "assessment": assessment}
        )
        return [runlog.relative_ref(saved["path"])]

    assessment = executor.execute_or_raise(
        "idea.feasibility",
        {"idea_text": idea_text, "intake": intake},
        artifact_hook=save,
    )
    return assessment, saved["path"]


def classify_level(idea_text: str) -> tuple[dict, Path]:
    """Classify which of the 3 levels this prompter message falls into.
    Shared by the CLI and the web API. Kept separate from screen_idea --
    feasibility scoring doesn't apply to Level 3 (review) input."""
    name = io.timestamped_name(idea_text)
    saved: dict[str, Path] = {}

    def save(classification: dict) -> list[str]:
        saved["path"] = io.save_level_classification(
            name, {"idea": idea_text, "classification": classification}
        )
        return [runlog.relative_ref(saved["path"])]

    classification = executor.execute_or_raise(
        "idea.level_classification",
        {"idea_text": idea_text},
        artifact_hook=save,
    )
    return classification, saved["path"]


def review_curriculum(curriculum_text: str, constraints: str | None = None) -> tuple[dict, Path]:
    """Level-3 flow: feedback on an already-completed curriculum/project.
    Shared by the CLI and the web API."""
    name = io.timestamped_name(curriculum_text)
    saved: dict[str, Path] = {}

    def save(review: dict) -> list[str]:
        saved["path"] = io.save_curriculum_review(
            name,
            {"curriculum": curriculum_text, "constraints": constraints, "review": review},
        )
        return [runlog.relative_ref(saved["path"])]

    review = executor.execute_or_raise(
        "curriculum.review",
        {"curriculum_text": curriculum_text, "constraints": constraints},
        artifact_hook=save,
    )
    return review, saved["path"]


def screen(idea_text: str) -> Path:
    assessment, path = screen_idea(idea_text)

    print(f"Verdict: {assessment.get('verdict', assessment)} ({assessment.get('overall_score', '?')}%)")
    print(f"Summary: {assessment.get('summary', '')}")
    print(f"Full assessment saved: {path}")
    # HUMAN REVIEW GATE -- even a "feasible" verdict just clears the idea for
    # authoring. A human still writes data/courses/<id>.json and
    # data/personas/<id>.json before pipeline.orchestrator can run on it.
    return path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print('Usage: python -m pipeline.intake "<idea text>"')
        sys.exit(1)

    screen(sys.argv[1])
