"""Plain-assert tests for pipeline.handoff -- the configurable handoff.

The definition of done for this layer is that a two-skill handoff works and
can be rewired by configuration *where contracts permit*. Both halves of that
are tested here:

  - the shipped chains load, validate, and run, with data actually flowing
    from one skill's output into the next skill's input
  - a rewire the contracts don't permit is refused at load time, with every
    problem reported rather than just the first -- because the whole value of
    declaring contracts is that a bad rewire costs nothing to discover

Also pinned: the chain runner never clears a human approval gate, which is
what keeps v2's per-stage review intact when a chain drives it.

All model calls are stubbed and output/ is redirected to a tmpdir.

Run with: python tests/test_handoff.py
"""
import json
import os
import sys
import tempfile
from contextlib import ExitStack, contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import handoff, registry, runlog, steps  # noqa: E402
from pipeline.errors import ChainConfigError, IncompatibleContract  # noqa: E402

FEASIBILITY = {
    "summary": "ok",
    "verdict": "feasible",
    "overall_score": 88,
    "safety_override": False,
    "checks": {
        dim: {"score": 88, "pass": True, "notes": "n",
              "weight": None if dim == "safety" else 10}
        for dim in (
            "grade_level_fit", "materials_feasibility", "instructor_capability",
            "ai_assistance_value", "time_scope_fit", "safety",
            "pedagogical_alignment",
        )
    },
    "blocking_issues": [],
    "open_questions": [],
    "suggested_changes": [],
    "suggested_parts": [],
    "mock": True,
}

ROADMAP = {
    "title": "Self-Watering Planter",
    "total_sessions": 5,
    "session_length_minutes": 45,
    "duration_summary": "one week",
    "days": [],
    "open_questions": [],
    "shopping_list": [],
}

