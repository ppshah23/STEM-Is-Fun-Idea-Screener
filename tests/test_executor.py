"""Plain-assert tests for pipeline.executor and pipeline.runlog.

Two things are being pinned. First, that a skill runs under its contract:
bad inputs are refused before any model call, bad output is refused after,
and nothing marked `needs_clarification` or `future` runs at all. Second,
that *every* attempt produces an execution record carrying the required
fields -- execution id, skill and version, status, timing, error, and
references to inputs and outputs -- because a failure that leaves no trace is
the failure mode this layer exists to prevent.

All model calls are stubbed and output/ is redirected to a tmpdir, so nothing
is written to the real tree and no API key is needed.

Run with: python tests/test_executor.py
"""
import json
import os
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import contracts, executor, registry, runlog, steps  # noqa: E402
from pipeline.errors import (  # noqa: E402
    InputContractViolation,
    OutputContractViolation,
    SkillNotReady,
)

FEASIBILITY = {
    "summary": "ok",
    "verdict": "feasible",
    "overall_score": 88,
    "safety_override": False,
    "checks": {
        dim: {
            "score": 88,
            "pass": True,
            "notes": "n",
            "weight": None if dim == "safety" else 10,
        }
        for dim in (
            "grade_level_fit",
            "materials_feasibility",
            "instructor_capability",
            "ai_assistance_value",
            "time_scope_fit",
            "safety",
            "pedagogical_alignment",
        )
    },
    "blocking_issues": [],
    "open_questions": [],
    "suggested_changes": [],
    "suggested_parts": [],
    "mock": True,
}


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def _isolated(step_name="assess_idea_feasibility", returns=None, raises=None):
    """Redirect output/ to a tmpdir and stub the model step."""
    def stub(*_a, **_kw):
        if raises is not None:
            raise raises
        return returns if returns is not None else FEASIBILITY

    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with ExitStack() as stack:
            stack.enter_context(_patched(runlog, "EXECUTIONS_DIR", root / "executions"))
            stack.enter_context(_patched(runlog, "INDEX_PATH", root / "executions" / "index.jsonl"))
            stack.enter_context(_patched(runlog, "OUTPUT_DIR", root))
            stack.enter_context(_patched(steps, step_name, stub))
            yield root


# --------------------------------------------------------------------------
# Contract enforcement
# --------------------------------------------------------------------------

def test_a_ready_skill_executes_independently():
    with _isolated():
        result = executor.execute("idea.feasibility", {"idea_text": "a plant waterer"})
    assert result.succeeded, result.error
    assert result.output["verdict"] == "feasible"
    assert result.skill_version == "1.0.0"


def test_missing_a_required_input_fails_before_the_model_call():
    called = []

    def tripwire(*_a, **_kw):
        called.append(True)
        return FEASIBILITY

    with _isolated(returns=FEASIBILITY):
        with _patched(steps, "assess_idea_feasibility", tripwire):
            result = executor.execute("idea.feasibility", {})
    assert not result.succeeded
    assert isinstance(result.error, InputContractViolation)
    assert not called, "the handler ran despite invalid inputs"


def test_an_unexpected_input_is_refused():
    with _isolated():
        result = executor.execute(
            "idea.feasibility", {"idea_text": "x", "not_a_real_field": 1}
        )
    assert isinstance(result.error, InputContractViolation)


def test_an_empty_idea_is_refused_by_the_contract():
    with _isolated():
        result = executor.execute("idea.feasibility", {"idea_text": ""})
    assert isinstance(result.error, InputContractViolation)


def test_output_that_breaks_the_contract_is_caught():
    with _isolated(returns={"verdict": "feasible"}):
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
    assert isinstance(result.error, OutputContractViolation)
    assert result.error.errors, "no per-field detail was recorded"


def test_a_skill_needing_clarification_will_not_run():
    with _isolated():
        result = executor.execute("curriculum.analysis", {"anything": 1})
    assert isinstance(result.error, SkillNotReady)
    # The refusal says why, so the reader knows what decision is outstanding.
    assert "output schema" in str(result.error)


def test_a_future_skill_will_not_run():
    with _isolated():
        result = executor.execute("export.pptx", {})
    assert isinstance(result.error, SkillNotReady)


