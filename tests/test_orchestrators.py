"""Plain-assert tests for the three entry points that drive the pipeline:
pipeline.orchestrator, pipeline.roadmap, and pipeline.orchestrator_v2's CLI.

What matters in all three is sequencing and gating rather than computation:
the original chain has to run analyze -> adapt -> plan -> outline -> evaluate
in that order and then *stop* at the human review gate, and the v2 CLI has to
keep one approval per stage instead of auto-approving anything. The argparse
wiring is worth pinning too, since a changed flag name or a dropped choices=
list is a runtime error in someone's terminal, not a test failure.

All model calls and all v2-bridge calls are stubbed; nothing is written to
output/ and no v2 project is created.

Run with: python tests/test_orchestrators.py
"""
import io as _stdio
import json
import os
import sys
import tempfile
from contextlib import ExitStack, contextmanager, redirect_stdout, redirect_stderr
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import io, orchestrator, orchestrator_v2, roadmap, steps, v2_bridge  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


class _Recorder:
    def __init__(self, result=None):
        self.result = result
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        return self.result


class _Record:
    """Stands in for a v2 SkillRunRecord."""

    def __init__(self, id_="S1-abcd1234", status="pending", stage_id="S1", lesson_id=None):
        self.id = id_
        self.status = status
        self.stage_id = stage_id
        self.lesson_id = lesson_id
        self.approved_at = "2026-01-01T00:00:00Z"


class _Validation:
    def __init__(self, exists=True, slug="my_fan", missing_files=(), errors=()):
        self.exists = exists
        self.slug = slug
        self.missing_files = list(missing_files)
        self.errors = list(errors)


ROADMAP = {
    "title": "Self-Watering Planter",
    "total_sessions": 5,
    "session_length_minutes": 45,
    "duration_summary": "one week",
    "days": [],
    "open_questions": [],
    "shopping_list": [],
}


@contextmanager
def _captured():
    """Run with stdout/stderr captured, returning both buffers."""
    out, err = _stdio.StringIO(), _stdio.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        yield out, err


# --------------------------------------------------------------------------
# pipeline.orchestrator -- the original authoring chain
# --------------------------------------------------------------------------

@contextmanager
def _stubbed_chain():
    """Stub every step and io call the chain makes, recording the order."""
    order = []

    def recorder(name, result):
        def fake(*args, **kwargs):
            order.append(name)
            return result
        return fake

    with ExitStack() as stack:
        stack.enter_context(_patched(io, "load_course", lambda cid: {"course_id": cid}))
        stack.enter_context(_patched(io, "load_persona", lambda pid: {"persona_id": pid}))
        for name, result in (
            ("analyze_course", {"analysis": 1}),
            ("adapt_content", {"adapted": 1}),
            ("plan_lessons", {"lesson_plan": 1}),
            ("build_slide_outline", {"slides": 1}),
            ("evaluate_curriculum", {"summary": "looks good"}),
        ):
            stack.enter_context(_patched(steps, name, recorder(name, result)))
        save = _Recorder(Path("output/drafts/c_p.json"))
        approve = _Recorder()
        stack.enter_context(_patched(io, "save_draft", save))
        stack.enter_context(_patched(io, "approve_draft", approve))
        yield order, save, approve


def test_the_authoring_chain_runs_its_steps_in_order():
    with _stubbed_chain() as (order, _, _):
        with _captured():
            orchestrator.run("arduino-digital-io", "middle-school-beginner", {}, {})
    assert order == [
        "analyze_course",
        "adapt_content",
        "plan_lessons",
        "build_slide_outline",
        "evaluate_curriculum",
    ], order


def test_the_chain_stops_at_the_human_review_gate():
    # A draft is saved; nothing is approved. Approval is a separate, human act.
    with _stubbed_chain() as (_, save, approve):
        with _captured():
            orchestrator.run("c", "p", {}, {})
    assert len(save.calls) == 1
    assert approve.calls == [], "the orchestrator must never approve its own draft"


def test_the_draft_is_named_for_the_course_and_persona_it_was_built_from():
    with _stubbed_chain() as (_, save, _):
        with _captured():
            orchestrator.run("arduino-digital-io", "middle-school-beginner", {}, {})
    (name, payload), _ = save.calls[0]
    assert name == "arduino-digital-io_middle-school-beginner"
    assert set(payload) == {"analysis", "lesson_plan", "slide_outline", "evaluation"}


