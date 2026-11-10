"""Run a rubric over a skill's output and write down what it found.

    python -m pipeline.evaluation --suite idea-screener-core
    python -m pipeline.evaluation --suite idea-screener-core --live
    python -m pipeline.evaluation --list

The framework half of Week 3: rubrics (pipeline/rubrics.py) say what good
looks like, this runs them over real outputs and saves a machine-readable
result a Reviewer Agent can later read without a human in between.

Three decisions worth knowing before reading the code:

**Deterministic first, and for free.** Every required-field, count, enum and
placeholder check runs locally with no API call, so the suite is free to run
and gives the same answer twice. The model is asked only about things a
checker cannot reach. Without `--live` the judged criteria are recorded as
*not evaluated* rather than scored, because a skipped judgement and a failed
one are different findings and MOCK_MODE would happily invent numbers for
both.

**Cases come from saved output by default.** `output/ideas/` and
`output/roadmaps/` hold real screener runs, so the suite evaluates artifacts
that actually happened rather than ones written to pass. A case can also run
the skill fresh (`"kind": "run"`), which costs money and so needs `--live`.

**A case may be expected to fail.** `"expect": "fail"` on a deliberately
flawed output turns the failure into the assertion: if the rubric passes it,
the *rubric* is what is broken, and the run says so. A framework that has
never caught anything has not been shown to work.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import jsonschema

from . import contracts, redaction, registry, rubrics
from .errors import ContractViolation
from .io import OUTPUT_DIR

REPO = Path(__file__).resolve().parent.parent
SUITE_DIR = REPO / "config" / "eval_suites"
CASE_DIR = REPO / "config" / "eval_cases"
RESULTS_DIR = OUTPUT_DIR / "evaluations"
INDEX_PATH = RESULTS_DIR / "index.jsonl"

# pipeline/mock.py stamps this into every field it invents. An output
# carrying it is a fixture wearing a costume, and no rubric should pass one.
PLACEHOLDER_MARKERS = ("[MOCK_MODE]", "placeholder text -- no API call")

SUITE_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["suite", "version", "cases"],
    "additionalProperties": False,
    "properties": {
        "suite": {"type": "string", "minLength": 1},
        "version": {"type": "string", "pattern": r"^\d+\.\d+\.\d+$"},
        "description": {"type": "string"},
        "cases": {
            "type": "array",
            "minItems": 1,
            "items": {
                "type": "object",
                "required": ["id", "skill", "rubric", "source"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string", "pattern": r"^[a-z0-9-]+$"},
                    "skill": {"type": "string"},
                    "rubric": {"type": "string"},
                    "expect": {"enum": ["pass", "fail"]},
                    # "the deterministic half cannot test this expectation".
                    # Without --live the case is reported untestable rather
                    # than passed or failed.
                    "needs_judge": {"type": "boolean"},
                    "reference": {"type": "boolean"},
                    "reviewed_by": {"type": "string"},
                    "reviewed_on": {"type": "string"},
                    "notes": {"type": "string"},
                    "source": {
                        "type": "object",
                        "required": ["kind"],
                        "additionalProperties": False,
                        "properties": {
                            "kind": {"enum": ["saved", "inline", "run"]},
                            "path": {"type": "string"},
                            "output_path": {"type": "string"},
                            "input_path": {"type": "string"},
                            "inputs": {"type": "object"},
                        },
                    },
                },
            },
        },
    },
}


class EvaluationError(ValueError):
    """A suite or case that cannot be run as written."""


# --------------------------------------------------------------------------
# Reading values out of an output
# --------------------------------------------------------------------------

_MISSING = object()


def dig(payload: Any, path: str) -> Any:
    """Follow a dotted path, returning _MISSING rather than raising.

    "absent" is a result a criterion needs to report, not an exception that
    ends the run -- a missing field is the most common real finding.
    """
    if not path:
        return payload
    current = payload
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            return _MISSING
    return current


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _strings(v)]
    if isinstance(value, list):
        return [s for v in value for s in _strings(v)]
    return []


# --------------------------------------------------------------------------
# Deterministic checks
# --------------------------------------------------------------------------
#
# Each returns (score, evidence). Score is 1.0 or 0.0 -- these are facts.
# Evidence is written for a person reading the report, so it says what was
# found, not just that something was wrong.

Check = Callable[[Any, dict[str, Any], dict[str, Any]], tuple[float, str]]


def _check_schema(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    schema = ctx.get("output_schema")
    if not schema:
        return 1.0, "no output contract registered for this skill -- nothing to check against"
    validator = jsonschema.Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(output), key=lambda e: list(e.absolute_path))
    if not errors:
        return 1.0, "valid against the registered output contract"
    detail = "; ".join(
        f"{'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
        for e in errors[:4]
    )
    return 0.0, f"{len(errors)} contract violation(s): {detail}"


def _check_required_fields(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    fields = args.get("fields", [])
    if not fields:
        # A check with nothing to check passes everything. That is the worst
        # bug this framework can have -- a criterion that is always met looks
        # exactly like a criterion that is always satisfied -- so it raises.
        raise ValueError("required_fields was given no 'fields' to look for")
    missing = [f for f in fields if dig(output, f) is _MISSING]
    if missing:
        return 0.0, f"missing: {', '.join(missing)}"
    return 1.0, f"all present: {', '.join(fields)}"


def _empty_reason(path: str, value: Any) -> str | None:
    if value is _MISSING:
        return f"{path} is absent"
    if isinstance(value, str) and not value.strip():
        return f"{path} is an empty string"
    if isinstance(value, (list, dict)) and not value:
        return f"{path} is empty"
    return None


def _check_non_empty(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    """One path, or several. Several is all-or-nothing, on purpose.

    A criterion like "materials, steps, troubleshooting and assessment are
    all included" is one judgement over four fields, and a lesson missing its
    troubleshooting section is not three-quarters runnable.
    """
    paths = args.get("paths") or ([args["path"]] if "path" in args else [])
    if not paths:
        raise ValueError("non_empty was given no 'path' or 'paths'")

    gaps = [
        reason
        for path in paths
        if (reason := _empty_reason(path, dig(output, path))) is not None
    ]
    if gaps:
        return 0.0, "; ".join(gaps)
    if len(paths) == 1:
        value = dig(output, paths[0])
        shown = (
            value
            if isinstance(value, (int, float))
            else f"{len(_strings(value)) or len(value)} item(s)"
        )
        return 1.0, f"{paths[0]} has content ({shown})"
    return 1.0, f"all present and non-empty: {', '.join(paths)}"


def _check_min_items(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    path, count = args["path"], int(args["count"])
    value = dig(output, path)
    if not isinstance(value, list):
        return 0.0, f"{path} is not a list"
    if len(value) < count:
        return 0.0, f"{path} has {len(value)}, wanted at least {count}"
    return 1.0, f"{path} has {len(value)}"


def _check_enum(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    path, values = args["path"], args["values"]
    value = dig(output, path)
    if value is _MISSING:
        return 0.0, f"{path} is absent"
    if value not in values:
        return 0.0, f"{path} is {value!r}, not one of {', '.join(map(str, values))}"
    return 1.0, f"{path} is {value!r}"


def _check_in_range(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    path = args["path"]
    value = dig(output, path)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return 0.0, f"{path} is not a number ({value!r})"
    low, high = args.get("min"), args.get("max")
    if low is not None and value < low:
        return 0.0, f"{path} is {value}, below {low}"
    if high is not None and value > high:
        return 0.0, f"{path} is {value}, above {high}"
    return 1.0, f"{path} is {value}"


def _check_counts_match(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    """A list's length against a number the same output claims elsewhere.

    The cheapest way to catch a plan that says five sessions and describes
    three -- an inconsistency a reader notices immediately and a schema never
    will.
    """
    list_path, count_path = args["list_path"], args["count_path"]
    items, claimed = dig(output, list_path), dig(output, count_path)
    if items is _MISSING or claimed is _MISSING:
        return 0.0, f"cannot compare: {list_path} or {count_path} is absent"
    if not isinstance(items, list) or not isinstance(claimed, int):
        return 0.0, f"cannot compare: {list_path} is not a list or {count_path} is not an integer"
    if len(items) != claimed:
        return 0.0, f"{count_path} says {claimed} but {list_path} has {len(items)}"
    return 1.0, f"{claimed} matches {len(items)}"


def _check_all_items_have(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    path, fields = args["path"], args["fields"]
    items = dig(output, path)
    if not isinstance(items, list):
        return 0.0, f"{path} is not a list"
    if not items:
        return 0.0, f"{path} is empty"
    gaps = [
        f"[{i}] missing {f}"
        for i, item in enumerate(items)
        for f in fields
        if dig(item, f) is _MISSING or dig(item, f) in ("", None, [])
    ]
    if gaps:
        return 0.0, f"{len(gaps)} gap(s): " + "; ".join(gaps[:4])
    return 1.0, f"all {len(items)} item(s) carry {', '.join(fields)}"


def _check_no_placeholder(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    markers = args.get("markers", PLACEHOLDER_MARKERS)
    hits = [s for s in _strings(output) if any(m in s for m in markers)]
    if hits:
        return 0.0, f"{len(hits)} field(s) still carry placeholder text, e.g. {hits[0][:70]!r}"
    return 1.0, "no placeholder text"


def _check_distinct(output: Any, args: dict, ctx: dict) -> tuple[float, str]:
    """Items that should differ from one another, by one key.

    Catches the failure where a plan has the right number of days and the
    same day repeated -- structurally perfect, pedagogically worthless.
    """
    path, key = args["path"], args.get("key")
    items = dig(output, path)
    if not isinstance(items, list):
        return 0.0, f"{path} is not a list"
    values = [str(dig(item, key)) if key else json.dumps(item, sort_keys=True) for item in items]
    duplicates = {v for v in values if values.count(v) > 1}
    if duplicates:
        return 0.0, f"{len(duplicates)} repeated value(s) in {path}: {list(duplicates)[:3]}"
    return 1.0, f"all {len(values)} distinct"


CHECKS: dict[str, Check] = {
    "schema": _check_schema,
    "required_fields": _check_required_fields,
    "non_empty": _check_non_empty,
    "min_items": _check_min_items,
    "enum": _check_enum,
    "in_range": _check_in_range,
    "counts_match": _check_counts_match,
    "all_items_have": _check_all_items_have,
    "no_placeholder": _check_no_placeholder,
    "distinct": _check_distinct,
}

# What each check needs in `args` before it can mean anything. Each entry is a
# list of alternatives: a check is satisfied if any one group is fully present.
#
# This exists because of a specific bug, twice. A criterion whose args name
# the wrong key does not crash -- the check reads nothing, finds nothing
# wrong, and returns full marks. The rubric then reports a criterion it never
# evaluated as met, which is worse than no criterion at all, and it looks
# identical to a passing case in every report. Checked at suite load so a
# typo fails before any case runs rather than scoring one.
CHECK_ARGS: dict[str, list[tuple[str, ...]]] = {
    "schema": [()],
    "required_fields": [("fields",)],
    "non_empty": [("path",), ("paths",)],
    "min_items": [("path", "count")],
    "enum": [("path", "values")],
    "in_range": [("path",)],
    "counts_match": [("list_path", "count_path")],
    "all_items_have": [("path", "fields")],
    "no_placeholder": [()],
    "distinct": [("path",)],
}


def check_errors(rubric: dict[str, Any]) -> list[str]:
    """Every deterministic criterion whose check could not do its job."""
    problems: list[str] = []
    for criterion in rubrics.criteria(rubric, rubrics.DETERMINISTIC):
        name = criterion["check"]
        where = f"{rubrics.stamp(rubric)}: criterion {criterion['id']!r}"
        if name not in CHECKS:
            problems.append(f"{where} names unknown check {name!r}")
            continue
        args = criterion.get("args", {})
        groups = CHECK_ARGS[name]
        if any(all(args.get(key) for key in group) for group in groups):
            continue
        wanted = " or ".join(
            "+".join(group) if group else "(no args)" for group in groups
        )
        problems.append(
            f"{where} uses check {name!r}, which needs {wanted}; "
            f"got {sorted(args) or 'no args'}"
        )
    return problems


# --------------------------------------------------------------------------
# The judge
# --------------------------------------------------------------------------

JUDGE_OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "required": ["criteria"],
    "additionalProperties": False,
    "properties": {
        "criteria": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["id", "score", "evidence"],
                "additionalProperties": False,
                "properties": {
                    "id": {"type": "string"},
                    # No `minimum`/`maximum`: the structured-output API rejects
                    # numeric bounds ("For 'number' type, properties maximum,
                    # minimum are not supported"). The range is stated in the
                    # description and clamped in evaluate_case instead.
                    "score": {
                        "type": "number",
                        "description": (
                            "A score on the scale given in the context. Use only "
                            "the anchor values listed there -- no values between them."
                        ),
                    },
                    "evidence": {
                        "type": "string",
                        "description": "A quotation or specific reference from the output.",
                    },
                    "issue": {
                        "type": "string",
                        "description": "What to change. Empty when the criterion is fully met.",
                    },
                },
            },
        }
    },
}


def judge(
    output: Any,
    criteria: list[dict[str, Any]],
    *,
    skill_id: str,
    rubric: dict[str, Any],
) -> dict[str, Any]:
    """Ask a model the questions a checker cannot answer.

    One call for every judged criterion in a case rather than one per
    criterion: the judge reads the same artifact either way, and asking once
    keeps the cost proportional to cases instead of to rubric size.

    The scale travels with the question. A judge told to "score out of 4"
    invents its own idea of what a 2 is; a judge given the rubric's own
    anchors is answering the question the rubric asked, and two runs can be
    compared because they were asked the same thing.
    """
    from . import agent, skills

    playbook = skills.load_skill("evaluation-judge")
    anchors = rubrics.anchor_lines(rubric)
    task = (
        "Score the output below against each criterion. Answer every criterion "
        "exactly once, using its id verbatim. Quote the output as evidence. "
        f"Score only on this scale, using these values and no others: "
        f"{'; '.join(anchors)}."
    )
    return agent.run_skill(
        playbook,
        task,
        {
            "skill_under_evaluation": skill_id,
            "scale": {
                "max": rubrics.scale_max(rubric),
                "anchors": rubrics.scale(rubric)["anchors"],
            },
            "criteria": [
                {
                    "id": c["id"],
                    "title": c["title"],
                    "question": c["question"],
                    "guidance": c.get("guidance", ""),
                    "minimum_to_pass": rubrics.minimum_for(c, rubric),
                }
                for c in criteria
            ],
            "output": output,
        },
        effort="medium",
        output_schema=JUDGE_OUTPUT_SCHEMA,
    )


# --------------------------------------------------------------------------
# Suites and cases
# --------------------------------------------------------------------------


def load_suite(name: str) -> dict[str, Any]:
    path = SUITE_DIR / f"{name}.json"
    if not path.is_file():
        raise EvaluationError(
            f"Unknown suite {name!r}. Available: {', '.join(available_suites()) or 'none'}"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    validator = jsonschema.Draft202012Validator(SUITE_SCHEMA)
    errors = sorted(validator.iter_errors(data), key=lambda e: list(e.absolute_path))
    if errors:
        detail = "; ".join(
            f"{'.'.join(str(p) for p in e.absolute_path) or '<root>'}: {e.message}"
            for e in errors[:5]
        )
        raise EvaluationError(f"{path.name}: not a valid suite: {detail}")

    seen: set[str] = set()
    for case in data["cases"]:
        if case["id"] in seen:
            raise EvaluationError(f"{path.name}: two cases share the id {case['id']!r}")
        seen.add(case["id"])
    return data


def available_suites() -> list[str]:
    if not SUITE_DIR.is_dir():
        return []
    return sorted(p.stem for p in SUITE_DIR.glob("*.json"))


def load_case_payload(case: dict[str, Any], *, live: bool) -> tuple[Any, Any]:
    """Return (inputs, output) for a case. Inputs may be None."""
    source = case["source"]
    kind = source["kind"]

    if kind in ("saved", "inline"):
        base = REPO if kind == "saved" else CASE_DIR
        path = (base / source["path"]).resolve()
        if not path.is_file():
            raise EvaluationError(f"{case['id']}: no such file: {source['path']}")
        data = json.loads(path.read_text(encoding="utf-8"))
        output = dig(data, source.get("output_path", ""))
        if output is _MISSING:
            raise EvaluationError(
                f"{case['id']}: {source['path']} has no {source.get('output_path')!r}"
            )
        inputs = dig(data, source["input_path"]) if source.get("input_path") else None
        return (None if inputs is _MISSING else inputs), output

    if kind == "run":
        if not live:
            raise EvaluationError(
                f"{case['id']}: source kind 'run' calls the model, so it needs --live"
            )
        from . import executor

        inputs = source.get("inputs", {})
        return inputs, executor.execute_or_raise(case["skill"], inputs)

    raise EvaluationError(f"{case['id']}: unknown source kind {kind!r}")


# --------------------------------------------------------------------------
# Running
# --------------------------------------------------------------------------


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _save_payload(directory: Path, name: str, payload: Any) -> str:
    """Write a redacted copy of a payload and return a reference to it.

    Relative to the repo where it can be, absolute otherwise -- the same rule
    runlog.relative_ref follows, so a result stays portable between checkouts
    without a write outside the tree becoming an exception.
    """
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.json"
    path.write_text(
        json.dumps(redaction.redact(payload), indent=2, default=str), encoding="utf-8"
    )
    try:
        return str(path.relative_to(REPO)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


def evaluate_case(
    case: dict[str, Any], rubric: dict[str, Any], *, live: bool, directory: Path
) -> dict[str, Any]:
    """One case against one rubric. Never raises for a bad output -- that is
    the finding -- only for a case that cannot be set up."""
    skill = registry.get(case["skill"])
    inputs, output = load_case_payload(case, live=live)

    ctx = {"output_schema": skill.output_schema, "skill": skill}
    scores: dict[str, float] = {}
    rows: list[dict[str, Any]] = []
    findings: list[str] = []

    # Checks answer 0..1 -- a required field is there or it is not -- so on a
    # graded rubric a pass is full marks and a failure is a zero. That zero is
    # deliberate: on a 0-4 scale it reads as "missing or wrong", which is what
    # a failed required-field check means, and it trips critical_below.
    top = rubrics.scale_max(rubric)

    for criterion in rubrics.criteria(rubric, rubrics.DETERMINISTIC):
        check = CHECKS.get(criterion["check"])
        if check is None:
            rows.append(
                {
                    **_row(criterion, rubric),
                    "score": None,
                    "evidence": f"unknown check {criterion['check']!r}",
                    "issue": "the rubric names a check this runner does not implement",
                }
            )
            continue
        try:
            value, evidence = check(output, criterion.get("args", {}), ctx)
        except (KeyError, TypeError, ValueError) as exc:
            rows.append(
                {
                    **_row(criterion, rubric),
                    "score": None,
                    "evidence": f"{type(exc).__name__}: {exc}",
                    "issue": "the check could not run against this output",
                }
            )
            continue
        value = value * top
        scores[criterion["id"]] = value
        issue = "" if value >= top else evidence
        rows.append({**_row(criterion, rubric), "score": value, "evidence": evidence, "issue": issue})
        if issue:
            findings.append(f"{criterion['title']}: {evidence}")

    judged = rubrics.criteria(rubric, rubrics.JUDGED)
    judge_note = ""
    if judged and live:
        try:
            answered = judge(output, judged, skill_id=skill.id, rubric=rubric)
            verdicts = {v["id"]: v for v in answered["criteria"]}
        except Exception as exc:  # noqa: BLE001 -- a judge failure is a result, not a crash
            verdicts = {}
            judge_note = f"{type(exc).__name__}: {exc}"
        for criterion in judged:
            verdict = verdicts.get(criterion["id"])
            if verdict is None:
                rows.append(
                    {
                        **_row(criterion, rubric),
                        "score": None,
                        "evidence": judge_note or "the judge did not answer this criterion",
                        "issue": "not evaluated",
                    }
                )
                continue
            # Clamped rather than rejected: the judge is told the scale, but
            # JUDGE_OUTPUT_SCHEMA cannot enforce bounds on a number (the API
            # rejects minimum/maximum there), so the bound is held here.
            value = max(0.0, min(top, float(verdict["score"])))
            scores[criterion["id"]] = value
            issue = verdict.get("issue", "") if value < top else ""
            rows.append(
                {
                    **_row(criterion, rubric),
                    "score": value,
                    "evidence": verdict["evidence"],
                    "issue": issue,
                }
            )
            if issue:
                findings.append(f"{criterion['title']}: {issue}")
    elif judged:
        judge_note = "judged criteria skipped -- pass --live to run them"
        for criterion in judged:
            rows.append(
                {**_row(criterion, rubric), "score": None, "evidence": judge_note, "issue": "not evaluated"}
            )

    verdict = rubrics.score(rubric, scores)
    expect = case.get("expect", "pass")
    met: bool | None = verdict["passed"] if expect == "pass" else not verdict["passed"]

    # A case whose flaw only the judge can see has no testable expectation
    # when the judge did not run. Scoring it "NOT as expected" would be
    # false -- nothing was tested -- and scoring it "as expected" would be
    # worse. Same principle as an unevaluated criterion: untested is its own
    # answer, and it is the honest one.
    if case.get("needs_judge") and not live:
        met = None

    return {
        "case": case["id"],
        "skill": skill.id,
        "skill_version": skill.version,
        "skill_fingerprint": skill.fingerprint(),
        "rubric": rubrics.stamp(rubric),
        "source_kind": case["source"]["kind"],
        "expect": expect,
        "met_expectation": met,
        "reference": bool(case.get("reference")),
        "reviewed_by": case.get("reviewed_by", ""),
        "reviewed_on": case.get("reviewed_on", ""),
        "notes": case.get("notes", ""),
        "input_ref": _save_payload(directory, f"{case['id']}.input", inputs)
        if inputs is not None
        else None,
        "output_ref": _save_payload(directory, f"{case['id']}.output", output),
        "verdict": verdict,
        "judge_note": judge_note,
        "criteria": rows,
        "findings": findings,
    }


def _row(criterion: dict[str, Any], rubric: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": criterion["id"],
        "title": criterion["title"],
        "kind": criterion["kind"],
        "weight": criterion["weight"],
        "blocking": bool(criterion.get("blocking")),
        # The floor this criterion had to clear, written down beside the score
        # so a reader of result.json can see why a 2 failed without going back
        # to the rubric file.
        "minimum": rubrics.minimum_for(criterion, rubric),
    }


def run_suite(name: str, *, live: bool = False) -> dict[str, Any]:
    suite = load_suite(name)
    if live:
        # MOCK_MODE makes run_skill invent data shaped like the output schema,
        # which for the judge means invented scores and invented evidence --
        # the one failure this framework must never produce quietly. Refuse
        # rather than write a result that looks judged and is not.
        from . import agent

        if agent.MOCK_MODE:
            raise EvaluationError(
                "--live was asked for but MOCK_MODE=1, so the judge would "
                "invent scores and evidence instead of reading the output. "
                "Unset MOCK_MODE (check .env) and run again."
            )
    evaluation_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ") + f"_{name}"
    directory = RESULTS_DIR / evaluation_id
    started = time.monotonic()

    # Fail the whole suite on a broken rubric rather than scoring cases
    # against it: a check that cannot run is not a case-level finding, it is
    # a rubric nobody should be trusting.
    seen: set[str] = set()
    for case in suite["cases"]:
        name = case.get("rubric")
        if not name or name in seen:
            continue
        seen.add(name)
        problems = check_errors(rubrics.load(name))
        if problems:
            raise EvaluationError(
                f"{len(problems)} criterion/criteria cannot be checked as written:\n  "
                + "\n  ".join(problems)
            )

    cases: list[dict[str, Any]] = []
    for case in suite["cases"]:
        try:
            rubric = rubrics.load(case["rubric"])
            cases.append(evaluate_case(case, rubric, live=live, directory=directory))
        except (EvaluationError, rubrics.RubricError, KeyError) as exc:
            cases.append(
                {
                    "case": case["id"],
                    "skill": case.get("skill", ""),
                    "rubric": case.get("rubric", ""),
                    "error": f"{type(exc).__name__}: {exc}",
                    "met_expectation": False,
                    "verdict": {"passed": False, "score": 0.0},
                    "criteria": [],
                    "findings": [f"case could not be run: {exc}"],
                }
            )

    record = {
        "evaluation_id": evaluation_id,
        "suite": suite["suite"],
        "suite_version": suite["version"],
        "description": suite.get("description", ""),
        "started_at": _now(),
        "duration_ms": int((time.monotonic() - started) * 1000),
        "judge_ran": bool(live),
        "rubrics": sorted({c.get("rubric", "") for c in cases if c.get("rubric")}),
        "totals": {
            "cases": len(cases),
            "errored": sum(1 for c in cases if c.get("error")),
            "passed": sum(1 for c in cases if c.get("verdict", {}).get("passed")),
            "as_expected": sum(1 for c in cases if c.get("met_expectation")),
            # Expectations that could not be tested at all this run. Counted
            # separately so they are never silently folded into either column.
            "untestable": sum(1 for c in cases if c.get("met_expectation") is None),
            "flawed_cases_caught": sum(
                1 for c in cases if c.get("expect") == "fail" and c.get("met_expectation")
            ),
        },
        "cases": cases,
    }

    directory.mkdir(parents=True, exist_ok=True)
    (directory / "result.json").write_text(
        json.dumps(record, indent=2, default=str), encoding="utf-8"
    )
    (directory / "report.md").write_text(render_report(record), encoding="utf-8")
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with INDEX_PATH.open("a", encoding="utf-8") as handle:
        handle.write(
            json.dumps(
                {
                    "evaluation_id": evaluation_id,
                    "suite": record["suite"],
                    "suite_version": record["suite_version"],
                    "started_at": record["started_at"],
                    "judge_ran": record["judge_ran"],
                    **record["totals"],
                }
            )
            + "\n"
        )
    return record


def render_report(record: dict[str, Any]) -> str:
    """The same result, for a person. The JSON is for the Reviewer Agent."""
    totals = record["totals"]
    lines = [
        f"# {record['suite']} @ {record['suite_version']}",
        "",
        f"`{record['evaluation_id']}` · {record['started_at']} · {record['duration_ms']} ms",
        "",
        f"- cases: **{totals['cases']}**, behaved as expected: **{totals['as_expected']}**",
        f"- rubric passed: {totals['passed']}, errored: {totals['errored']}",
        f"- deliberately flawed cases caught: {totals['flawed_cases_caught']}",
        *(
            [
                f"- **{totals['untestable']} case(s) not testable without --live** "
                "(their flaw is only visible to the judge)"
            ]
            if totals.get("untestable")
            else []
        ),
        f"- judged criteria: {'scored by the judge' if record['judge_ran'] else 'skipped (no --live)'}",
        "",
    ]
    for case in record["cases"]:
        if case.get("error"):
            lines += [f"## {case['case']} — could not run", "", f"`{case['error']}`", ""]
            continue
        verdict = case["verdict"]
        if case["met_expectation"] is None:
            mark = "expectation not testable without --live"
        else:
            mark = "as expected" if case["met_expectation"] else "NOT as expected"
        lines += [
            f"## {case['case']} — {'pass' if verdict['passed'] else 'fail'} ({mark})",
            "",
            f"{case['skill']} v{case['skill_version']} · rubric {case['rubric']} · "
            f"score {verdict['score']} of {verdict.get('scale_max', 1)} "
            f"against {verdict['threshold']}",
            "",
        ]
        if case["reference"]:
            lines.append(f"Human-reviewed reference example ({case['reviewed_by']}).\n")
        if verdict.get("critical"):
            lines.append(
                f"**Critical failure** on: {', '.join(verdict['critical'])}\n"
            )
        if verdict["failed_blocking"]:
            floors = {
                row["id"]: row.get("minimum")
                for row in case["criteria"]
                if row["id"] in verdict["failed_blocking"]
            }
            named = ", ".join(
                f"{cid} (needed {floors[cid]:g})" if floors.get(cid) is not None else cid
                for cid in verdict["failed_blocking"]
            )
            lines.append(f"Below its required minimum: {named}\n")
        if verdict["not_evaluated"]:
            lines.append(f"Not evaluated: {', '.join(verdict['not_evaluated'])}\n")
        if case["findings"]:
            lines.append("What to fix:\n")
            lines += [f"- {f}" for f in case["findings"]]
            lines.append("")
        else:
            lines.append("No issues found by the criteria that ran.\n")
    return "\n".join(lines)


def contract_check(name: str) -> list[dict[str, str]]:
    """Validate every case in a suite against its skill's own output contract.

    This is the gate that existed before the rubrics: does the payload satisfy
    the schema the skill promises? Run it beside a suite run and the gap is the
    point -- the deliberately flawed cases come back contract-clean, because a
    schema can only check that a field is present and typed, never that 45
    minutes is long enough to solder thirteen joints.
    """
    suite = load_suite(name)
    rows: list[dict[str, str]] = []
    for case in suite["cases"]:
        skill_id = case["skill"]
        try:
            _, output = load_case_payload(case, live=False)
        except EvaluationError as exc:
            rows.append({"case": case["id"], "contract": "unreadable", "detail": str(exc)})
            continue
        try:
            skill = registry.get(skill_id)
        except KeyError:
            rows.append({"case": case["id"], "contract": "no skill", "detail": skill_id})
            continue
        if skill.output_schema is None:
            # Finding §1.2: six Idea Screener skills declare no output contract.
            # There is no gate to compare the rubric against, which makes the
            # rubric the only thing checking this skill at all -- say so rather
            # than printing a pass that was never tested.
            rows.append(
                {
                    "case": case["id"],
                    "contract": "none",
                    "detail": f"{skill_id} declares no output contract (finding §1.2)",
                }
            )
            continue
        try:
            contracts.validate_output(skill_id, skill.output_schema, output)
        except ContractViolation as exc:
            rows.append({"case": case["id"], "contract": "fail", "detail": str(exc)})
        else:
            rows.append({"case": case["id"], "contract": "pass", "detail": ""})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="evaluation", description="Run a rubric suite over saved skill output"
    )
    parser.add_argument("--suite", help="Suite name from config/eval_suites/")
    parser.add_argument("--list", action="store_true", help="Show the suites and their cases")
    parser.add_argument(
        "--contract-check",
        action="store_true",
        help="Only check each case against its skill's output contract, and stop",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Run the LLM judge (and any 'run' cases). Costs money; off by default.",
    )
    args = parser.parse_args(argv)

    if args.list or not args.suite:
        names = available_suites()
        if not names:
            print(f"No suites in {SUITE_DIR}", file=sys.stderr)
            return 1
        for name in names:
            try:
                suite = load_suite(name)
            except EvaluationError as exc:
                print(f"{name:24} INVALID -- {exc}")
                continue
            flawed = sum(1 for c in suite["cases"] if c.get("expect") == "fail")
            print(
                f"{name:24} v{suite['version']}  {len(suite['cases'])} case(s), "
                f"{flawed} expected to fail"
            )
        return 0 if args.list else 1

    if args.contract_check:
        try:
            rows = contract_check(args.suite)
        except (EvaluationError, rubrics.RubricError) as exc:
            print(str(exc), file=sys.stderr)
            return 1
        for row in rows:
            detail = f"  {row['detail']}" if row["detail"] else ""
            print(f"{row['case']:34} contract {row['contract']}{detail}")
        clean = sum(1 for row in rows if row["contract"] == "pass")
        print(
            f"\n{clean}/{len(rows)} case(s) satisfy their output contract. "
            "The contract is a floor, not a judgement:\nrun the suite without "
            "--contract-check to see which of these are wrong anyway."
        )
        return 0

    try:
        record = run_suite(args.suite, live=args.live)
    except (EvaluationError, rubrics.RubricError) as exc:
        print(str(exc), file=sys.stderr)
        return 1

    totals = record["totals"]
    print(render_report(record))
    print(f"Wrote {RESULTS_DIR / record['evaluation_id']}/result.json")
    # Untestable cases are not failures. Exit 0 when everything that could be
    # tested behaved, so a free run is still usable as a gate; the report says
    # plainly how much went untested.
    testable = totals["cases"] - totals.get("untestable", 0)
    return 0 if totals["as_expected"] == testable else 1


if __name__ == "__main__":
    raise SystemExit(main())
