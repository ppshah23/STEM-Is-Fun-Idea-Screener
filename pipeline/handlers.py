"""Uniform handlers for registered skills.

Every handler takes keyword arguments matching its input contract and returns
a plain dict matching its output contract. That uniformity is what lets the
executor and the chain runner treat an Idea Screener step and a Curriculum
Architect stage as the same kind of thing.

These are adapters, not reimplementations: the Idea Screener handlers call
`pipeline.steps` exactly as `pipeline.intake` and `app.py` always have, and
the Architect handlers call `pipeline.v2_bridge`. Nothing here duplicates a
decision that already lives in scoring.py, level_matrix.py, or v2's engine.

The one real job they do beyond forwarding is translating foreign failures
into this package's taxonomy (pipeline/errors.py), so an execution record
carries a code the reporting layer can group on instead of a vendor's
exception name.
"""

from __future__ import annotations

from typing import Any

from . import io, steps
from .errors import (
    PrerequisiteMissing,
    SkillExecutionError,
    SkillUnavailable,
)

# --------------------------------------------------------------------------
# Idea Screener
# --------------------------------------------------------------------------


def idea_feasibility(*, idea_text: str, intake: dict | None = None) -> dict:
    return steps.assess_idea_feasibility(idea_text, intake)


def idea_level_classification(*, idea_text: str) -> dict:
    return steps.classify_idea_level(idea_text)


def curriculum_roadmap(
    *,
    idea_text: str,
    feasibility_notes: dict | None = None,
    level: str | None = None,
    intake: dict | None = None,
) -> dict:
    return steps.draft_curriculum_roadmap(
        idea_text, feasibility_notes=feasibility_notes, level=level, intake=intake
    )


def curriculum_interview_turn(
    *,
    idea_text: str,
    transcript: list[dict],
    level: str | None = None,
    intake: dict | None = None,
) -> dict:
    return steps.interview_turn(idea_text, transcript, level, intake)


def curriculum_review(*, curriculum_text: str, constraints: str | None = None) -> dict:
    return steps.review_curriculum(curriculum_text, constraints)


# --------------------------------------------------------------------------
# Curriculum Architect (curriculum_developer_tool_v2)
# --------------------------------------------------------------------------

# Substrings of v2's SkillRunError messages that mean "the wiring is fine, the
# upstream work just hasn't happened". Matched rather than typed because v2
# raises one SkillRunError for every failure mode it has.
_PREREQUISITE_SIGNALS = (
    "missing approved upstream stage",
    "no approved s1 run found",
    "no approved s2 run found",
    "project not found",
    "project manifest missing",
    "requires approved s2",
    "see lessons_index",
)


def _bridge():
    """Import the v2 bridge, or explain precisely what's missing.

    Kept lazy so the registry can be listed, and the Idea Screener skills can
    run, in a checkout that has no sibling curriculum_developer_tool_v2.
    """
    try:
        from . import v2_bridge
    except ImportError as exc:
        raise SkillUnavailable(
            "curriculum_developer_tool_v2's engine is not importable. Install it with "
            '`pip install -r requirements.txt` (which includes `-e '
            "../../curriculum_developer_tool_v2`), or set CURRICULUM_V2_ROOT if the two "
            f"repos are not siblings. Underlying error: {exc}"
        ) from exc
    if not v2_bridge.V2_ROOT.is_dir():
        raise SkillUnavailable(
            f"curriculum_developer_tool_v2 checkout not found at {v2_bridge.V2_ROOT}. "
            "Check it out as a sibling of STEM-Is-Fun-V2/, or set CURRICULUM_V2_ROOT."
        )
    return v2_bridge


def _translate(exc: Exception, context: str) -> SkillExecutionError | PrerequisiteMissing:
    message = str(exc)
    if any(signal in message.lower() for signal in _PREREQUISITE_SIGNALS):
        return PrerequisiteMissing(f"{context}: {message}")
    return SkillExecutionError(f"{context}: {message}", cause=exc)