def test_the_chain_reports_where_the_draft_landed():
    with _stubbed_chain():
        with _captured() as (out, _):
            orchestrator.run("c", "p", {}, {})
    printed = out.getvalue()
    assert "Draft ready for review" in printed
    assert "looks good" in printed


# --------------------------------------------------------------------------
# pipeline.roadmap
# --------------------------------------------------------------------------

def test_drafting_a_roadmap_saves_it_and_returns_both_halves():
    draft = _Recorder(ROADMAP)
    save = _Recorder(Path("output/roadmaps/x.md"))
    with ExitStack() as stack:
        stack.enter_context(_patched(steps, "draft_curriculum_roadmap", draft))
        stack.enter_context(_patched(io, "save_roadmap", save))
        result, path = roadmap.draft_roadmap("a self-watering plant")

    assert result == ROADMAP
    assert path == Path("output/roadmaps/x.md")
    (name, idea_text, saved_roadmap), _ = save.calls[0]
    assert idea_text == "a self-watering plant"
    assert saved_roadmap == ROADMAP
    assert name.endswith("_a-self-watering-plant"), name


def test_feasibility_notes_are_forwarded_to_the_roadmap_step():
    draft = _Recorder(ROADMAP)
    with ExitStack() as stack:
        stack.enter_context(_patched(steps, "draft_curriculum_roadmap", draft))
        stack.enter_context(_patched(io, "save_roadmap", _Recorder(Path("x.md"))))
        roadmap.draft_roadmap("an idea", feasibility_notes={"verdict": "feasible"})
    # Asserted on what reaches the step, not on how it is bound: draft_roadmap
    # now goes through pipeline.executor, which calls the step with keywords.
    args, kwargs = draft.calls[0]
    bound = {"idea_text": args[0] if args else kwargs.get("idea_text"), **kwargs}
    assert bound["idea_text"] == "an idea", bound
    assert bound["feasibility_notes"] == {"verdict": "feasible"}, bound


def test_the_roadmap_cli_prints_the_shape_of_what_it_drafted():
    with ExitStack() as stack:
        stack.enter_context(_patched(steps, "draft_curriculum_roadmap", _Recorder(ROADMAP)))
        stack.enter_context(_patched(io, "save_roadmap", _Recorder(Path("x.md"))))
        with _captured() as (out, _):
            roadmap.draft("an idea")
    printed = out.getvalue()
    assert "Self-Watering Planter" in printed
    assert "5 sessions x 45 min" in printed


# --------------------------------------------------------------------------
# orchestrator_v2 -- argparse wiring
# --------------------------------------------------------------------------

def test_every_documented_subcommand_is_registered():
    for argv in (
        ["create-project", "p", "--title", "T", "--product-line", "explorer"],
        ["validate-project", "p"],
        ["run-skill", "S1", "--project", "p"],
        ["seed-fixture", "S2", "--project", "p"],
        ["approve-run", "--project", "p", "S1-abcd"],
        ["reject-run", "--project", "p", "S1-abcd"],
        ["list-runs", "--project", "p"],
    ):
        called = _Recorder(0)
        with _patched(orchestrator_v2, f"cmd_{argv[0].replace('-', '_')}", called):
            with _captured():
                assert orchestrator_v2.main(argv) == 0, argv
        assert len(called.calls) == 1, argv


def test_a_subcommand_is_required():
    with _captured():
        try:
            orchestrator_v2.main([])
        except SystemExit as exc:
            assert exc.code != 0
            return
    raise AssertionError("expected argparse to reject a bare invocation")


def test_the_product_line_is_restricted_to_the_three_real_lines():
    with _captured():
        try:
            orchestrator_v2.main(
                ["create-project", "p", "--title", "T", "--product-line", "not-a-line"]
            )
        except SystemExit as exc:
            assert exc.code != 0
            return
    raise AssertionError("expected an invalid --product-line to be rejected")


def test_an_unsupported_provider_is_rejected():
    # A typo must fail in argparse rather than reaching v2's factory.
    with _captured():
        try:
            orchestrator_v2.main(["run-skill", "S1", "--project", "p", "--provider", "gemini"])
        except SystemExit as exc:
            assert exc.code != 0
            return
    raise AssertionError("expected an unsupported --provider to be rejected")


