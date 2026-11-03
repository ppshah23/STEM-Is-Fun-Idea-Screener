"""Input and output contracts for registered skills.

`schemas.py` holds the schemas Claude generates *against* -- what the model is
constrained to return. Those are not the same as a skill's output contract:
`steps.assess_idea_feasibility` takes the model's raw IDEA_FEASIBILITY and
runs it through `pipeline.scoring`, adding `verdict`, `overall_score`,
`safety_override`, and per-check `pass`/`weight`. A downstream skill consumes
*that*, so that is what has to be declared.

So: schemas.py describes the model boundary, this module describes the skill
boundary. Output contracts here are built from schemas.py pieces wherever the
shape is genuinely shared, and never by copying it.

Input contracts did not exist before this module -- every step function just
took positional arguments and trusted them. Declaring them is what lets a
chain be rewired and checked before it runs rather than after it fails.
"""

from __future__ import annotations

from typing import Any

import jsonschema

from . import schemas
from .errors import InputContractViolation, OutputContractViolation

# --------------------------------------------------------------------------
# Shared input fragments
# --------------------------------------------------------------------------

# The teacher questionnaire (pipeline/questionnaire.py). Chip questions answer
# with a list, free-text ones with a string, and the whole thing is optional
# because the CLI path has no form in front of it.
INTAKE_ANSWERS = {
    "type": ["object", "null"],
    "description": "Questionnaire answers keyed by question id; null when unanswered.",
    "additionalProperties": {"type": ["string", "array", "null"]},
}

IDEA_TEXT = {
    "type": "string",
    "minLength": 1,
    "description": "Free-form project idea as the prompter wrote it.",
}

LEVEL = {
    "type": ["string", "null"],
    "enum": ["level_1", "level_2", "level_3", None],
    "description": "Routing level from idea.level_classification, when known.",
}

# --------------------------------------------------------------------------
# Input contracts
# --------------------------------------------------------------------------

IDEA_FEASIBILITY_INPUT = {
    "type": "object",
    "properties": {"idea_text": IDEA_TEXT, "intake": INTAKE_ANSWERS},
    "required": ["idea_text"],
    "additionalProperties": False,
}

IDEA_LEVEL_INPUT = {
    "type": "object",
    # Deliberately idea_text only, matching /api/classify-level: the level
    # matrix is calibrated on unprompted phrasing, and form answers skew
    # goal_clarity and decision_ownership.
    "properties": {"idea_text": IDEA_TEXT},
    "required": ["idea_text"],
    "additionalProperties": False,
}

CURRICULUM_ROADMAP_INPUT = {
    "type": "object",
    "properties": {
        "idea_text": IDEA_TEXT,
        "feasibility_notes": {
            "type": ["object", "null"],
            "description": "An idea.feasibility result, when one has been run.",
        },
        "level": LEVEL,
        "intake": INTAKE_ANSWERS,
    },
    "required": ["idea_text"],
    "additionalProperties": False,
}

CURRICULUM_INTERVIEW_INPUT = {
    "type": "object",
    "properties": {
        "idea_text": IDEA_TEXT,
        "transcript": {
            "type": "array",
            "description": "Growing exchange list; the caller owns and resends it each turn.",
            "items": {
                "type": "object",
                "properties": {
                    "role": {"type": "string", "enum": ["ai", "prompter"]},
                    "message": {"type": "string"},
                },
                "required": ["role", "message"],
                "additionalProperties": False,
            },
        },
        "level": LEVEL,
        "intake": INTAKE_ANSWERS,
    },
    "required": ["idea_text", "transcript"],
    "additionalProperties": False,
}

CURRICULUM_REVIEW_INPUT = {
    "type": "object",
    "properties": {
        "curriculum_text": {
            "type": "string",
            "minLength": 1,
            "description": "The already-completed curriculum the prompter submitted.",
        },
        "constraints": {"type": ["string", "null"]},
    },
    "required": ["curriculum_text"],
    "additionalProperties": False,
}

