"""Advance a Curriculum Architect project from the app, not just the CLI.

The web UI could already say where a project stood; it could not move one.
This is the service layer that lets it, and the whole of it is shaped by two
constraints that are not negotiable from a button:

**Writes go to the workspace, never to the source checkout.** Every function
here that can write calls workspace.activate() first and fails loudly if no
workspace has been built. The read-only checkout is reachable only through
`overview`, and only to list what could be brought over.

**The human gate stays a human gate.** `advance` runs a stage and returns a
*pending* run. Nothing here approves anything; `approve` is a separate call
the person makes after reading the output. v2's design is one review per
stage, and collapsing run-and-approve into one endpoint would quietly delete
that -- see docs/ARCHITECTURE_FINDINGS.md §3.3.
"""

from __future__ import annotations

from typing import Any

from . import workspace

# S2 and S3 read a fixture derived from the approved stage above them. S0/S1
# are seeded by create-project, so only these two need a seeding pass before
# `fake` can run them.
NEEDS_FIXTURE = frozenset({"S2", "S3"})

# S4 cannot run through this bridge on either provider, so the UI refuses it
# with the reason rather than letting the engine fail halfway in:
#   - `fake`   -> v2's FIXTURE_FILES has no S4 entry, and its per-lesson
#                 fixture lookup is written for S3 only.
#   - `openai` -> LIVE_OPENAI_STAGES is {S1, S2, S3}; S4 is refused up front.
# Projects that show approved S4 runs got them from somewhere other than this
# code path. See docs/ARCHITECTURE_FINDINGS.md.
UNRUNNABLE = {
    "S4": (
        "S4 cannot run through this bridge. v2 has no fake fixture mapping for "
        "it, and its live provider accepts S1, S2 and S3 only. Advancing past "
        "S3 needs a change in curriculum_developer_tool_v2."
    )
}


class ArchitectError(RuntimeError):
    """Something the person can act on, phrased for the screen it lands on."""


def _writable():
    """Activate the workspace and hand back the bridge, or explain why not."""
    try:
        workspace.activate()
    except FileNotFoundError as exc:
        raise ArchitectError(str(exc)) from exc
    from . import v2_bridge

    return v2_bridge


def _run_dict(record: Any) -> dict:
    report = getattr(record, "validation_report", None) or {}
    return {
        "id": record.id,
        "project": record.project_slug,
        "stage": record.stage_id,
        "version": record.stage_version,
        "status": record.status,
        "lesson": record.lesson_id,
        "created_at": record.created_at,
        "approved_at": record.approved_at,
        "approved_by": record.approved_by,
        "valid": bool(report.get("valid", True)),
        "errors": list(report.get("errors") or []),
        "markdown": record.rendered_markdown,
    }


def overview() -> dict:
    """What can be worked on here, and what could be brought over.

    Deliberately two lists rather than one merged one: a project in the
    workspace can be advanced, a project in the source checkout cannot be
    touched until it is copied, and blurring that is how someone ends up
    believing they wrote into a read-only tree.
    """
    state = workspace.status()
    adoptable = [p for p in state["source_projects"] if p not in state["workspace_projects"]]
    return {
        "workspace": state["workspace"],
        "built": state["exists"],
        "source": state["source"],
        "projects": state["workspace_projects"],
        "adoptable": adoptable,
        "init_hint": "python -m pipeline.workspace init --project <slug>",
    }


def use_workspace() -> bool:
    """Point this process at the workspace if there is one. Says whether it did.

    For readers rather than writers: a page that lists projects should show
    the workspace's state when it exists, because that is where the runs are
    going, and fall back to the read-only checkout when it does not, because a
    list is still better than an error.
    """
    try:
        _writable()
    except ArchitectError:
        return False
    return True


def adopt(project: str) -> dict:
    """Copy a project and its run history out of the read-only checkout."""
    try:
        _, copied, kept = workspace.build([project])
    except (FileNotFoundError, ValueError) as exc:
        raise ArchitectError(str(exc)) from exc
    return {"project": project, "copied": bool(copied), "already_here": bool(kept)}


def position(project: str) -> dict:
    """Where the project stands, read from the workspace."""
    _writable()
    from . import flow_map

    if project not in flow_map.list_projects():
        raise ArchitectError(
            f"{project!r} is not in the workspace. Bring it over first, "
            "or pick one of: " + (", ".join(flow_map.list_projects()) or "none")
        )
    flow = flow_map.build_flow(project, flow_map._stage_meta())
    out = flow_map.as_dict(flow)
    out["blocked"] = UNRUNNABLE.get(flow.next_stage)
    return out


def advance(project: str, *, provider: str = "fake") -> dict:
    """Run whatever comes next and leave it pending for a human to read.

    The stage is not a parameter on purpose. The next step is a property of
    the run history -- a half-finished S3 goes back to S3 for the next lesson,
    not on to S4 -- and letting a caller name the stage would let the UI and
    the engine disagree about where the project is.
    """
    bridge = _writable()
    where = position(project)
    stage = where["next_stage"]
    lesson = where["next_lesson"] or None

    if not stage:
        raise ArchitectError(f"{project} has no stage queued -- every stage is approved.")
    if where["blocked"]:
        raise ArchitectError(where["blocked"])

    try:
        if stage in NEEDS_FIXTURE:
            bridge.seed_next_fixture(project_slug=project, stage_id=stage, lesson_id=lesson)
        record = bridge.run_skill(
            stage_id=stage, project_slug=project, provider=provider, lesson_id=lesson
        )
    except bridge.SkillRunError as exc:
        raise ArchitectError(str(exc)) from exc

    run = _run_dict(record)
    run["gate"] = where["next_gate"]
    run["provider"] = provider
    return run


def approve(project: str, run_id: str, *, approved_by: str = "app-user") -> dict:
    bridge = _writable()
    try:
        record = bridge.approve_run(
            project_slug=project, run_id=run_id, approved_by=approved_by
        )
    except bridge.SkillRunError as exc:
        raise ArchitectError(str(exc)) from exc
    return _run_dict(record)


def reject(project: str, run_id: str) -> dict:
    bridge = _writable()
    try:
        record = bridge.reject_run(project_slug=project, run_id=run_id)
    except bridge.SkillRunError as exc:
        raise ArchitectError(str(exc)) from exc
    return _run_dict(record)


def runs(project: str) -> list[dict]:
    bridge = _writable()
    try:
        return [_run_dict(r) for r in bridge.list_runs(project)]
    except bridge.SkillRunError as exc:
        raise ArchitectError(str(exc)) from exc