LEVEL = {
    "summary": "ok",
    "level": "level_1",
    "level_label": "Guided",
    "existing_artifact_override": False,
    "matrix": {},
    "signals": {},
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


class _Recorder:
    def __init__(self, returns):
        self.returns = returns
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.returns


@contextmanager
def _isolated(**stubs):
    """Redirect output/ to a tmpdir and stub the named model steps."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with ExitStack() as stack:
            stack.enter_context(_patched(runlog, "EXECUTIONS_DIR", root / "executions"))
            stack.enter_context(
                _patched(runlog, "INDEX_PATH", root / "executions" / "index.jsonl")
            )
            stack.enter_context(_patched(runlog, "OUTPUT_DIR", root))
            for name, value in stubs.items():
                stack.enter_context(_patched(steps, name, value))
            yield root


def _chain(steps_config, inputs=None, name="probe"):
    return handoff.parse_chain(
        {
            "chain": name,
            "version": "1.0.0",
            "inputs": inputs or {"idea_text": {"type": "string", "required": True}},
            "steps": steps_config,
        },
        source="<test>",
    )


# --------------------------------------------------------------------------
# The shipped chains
# --------------------------------------------------------------------------

def test_every_shipped_chain_is_discoverable():
    names = handoff.available_chains()
    assert "screen-then-roadmap" in names, names
    assert "classify-screen-roadmap" in names, names


def test_every_shipped_chain_loads_and_validates():
    for name in handoff.available_chains():
        chain = handoff.load_chain(name)
        problems = handoff.validate_chain(chain)
        assert not problems, f"{name}: {problems}"


def test_every_shipped_chain_only_wires_ready_skills():
    for name in handoff.available_chains():
        for step in handoff.load_chain(name).steps:
            assert registry.get(step.skill).is_ready, f"{name} wires {step.skill}"


def test_an_unknown_chain_name_lists_what_is_available():
    try:
        handoff.load_chain("no-such-chain")
    except ChainConfigError as exc:
        assert "screen-then-roadmap" in str(exc)
    else:
        raise AssertionError("expected ChainConfigError")


# --------------------------------------------------------------------------
# The two-skill handoff actually running
# --------------------------------------------------------------------------

def test_the_two_skill_handoff_runs_both_steps():
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(
        assess_idea_feasibility=_Recorder(FEASIBILITY),
        draft_curriculum_roadmap=roadmap_step,
    ):
        run = handoff.run_chain("screen-then-roadmap", {"idea_text": "a plant waterer"})

    assert run.succeeded, run.summary()
    assert [r.skill_id for r in run.results] == ["idea.feasibility", "curriculum.roadmap"]
    assert all(r.status == "succeeded" for r in run.results)


def test_the_handoff_actually_passes_data_between_the_skills():
    """The point of the chain: the screen's result reaches the roadmap step."""
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(
        assess_idea_feasibility=_Recorder(FEASIBILITY),
        draft_curriculum_roadmap=roadmap_step,
    ):
        handoff.run_chain("screen-then-roadmap", {"idea_text": "a plant waterer"})

    _, kwargs = roadmap_step.calls[0]
    assert kwargs["feasibility_notes"] == FEASIBILITY
    assert kwargs["feasibility_notes"]["verdict"] == "feasible"


def test_each_chain_step_gets_its_own_execution_record():
    with _isolated(
        assess_idea_feasibility=_Recorder(FEASIBILITY),
        draft_curriculum_roadmap=_Recorder(ROADMAP),
    ):
        run = handoff.run_chain("screen-then-roadmap", {"idea_text": "x"})
        records = runlog.recent(limit=10, chain_id=run.chain_id)

    assert len(records) == 2, records
    assert {r["chain"]["step_id"] for r in records} == {"screen", "roadmap"}
    assert all(r["chain"]["chain_name"] == "screen-then-roadmap" for r in records)
    assert {r["chain"]["step_index"] for r in records} == {0, 1}


def test_the_chain_id_ties_the_steps_together():
    with _isolated(
        assess_idea_feasibility=_Recorder(FEASIBILITY),
        draft_curriculum_roadmap=_Recorder(ROADMAP),
    ):
        run = handoff.run_chain("screen-then-roadmap", {"idea_text": "x"})
    chain_ids = {r.record["chain"]["chain_id"] for r in run.results}
    assert chain_ids == {run.chain_id}


def test_a_required_chain_input_is_demanded_up_front():
    with _isolated():
        try:
            handoff.run_chain("screen-then-roadmap", {})
        except ChainConfigError as exc:
            assert "idea_text" in str(exc)
        else:
            raise AssertionError("expected ChainConfigError")


# --------------------------------------------------------------------------
# Rewiring
# --------------------------------------------------------------------------

def test_the_same_two_skills_rewired_still_run():
    """classify-screen-roadmap is screen-then-roadmap with a step in front."""
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(
        classify_idea_level=_Recorder(LEVEL),
        assess_idea_feasibility=_Recorder(FEASIBILITY),
        draft_curriculum_roadmap=roadmap_step,
    ):
        run = handoff.run_chain("classify-screen-roadmap", {"idea_text": "x"})

    assert run.succeeded, run.summary()
    assert [r.skill_id for r in run.results] == [
        "idea.level_classification",
        "idea.feasibility",
        "curriculum.roadmap",
    ]
    # The rewire added an input the roadmap's contract already permitted.
    _, kwargs = roadmap_step.calls[0]
    assert kwargs["level"] == "level_1"
    assert kwargs["feasibility_notes"] == FEASIBILITY


def test_rewiring_needs_no_code_change():
    """A chain built inline, never written to disk, runs the same way."""
    chain = _chain(
        [
            {
                "id": "only_roadmap",
                "skill": "curriculum.roadmap",
                "inputs": {"idea_text": "$chain.idea_text"},
            }
        ]
    )
    assert handoff.validate_chain(chain) == []
    with _isolated(draft_curriculum_roadmap=_Recorder(ROADMAP)):
        run = handoff.run_chain(chain, {"idea_text": "x"})
    assert run.succeeded, run.summary()


def test_a_literal_value_can_be_wired_from_config():
    chain = _chain(
        [
            {
                "id": "review",
                "skill": "curriculum.review",
                "inputs": {
                    "curriculum_text": "$chain.idea_text",
                    "constraints": "two 45-minute sessions",
                },
            }
        ]
    )
    assert handoff.validate_chain(chain) == []
    review = _Recorder(
        {
            "summary": "ok",
            "strengths": [],
            "cut_candidates": [],
            "add_candidates": [],
            "adjust_candidates": [],
            "open_questions": [],
            "restructured_outline": [],
        }
    )
    with _isolated(review_curriculum=review):
        handoff.run_chain(chain, {"idea_text": "a finished unit"})
    args, kwargs = review.calls[0]
    assert "two 45-minute sessions" in (list(args) + list(kwargs.values()))


# --------------------------------------------------------------------------
# Rewires the contracts do NOT permit
# --------------------------------------------------------------------------

def test_an_input_the_consumer_does_not_accept_is_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "classify",
                    "skill": "idea.level_classification",
                    "inputs": {
                        "idea_text": "$chain.idea_text",
                        # classify takes idea text only, deliberately
                        "intake": "$chain.idea_text",
                    },
                }
            ]
        )
    )
    assert any("does not accept input 'intake'" in p for p in problems), problems