# --------------------------------------------------------------------------
# Output contracts
# --------------------------------------------------------------------------

# pipeline.scoring adds pass/weight to each dimension and lifts verdict,
# overall_score and safety_override to the top level. `weight` is null for
# safety, which is a hard gate rather than a weighted input.
_SCORED_CHECK = {
    "type": "object",
    "properties": {
        "score": {"type": "integer"},
        "pass": {"type": "boolean"},
        "notes": {"type": "string"},
        "weight": {"type": ["integer", "null"]},
    },
    "required": ["score", "pass", "notes", "weight"],
    "additionalProperties": False,
}

IDEA_FEASIBILITY_OUTPUT = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "verdict": {
            "type": "string",
            "enum": [
                "feasible",
                "feasible_with_changes",
                "needs_more_info",
                "not_feasible",
            ],
        },
        "overall_score": {"type": "integer", "minimum": 0, "maximum": 100},
        "safety_override": {"type": "boolean"},
        "checks": {
            "type": "object",
            "properties": {dim: _SCORED_CHECK for dim in schemas.CHECK_DIMENSIONS},
            "required": list(schemas.CHECK_DIMENSIONS),
            "additionalProperties": False,
        },
        "blocking_issues": {"type": "array", "items": {"type": "string"}},
        "open_questions": {"type": "array", "items": {"type": "string"}},
        "suggested_changes": {"type": "array", "items": {"type": "string"}},
        "suggested_parts": {"type": "array", "items": schemas.SHOPPING_ITEM},
        "mock": {"type": "boolean"},
    },
    "required": [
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
    ],
    "additionalProperties": False,
}

# pipeline.level_matrix returns the Pugh matrix alongside the decision, so the
# routing is auditable rather than just asserted.
IDEA_LEVEL_OUTPUT = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "level": {"type": "string", "enum": ["level_1", "level_2", "level_3"]},
        "level_label": {"type": "string", "enum": ["Guided", "Driven", "Review"]},
        "existing_artifact_override": {"type": "boolean"},
        "matrix": {"type": "object"},
        "signals": {"type": "object"},
        "mock": {"type": "boolean"},
    },
    "required": [
        "summary",
        "level",
        "level_label",
        "existing_artifact_override",
        "matrix",
        "signals",
        "mock",
    ],
    "additionalProperties": False,
}

# These three pass the model's output through untouched, so the skill contract
# is the model contract. Referenced, not copied, so they can't drift.
CURRICULUM_ROADMAP_OUTPUT = schemas.CURRICULUM_ROADMAP
CURRICULUM_INTERVIEW_OUTPUT = schemas.CURRICULUM_INTERVIEW_TURN
CURRICULUM_REVIEW_OUTPUT = schemas.CURRICULUM_REVIEW

# --------------------------------------------------------------------------
# Curriculum Architect (curriculum_developer_tool_v2) contracts
# --------------------------------------------------------------------------

ARCHITECT_CREATE_PROJECT_INPUT = {
    "type": "object",
    "properties": {
        "project_id": {
            "type": "string",
            # v2 validates the slug itself; mirrored here so a bad id fails
            # before we reach across the repo boundary.
            "pattern": "^[a-z0-9][a-z0-9_]*$",
            "minLength": 1,
        },
        "title": {"type": ["string", "null"]},
        "product_line": {"type": "string", "enum": ["explorer", "maker", "innovator"]},
        "domains": {"type": "array", "items": {"type": "string"}},
        "pedagogy_profile_id": {"type": "string"},
        "roadmap": {
            "type": ["object", "null"],
            "description": (
                "A curriculum.roadmap output. Rendered to Markdown and handed to "
                "v2 as intake.md, which is how a screened idea becomes an "
                "Architect project."
            ),
        },
        "idea_text": {
            "type": ["string", "null"],
            "description": (
                "The originating idea, quoted in the rendered intake.md. Declared "
                "separately because curriculum.roadmap's output contract is closed "
                "and does not carry the idea it was drafted from."
            ),
        },
    },
    "required": ["project_id", "product_line"],
    "additionalProperties": False,
}

