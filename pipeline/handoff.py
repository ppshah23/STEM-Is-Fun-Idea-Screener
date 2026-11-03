"""Configurable handoffs: run a sequence of skills wired together by config.

A chain is a JSON file under config/chains/. Nothing about the order of
skills is compiled in -- a chain names the steps, and each step says where
each of its inputs comes from. Rewiring is editing that file.

Wiring references, used as an input's value:

    $chain.<key>                      a chain-level input
    $steps.<step_id>.output           a prior step's whole output
    $steps.<step_id>.output.a.b       a field inside it (dotted path)

Anything not starting with `$` is a literal, so constants live in the config
too (`"product_line": "explorer"`).

The important property is that a rewire is checked before anything runs.
`validate_chain` resolves every reference against the two skills' declared
contracts and reports *all* the problems it finds -- an input the consumer
doesn't accept, a field the producer doesn't promise, a reference to a later
step, a required input nobody supplies. That is what "rewireable where
contracts permit" means in practice: permitted rewires load, impermissible
ones fail at load time with a list, not halfway through a paid run.

A step may also carry:

    when       conditions that must hold, or the step is skipped and logged
    on_error   "halt" (default) or "continue"
    expects_version  "1.0.0" exact, or "1.x" for any 1.*

Human approval gates are deliberately *not* automated. Where a step's skill
declares approval_gate="hard" (every Architect stage), the chain runs that
step and stops; it never approves on the pipeline's behalf.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import contracts, executor, registry, runlog
from .errors import ChainConfigError, IncompatibleContract

CHAINS_DIR = Path(__file__).parent.parent / "config" / "chains"

CHAIN_REF = "$chain."
STEPS_REF = "$steps."

STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_HALTED = "halted"

_MISSING = object()


# --------------------------------------------------------------------------
# Config loading
# --------------------------------------------------------------------------


@dataclass
class ChainStep:
    id: str
    skill: str
    inputs: dict[str, Any] = field(default_factory=dict)
    when: list[dict[str, Any]] = field(default_factory=list)
    on_error: str = "halt"
    expects_version: str | None = None


@dataclass
class Chain:
    name: str
    version: str
    description: str
    inputs: dict[str, Any]
    steps: list[ChainStep]
    source: str = "<inline>"


def load_chain(name_or_path: str | Path) -> Chain:
    """Load a chain by config name (config/chains/<name>.json) or by path."""
    path = Path(name_or_path)
    if not path.suffix:
        path = CHAINS_DIR / f"{name_or_path}.json"
    if not path.is_file():
        available = (
            ", ".join(sorted(p.stem for p in CHAINS_DIR.glob("*.json")))
            if CHAINS_DIR.is_dir()
            else "none"
        )
        raise ChainConfigError(f"Chain config not found: {path}. Available: {available}")

    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ChainConfigError(f"{path}: invalid JSON ({exc})") from exc

    return parse_chain(raw, source=str(path))


def parse_chain(raw: dict[str, Any], *, source: str = "<inline>") -> Chain:
    for key in ("chain", "version", "steps"):
        if key not in raw:
            raise ChainConfigError(f"{source}: chain config is missing required key '{key}'")

    if not isinstance(raw["steps"], list) or not raw["steps"]:
        raise ChainConfigError(f"{source}: 'steps' must be a non-empty list")

    steps: list[ChainStep] = []
    for index, entry in enumerate(raw["steps"]):
        if not isinstance(entry, dict):
            raise ChainConfigError(f"{source}: step {index} is not an object")
        for key in ("id", "skill"):
            if key not in entry:
                raise ChainConfigError(f"{source}: step {index} is missing '{key}'")
        on_error = entry.get("on_error", "halt")
        if on_error not in ("halt", "continue"):
            raise ChainConfigError(
                f"{source}: step '{entry['id']}' has on_error={on_error!r}; "
                f"expected 'halt' or 'continue'"
            )
        steps.append(
            ChainStep(
                id=entry["id"],
                skill=entry["skill"],
                inputs=entry.get("inputs", {}),
                when=entry.get("when", []),
                on_error=on_error,
                expects_version=entry.get("expects_version"),
            )
        )

    return Chain(
        name=raw["chain"],
        version=str(raw["version"]),
        description=raw.get("description", ""),
        inputs=raw.get("inputs", {}),
        steps=steps,
        source=source,
    )


# --------------------------------------------------------------------------
# Compatibility checking
# --------------------------------------------------------------------------


def _version_matches(declared: str, expected: str) -> bool:
    """Exact match, or major-wildcard ('1.x' / '1.*')."""
    if expected in ("*", "any"):
        return True
    if expected.endswith((".x", ".*")):
        return declared.split(".")[0] == expected.rsplit(".", 1)[0].split(".")[0]
    return declared == expected


def _parse_ref(value: Any) -> tuple[str, str, list[str]] | None:
    """(kind, head, path) for a reference string, or None for a literal."""
    if not isinstance(value, str) or not value.startswith("$"):
        return None
    if value.startswith(CHAIN_REF):
        return ("chain", value[len(CHAIN_REF):], [])
    if value.startswith(STEPS_REF):
        rest = value[len(STEPS_REF):].split(".")
        if len(rest) < 2 or rest[1] != "output":
            return None
        return ("step", rest[0], rest[2:])
    return None


def validate_chain(chain: Chain) -> list[str]:
    """Every contract problem in a chain's wiring. Empty list means it loads."""
    problems: list[str] = []
    seen_steps: dict[str, str] = {}  # step id -> skill id

    for index, step in enumerate(chain.steps):
        where = f"step '{step.id}' (#{index})"

        if step.id in seen_steps:
            problems.append(f"{where}: duplicate step id")
            continue

        try:
            skill = registry.get(step.skill)
        except Exception as exc:
            problems.append(f"{where}: {exc}")
            seen_steps[step.id] = step.skill
            continue

        if not skill.is_ready:
            problems.append(
                f"{where}: skill '{skill.id}' is marked '{skill.readiness}', "
                f"so it cannot be chained ({skill.notes.splitlines()[0] if skill.notes else ''})"
            )

        if step.expects_version and not _version_matches(skill.version, step.expects_version):
            problems.append(
                f"{where}: expects_version '{step.expects_version}' but "
                f"'{skill.id}' is registered at {skill.version}"
            )

        in_schema = skill.input_schema or {}
        accepted = contracts.declared_fields(in_schema)
        closed = not contracts.accepts_additional(in_schema)

        # Inputs the consumer doesn't accept.
        if accepted and closed:
            for key in step.inputs:
                if key not in accepted:
                    problems.append(
                        f"{where}: '{skill.id}' does not accept input '{key}' "
                        f"(accepts: {', '.join(sorted(accepted))})"
                    )

        # Required inputs nobody supplies.
        for required in in_schema.get("required", []):
            if required not in step.inputs:
                problems.append(
                    f"{where}: '{skill.id}' requires input '{required}', "
                    f"which the chain does not wire"
                )

        # Resolve each reference against the producing contract.
        for key, value in step.inputs.items():
            ref = _parse_ref(value)
            if ref is None:
                continue
            kind, head, path = ref

            if kind == "chain":
                if chain.inputs and head not in chain.inputs:
                    problems.append(
                        f"{where}: input '{key}' reads $chain.{head}, which is not "
                        f"declared in the chain's 'inputs' "
                        f"(declared: {', '.join(sorted(chain.inputs))})"
                    )
                continue

            if head not in seen_steps:
                problems.append(
                    f"{where}: input '{key}' reads $steps.{head}.output, but no "
                    f"earlier step has id '{head}'"
                )
                continue

            if not path:
                continue

            producer = registry.get(seen_steps[head])
            produced = contracts.declared_fields(producer.output_schema or {})
            producer_closed = not contracts.accepts_additional(producer.output_schema or {})
            if produced and producer_closed and path[0] not in produced:
                problems.append(
                    f"{where}: input '{key}' reads $steps.{head}.output.{'.'.join(path)}, "
                    f"but '{producer.id}' does not promise a top-level "
                    f"'{path[0]}' (promises: {', '.join(sorted(produced))})"
                )

        # `when` conditions are references too, and a guard reading a field
        # that doesn't exist silently never fires -- worth catching here.
        for condition in step.when:
            ref = _parse_ref(condition.get("ref"))
            if ref is None:
                problems.append(
                    f"{where}: 'when' condition has no resolvable 'ref' "
                    f"({condition.get('ref')!r})"
                )
                continue
            kind, head, path = ref
            if kind == "step" and head not in seen_steps:
                problems.append(
                    f"{where}: 'when' condition reads $steps.{head}.output, but no "
                    f"earlier step has id '{head}'"
                )

        seen_steps[step.id] = step.skill

    return problems


