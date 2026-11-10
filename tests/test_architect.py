"""Plain-assert tests for pipeline.architect, the advance-a-project service.

Three things here are worth protecting, because all three are the sort of
thing a well-meaning refactor removes without noticing:

  - a run comes back *pending*. v2 gates every stage on a human reading the
    output, and the moment advance() approves its own run that gate is gone
    from the only place it is enforced.
  - the stage comes from the run history, not from the caller. A half-done S3
    goes back to S3 for the next lesson, and a UI that could name the stage
    could disagree with the engine about where the project is.
  - S4 is refused up front, with the reason, instead of failing somewhere
    inside v2.

The bridge is stubbed throughout, so nothing here runs the engine, writes a
run record, or reads curriculum_developer_tool_v2.

Run with: python tests/test_architect.py
"""
import os
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import architect, workspace  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


class _StubError(RuntimeError):
    pass


class _Record:
    """Stands in for a v2 SkillRunRecord."""

    def __init__(self, stage_id, status="pending", lesson_id=None, run_id="S3-stub"):
        self.id = run_id
        self.project_slug = "demo"
        self.stage_id = stage_id
        self.stage_version = "0.1.0"
        self.status = status
        self.lesson_id = lesson_id
        self.created_at = "2026-01-01T00:00:00+00:00"
        self.approved_at = None
        self.approved_by = None
        self.validation_report = {"valid": True, "errors": []}
        self.rendered_markdown = "# output"


class _StubBridge:
    """Records what the service asked the engine to do."""

    SkillRunError = _StubError

    def __init__(self, fail=None):
        self.seeded = []
        self.ran = []
        self.approved = []
        self.fail = fail

    def seed_next_fixture(self, *, project_slug, stage_id, lesson_id=None):
        self.seeded.append((project_slug, stage_id, lesson_id))
        return Path("fixture.json")

    def run_skill(self, *, stage_id, project_slug, provider="fake", lesson_id=None):
        if self.fail:
            raise _StubError(self.fail)
        self.ran.append((stage_id, project_slug, provider, lesson_id))
        return _Record(stage_id, lesson_id=lesson_id)

    def approve_run(self, *, project_slug, run_id, approved_by="app-user"):
        self.approved.append((project_slug, run_id, approved_by))
        record = _Record("S3", status="approved", run_id=run_id)
        record.approved_by = approved_by
        return record


def _where(stage="S3", lesson="lesson4", gate="hard", blocked=None):
    return {
        "id": "demo",
        "next_stage": stage,
        "next_lesson": lesson,
        "next_gate": gate,
        "blocked": blocked,
    }


@contextmanager
def _service(bridge=None, where=None):
    bridge = bridge or _StubBridge()
    with _patched(architect, "_writable", lambda: bridge):
        with _patched(architect, "position", lambda project: where or _where()):
            yield bridge


# --- the gate stays a human gate -----------------------------------------


def test_advance_leaves_the_run_pending():
    with _service() as bridge:
        run = architect.advance("demo")
    assert run["status"] == "pending", run["status"]
    assert bridge.approved == [], "advance() approved its own run"


def test_advance_reports_the_gate_it_stopped_at():
    with _service():
        run = architect.advance("demo")
    assert run["gate"] == "hard", run["gate"]


def test_approve_is_a_separate_call():
    bridge = _StubBridge()
    with _patched(architect, "_writable", lambda: bridge):
        run = architect.approve("demo", "S3-stub")
    assert run["status"] == "approved", run["status"]
    assert bridge.approved == [("demo", "S3-stub", "app-user")], bridge.approved


# --- the stage comes from the history ------------------------------------


def test_advance_runs_the_stage_the_history_points_at():
    with _service(where=_where(stage="S3", lesson="lesson4")) as bridge:
        architect.advance("demo")
    assert bridge.ran == [("S3", "demo", "fake", "lesson4")], bridge.ran


def test_a_lesson_scoped_stage_carries_its_lesson_into_the_fixture():
    with _service(where=_where(stage="S3", lesson="lesson4")) as bridge:
        architect.advance("demo")
    assert bridge.seeded == [("demo", "S3", "lesson4")], bridge.seeded


def test_only_the_stages_that_need_a_fixture_get_one():
    # S0 and S1 are seeded by create-project; seeding them again would
    # overwrite intake with a derivation of itself.
    with _service(where=_where(stage="S1", lesson="")) as bridge:
        architect.advance("demo")
    assert bridge.seeded == [], bridge.seeded
    assert bridge.ran == [("S1", "demo", "fake", None)], bridge.ran


def test_a_finished_project_is_refused_rather_than_run():
    with _service(where=_where(stage="", lesson="")) as bridge:
        try:
            architect.advance("demo")
        except architect.ArchitectError as exc:
            assert "approved" in str(exc), str(exc)
        else:
            raise AssertionError("expected a refusal for a project with nothing queued")
    assert bridge.ran == [], bridge.ran


# --- failures that are the person's to act on ----------------------------


def test_s4_is_refused_up_front_with_the_reason():
    blocked = architect.UNRUNNABLE["S4"]
    with _service(where=_where(stage="S4", lesson="lesson1", blocked=blocked)) as bridge:
        try:
            architect.advance("demo")
        except architect.ArchitectError as exc:
            assert "S4" in str(exc), str(exc)
            assert "curriculum_developer_tool_v2" in str(exc), str(exc)
        else:
            raise AssertionError("expected S4 to be refused")
    assert bridge.ran == [], "S4 reached the engine"


def test_an_engine_failure_arrives_as_something_readable():
    bridge = _StubBridge(fail="Missing fixture s3_lesson_content_lesson9.json")
    with _service(bridge=bridge):
        try:
            architect.advance("demo")
        except architect.ArchitectError as exc:
            assert "Missing fixture" in str(exc), str(exc)
        else:
            raise AssertionError("expected the engine error to surface")


def test_without_a_workspace_the_error_says_how_to_build_one():
    def _no_workspace(*_args, **_kwargs):
        raise FileNotFoundError(
            "No workspace at /x. Build one with `python -m pipeline.workspace init`."
        )

    with _patched(workspace, "activate", _no_workspace):
        try:
            architect.advance("demo")
        except architect.ArchitectError as exc:
            assert "pipeline.workspace init" in str(exc), str(exc)
        else:
            raise AssertionError("expected a refusal with no workspace built")


def test_use_workspace_answers_instead_of_raising():
    def _no_workspace(*_args, **_kwargs):
        raise FileNotFoundError("nope")

    with _patched(workspace, "activate", _no_workspace):
        assert architect.use_workspace() is False

    with _patched(workspace, "activate", lambda *a, **k: Path(".")):
        assert architect.use_workspace() is True


# --- the two roots stay apart --------------------------------------------


def test_overview_keeps_adoptable_out_of_the_workable_list():
    state = {
        "workspace": "/ws",
        "exists": True,
        "source": "/src",
        "workspace_projects": ["night_light"],
        "source_projects": ["night_light", "my_fan"],
    }
    with _patched(workspace, "status", lambda *a, **k: state):
        out = architect.overview()
    assert out["projects"] == ["night_light"], out["projects"]
    assert out["adoptable"] == ["my_fan"], out["adoptable"]
    assert out["source"] == "/src", out["source"]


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