ARCHITECT_CREATE_PROJECT_OUTPUT = {
    "type": "object",
    "properties": {
        "project_id": {"type": "string"},
        "project_dir": {"type": "string"},
        "title": {"type": "string"},
        "product_line": {"type": "string"},
        "domains": {"type": "array", "items": {"type": "string"}},
        "seeded_from_roadmap": {"type": "boolean"},
    },
    "required": [
        "project_id",
        "project_dir",
        "title",
        "product_line",
        "domains",
        "seeded_from_roadmap",
    ],
    "additionalProperties": False,
}

ARCHITECT_STAGE_INPUT = {
    "type": "object",
    "properties": {
        "project_id": {"type": "string", "minLength": 1},
        # v2's get_llm_client accepts these two only. `anthropic` is NOT
        # offered: the engine has no Anthropic client, so asking for one
        # fails inside v2 rather than here. See ARCHITECTURE_FINDINGS.md 1.1.
        "provider": {"type": "string", "enum": ["fake", "openai"]},
        "lesson_id": {"type": ["string", "null"]},
        "seed_fixture": {
            "type": "boolean",
            "description": (
                "Derive this stage's fixture from the approved upstream run "
                "before running. Only meaningful for provider=fake on S2/S3."
            ),
        },
    },
    "required": ["project_id"],
    "additionalProperties": False,
}

# v2 returns a SkillRunRecord. Only the fields a caller or a downstream step
# can rely on are declared; `envelope` carries v2's own validated payload,
# which v2's stage schemas already govern.
ARCHITECT_STAGE_OUTPUT = {
    "type": "object",
    "properties": {
        "run_id": {"type": "string"},
        "project_id": {"type": "string"},
        "stage_id": {"type": "string"},
        "stage_version": {"type": "string"},
        "status": {"type": "string"},
        "lesson_id": {"type": ["string", "null"]},
        "envelope": {"type": ["object", "null"]},
        "validation_report": {"type": "object"},
        "approval_required": {"type": "boolean"},
    },
    "required": [
        "run_id",
        "project_id",
        "stage_id",
        "stage_version",
        "status",
        "envelope",
        "approval_required",
    ],
    "additionalProperties": False,
}


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def _format_errors(schema: dict[str, Any], instance: Any) -> list[str]:
    """Every validation error, deepest path first, not just the first one."""
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(instance), key=lambda e: list(e.absolute_path))
    formatted = []
    for err in errors:
        path = ".".join(str(p) for p in err.absolute_path) or "<root>"
        formatted.append(f"{path}: {err.message}")
    return formatted


def validate_input(skill_id: str, schema: dict[str, Any], payload: Any) -> None:
    errors = _format_errors(schema, payload)
    if errors:
        raise InputContractViolation(
            f"{skill_id}: inputs do not satisfy the input contract "
            f"({len(errors)} problem(s))",
            errors,
        )


def validate_output(skill_id: str, schema: dict[str, Any], payload: Any) -> None:
    errors = _format_errors(schema, payload)
    if errors:
        raise OutputContractViolation(
            f"{skill_id}: output does not satisfy the output contract "
            f"({len(errors)} problem(s))",
            errors,
        )


def declared_fields(schema: dict[str, Any]) -> set[str]:
    """Top-level property names a schema declares.

    Used by the chain compatibility check to decide whether
    `$steps.x.output.foo` names something the producing skill actually
    promises. An object with no `properties` (or with additionalProperties
    open) returns empty, which the checker reads as "can't verify" rather
    than "invalid".
    """
    if schema.get("type") not in ("object", ["object"], None):
        return set()
    return set(schema.get("properties", {}))


def accepts_additional(schema: dict[str, Any]) -> bool:
    """Whether a schema permits properties it doesn't name."""
    return schema.get("additionalProperties", True) is not False
