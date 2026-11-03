"""Run one registered skill, under contract, with an execution record.

`execute` is the only way a skill should be invoked. It is the single place
that:

  1. refuses anything not marked ready in the registry
  2. validates inputs before spending a model call
  3. times the handler and catches everything it can raise
  4. validates the output against the skill's declared contract
  5. writes an execution record either way

Point 5 is unconditional -- the record is written in a `finally`, so a failed
run is as observable as a successful one. That is the whole reason a failure
taxonomy exists (pipeline/errors.py): every outcome lands in the log with a
code, not just the ones that worked.

`execute` returns an ExecutionResult rather than raising, so a chain can
decide what a failure means. `execute_or_raise` is the thin wrapper for
callers that want the exception (the existing entry points use it, so their
behaviour is unchanged).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable

from . import contracts, registry, runlog
from .errors import (
    ContractViolation,
    SkillError,
    SkillExecutionError,
    SkillNotReady,
)


@dataclass
class ExecutionResult:
    execution_id: str
    skill_id: str
    skill_version: str
    status: str
    output: dict[str, Any] | None = None
    error: BaseException | None = None
    record: dict[str, Any] = field(default_factory=dict)
    duration_ms: int = 0

    @property
    def succeeded(self) -> bool:
        return self.status == runlog.STATUS_SUCCEEDED

    def unwrap(self) -> dict[str, Any]:
        """The output, or re-raise what went wrong."""
        if self.error is not None:
            raise self.error
        if self.output is None:
            raise SkillExecutionError(
                f"{self.skill_id}: execution produced no output and no error"
            )
        return self.output


def execute(
    skill_id: str,
    inputs: dict[str, Any] | None = None,
    *,
    chain: dict[str, Any] | None = None,
    artifacts: list[str] | None = None,
    artifact_hook: Callable[[dict[str, Any]], list[str]] | None = None,
) -> ExecutionResult:
    """Execute one skill. Never raises for an expected failure -- see the record.

    `artifact_hook` runs after the output validates and returns references to
    the deliverables it persisted. That is how the existing entry points keep
    writing output/ideas/, output/roadmaps/ and friends while having those
    files named in the same execution record -- one record write, and the
    artifact list is accurate rather than predicted.

    A hook that raises fails the execution: if the deliverable could not be
    saved, the step did not deliver, whatever the model returned.
    """
    inputs = dict(inputs or {})
    execution_id = runlog.new_execution_id()
    started_at = datetime.now(timezone.utc)

    skill = registry.get(skill_id)  # SkillNotFound is a programming error; let it raise

    status = runlog.STATUS_FAILED
    output: dict[str, Any] | None = None
    error: BaseException | None = None
    error_details: list[str] = []
    input_ref: str | None = None
    output_ref: str | None = None

    # Surfaced in the record's environment block. Only the Architect stages
    # take a provider; for the Idea Screener the model is fixed in agent.py.
    provider = inputs.get("provider") if isinstance(inputs.get("provider"), str) else None

    try:
        if not skill.is_ready:
            raise SkillNotReady(
                f"{skill_id} is marked '{skill.readiness}' and will not be executed. "
                f"{skill.notes}"
            )

        if skill.handler is None:
            raise SkillNotReady(f"{skill_id} is marked ready but has no handler registered")

        if skill.input_schema is not None:
            contracts.validate_input(skill_id, skill.input_schema, inputs)

        # Saved only once the inputs are known-valid, so the log isn't
        # littered with records of malformed calls carrying payload files.
        input_ref = runlog.save_payload(execution_id, "input", inputs)

        raw = skill.handler(**inputs)

        if not isinstance(raw, dict):
            raise SkillExecutionError(
                f"{skill_id}: handler returned {type(raw).__name__}, expected dict"
            )

        output_ref = runlog.save_payload(execution_id, "output", raw)

        if skill.output_schema is not None:
            contracts.validate_output(skill_id, skill.output_schema, raw)

        if artifact_hook is not None:
            hook_refs = artifact_hook(raw)
            artifacts = [*(artifacts or []), *(hook_refs or [])]

        output = raw
        status = runlog.STATUS_SUCCEEDED

    except SkillError as exc:
        error = exc
        error_details = list(getattr(exc, "errors", []) or [])

    except Exception as exc:
        # Anything the handler didn't translate -- a provider SDK error, a
        # JSON decode failure in agent.run_skill, a KeyError in scoring.
        # Wrapped so the record carries one code, with the original type kept.
        error = SkillExecutionError(f"{skill_id}: {exc}", cause=exc)
        error_details = [f"{type(exc).__name__}: {exc}"]

    finally:
        ended_at = datetime.now(timezone.utc)
        record = runlog.build_record(
            execution_id=execution_id,
            skill_id=skill.id,
            skill_version=skill.version,
            skill_fingerprint=skill.fingerprint(),
            toolchain=skill.toolchain,
            status=status,
            started_at=started_at,
            ended_at=ended_at,
            inputs=inputs,
            input_ref=input_ref,
            output_ref=output_ref,
            artifacts=artifacts,
            error=error,
            error_code=getattr(error, "code", None) if error else None,
            error_details=error_details,
            chain=chain,
            provider=provider,
        )
        runlog.save(record)

    return ExecutionResult(
        execution_id=execution_id,
        skill_id=skill.id,
        skill_version=skill.version,
        status=status,
        output=output,
        error=error,
        record=record,
        duration_ms=record["timing"]["duration_ms"],
    )


def execute_or_raise(
    skill_id: str,
    inputs: dict[str, Any] | None = None,
    *,
    chain: dict[str, Any] | None = None,
    artifacts: list[str] | None = None,
    artifact_hook: Callable[[dict[str, Any]], list[str]] | None = None,
) -> dict[str, Any]:
    """Execute and return the output, raising on failure.

    Used by the existing entry points (pipeline.intake, pipeline.roadmap,
    app.py) so their callers see the same exceptions they always did, while
    still getting an execution record for every run.
    """
    result = execute(
        skill_id, inputs, chain=chain, artifacts=artifacts, artifact_hook=artifact_hook
    )
    return result.unwrap()


def record_skipped(
    skill_id: str,
    *,
    reason: str,
    chain: dict[str, Any] | None = None,
    inputs: dict[str, Any] | None = None,
) -> ExecutionResult:
    """Log a step a chain decided not to run.

    A skipped step is part of what happened and belongs in the log -- a chain
    that stopped because an idea screened `not_feasible` should be visible as
    a deliberate halt, not as a missing record.
    """
    execution_id = runlog.new_execution_id()
    moment = datetime.now(timezone.utc)
    skill = registry.get(skill_id)

    record = runlog.build_record(
        execution_id=execution_id,
        skill_id=skill.id,
        skill_version=skill.version,
        skill_fingerprint=skill.fingerprint(),
        toolchain=skill.toolchain,
        status=runlog.STATUS_SKIPPED,
        started_at=moment,
        ended_at=moment,
        inputs=inputs,
        chain=chain,
        note=reason,
    )
    runlog.save(record)

    return ExecutionResult(
        execution_id=execution_id,
        skill_id=skill.id,
        skill_version=skill.version,
        status=runlog.STATUS_SKIPPED,
        record=record,
    )


__all__ = [
    "ContractViolation",
    "ExecutionResult",
    "execute",
    "execute_or_raise",
    "record_skipped",
]
