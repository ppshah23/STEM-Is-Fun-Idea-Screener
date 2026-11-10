"""Plain-assert tests for pipeline.workspace, the writable Architect root.

The whole point of this module is a boundary: v2's checkout is an input and
must stay byte-identical, while everything the engine writes lands inside this
repo. So the tests that matter are the ones about direction -- that a build
reads the source and never writes it, that an existing project pack is not
quietly replaced by the source's older copy, and that activation actually
moves the root the bridge will use.

Both roots are temporary here, so these tests read nothing from and write
nothing to the real curriculum_developer_tool_v2.

Run with: python tests/test_workspace.py
"""
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import v2_bridge, workspace  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def _env(name, value):
    original = os.environ.get(name)
    if value is None:
        os.environ.pop(name, None)
    else:
        os.environ[name] = value
    try:
        yield
    finally:
        if original is None:
            os.environ.pop(name, None)
        else:
            os.environ[name] = original


@contextmanager
def _roots(projects=("night_light",), lessons=2):
    """A throwaway source checkout and an empty place to build a workspace."""
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        source = base / "curriculum_developer_tool_v2"

        skill_dir = source / "content" / "skills" / "S3"
        skill_dir.mkdir(parents=True)
        (skill_dir / "skill.yaml").write_text(
            'id: S3\nversion: "0.1.0"\nscope: lesson\napproval_gate: hard\n', encoding="utf-8"
        )
        guidance = source / "content" / "product_lines"
        guidance.mkdir(parents=True)
        (guidance / "explorer.md").write_text("# Explorer\n", encoding="utf-8")
        schemas = source / "platform" / "schemas"
        schemas.mkdir(parents=True)
        (schemas / "S1_domain_plan.schema.json").write_text("{}", encoding="utf-8")

        for project in projects:
            pack = source / "content" / "projects" / project
            pack.mkdir(parents=True)
            (pack / "project.yaml").write_text(
                f"id: {project}\n" + "lesson_ids:\n" + "".join(f"- lesson{n + 1}\n" for n in range(lessons)),
                encoding="utf-8",
            )
            runs = source / "runs" / project
            runs.mkdir(parents=True)
            (runs / "S2-aaaa.json").write_text('{"stage_id": "S2"}', encoding="utf-8")

        with _patched(workspace, "source_root", lambda: source):
            yield source, base / "ws"


def _snapshot(root):
    return {
        str(p.relative_to(root)): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


# --- what comes over ------------------------------------------------------


def test_build_copies_the_guidance_the_engine_reads():
    with _roots() as (_source, target):
        path, _, _ = workspace.build(target=target)
        assert (path / "content" / "skills" / "S3" / "skill.yaml").is_file()
        assert (path / "content" / "product_lines" / "explorer.md").is_file()
        assert (path / "platform" / "schemas" / "S1_domain_plan.schema.json").is_file()


def test_build_leaves_a_marker_so_workspace_root_stops_walking():
    # v2's fixture seeding chdirs into the root and rediscovers it by looking
    # for pyproject.toml beside content/. Without the marker it would walk up
    # past the workspace and find this repo, or nothing at all.
    with _roots() as (_source, target):
        path, _, _ = workspace.build(target=target)
        assert (path / "pyproject.toml").is_file()
        assert (path / "content").is_dir()


def test_no_project_comes_over_unless_it_is_asked_for():
    with _roots() as (_source, target):
        path, copied, kept = workspace.build(target=target)
        assert copied == [], copied
        assert kept == [], kept
        assert workspace.projects(path) == [], workspace.projects(path)


def test_a_requested_project_brings_its_run_history():
    # An approved upstream run is what fixture seeding derives the next stage
    # from, so a project that arrives without its runs looks unstarted.
    with _roots() as (_source, target):
        path, copied, _ = workspace.build(["night_light"], target=target)
        assert copied == ["night_light"], copied
        assert (path / "content" / "projects" / "night_light" / "project.yaml").is_file()
        assert (path / "runs" / "night_light" / "S2-aaaa.json").is_file()


def test_an_unknown_project_names_the_ones_that_exist():
    with _roots() as (_source, target):
        try:
            workspace.build(["no_such_project"], target=target)
        except FileNotFoundError as exc:
            assert "night_light" in str(exc), str(exc)
        else:
            raise AssertionError("expected FileNotFoundError for an unknown project")


# --- which way the copying goes ------------------------------------------


def test_building_never_writes_to_the_source_checkout():
    with _roots() as (source, target):
        before = _snapshot(source)
        workspace.build(["night_light"], target=target)
        workspace.build(["night_light"], target=target, refresh=True)
        assert _snapshot(source) == before


def test_work_done_in_the_workspace_survives_a_rebuild():
    with _roots() as (_source, target):
        path, _, _ = workspace.build(["night_light"], target=target)
        advanced = path / "runs" / "night_light" / "S3-bbbb.json"
        advanced.write_text('{"stage_id": "S3"}', encoding="utf-8")

        _, copied, kept = workspace.build(["night_light"], target=target)
        assert kept == ["night_light"], kept
        assert copied == [], copied
        assert advanced.is_file(), "a plain rebuild threw away the advanced run"


def test_refresh_is_what_discards_it():
    with _roots() as (_source, target):
        path, _, _ = workspace.build(["night_light"], target=target)
        advanced = path / "runs" / "night_light" / "S3-bbbb.json"
        advanced.write_text('{"stage_id": "S3"}', encoding="utf-8")

        _, copied, kept = workspace.build(["night_light"], target=target, refresh=True)
        assert copied == ["night_light"], copied
        assert kept == [], kept
        assert not advanced.exists(), "refresh kept a run the source checkout does not have"


def test_the_workspace_refuses_to_be_the_source():
    with _roots() as (source, _target):
        try:
            workspace.build(target=source)
        except ValueError as exc:
            assert "source" in str(exc).lower(), str(exc)
        else:
            raise AssertionError("expected a refusal to build on top of the source checkout")


# --- switching the bridge over -------------------------------------------


def test_activate_moves_the_root_the_bridge_already_froze():
    # v2_bridge.V2_ROOT is read from the environment once, at import. A flag
    # parsed after that cannot change it by setting the variable alone, which
    # is why activate() rebinds the attribute too.
    with _roots() as (_source, target):
        path, _, _ = workspace.build(["night_light"], target=target)
        original = v2_bridge.V2_ROOT
        with _env("CURRICULUM_V2_ROOT", None):
            try:
                returned = workspace.activate(path)
                assert returned == path.resolve(), returned
                assert v2_bridge.V2_ROOT == path.resolve(), v2_bridge.V2_ROOT
                assert os.environ["CURRICULUM_V2_ROOT"] == str(path.resolve())
            finally:
                v2_bridge.V2_ROOT = original


def test_activating_a_workspace_that_was_never_built_says_how_to_build_it():
    with _roots() as (_source, target):
        try:
            workspace.activate(target)
        except FileNotFoundError as exc:
            assert "pipeline.workspace init" in str(exc), str(exc)
        else:
            raise AssertionError("expected FileNotFoundError for a missing workspace")


def test_status_reports_both_roots_apart():
    with _roots() as (source, target):
        workspace.build(["night_light"], target=target)
        state = workspace.status(target)
        assert state["source"] == str(source), state["source"]
        assert state["workspace"] == str(target.resolve()), state["workspace"]
        assert state["source_projects"] == ["night_light"], state["source_projects"]
        assert state["workspace_projects"] == ["night_light"], state["workspace_projects"]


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