def test_a_field_the_producer_does_not_promise_is_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "screen",
                    "skill": "idea.feasibility",
                    "inputs": {"idea_text": "$chain.idea_text"},
                },
                {
                    "id": "roadmap",
                    "skill": "curriculum.roadmap",
                    "inputs": {
                        "idea_text": "$chain.idea_text",
                        "feasibility_notes": "$steps.screen.output.no_such_field",
                    },
                },
            ]
        )
    )
    assert any("does not promise a top-level 'no_such_field'" in p for p in problems), problems


def test_a_missing_required_input_is_refused():
    problems = handoff.validate_chain(
        _chain([{"id": "screen", "skill": "idea.feasibility", "inputs": {}}])
    )
    assert any("requires input 'idea_text'" in p for p in problems), problems


def test_reading_from_a_later_step_is_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "roadmap",
                    "skill": "curriculum.roadmap",
                    "inputs": {
                        "idea_text": "$chain.idea_text",
                        "feasibility_notes": "$steps.screen.output",
                    },
                },
                {
                    "id": "screen",
                    "skill": "idea.feasibility",
                    "inputs": {"idea_text": "$chain.idea_text"},
                },
            ]
        )
    )
    assert any("no earlier step has id 'screen'" in p for p in problems), problems


def test_an_undeclared_chain_input_is_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "screen",
                    "skill": "idea.feasibility",
                    "inputs": {"idea_text": "$chain.not_declared"},
                }
            ]
        )
    )
    assert any("not declared in the chain's 'inputs'" in p for p in problems), problems


def test_chaining_a_skill_that_needs_clarification_is_refused():
    problems = handoff.validate_chain(
        _chain([{"id": "analyze", "skill": "curriculum.analysis", "inputs": {}}])
    )
    assert any("needs_clarification" in p for p in problems), problems


def test_a_version_mismatch_is_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "screen",
                    "skill": "idea.feasibility",
                    "expects_version": "9.0.0",
                    "inputs": {"idea_text": "$chain.idea_text"},
                }
            ]
        )
    )
    assert any("expects_version '9.0.0'" in p for p in problems), problems


def test_a_major_wildcard_version_matches():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "screen",
                    "skill": "idea.feasibility",
                    "expects_version": "1.x",
                    "inputs": {"idea_text": "$chain.idea_text"},
                }
            ]
        )
    )
    assert problems == []


def test_duplicate_step_ids_are_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {"id": "a", "skill": "idea.feasibility",
                 "inputs": {"idea_text": "$chain.idea_text"}},
                {"id": "a", "skill": "idea.feasibility",
                 "inputs": {"idea_text": "$chain.idea_text"}},
            ]
        )
    )
    assert any("duplicate step id" in p for p in problems), problems


def test_a_guard_reading_a_nonexistent_step_is_refused():
    problems = handoff.validate_chain(
        _chain(
            [
                {
                    "id": "screen",
                    "skill": "idea.feasibility",
                    "inputs": {"idea_text": "$chain.idea_text"},
                    "when": [{"ref": "$steps.ghost.output.verdict", "equals": "feasible"}],
                }
            ]
        )
    )
    assert any("no earlier step has id 'ghost'" in p for p in problems), problems


