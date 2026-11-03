import sys
from pathlib import Path

from . import executor, io, runlog


def draft_roadmap(idea_text: str, feasibility_notes: dict | None = None) -> tuple[dict, Path]:
    """Draft a day-by-day curriculum roadmap and save it (JSON + rendered .md).
    Shared by the CLI and any future caller (e.g. chained after pipeline.intake).

    Runs through pipeline.executor, so the run is contract-checked and logged
    under output/executions/. The saved files and this signature are unchanged
    -- `config/chains/screen-then-roadmap.json` is the declarative version of
    the same two-step handoff this function's `feasibility_notes` argument has
    always allowed."""
    name = io.timestamped_name(idea_text)
    saved: dict[str, Path] = {}

    def save(roadmap: dict) -> list[str]:
        saved["path"] = io.save_roadmap(name, idea_text, roadmap)
        return [runlog.relative_ref(saved["path"])]

    roadmap = executor.execute_or_raise(
        "curriculum.roadmap",
        {"idea_text": idea_text, "feasibility_notes": feasibility_notes},
        artifact_hook=save,
    )
    return roadmap, saved["path"]


def draft(idea_text: str):
    roadmap, path = draft_roadmap(idea_text)

    print(f"{roadmap['title']} -- {roadmap['total_sessions']} sessions x {roadmap['session_length_minutes']} min")
    print(f"Roadmap saved: {path}")
    # HUMAN REVIEW GATE -- this is a rough preview, not an authored course.
    # A human still decides whether to proceed to full authoring from here.
    return path


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print('Usage: python -m pipeline.roadmap "<idea text>"')
        sys.exit(1)

    draft(sys.argv[1])