def test_every_provider_the_cli_offers_is_accepted():
    for provider in ("fake", "openai"):
        called = _Recorder(0)
        with _patched(orchestrator_v2, "cmd_run_skill", called):
            with _captured():
                orchestrator_v2.main(
                    ["run-skill", "S1", "--project", "p", "--provider", provider]
                )
        assert called.calls, f"--provider {provider} was not accepted"
        (args,), _ = called.calls[0]
        assert args.provider == provider


def test_the_cli_never_offers_a_provider_v2_cannot_build():
    """Guards the defect in ARCHITECTURE_FINDINGS 1.1: this CLI advertised
    `--provider anthropic` while v2's factory accepted only fake and openai,
    so every live bridge run died inside get_llm_client. The CLI must not
    offer a provider the engine will reject."""
    from curriculum_engine.application.errors import SkillRunError
    from curriculum_engine.infrastructure.llm import get_llm_client

    offered = {"fake", "openai"}
    for provider in offered:
        get_llm_client(provider, "any_project")  # must not raise

    # And the one that is still missing stays rejected, so if someone adds an
    # Anthropic client to v2 later this test tells them to widen the CLI too.
    try:
        get_llm_client("anthropic", "any_project")
    except SkillRunError:
        pass
    else:
        raise AssertionError(
            "v2 now builds an anthropic client -- add it to orchestrator_v2's "
            "--provider choices and to contracts.ARCHITECT_STAGE_INPUT"
        )


def test_run_skill_defaults_to_the_offline_provider():
    # So a first run can't quietly spend API credits.
    called = _Recorder(0)
    with _patched(orchestrator_v2, "cmd_run_skill", called):
        with _captured():
            orchestrator_v2.main(["run-skill", "S1", "--project", "p"])
    (args,), _ = called.calls[0]
    assert args.provider == "fake"


def test_seed_fixture_only_offers_the_stages_that_need_one():
    # S1 reads the project pack directly; only S2/S3 derive from an upstream run.
    with _captured():
        try:
            orchestrator_v2.main(["seed-fixture", "S1", "--project", "p"])
        except SystemExit as exc:
            assert exc.code != 0
            return
    raise AssertionError("expected seed-fixture to reject S1")


def test_approve_run_records_who_approved_it():
    called = _Recorder(0)
    with _patched(orchestrator_v2, "cmd_approve_run", called):
        with _captured():
            orchestrator_v2.main(["approve-run", "--project", "p", "S1-abcd"])
    (args,), _ = called.calls[0]
    assert args.run_id == "S1-abcd"
    assert args.by == "local-user"


# --------------------------------------------------------------------------
# orchestrator_v2 -- commands and their exit codes
# --------------------------------------------------------------------------

class _Args:
    def __init__(self, **kwargs):
        for key, value in kwargs.items():
            setattr(self, key, value)


def test_a_successful_run_skill_reports_the_run_and_exits_zero():
    with _patched(v2_bridge, "run_skill", _Recorder(_Record())):
        with _captured() as (out, _):
            code = orchestrator_v2.cmd_run_skill(
                _Args(stage="S1", project="my_fan", provider="fake", lesson=None)
            )
    assert code == 0
    assert "S1-abcd1234" in out.getvalue()
    assert "pending" in out.getvalue()


def test_a_failed_run_skill_exits_nonzero_and_explains_itself_on_stderr():
    def boom(**kwargs):
        raise v2_bridge.SkillRunError("No approved S1 run found")

    with _patched(v2_bridge, "run_skill", boom):
        with _captured() as (out, err):
            code = orchestrator_v2.cmd_run_skill(
                _Args(stage="S2", project="my_fan", provider="fake", lesson=None)
            )
    assert code == 1
    assert "No approved S1 run found" in err.getvalue()
    assert out.getvalue() == "", "errors belong on stderr"


def test_validate_project_exits_nonzero_when_the_project_is_missing():
    with _patched(v2_bridge, "validate_project", _Recorder(_Validation(exists=False))):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_validate_project(_Args(project="nope")) == 1
    assert "not found" in out.getvalue()


def test_validate_project_lists_what_is_missing_and_exits_nonzero():
    result = _Validation(missing_files=["s1.json"], errors=["bad product line"])
    with _patched(v2_bridge, "validate_project", _Recorder(result)):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_validate_project(_Args(project="my_fan")) == 1
    printed = out.getvalue()
    assert "s1.json" in printed
    assert "bad product line" in printed