def test_every_problem_is_reported_not_just_the_first():
    problems = handoff.validate_chain(
        _chain(
            [
                {"id": "a", "skill": "idea.feasibility", "inputs": {}},
                {"id": "b", "skill": "curriculum.analysis", "inputs": {}},
            ]
        )
    )
    assert len(problems) >= 2, problems


def test_load_and_validate_raises_with_the_whole_list():
    path = Path(tempfile.mkdtemp()) / "broken.json"
    path.write_text(
        json.dumps(
            {
                "chain": "broken",
                "version": "1.0.0",
                "inputs": {"idea_text": {"type": "string", "required": True}},
                "steps": [{"id": "a", "skill": "idea.feasibility", "inputs": {}}],
            }
        ),
        encoding="utf-8",
    )
    try:
        handoff.load_and_validate(path)
    except IncompatibleContract as exc:
        assert exc.incompatibilities
        assert "requires input 'idea_text'" in str(exc)
    else:
        raise AssertionError("expected IncompatibleContract")


def test_a_malformed_config_is_rejected_clearly():
    for raw, expected in [
        ({"version": "1.0.0", "steps": []}, "missing required key 'chain'"),
        ({"chain": "x", "steps": []}, "missing required key 'version'"),
        ({"chain": "x", "version": "1"}, "missing required key 'steps'"),
        ({"chain": "x", "version": "1", "steps": []}, "non-empty list"),
        ({"chain": "x", "version": "1", "steps": [{"skill": "a"}]}, "missing 'id'"),
        ({"chain": "x", "version": "1", "steps": [{"id": "a"}]}, "missing 'skill'"),
    ]:
        try:
            handoff.parse_chain(raw, source="<test>")
        except ChainConfigError as exc:
            assert expected in str(exc), (expected, str(exc))
        else:
            raise AssertionError(f"expected ChainConfigError for {raw}")


def test_an_unknown_on_error_mode_is_rejected():
    try:
        handoff.parse_chain(
            {
                "chain": "x",
                "version": "1",
                "steps": [{"id": "a", "skill": "idea.feasibility", "on_error": "shrug"}],
            },
            source="<test>",
        )
    except ChainConfigError as exc:
        assert "on_error" in str(exc)
    else:
        raise AssertionError("expected ChainConfigError")


# --------------------------------------------------------------------------
# Guards, halting, and the approval gate
# --------------------------------------------------------------------------

def test_a_guard_halts_the_chain_and_logs_the_skip():
    rejected = {**FEASIBILITY, "verdict": "not_feasible"}
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(
        assess_idea_feasibility=_Recorder(rejected),
        draft_curriculum_roadmap=roadmap_step,
    ):
        run = handoff.run_chain("screen-then-roadmap", {"idea_text": "x"})

    assert run.status == handoff.STATUS_HALTED, run.summary()
    assert not roadmap_step.calls, "the roadmap ran despite a not_feasible verdict"
    assert [r.status for r in run.results] == ["succeeded", "skipped"]
    assert "not_feasible" in run.halted_reason


def test_a_failed_step_halts_the_chain_by_default():
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(
        assess_idea_feasibility=_Recorder({"verdict": "feasible"}),  # breaks its contract
        draft_curriculum_roadmap=roadmap_step,
    ):
        run = handoff.run_chain("screen-then-roadmap", {"idea_text": "x"})

    assert run.status == handoff.STATUS_FAILED, run.summary()
    assert not roadmap_step.calls


def test_on_error_continue_lets_the_chain_proceed():
    chain = _chain(
        [
            {
                "id": "screen",
                "skill": "idea.feasibility",
                "inputs": {"idea_text": "$chain.idea_text"},
                "on_error": "continue",
            },
            {
                "id": "roadmap",
                "skill": "curriculum.roadmap",
                "inputs": {"idea_text": "$chain.idea_text"},
            },
        ]
    )
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(
        assess_idea_feasibility=_Recorder({"bad": 1}),
        draft_curriculum_roadmap=roadmap_step,
    ):
        run = handoff.run_chain(chain, {"idea_text": "x"})

    assert roadmap_step.calls, "on_error=continue did not continue"
    assert run.succeeded, run.summary()


