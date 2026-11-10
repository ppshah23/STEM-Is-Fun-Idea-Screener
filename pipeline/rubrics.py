"""The shared rubric format: one shape every skill's criteria are written in.

    python -m pipeline.rubrics --list
    python -m pipeline.rubrics --show idea.feasibility

A rubric says what a good output of one skill looks like, in a form something
other than a person can read. It is a config file, not code, for the same
reason `config/chains/` is: the criteria for "is this roadmap any good" belong
to whoever owns the curriculum, and they must be able to change them, and to
see that they changed, without a release.

Two kinds of criterion, and the split is the point:

  **deterministic** -- a named check over the output. Cheap, exact, repeatable,
  and it cannot be argued with. Required fields, enums, counts, cross-field
  agreement, placeholder text. These are facts about the artifact.

  **judged** -- a question put to a model. Everything deterministic checks
  cannot reach: whether a justification is specific to *this* idea, whether a
  day's activities could fill the minutes claimed, whether the reading level
  suits the grade band. These are opinions, so they carry evidence and are
  scored on a scale rather than passing or failing.

Scoring is a weighted mean of criterion scores, and a rubric passes when it
clears `threshold.pass` *and* every criterion meets its floor *and* nothing
scored a critical failure.

**The scale is the rubric's to declare.** By default a criterion scores 0..1,
which suits criteria that mostly pass or fail. A rubric that wants graded
judgement declares one instead:

    "scale": {"max": 4, "anchors": {
        "0": "missing or wrong", "1": "major deficiencies",
        "2": "partially meets",  "3": "meets with minor issues",
        "4": "strong"}}

Named anchors are not decoration. They are what a judge is given in place of
"score this out of four", and the difference between a 2 and a 3 is only
reproducible if someone wrote down what each one means. Everything else --
`threshold.pass`, a criterion's `minimum` -- is then expressed on that scale,
so a 0-4 rubric passes at 3.0, not at 0.75.

**Three ways a criterion can sink a case**, in rising order of severity:

  `minimum: 3`  -- this criterion must clear 3 whatever the mean says. The
  passing rule "weighted >= 3.0 AND objective preservation >= 3" is two
  thresholds, and the second is this one.

  `blocking: true` -- shorthand for a minimum of full marks. For things no
  amount of good prose redeems: an output that violates its own contract is
  not a good output with one flaw.

  `threshold.critical_below: 1` -- rubric-wide. *Any* criterion under this is
  a critical failure and the case fails, however it was weighted. On a 0-4
  scale this is the "no critical failure" rule: a zero anywhere means
  something is missing or wrong, and a missing troubleshooting section is not
  offset by a strong activity sequence.

Rubrics are versioned and the version is written into every result, because a
score is meaningless without the ruler. Changing criteria, weights, the scale
or the threshold is a version bump; changing a description is not.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import jsonschema

REPO = Path(__file__).resolve().parent.parent
RUBRIC_DIR = REPO / "config" / "rubrics"

DETERMINISTIC = "deterministic"
JUDGED = "judged"

# What a rubric scores on when it declares no scale of its own. 0..1 with a
# half mark: enough for criteria that mostly pass or fail, and the scale both
# shipped Idea Screener rubrics were written against.
DEFAULT_SCALE: dict[str, Any] = {
    "max": 1.0,
    "anchors": {
        "0": "does not meet the criterion",
        "0.5": "partly meets it, with a real gap",
        "1": "meets it",
    },
}

# The rubric format, as a schema, so a malformed rubric fails at load with a
# path to the problem rather than at scoring time with a KeyError. Kept here
# rather than in contracts.py: that file is the contract between skills, this
# is the contract between a rubric author and the runner.
RUBRIC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["rubric", "version", "applies_to", "threshold", "criteria"],
    "additionalProperties": False,
    "properties": {
        "rubric": {"type": "string", "minLength": 1},
        "version": {"type": "string", "pattern": r"^\d+\.\d+\.\d+$"},
        "applies_to": {
            "type": "string",
            "minLength": 1,
            "description": "Skill id from pipeline/registry.py whose output this judges.",
        },
        "description": {"type": "string"},
        "scale": {
            "type": "object",
            "required": ["max", "anchors"],
            "additionalProperties": False,
            "properties": {
                "max": {"type": "number", "exclusiveMinimum": 0},
                # score -> what that score means. Given verbatim to the judge,
                # so these are the words the scoring actually turns on.
                "anchors": {
                    "type": "object",
                    "minProperties": 2,
                    "additionalProperties": {"type": "string", "minLength": 1},
                },
                "comment": {"type": "string"},
            },
        },
        "threshold": {
            "type": "object",
            "required": ["pass"],
            "additionalProperties": False,
            "properties": {
                "pass": {"type": "number", "minimum": 0},
                "critical_below": {"type": "number", "exclusiveMinimum": 0},
                "comment": {"type": "string"},
            },
        },
        "criteria": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["id", "title", "kind", "weight"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "pattern": r"^[a-z0-9_]+$"},
                    "title": {"type": "string", "minLength": 1},
                    "kind": {"enum": [DETERMINISTIC, JUDGED]},
                    "weight": {"type": "number", "exclusiveMinimum": 0},
                    "blocking": {"type": "boolean"},
                    "minimum": {"type": "number", "minimum": 0},
                    "comment": {"type": "string"},
                    # deterministic only
                    "check": {"type": "string"},
                    "args": {"type": "object"},
                    # judged only
                    "question": {"type": "string"},
                    "guidance": {"type": "string"},
                },
            },
        },
    },
}


class RubricError(ValueError):
    """A rubric that cannot be trusted to score anything."""


def _check_shape(data: dict[str, Any], where: str) -> None:
    validator = jsonschema.Draft202012Validator(RUBRIC_SCHEMA)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        detail = "; ".join(
            f"{'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
            for e in errors[:5]
        )
        raise RubricError(f"{where}: not a valid rubric ({len(errors)} problem(s)): {detail}")


def _check_scale(data: dict[str, Any], where: str) -> None:
    """Everything expressed on the scale has to fit on it.

    A threshold above the maximum is a rubric nothing can pass, and a floor
    above the maximum is a criterion nothing can clear. Both are typos that a
    JSON Schema cannot catch, because the bound they violate lives in another
    part of the same file.
    """
    top = scale_max(data)
    anchors = scale(data)["anchors"]

    for key in anchors:
        try:
            value = float(key)
        except ValueError:
            raise RubricError(
                f"{where}: scale anchor {key!r} is not a number"
            ) from None
        if not 0 <= value <= top:
            raise RubricError(f"{where}: scale anchor {key!r} is outside 0..{top:g}")

    threshold = float(data["threshold"]["pass"])
    if threshold > top:
        raise RubricError(
            f"{where}: threshold.pass is {threshold:g} but the scale tops out "
            f"at {top:g} -- nothing could ever pass"
        )

    critical = data["threshold"].get("critical_below")
    if critical is not None and float(critical) > top:
        raise RubricError(
            f"{where}: threshold.critical_below is {float(critical):g}, above the "
            f"scale maximum {top:g} -- every criterion would be a critical failure"
        )

    for criterion in data["criteria"]:
        if criterion.get("blocking") and "minimum" in criterion:
            raise RubricError(
                f"{where}: criterion {criterion['id']!r} sets both blocking and "
                "minimum -- blocking already means a minimum of full marks"
            )
        floor = criterion.get("minimum")
        if floor is not None and float(floor) > top:
            raise RubricError(
                f"{where}: criterion {criterion['id']!r} needs {float(floor):g} but "
                f"the scale tops out at {top:g}"
            )


def _check_criteria(data: dict[str, Any], where: str) -> None:
    """The parts a JSON Schema cannot say: each kind needs its own field, and
    ids have to be unique or results cannot be joined back to criteria."""
    seen: set[str] = set()
    for criterion in data["criteria"]:
        cid = criterion["id"]
        if cid in seen:
            raise RubricError(f"{where}: two criteria share the id {cid!r}")
        seen.add(cid)

        if criterion["kind"] == DETERMINISTIC and not criterion.get("check"):
            raise RubricError(f"{where}: deterministic criterion {cid!r} names no check")
        if criterion["kind"] == JUDGED and not criterion.get("question"):
            raise RubricError(f"{where}: judged criterion {cid!r} asks no question")
        if criterion["kind"] == JUDGED and criterion.get("check"):
            raise RubricError(
                f"{where}: judged criterion {cid!r} also names a check -- pick one kind"
            )


def load(name: str) -> dict[str, Any]:
    """Load one rubric by file stem, validated."""
    path = RUBRIC_DIR / f"{name}.json"
    if not path.is_file():
        raise RubricError(
            f"Unknown rubric {name!r}. Available: {', '.join(available()) or 'none'}"
        )
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RubricError(f"{path.name}: not valid JSON ({exc})") from exc

    _check_shape(data, path.name)
    _check_criteria(data, path.name)
    _check_scale(data, path.name)
    return data


def available() -> list[str]:
    if not RUBRIC_DIR.is_dir():
        return []
    return sorted(p.stem for p in RUBRIC_DIR.glob("*.json"))


def stamp(rubric: dict[str, Any]) -> str:
    """`id@version` -- what gets written into a result so the ruler is known."""
    return f"{rubric['rubric']}@{rubric['version']}"


def criteria(rubric: dict[str, Any], kind: str | None = None) -> list[dict[str, Any]]:
    if kind is None:
        return list(rubric["criteria"])
    return [c for c in rubric["criteria"] if c["kind"] == kind]


def total_weight(rubric: dict[str, Any]) -> float:
    return sum(float(c["weight"]) for c in rubric["criteria"])


def scale(rubric: dict[str, Any]) -> dict[str, Any]:
    """The scale this rubric scores on, declared or default."""
    return rubric.get("scale") or DEFAULT_SCALE


def scale_max(rubric: dict[str, Any]) -> float:
    return float(scale(rubric)["max"])


def anchor_lines(rubric: dict[str, Any]) -> list[str]:
    """The anchors as `score = meaning`, low to high.

    Sorted numerically rather than by string, or a 0-10 scale would hand the
    judge 10 between 1 and 2.
    """
    anchors = scale(rubric)["anchors"]
    return [
        f"{key} = {anchors[key]}"
        for key in sorted(anchors, key=float)
    ]


def minimum_for(criterion: dict[str, Any], rubric: dict[str, Any]) -> float | None:
    """The floor this criterion must clear, or None if it has no floor.

    `blocking: true` is shorthand for full marks, which is what it has always
    meant -- on the default 0..1 scale the two are the same statement.
    """
    if "minimum" in criterion:
        return float(criterion["minimum"])
    if criterion.get("blocking"):
        return scale_max(rubric)
    return None


def score(rubric: dict[str, Any], scores: dict[str, float]) -> dict[str, Any]:
    """Weighted mean, the per-criterion floors, and the critical rule.

    A criterion the runner could not evaluate is absent from `scores` rather
    than scored zero: "we did not check" and "it failed" are different
    results, and averaging the first as the second would quietly turn a
    skipped judge call into a failing grade.

    `failed_blocking` holds every criterion that missed its floor, whether
    that floor came from `blocking` or from an explicit `minimum`. The name
    predates graded scales and is kept because results already on disk use it.
    """
    top = scale_max(rubric)
    critical_below = rubric["threshold"].get("critical_below")

    weighed = 0.0
    weight = 0.0
    missing: list[str] = []
    failed_blocking: list[str] = []
    critical: list[str] = []

    for criterion in rubric["criteria"]:
        cid = criterion["id"]
        if cid not in scores:
            missing.append(cid)
            continue
        value = max(0.0, min(top, float(scores[cid])))
        weighed += value * float(criterion["weight"])
        weight += float(criterion["weight"])

        floor = minimum_for(criterion, rubric)
        if floor is not None and value < floor:
            failed_blocking.append(cid)
        if critical_below is not None and value < float(critical_below):
            critical.append(cid)

    overall = round(weighed / weight, 4) if weight else 0.0
    threshold = float(rubric["threshold"]["pass"])
    return {
        "score": overall,
        "scale_max": top,
        "threshold": threshold,
        "passed": (
            bool(weight)
            and overall >= threshold
            and not failed_blocking
            and not critical
        ),
        "failed_blocking": failed_blocking,
        "critical": critical,
        "not_evaluated": missing,
        "weight_evaluated": round(weight / total_weight(rubric), 4) if total_weight(rubric) else 0.0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="rubrics", description="Inspect the evaluation rubrics"
    )
    parser.add_argument("--list", action="store_true", help="Every rubric and what it judges")
    parser.add_argument("--show", metavar="NAME", help="Print one rubric's criteria")
    args = parser.parse_args(argv)

    if args.show:
        try:
            rubric = load(args.show)
        except RubricError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        top = scale_max(rubric)
        print(f"{stamp(rubric)}  ->  {rubric['applies_to']}")
        print(f"  scale   0..{top:g}")
        for line in anchor_lines(rubric):
            print(f"            {line}")
        print(f"  pass at {float(rubric['threshold']['pass']):g} of {top:g}")
        critical = rubric["threshold"].get("critical_below")
        if critical is not None:
            print(f"  critical failure: any criterion below {float(critical):g}")
        total = total_weight(rubric)
        for criterion in rubric["criteria"]:
            floor = minimum_for(criterion, rubric)
            flag = f" [needs {floor:g}]" if floor is not None else ""
            detail = criterion.get("check") or criterion.get("question", "")
            share = float(criterion["weight"]) / total * 100 if total else 0.0
            print(
                f"  {criterion['kind']:13} w={criterion['weight']:<4} "
                f"({share:4.1f}%) {criterion['id']}{flag}"
            )
            print(f"      {criterion['title']}")
            print(f"      {detail}")
        return 0

    names = available()
    if not names:
        print(f"No rubrics in {RUBRIC_DIR}", file=sys.stderr)
        return 1
    for name in names:
        try:
            rubric = load(name)
        except RubricError as exc:
            print(f"{name:28} INVALID -- {exc}")
            continue
        counts = {
            kind: len(criteria(rubric, kind)) for kind in (DETERMINISTIC, JUDGED)
        }
        print(
            f"{stamp(rubric):34} {rubric['applies_to']:22} "
            f"{counts[DETERMINISTIC]} checks, {counts[JUDGED]} judged"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