def load_and_validate(name_or_path: str | Path) -> Chain:
    """Load a chain and refuse it if its wiring isn't permitted."""
    chain = load_chain(name_or_path)
    problems = validate_chain(chain)
    if problems:
        raise IncompatibleContract(
            f"Chain '{chain.name}' has {len(problems)} contract problem(s):\n  - "
            + "\n  - ".join(problems),
            problems,
        )
    return chain


# --------------------------------------------------------------------------
# Execution
# --------------------------------------------------------------------------


def _dig(payload: Any, path: list[str]) -> Any:
    current = payload
    for part in path:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return _MISSING
    return current


def _resolve(value: Any, chain_inputs: dict[str, Any], outputs: dict[str, Any]) -> Any:
    ref = _parse_ref(value)
    if ref is None:
        return value
    kind, head, path = ref
    if kind == "chain":
        return chain_inputs.get(head)
    resolved = _dig(outputs.get(head, {}), path) if path else outputs.get(head)
    return None if resolved is _MISSING else resolved


def _condition_holds(
    condition: dict[str, Any], chain_inputs: dict[str, Any], outputs: dict[str, Any]
) -> tuple[bool, str]:
    actual = _resolve(condition.get("ref"), chain_inputs, outputs)
    label = f"{condition.get('ref')} = {actual!r}"

    if "equals" in condition:
        return actual == condition["equals"], f"{label}, expected {condition['equals']!r}"
    if "in" in condition:
        return actual in condition["in"], f"{label}, expected one of {condition['in']!r}"
    if "not_in" in condition:
        return actual not in condition["not_in"], f"{label}, excluded {condition['not_in']!r}"
    if "truthy" in condition:
        return bool(actual) is bool(condition["truthy"]), f"{label}, expected truthy={condition['truthy']}"
    if "exists" in condition:
        return (actual is not None) is bool(condition["exists"]), f"{label}, expected exists={condition['exists']}"

    raise ChainConfigError(
        f"'when' condition on {condition.get('ref')} has no operator "
        f"(expected one of: equals, in, not_in, truthy, exists)"
    )