def test_an_optional_input_from_a_skipped_step_falls_back_to_the_default():
    """A dropped None must not be passed as an explicit None."""
    chain = _chain(
        [
            {
                "id": "roadmap",
                "skill": "curriculum.roadmap",
                "inputs": {
                    "idea_text": "$chain.idea_text",
                    "level": "$chain.absent_level",
                },
            }
        ],
        inputs={
            "idea_text": {"type": "string", "required": True},
            "absent_level": {"type": "string", "required": False},
        },
    )
    roadmap_step = _Recorder(ROADMAP)
    with _isolated(draft_curriculum_roadmap=roadmap_step):
        run = handoff.run_chain(chain, {"idea_text": "x"})
    assert run.succeeded, run.summary()
    _, kwargs = roadmap_step.calls[0]
    assert kwargs.get("level") is None


def test_no_shipped_chain_automates_an_approval_gate():
    """No chain config may name an approval step. Approval is a human act;
    there is deliberately no skill for it and no `approve` verb in the
    handoff vocabulary."""
    for name in handoff.available_chains():
        for step in handoff.load_chain(name).steps:
            assert "approve" not in step.skill, (name, step.skill)
            assert "approve" not in step.id, (name, step.id)


def test_the_walkthrough_never_approves_a_stage_without_a_human():
    """pipeline/demo.py walks S1 -> S2 -> S3, so it is the one place that could
    quietly automate an approval gate. It must refuse to approve when stdin is
    not a terminal -- otherwise piping the walkthrough anywhere, or running it
    in CI, would advance stages nobody read."""
    from pipeline import demo

    class _NotATerminal:
        def isatty(self):
            return False

        def readline(self):  # pragma: no cover - reached only on a regression
            raise AssertionError("the walkthrough prompted a non-interactive stdin")

    original = sys.stdin
    sys.stdin = _NotATerminal()
    try:
        assert demo._ask_approval("demo_walkthrough", "S1-abcd1234") is False
    finally:
        sys.stdin = original


def test_the_walkthrough_ships_no_flag_that_approves_for_you():
    """There is no --yes/--auto-approve/--force escape hatch on the
    walkthrough. Adding one would defeat the gate from the outside."""
    import inspect

    from pipeline import demo

    source = inspect.getsource(demo)
    for flag in ("--yes", "--auto-approve", "--approve", "--force", "--no-prompt"):
        assert flag not in source, flag


def test_no_shipped_chain_wires_a_hard_gated_skill():
    """A tripwire, not a law. Whether a chain may drive a gated stage at all
    is an open question (ARCHITECTURE_FINDINGS 3.3), so the shipped chains
    stay clear of gated skills and this test forces that question to be
    answered deliberately rather than by accident."""
    for name in handoff.available_chains():
        for step in handoff.load_chain(name).steps:
            skill = registry.get(step.skill)
            assert skill.approval_gate != "hard", (
                f"chain '{name}' wires hard-gated '{skill.id}'. If that is "
                f"intended, the chain must stop at it and "
                f"ARCHITECTURE_FINDINGS 3.3 needs resolving first."
            )


def test_the_registry_still_records_the_architect_gates():
    """The gates themselves must stay recorded even though no shipped chain
    touches them -- that is what makes the tripwire above meaningful."""
    for stage in (
        "architect.s1_domain_plan",
        "architect.s2_lesson_architecture",
        "architect.s3_lesson_content",
    ):
        assert registry.get(stage).approval_gate == "hard", stage


def test_the_chain_summary_names_every_execution_id():
    with _isolated(
        assess_idea_feasibility=_Recorder(FEASIBILITY),
        draft_curriculum_roadmap=_Recorder(ROADMAP),
    ):
        run = handoff.run_chain("screen-then-roadmap", {"idea_text": "x"})
    summary = run.summary()
    for result in run.results:
        assert result.execution_id in summary, summary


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