def architect_create_project(
    *,
    project_id: str,
    product_line: str,
    title: str | None = None,
    domains: list[str] | None = None,
    pedagogy_profile_id: str = "stem_is_fun_default",
    roadmap: dict | None = None,
    idea_text: str | None = None,
) -> dict:
    """Create a v2 project pack, optionally seeded from a screened roadmap.

    This is the actual Idea Screener -> Curriculum Architect boundary. A
    roadmap is rendered with the *existing* `io.render_roadmap_markdown` and
    handed to v2 as intake.md, so the Architect's S0 intake is the same
    document a human would have reviewed -- no second renderer, no parallel
    format to keep in sync.
    """
    bridge = _bridge()

    from_intake = None
    resolved_title = title
    if roadmap is not None:
        rendered = io.render_roadmap_markdown(idea_text or roadmap.get("title", ""), roadmap)
        if not resolved_title:
            resolved_title = roadmap.get("title") or "Untitled project"
        # v2 reads intake from a path, so the rendered doc needs a file. It
        # goes in this project's own output/ tree rather than the system temp
        # dir, so the handed-over document is as auditable as everything else
        # the pipeline writes.
        intake_dir = io.OUTPUT_DIR / "architect_intake"
        intake_dir.mkdir(parents=True, exist_ok=True)
        from_intake = intake_dir / f"{project_id}.md"
        from_intake.write_text(rendered, encoding="utf-8")

    if not resolved_title:
        raise PrerequisiteMissing(
            "architect.create_project needs either `title` or a `roadmap` to take one from"
        )

    try:
        project_dir = bridge.create_project(
            project_id=project_id,
            title=resolved_title,
            product_line=product_line,
            domains=domains or [],
            pedagogy_profile_id=pedagogy_profile_id,
            from_intake=from_intake,
        )
    except Exception as exc:
        raise _translate(exc, "architect.create_project") from exc

    return {
        "project_id": project_id,
        "project_dir": str(project_dir),
        "title": resolved_title,
        "product_line": product_line,
        "domains": domains or [],
        "seeded_from_roadmap": roadmap is not None,
    }


def _architect_stage(
    stage_id: str,
    *,
    project_id: str,
    provider: str = "fake",
    lesson_id: str | None = None,
    seed_fixture: bool = False,
) -> dict:
    bridge = _bridge()

    # provider=fake replays a fixture envelope. create-project seeds S1's, but
    # S2/S3 have to be derived from the approved upstream run first -- that is
    # v2's own fixture_builder, not an LLM call.
    if seed_fixture and provider == "fake" and stage_id in ("S2", "S3"):
        try:
            bridge.seed_next_fixture(
                project_slug=project_id, stage_id=stage_id, lesson_id=lesson_id
            )
        except Exception as exc:
            raise _translate(exc, f"architect.{stage_id.lower()} fixture seeding") from exc

    try:
        record = bridge.run_skill(
            stage_id=stage_id,
            project_slug=project_id,
            provider=provider,
            lesson_id=lesson_id,
        )
    except Exception as exc:
        raise _translate(exc, f"architect.{stage_id.lower()}") from exc

    return {
        "run_id": record.id,
        "project_id": record.project_slug,
        "stage_id": record.stage_id,
        "stage_version": record.stage_version,
        "status": record.status,
        "lesson_id": record.lesson_id,
        "envelope": record.output_json,
        "validation_report": record.validation_report or {},
        # v2 gates every stage on a human. A chain can produce the run but
        # must not advance past it on its own, so this is surfaced rather
        # than inferred from `status`.
        "approval_required": record.status == "pending",
    }


def architect_s1(**kwargs: Any) -> dict:
    return _architect_stage("S1", **kwargs)


def architect_s2(**kwargs: Any) -> dict:
    return _architect_stage("S2", **kwargs)


def architect_s3(**kwargs: Any) -> dict:
    return _architect_stage("S3", **kwargs)
