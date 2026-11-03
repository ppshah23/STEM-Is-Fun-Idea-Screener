"""The skill registry: one entry per Idea Screener and Curriculum Architect skill.

This is the inventory, and it is code rather than a document so it cannot
drift from what actually runs. `docs/SKILL_INVENTORY.md` is generated from
this module (`python -m pipeline.skillctl inventory --markdown`), not
maintained alongside it.

Readiness is a judgement about whether a skill can be *executed and relied
on*, not about whether its playbook reads well:

  ready                 Has an input contract, an output contract, a handler,
                        and deterministic failure behaviour. Safe to run
                        standalone and to wire into a chain.
  needs_clarification   Implemented and reachable, but something a contract
                        would have to pin down is still undecided -- almost
                        always a missing output schema, which means its
                        output cannot be validated and no downstream step can
                        safely consume it. `notes` says what decision is
                        outstanding.
  future                Deliberately not implemented yet. `notes` says what
                        it is waiting on.

Only `ready` skills execute. The executor refuses the others by design (see
pipeline/errors.py SkillNotReady) rather than running them unvalidated.

Versioning. Each ready skill carries an explicit semver that this module
owns. A version alone is not enough, though: a skill's behaviour is its
playbook plus its contracts, and editing `skills/idea-feasibility.md` changes
behaviour without touching any version string. So each entry also computes a
`fingerprint` over its playbook text and its two contracts. The version is
what you promise; the fingerprint is what actually ran, and both go into
every execution record.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from . import contracts, handlers
from .errors import SkillNotFound
from .skills import SKILLS_DIR

READY = "ready"
NEEDS_CLARIFICATION = "needs_clarification"
FUTURE = "future"

IDEA_SCREENER = "idea_screener"
CURRICULUM_ARCHITECT = "curriculum_architect"


@dataclass(frozen=True)
class Skill:
    id: str
    version: str
    title: str
    toolchain: str
    readiness: str
    scope: str
    notes: str = ""
    playbook: str | None = None
    input_schema: dict[str, Any] | None = None
    output_schema: dict[str, Any] | None = None
    handler: Callable[..., dict] | None = None
    # v2 gates each stage on a human; the Idea Screener's own skills stop for
    # review but have no machine-enforced gate, so this is informational.
    approval_gate: str = "none"
    # Where the version string comes from, when it isn't this file.
    version_source: str = "pipeline/registry.py"
    consumes: tuple[str, ...] = field(default_factory=tuple)

    @property
    def is_ready(self) -> bool:
        return self.readiness == READY

    def playbook_path(self) -> Path | None:
        if not self.playbook:
            return None
        return SKILLS_DIR / f"{self.playbook}.md"

    def fingerprint(self) -> str:
        """Stable hash of everything that determines this skill's behaviour.

        Changes when the playbook text or either contract changes, even if
        `version` doesn't -- which is the point. Recorded on every execution
        so an unexpected output can be traced to an unversioned edit.
        """
        parts: list[str] = [self.id, self.version]

        path = self.playbook_path()
        if path is not None and path.is_file():
            parts.append(hashlib.sha256(path.read_bytes()).hexdigest())
        else:
            parts.append("no-playbook")

        for schema in (self.input_schema, self.output_schema):
            if schema is None:
                parts.append("no-schema")
            else:
                canonical = json.dumps(schema, sort_keys=True, default=str)
                parts.append(hashlib.sha256(canonical.encode("utf-8")).hexdigest())

        return hashlib.sha256("\x00".join(parts).encode("utf-8")).hexdigest()[:12]


# --------------------------------------------------------------------------
# Curriculum Architect stage versions
# --------------------------------------------------------------------------

# v2 owns its stage versions in content/skills/<stage>/skill.yaml. Read them
# live so this registry reports what the engine will actually run, and fall
# back to the version pinned here when the checkout is absent -- listing the
# inventory must work without the sibling repo.
_ARCHITECT_FALLBACK_VERSION = "0.1.0"


def architect_stage_version(stage_id: str) -> tuple[str, str]:
    """(version, source) for a v2 stage."""
    try:
        from . import v2_bridge
        from curriculum_engine.application.skill_registry import load_stage_definition

        definition = load_stage_definition(stage_id, v2_bridge.V2_ROOT)
        version = str(definition.get("version", _ARCHITECT_FALLBACK_VERSION))
        return version, f"v2:content/skills/{stage_id}/skill.yaml"
    except Exception:
        return _ARCHITECT_FALLBACK_VERSION, "pipeline/registry.py (v2 checkout unavailable)"


def _architect(stage_id: str, **kwargs: Any) -> Skill:
    version, source = architect_stage_version(stage_id)
    return Skill(version=version, version_source=source, **kwargs)


# --------------------------------------------------------------------------
# The inventory
# --------------------------------------------------------------------------


def _build_registry() -> dict[str, Skill]:
    entries: list[Skill] = [
        # ---------------- Idea Screener: ready ----------------
        Skill(
            id="idea.feasibility",
            version="1.0.0",
            title="Idea feasibility screen",
            toolchain=IDEA_SCREENER,
            readiness=READY,
            scope="idea",
            playbook="idea-feasibility",
            input_schema=contracts.IDEA_FEASIBILITY_INPUT,
            output_schema=contracts.IDEA_FEASIBILITY_OUTPUT,
            handler=handlers.idea_feasibility,
            notes=(
                "Model scores 7 dimensions; pipeline.scoring turns them into a "
                "weighted verdict, with safety as a hard override rather than a "
                "weighted input."
            ),
        ),
        Skill(
            id="idea.level_classification",
            version="1.0.0",
            title="Idea level classification",
            toolchain=IDEA_SCREENER,
            readiness=READY,
            scope="idea",
            playbook="idea-level-classification",
            input_schema=contracts.IDEA_LEVEL_INPUT,
            output_schema=contracts.IDEA_LEVEL_OUTPUT,
            handler=handlers.idea_level_classification,
            notes=(
                "Model scores 5 signals; pipeline.level_matrix routes via a Pugh "
                "matrix with Level 1 as the datum. Takes idea text only -- form "
                "answers would skew goal_clarity and decision_ownership."
            ),
        ),
        Skill(
            id="curriculum.roadmap",
            version="1.0.0",
            title="Day-by-day curriculum roadmap",
            toolchain=IDEA_SCREENER,
            readiness=READY,
            scope="course",
            playbook="curriculum-roadmap",
            input_schema=contracts.CURRICULUM_ROADMAP_INPUT,
            output_schema=contracts.CURRICULUM_ROADMAP_OUTPUT,
            handler=handlers.curriculum_roadmap,
            consumes=("idea.feasibility", "idea.level_classification"),
            notes=(
                "Optional feasibility_notes and level inputs are what make this "
                "rewireable: it runs standalone, after the screen, or after "
                "classification."
            ),
        ),
        Skill(
            id="curriculum.interview_turn",
            version="1.0.0",
            title="Pre-roadmap clarifying interview turn",
            toolchain=IDEA_SCREENER,
            readiness=READY,
            scope="idea",
            playbook="curriculum-interview",
            input_schema=contracts.CURRICULUM_INTERVIEW_INPUT,
            output_schema=contracts.CURRICULUM_INTERVIEW_OUTPUT,
            handler=handlers.curriculum_interview_turn,
            notes=(
                "One turn per call and stateless -- the caller owns the transcript "
                "and resends it. A chain cannot drive this to completion on its "
                "own; it needs a human or a loop that decides when status is 'ready'."
            ),
        ),
        Skill(
            id="curriculum.review",
            version="1.0.0",
            title="Completed-curriculum review",
            toolchain=IDEA_SCREENER,
            readiness=READY,
            scope="course",
            playbook="curriculum-review",
            input_schema=contracts.CURRICULUM_REVIEW_INPUT,
            output_schema=contracts.CURRICULUM_REVIEW_OUTPUT,
            handler=handlers.curriculum_review,
            notes=(
                "Level-3 path. Never rewrites the prompter's substance; reorganizes "
                "it onto the house day-arc and slide-layout taxonomy."
            ),
        ),
        # ---------------- Curriculum Architect: ready ----------------
        _architect(
            "S1",
            id="architect.create_project",
            title="Create Architect project pack",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=READY,
            scope="course",
            input_schema=contracts.ARCHITECT_CREATE_PROJECT_INPUT,
            output_schema=contracts.ARCHITECT_CREATE_PROJECT_OUTPUT,
            handler=handlers.architect_create_project,
            consumes=("curriculum.roadmap",),
            notes=(
                "Deterministic, no model call. The Idea Screener -> Architect "
                "boundary: renders a roadmap to Markdown as v2's intake.md and "
                "seeds S0 plus the S1 fixture. Versioned with S1 because that is "
                "the stage whose fixture it seeds."
            ),
        ),
        _architect(
            "S1",
            id="architect.s1_domain_plan",
            title="S1 domain and progression plan",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=READY,
            scope="course",
            input_schema=contracts.ARCHITECT_STAGE_INPUT,
            output_schema=contracts.ARCHITECT_STAGE_OUTPUT,
            handler=handlers.architect_s1,
            approval_gate="hard",
            consumes=("architect.create_project",),
            notes=(
                "Live on provider=openai; replays a fixture on fake. There is no "
                "anthropic provider in v2 -- see ARCHITECTURE_FINDINGS.md 1.1."
            ),
        ),
        _architect(
            "S2",
            id="architect.s2_lesson_architecture",
            title="S2 lesson architecture",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=READY,
            scope="course",
            input_schema=contracts.ARCHITECT_STAGE_INPUT,
            output_schema=contracts.ARCHITECT_STAGE_OUTPUT,
            handler=handlers.architect_s2,
            approval_gate="hard",
            consumes=("architect.s1_domain_plan",),
            notes="Requires an approved S1. On provider=fake, needs seed_fixture first.",
        ),
        _architect(
            "S3",
            id="architect.s3_lesson_content",
            title="S3 lesson content outline",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=READY,
            scope="lesson",
            input_schema=contracts.ARCHITECT_STAGE_INPUT,
            output_schema=contracts.ARCHITECT_STAGE_OUTPUT,
            handler=handlers.architect_s3,
            approval_gate="hard",
            consumes=("architect.s2_lesson_architecture",),
            notes=(
                "Per lesson -- requires lesson_id from lessons_index.md, written "
                "when S2 is approved. On provider=fake, needs seed_fixture first."
            ),
        ),
        # ---------------- Idea Screener: needs clarification ----------------
        # All six share one root cause: pipeline.steps calls run_skill without
        # an output_schema, so the response is best-effort JSON-parsed and
        # there is nothing to validate against. Until each has a schema in
        # schemas.py, no contract can be written and no chain can consume them.
        Skill(
            id="curriculum.analysis",
            version="0.1.0",
            title="Curriculum analysis for an audience",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="course",
            playbook="curriculum-analysis",
            notes=(
                "No output schema (steps.analyze_course passes no output_schema), so "
                "output cannot be validated. Also needs a decision on where its "
                "`pedagogy` argument comes from: orchestrator.run passes {} and "
                "skills/instructor-pedagogy.md has no loader."
            ),
        ),
        Skill(
            id="grade_level.adaptation",
            version="0.1.0",
            title="Grade-level content adaptation",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="course",
            playbook="grade-level-adaptation",
            notes="No output schema. Consumes curriculum.analysis, which has none either.",
        ),
        Skill(
            id="lesson.planning",
            version="0.1.0",
            title="Lesson sequence planning",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="course",
            playbook="lesson-planning",
            notes=(
                "No output schema. Overlaps architect.s2_lesson_architecture, which "
                "does have one -- see the open question about which owns lesson "
                "sequencing."
            ),
        ),
        Skill(
            id="slide.storytelling",
            version="0.1.0",
            title="Slide-by-slide outline",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="lesson",
            playbook="slide-storytelling",
            notes=(
                "No output schema, though schemas.RESTRUCTURED_SLIDE already models "
                "a slide for curriculum.review -- reusing it is the obvious fix."
            ),
        ),
        Skill(
            id="worksheet.generation",
            version="0.1.0",
            title="Worksheet spec",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="lesson",
            playbook="worksheet-generation",
            notes="No output schema. Its only consumer, io.export_worksheet, is a stub.",
        ),
        Skill(
            id="curriculum.evaluation",
            version="0.1.0",
            title="Objective-preservation evaluation",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="course",
            playbook="curriculum-evaluation",
            notes=(
                "No output schema. Also takes a `rubric_context` that "
                "orchestrator.run passes as {} -- the rubric source is undecided."
            ),
        ),
        Skill(
            id="instructor.pedagogy",
            version="0.1.0",
            title="Instructor pedagogy profile",
            toolchain=IDEA_SCREENER,
            readiness=NEEDS_CLARIFICATION,
            scope="instructor",
            playbook="instructor-pedagogy",
            notes=(
                "Playbook exists but nothing loads it -- there is no step function "
                "and no profile store. Duplicates architect.sp_pedagogy_profile; one "
                "of the two should own instructor profiles."
            ),
        ),
        # ---------------- Curriculum Architect: needs clarification ----------------
        _architect(
            "Sp",
            id="architect.sp_pedagogy_profile",
            title="Sp instructor pedagogy profile",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=NEEDS_CLARIFICATION,
            scope="instructor",
            approval_gate="soft",
            notes=(
                "Has guidance.md and skill.yaml but no stage payload schema, so v2 "
                "cannot run it live (not in LIVE_STAGES). Profiles are read from "
                "content/instructor_pedagogy/ instead. Overlaps "
                "instructor.pedagogy."
            ),
        ),
        _architect(
            "S0",
            id="architect.s0_intake",
            title="S0 project intake",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=NEEDS_CLARIFICATION,
            scope="course",
            approval_gate="soft",
            notes=(
                "Has a payload schema but is not generated -- create-project writes "
                "the S0 envelope from intake.md, so architect.create_project already "
                "covers this path. Whether S0 should ever be a model call is open."
            ),
        ),
        # ---------------- Future ----------------
        _architect(
            "S4",
            id="architect.s4_artifact_outline",
            title="S4 slide/artifact outline",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=FUTURE,
            scope="lesson",
            approval_gate="soft",
            notes=(
                "guidance.md and skill.yaml exist; no payload schema and not in v2's "
                "LIVE_STAGES. Waiting on a schema, and on the slide.storytelling "
                "overlap being resolved."
            ),
        ),
        Skill(
            id="architect.coverage_review",
            version="0.0.0",
            title="Coverage review (legacy Skill 1)",
            toolchain=CURRICULUM_ARCHITECT,
            readiness=FUTURE,
            scope="course",
            version_source="v2:content/skills/_deferred/ (no skill.yaml)",
            notes=(
                "Deliberately deferred in v2 -- content/skills/_deferred/, no "
                "skill.yaml, excluded from stage discovery by the leading "
                "underscore. Off the default path; for greenfield courses with "
                "messy source curricula."
            ),
        ),
        # The deferred stages from v2's own registry proposal,
        # docs/architecture/SKILL_REGISTRY_V0.md "Deferred stages
        # (post-prototype slice)". None has a skill.yaml, a payload schema, or
        # a folder under content/skills/, so none is discoverable by v2's
        # stage registry -- they exist as a documented plan, and in T-CODE's
        # case as finished guidance content. Inventoried here because they are
        # named Curriculum Architect stages; omitting them would make the
        # Future column look like just the two code stubs.
        Skill(
            id="export.pptx",
            version="0.0.0",
            title="Slide deck export",
            toolchain=IDEA_SCREENER,
            readiness=FUTURE,
            scope="lesson",
            notes=(
                "io.export_pptx raises NotImplementedError. Deterministic rendering, "
                "no model call. Needs Framework/Template.pptx wired up via "
                "python-pptx and the layout taxonomy in "
                "Framework/CURRICULUM_STYLE_GUIDE.md section 2."
            ),
        ),
        Skill(
            id="export.worksheet",
            version="0.0.0",
            title="Worksheet export",
            toolchain=IDEA_SCREENER,
            readiness=FUTURE,
            scope="lesson",
            notes=(
                "io.export_worksheet raises NotImplementedError. Blocked on "
                "worksheet.generation having an output schema to render from."
            ),
        ),
    ]

    entries.extend(_deferred_architect_stages())

    return {skill.id: skill for skill in entries}


# Documented in v2's registry proposal but not built. `branch` stages activate
# from S1's `activated_branches[]` rather than running in sequence.
_DEFERRED_V2_DOC = "v2:docs/architecture/SKILL_REGISTRY_V0.md (deferred, no skill.yaml)"


def _deferred_architect_stages() -> list[Skill]:
    def entry(skill_id: str, title: str, scope: str, notes: str) -> Skill:
        return Skill(
            id=skill_id,
            version="0.0.0",
            title=title,
            toolchain=CURRICULUM_ARCHITECT,
            readiness=FUTURE,
            scope=scope,
            version_source=_DEFERRED_V2_DOC,
            notes=notes,
        )

    return [
        entry(
            "architect.t_bom",
            "T-BOM bill-of-materials architect",
            "course",
            "Proposes parts, then a human makes the inventory decision. Would "
            "overlap idea.feasibility's suggested_parts and "
            "curriculum.roadmap's shopping_list, which already find real "
            "purchasable parts by web search -- so who owns parts is an open "
            "question, not just a missing stage.",
        ),
        entry(
            "architect.t_inv",
            "T-INV inventory review",
            "course",
            "Compare a proposed BOM against real stock (Airtable, per v2's "
            "note). Blocked on T-BOM and on an inventory source of truth.",
        ),
        entry(
            "architect.t_code",
            "T-CODE code architect / author / teaching",
            "lesson",
            "Arduino branch, activated by S1. Guidance content is COMPLETE in "
            "content/domains/arduino/technical_branches/T-CODE/ "
            "(architect.md, author.md, teaching.md -- legacy CodeA/B/C, all "
            "marked done in LEGACY_SKILL_DECOMPOSITION.md). What is missing is "
            "the stage: no skill.yaml, no payload schema, nothing runs it. The "
            "closest-to-ready Future item.",
        ),
        entry(
            "architect.t_sch",
            "T-SCH schematic / wiring intent",
            "lesson",
            "Electronics and Arduino branch. Stub content exists at "
            "content/domains/electronics/technical_branches/T-SCH/"
            "wiring_intent.md; no stage, no schema.",
        ),
        entry(
            "architect.t_cad",
            "T-CAD CAD / printable intent",
            "lesson",
            "Mechanical and 3D-printing branch. Stub content at "
            "technical_branches/T-CAD/intent.md under both domains; no stage, "
            "no schema. Both parent domains are themselves Phase-4 stubs.",
        ),
        entry(
            "architect.s_eval",
            "S-EVAL quality evaluation",
            "course",
            "Scores produced curriculum against eval dimensions. Overlaps "
            "curriculum.evaluation on the Idea Screener side, which is itself "
            "Needs clarification -- so quality evaluation is currently modelled "
            "twice and implemented nowhere.",
        ),
        entry(
            "architect.s_rev",
            "S-REV eval-guided revision",
            "course",
            "Revises curriculum from S-EVAL findings. Blocked on S-EVAL. Also "
            "the only stage that would rewrite an approved artifact, which the "
            "approval-gate model has no answer for yet.",
        ),
    ]



_REGISTRY: dict[str, Skill] | None = None


def registry() -> dict[str, Skill]:
    """The registry, built once per process.

    Built lazily rather than at import time because the Architect entries read
    versions from the v2 checkout, and importing this module must not depend
    on that checkout being present.
    """
    global _REGISTRY
    if _REGISTRY is None:
        _REGISTRY = _build_registry()
    return _REGISTRY


def reset_cache() -> None:
    """Drop the cached registry. For tests that move the v2 root."""
    global _REGISTRY
    _REGISTRY = None


def get(skill_id: str) -> Skill:
    try:
        return registry()[skill_id]
    except KeyError:
        known = ", ".join(sorted(registry()))
        raise SkillNotFound(f"Unknown skill: {skill_id}. Registered: {known}") from None


def all_skills() -> list[Skill]:
    return sorted(registry().values(), key=lambda s: (s.toolchain, s.id))


def ready_skills() -> list[Skill]:
    return [s for s in all_skills() if s.is_ready]


def by_readiness(readiness: str) -> list[Skill]:
    return [s for s in all_skills() if s.readiness == readiness]