def test_validate_project_says_ok_on_a_clean_pack():
    with _patched(v2_bridge, "validate_project", _Recorder(_Validation())):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_validate_project(_Args(project="my_fan")) == 0
    assert "OK" in out.getvalue()


def test_listing_runs_on_an_empty_project_is_not_an_error():
    with _patched(v2_bridge, "list_runs", _Recorder([])):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_list_runs(_Args(project="my_fan")) == 0
    assert "No runs found" in out.getvalue()


def test_listing_runs_shows_each_runs_stage_and_status():
    runs = [_Record("S1-a", "approved", "S1"), _Record("S3-b", "pending", "S3", "lesson1")]
    with _patched(v2_bridge, "list_runs", _Recorder(runs)):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_list_runs(_Args(project="my_fan")) == 0
    printed = out.getvalue()
    assert "S1-a" in printed and "approved" in printed
    assert "lesson=lesson1" in printed


def test_approving_and_rejecting_report_the_outcome():
    with _patched(v2_bridge, "approve_run", _Recorder(_Record(status="approved"))):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_approve_run(
                _Args(project="p", run_id="S1-abcd1234", by="me")
            ) == 0
    assert "Approved S1-abcd1234" in out.getvalue()

    with _patched(v2_bridge, "reject_run", _Recorder(_Record(status="rejected"))):
        with _captured() as (out, _):
            assert orchestrator_v2.cmd_reject_run(_Args(project="p", run_id="S1-abcd1234")) == 0
    assert "Rejected S1-abcd1234" in out.getvalue()


# --------------------------------------------------------------------------
# orchestrator_v2 -- seeding a v2 project from a saved roadmap
# --------------------------------------------------------------------------

@contextmanager
def _saved_roadmap(name="20260101T000000Z_plant", idea="a self-watering plant"):
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "roadmaps").mkdir()
        (root / "roadmaps" / f"{name}.json").write_text(
            json.dumps({"idea": idea, "roadmap": ROADMAP}), encoding="utf-8"
        )
        with _patched(io, "OUTPUT_DIR", root):
            yield name


def test_a_saved_roadmap_renders_to_markdown_for_v2s_intake():
    with _saved_roadmap() as name:
        rendered = orchestrator_v2._render_saved_roadmap(name)
    assert rendered.startswith("# Self-Watering Planter")
    assert "a self-watering plant" in rendered


def test_a_missing_roadmap_name_is_reported_rather_than_traced():
    with _saved_roadmap():
        with _captured() as (_, err):
            code = orchestrator_v2.cmd_create_project(
                _Args(
                    project_id="p", title=None, from_roadmap="no-such-roadmap",
                    product_line="explorer", pedagogy="stem_is_fun_default", domains=None,
                )
            )
    assert code == 1
    assert "roadmap not found" in err.getvalue()


def test_a_title_is_recovered_from_the_roadmap_when_none_is_given():
    create = _Recorder(Path("content/projects/p"))
    with _saved_roadmap() as name:
        with _patched(v2_bridge, "create_project", create):
            with _captured():
                code = orchestrator_v2.cmd_create_project(
                    _Args(
                        project_id="test_from_roadmap", title=None, from_roadmap=name,
                        product_line="explorer", pedagogy="stem_is_fun_default",
                        domains="arduino,electronics",
                    )
                )
    assert code == 0
    _, kwargs = create.calls[0]
    assert kwargs["title"] == "Self-Watering Planter", kwargs["title"]
    assert kwargs["from_intake"] is not None
    assert kwargs["from_intake"].read_text(encoding="utf-8").startswith("# Self-Watering Planter")
    kwargs["from_intake"].unlink(missing_ok=True)


def test_an_explicit_title_is_not_overridden_by_the_roadmap():
    create = _Recorder(Path("content/projects/p"))
    with _saved_roadmap() as name:
        with _patched(v2_bridge, "create_project", create):
            with _captured():
                orchestrator_v2.cmd_create_project(
                    _Args(
                        project_id="test_explicit_title", title="My Own Title",
                        from_roadmap=name, product_line="explorer",
                        pedagogy="stem_is_fun_default", domains=None,
                    )
                )
    _, kwargs = create.calls[0]
    assert kwargs["title"] == "My Own Title"
    kwargs["from_intake"].unlink(missing_ok=True)


