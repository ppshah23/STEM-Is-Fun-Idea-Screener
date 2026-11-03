"""Failure taxonomy for skill execution.

Every failure a skill run can produce has exactly one class here and one
stable `code`. The code is what lands in the execution record's `error.code`
(see pipeline/runlog.py), so a reader can tell "the teacher's input was
malformed" from "the model returned the wrong shape" from "the v2 checkout
isn't there" without parsing a message string.

Message text is for humans and may change. Codes are a contract -- renaming
one is a breaking change for anything querying the run log.
"""

from __future__ import annotations


class SkillError(Exception):
    """Base for anything that stops a single skill from producing output."""

    code = "skill_error"


class SkillNotFound(SkillError):
    """No skill registered under that id."""

    code = "skill_not_found"


class SkillNotReady(SkillError):
    """Registered, but not marked ready -- see pipeline/registry.py readiness.

    Raised rather than warned: a skill marked `needs_clarification` has no
    enforceable output contract, so running it would produce an execution
    record we can't validate and a downstream step can't safely consume.
    """

    code = "skill_not_ready"


class SkillUnavailable(SkillError):
    """Ready in principle, but its runtime isn't present in this environment.

    Distinct from SkillNotReady: the contract is fine and the skill is
    implemented, something outside this repo is missing -- most often the
    sibling curriculum_developer_tool_v2 checkout behind the Curriculum
    Architect stages.
    """

    code = "skill_unavailable"


class PrerequisiteMissing(SkillError):
    """A required upstream artifact does not exist yet.

    Not a contract violation -- the wiring is right, the work just hasn't been
    done. Approving S1 before S2 can run is the canonical case.
    """

    code = "prerequisite_missing"


class ContractViolation(SkillError):
    """Base for a payload that doesn't match its declared contract."""

    code = "contract_violation"

    def __init__(self, message: str, errors: list[str] | None = None):
        super().__init__(message)
        self.errors = errors or []


class InputContractViolation(ContractViolation):
    """The caller's inputs don't satisfy the skill's input contract.

    Caught before any model call, so it costs nothing.
    """

    code = "input_contract_violation"


class OutputContractViolation(ContractViolation):
    """The skill produced output that doesn't satisfy its output contract.

    This is the expensive one -- the model call already happened. The
    execution record keeps the offending output so the failure is debuggable
    without re-running it.
    """

    code = "output_contract_violation"


class SkillExecutionError(SkillError):
    """The handler raised something the skill layer doesn't model.

    Wraps the original exception rather than replacing it, so the run log can
    record the underlying type (an Anthropic APIStatusError, a JSON decode
    failure) while still presenting one code to callers.
    """

    code = "skill_execution_error"

    def __init__(self, message: str, cause: BaseException | None = None):
        super().__init__(message)
        self.cause = cause


class ChainError(Exception):
    """Base for anything that stops a chain before or between its steps."""

    code = "chain_error"


class ChainConfigError(ChainError):
    """The chain config is malformed -- bad JSON, missing keys, unknown step."""

    code = "chain_config_error"


class IncompatibleContract(ChainError):
    """A step's wiring isn't permitted by the two skills' contracts.

    Raised at chain-load time, not mid-run: the whole point of declaring
    contracts is that a bad rewire is caught before the first model call.
    Carries every incompatibility found, not just the first, so one pass over
    a rewired config reports all of it.
    """

    code = "incompatible_contract"

    def __init__(self, message: str, incompatibilities: list[str] | None = None):
        super().__init__(message)
        self.incompatibilities = incompatibilities or []