def test_an_unmodelled_handler_exception_is_wrapped_not_lost():
    with _isolated(raises=RuntimeError("the provider fell over")):
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
    assert not result.succeeded
    assert result.error.code == "skill_execution_error"
    assert "the provider fell over" in str(result.error)


def test_unwrap_returns_output_or_raises_the_original_error():
    with _isolated():
        ok = executor.execute("idea.feasibility", {"idea_text": "x"})
    assert ok.unwrap()["verdict"] == "feasible"

    with _isolated(returns={"nope": 1}):
        bad = executor.execute("idea.feasibility", {"idea_text": "x"})
    try:
        bad.unwrap()
    except OutputContractViolation:
        pass
    else:
        raise AssertionError("expected OutputContractViolation")


# --------------------------------------------------------------------------
# Execution records
# --------------------------------------------------------------------------

def test_a_successful_run_records_every_required_field():
    with _isolated():
        result = executor.execute("idea.feasibility", {"idea_text": "a plant waterer"})
    record = result.record

    assert record["execution_id"] == result.execution_id
    assert record["skill"]["id"] == "idea.feasibility"
    assert record["skill"]["version"] == "1.0.0"
    assert record["skill"]["fingerprint"]
    assert record["skill"]["toolchain"] == "idea_screener"
    assert record["status"] == "succeeded"
    assert record["timing"]["started_at"]
    assert record["timing"]["ended_at"]
    assert isinstance(record["timing"]["duration_ms"], int)
    assert record["error"] is None
    assert record["inputs"]["ref"]
    assert record["outputs"]["ref"]


def test_a_failed_run_is_recorded_just_as_fully():
    with _isolated(raises=RuntimeError("boom")):
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
    record = result.record
    assert record["status"] == "failed"
    assert record["error"]["code"] == "skill_execution_error"
    assert record["error"]["type"] == "SkillExecutionError"
    assert "boom" in record["error"]["message"]
    assert record["timing"]["duration_ms"] >= 0


def test_a_contract_failure_records_its_per_field_details():
    with _isolated(returns={"verdict": "feasible"}):
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
    details = result.record["error"]["details"]
    assert details, result.record
    assert any("summary" in d for d in details), details


def test_the_record_is_written_to_disk_and_indexed():
    with _isolated() as root:
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
        path = root / "executions" / f"{result.execution_id}.json"
        assert path.is_file()
        on_disk = json.loads(path.read_text(encoding="utf-8"))
        assert on_disk["execution_id"] == result.execution_id

        index = (root / "executions" / "index.jsonl").read_text(encoding="utf-8")
        assert result.execution_id in index


def test_a_failed_run_is_written_to_disk_too():
    with _isolated(raises=RuntimeError("boom")) as root:
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
        assert (root / "executions" / f"{result.execution_id}.json").is_file()


def test_execution_ids_are_unique_per_attempt():
    with _isolated():
        first = executor.execute("idea.feasibility", {"idea_text": "x"})
        second = executor.execute("idea.feasibility", {"idea_text": "x"})
    assert first.execution_id != second.execution_id


def test_the_record_holds_references_not_payloads():
    """The idea text must not be duplicated inline in the record."""
    with _isolated():
        result = executor.execute(
            "idea.feasibility", {"idea_text": "a very distinctive phrase"}
        )
    serialized = json.dumps(result.record)
    assert "a very distinctive phrase" not in serialized, serialized
    assert result.record["inputs"]["digest"] == {
        "keys": ["idea_text"],
        "size": 1,
    }


def test_the_saved_payload_copies_are_redacted():
    with _isolated() as root:
        result = executor.execute(
            "idea.feasibility",
            {"idea_text": "mail me at teacher@school.edu", "intake": None},
        )
        saved = (
            root / "executions" / result.execution_id / "input.json"
        ).read_text(encoding="utf-8")
    assert "teacher@school.edu" not in saved, saved
    assert "[REDACTED]" in saved


def test_an_invalid_input_leaves_no_payload_file_behind():
    """No point keeping a payload copy for a call that never ran."""
    with _isolated() as root:
        result = executor.execute("idea.feasibility", {})
    assert result.record["inputs"]["ref"] is None
    assert not (root / "executions" / result.execution_id).exists()


def test_mock_mode_is_recorded_in_the_environment_block():
    with _isolated():
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
    assert result.record["environment"]["mock_mode"] is True