@dataclass
class ChainRun:
    chain_id: str
    chain_name: str
    chain_version: str
    status: str
    results: list[executor.ExecutionResult] = field(default_factory=list)
    outputs: dict[str, Any] = field(default_factory=dict)
    halted_reason: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == STATUS_SUCCEEDED

    def summary(self) -> str:
        lines = [
            f"chain {self.chain_name} v{self.chain_version} -> {self.status} "
            f"(chain_id={self.chain_id})"
        ]
        for result in self.results:
            lines.append(
                f"  {result.skill_id:<34} {result.status:<9} "
                f"{result.duration_ms:>6}ms  execution_id={result.execution_id}"
            )
            if result.error is not None:
                lines.append(f"      {type(result.error).__name__}: {result.error}")
        if self.halted_reason:
            lines.append(f"  halted: {self.halted_reason}")
        return "\n".join(lines)


def run_chain(
    chain: Chain | str | Path,
    chain_inputs: dict[str, Any] | None = None,
) -> ChainRun:
    """Execute a chain step by step, logging every step as its own execution."""
    if not isinstance(chain, Chain):
        chain = load_and_validate(chain)

    chain_inputs = dict(chain_inputs or {})

    missing = [
        key
        for key, spec in chain.inputs.items()
        if isinstance(spec, dict) and spec.get("required") and chain_inputs.get(key) is None
    ]
    if missing:
        raise ChainConfigError(
            f"Chain '{chain.name}' requires input(s) {', '.join(sorted(missing))}"
        )

    chain_id = uuid.uuid4().hex
    run = ChainRun(
        chain_id=chain_id,
        chain_name=chain.name,
        chain_version=chain.version,
        status=STATUS_SUCCEEDED,
    )
    outputs: dict[str, Any] = {}

    for index, step in enumerate(chain.steps):
        chain_context = {
            "chain_id": chain_id,
            "chain_name": chain.name,
            "chain_version": chain.version,
            "chain_source": chain.source,
            "step_id": step.id,
            "step_index": index,
        }

        skip_reason: str | None = None
        for condition in step.when:
            holds, explanation = _condition_holds(condition, chain_inputs, outputs)
            if not holds:
                skip_reason = f"'when' condition not met: {explanation}"
                break

        if skip_reason is not None:
            run.results.append(
                executor.record_skipped(step.skill, reason=skip_reason, chain=chain_context)
            )
            run.status = STATUS_HALTED
            run.halted_reason = f"step '{step.id}' skipped -- {skip_reason}"
            # A guard is a decision about the whole chain, not just one step:
            # downstream steps consume this one's output, so continuing would
            # feed them nothing.
            break

        resolved = {
            key: _resolve(value, chain_inputs, outputs) for key, value in step.inputs.items()
        }
        # An optional input wired to a step that didn't run resolves to None;
        # drop it so the handler's own default applies instead.
        resolved = {k: v for k, v in resolved.items() if v is not None}

        result = executor.execute(step.skill, resolved, chain=chain_context)
        run.results.append(result)

        if result.status == runlog.STATUS_SUCCEEDED:
            outputs[step.id] = result.output
            run.outputs[step.id] = result.output
            continue

        if step.on_error == "continue":
            continue

        run.status = STATUS_FAILED
        run.halted_reason = f"step '{step.id}' failed: {result.error}"
        break

    return run


def available_chains() -> list[str]:
    if not CHAINS_DIR.is_dir():
        return []
    return sorted(p.stem for p in CHAINS_DIR.glob("*.json"))