def test_creating_a_project_with_no_title_and_no_roadmap_is_refused():
    with _captured() as (_, err):
        code = orchestrator_v2.cmd_create_project(
            _Args(
                project_id="p", title=None, from_roadmap=None, product_line="explorer",
                pedagogy="stem_is_fun_default", domains=None,
            )
        )
    assert code == 1
    assert "--title is required" in err.getvalue()


def test_domains_are_split_and_trimmed_into_a_list():
    create = _Recorder(Path("content/projects/p"))
    with _patched(v2_bridge, "create_project", create):
        with _captured():
            orchestrator_v2.cmd_create_project(
                _Args(
                    project_id="p", title="T", from_roadmap=None, product_line="explorer",
                    pedagogy="stem_is_fun_default", domains=" arduino , electronics ,, ",
                )
            )
    _, kwargs = create.calls[0]
    assert kwargs["domains"] == ["arduino", "electronics"], kwargs["domains"]


def test_no_domains_flag_means_an_empty_list_not_none():
    create = _Recorder(Path("content/projects/p"))
    with _patched(v2_bridge, "create_project", create):
        with _captured():
            orchestrator_v2.cmd_create_project(
                _Args(
                    project_id="p", title="T", from_roadmap=None, product_line="explorer",
                    pedagogy="stem_is_fun_default", domains=None,
                )
            )
    _, kwargs = create.calls[0]
    assert kwargs["domains"] == []


# --------------------------------------------------------------------------
# v2_bridge -- the seam into the other repo
# --------------------------------------------------------------------------

def test_the_bridge_points_at_a_sibling_checkout_by_default():
    assert v2_bridge.V2_ROOT.name == "curriculum_developer_tool_v2"


def test_the_bridge_exports_one_function_per_v2_stage_action():
    for name in ("create_project", "run_skill", "approve_run", "reject_run", "list_runs",
                 "validate_project", "seed_next_fixture"):
        assert name in v2_bridge.__all__, name
        assert callable(getattr(v2_bridge, name)), name


def test_the_bridge_never_auto_approves_a_run():
    # v2 keeps one human gate per stage; run_skill returning a pending record
    # and approve_run being a separate call is what preserves that.
    record = _Record(status="pending")
    with _patched(v2_bridge, "_run_skill", _Recorder(record)):
        result = v2_bridge.run_skill(stage_id="S1", project_slug="my_fan")
    assert result.status == "pending"


def test_seeding_a_fixture_for_a_stage_that_does_not_need_one_is_refused():
    for stage in ("S0", "S1", "Sp", "S4"):
        try:
            v2_bridge.seed_next_fixture(project_slug="my_fan", stage_id=stage)
        except v2_bridge.SkillRunError as exc:
            assert stage in str(exc), (stage, str(exc))
            continue
        raise AssertionError(f"expected seed_next_fixture to refuse {stage}")


def test_seeding_s3_without_a_lesson_is_refused_before_any_lookup():
    try:
        v2_bridge.seed_next_fixture(project_slug="my_fan", stage_id="S3")
    except v2_bridge.SkillRunError as exc:
        assert "lesson id" in str(exc)
        return
    raise AssertionError("expected S3 seeding to require a lesson id")


def test_seeding_s2_without_an_approved_upstream_run_is_refused():
    with _patched(v2_bridge, "_find_approved_run", _Recorder(None)):
        try:
            v2_bridge.seed_next_fixture(project_slug="my_fan", stage_id="S2")
        except v2_bridge.SkillRunError as exc:
            assert "approve S1 first" in str(exc)
            return
    raise AssertionError("expected S2 seeding to require an approved S1")


if __name__ == "__main__":
    tests = [v for k, v in list(globals().items()) if k.startswith("test_")]
    failures = []
    for test in tests:
        try:
            test()
        except Exception as exc:
            failures.append((test.__name__, exc))
            print(f"FAIL: {test.__name__}: {type(exc).__name__}: {exc}")
        else:
            print(f"PASS: {test.__name__}")

    print(f"\n{len(tests) - len(failures)}/{len(tests)} tests passed.")
    if failures:
        print(f"{len(failures)} failed: " + ", ".join(name for name, _ in failures))
        sys.exit(1)