def test_the_artifact_hook_names_the_deliverable_in_the_same_record():
    with _isolated():
        result = executor.execute(
            "idea.feasibility",
            {"idea_text": "x"},
            artifact_hook=lambda _out: ["output/ideas/20260101T000000Z_x.json"],
        )
    assert result.record["outputs"]["artifacts"] == [
        "output/ideas/20260101T000000Z_x.json"
    ]


def test_a_hook_that_cannot_save_fails_the_execution():
    """If the deliverable wasn't persisted, the step didn't deliver."""
    def broken(_out):
        raise OSError("disk full")

    with _isolated():
        result = executor.execute(
            "idea.feasibility", {"idea_text": "x"}, artifact_hook=broken
        )
    assert not result.succeeded
    assert "disk full" in str(result.error)


def test_a_skipped_step_is_recorded_as_part_of_what_happened():
    with _isolated():
        result = executor.record_skipped(
            "curriculum.roadmap", reason="verdict was not_feasible"
        )
    assert result.status == "skipped"
    assert result.record["note"] == "verdict was not_feasible"
    assert result.record["error"] is None


def test_recent_returns_newest_first():
    with _isolated():
        executor.execute("idea.feasibility", {"idea_text": "first"})
        second = executor.execute("idea.feasibility", {"idea_text": "second"})
        records = runlog.recent(limit=5)
    assert records[0]["execution_id"] == second.execution_id


def test_recent_can_filter_to_one_chain_run():
    with _isolated():
        executor.execute("idea.feasibility", {"idea_text": "loose"})
        chained = executor.execute(
            "idea.feasibility",
            {"idea_text": "chained"},
            chain={"chain_id": "abc123", "chain_name": "demo", "step_id": "screen"},
        )
        records = runlog.recent(limit=10, chain_id="abc123")
    assert [r["execution_id"] for r in records] == [chained.execution_id]


def test_a_truncated_index_line_does_not_make_the_log_unreadable():
    with _isolated() as root:
        result = executor.execute("idea.feasibility", {"idea_text": "x"})
        with (root / "executions" / "index.jsonl").open("a", encoding="utf-8") as fh:
            fh.write('{"execution_id": "half-writ')
        records = runlog.recent(limit=5)
    assert [r["execution_id"] for r in records] == [result.execution_id]


# --------------------------------------------------------------------------
# Contract helpers
# --------------------------------------------------------------------------

def test_declared_fields_reads_an_object_schema():
    assert contracts.declared_fields(
        {"type": "object", "properties": {"a": {}, "b": {}}}
    ) == {"a", "b"}


def test_declared_fields_is_empty_for_an_unspecified_object():
    assert contracts.declared_fields({"type": "object"}) == set()


def test_accepts_additional_reflects_the_schema():
    assert contracts.accepts_additional({"type": "object"}) is True
    assert contracts.accepts_additional(
        {"type": "object", "additionalProperties": False}
    ) is False


def test_every_ready_contract_is_a_valid_json_schema():
    import jsonschema

    for skill in registry.ready_skills():
        jsonschema.Draft202012Validator.check_schema(skill.input_schema)
        jsonschema.Draft202012Validator.check_schema(skill.output_schema)


def test_resolve_ref_round_trips_a_saved_payload():
    with _isolated():
        ref = runlog.save_payload(runlog.new_execution_id(), "output", {"verdict": "feasible"})
        # `ref` is stored relative and slash-separated; it has to resolve back
        # to the file that was written, on Windows too.
        assert runlog.resolve_ref(ref).is_file()
        assert runlog.load_payload(ref) == {"verdict": "feasible"}


def test_load_payload_returns_none_when_nothing_was_written():
    # A failed step records an error and no output payload, so `outputs.ref`
    # is null; the viewer has to cope rather than raise.
    with _isolated():
        assert runlog.load_payload(None) is None
        assert runlog.load_payload("executions/does-not-exist/output.json") is None


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:  # keep going so one break doesn't hide the rest
            failures.append((test.__name__, exc))
            print(f"FAIL: {test.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS: {test.__name__}")

    print(f"\n{len(tests) - len(failures)}/{len(tests)} tests passed.")
    if failures:
        print(f"{len(failures)} failed: " + ", ".join(name for name, _ in failures))
        sys.exit(1)
