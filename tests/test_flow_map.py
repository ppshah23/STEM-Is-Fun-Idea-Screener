"""Plain-assert tests for pipeline.flow_map, the per-project flow diagram.

What matters here is the position logic, not the drawing: the map's whole
claim is "this is where the project is and this is what runs next", so a wrong
next-step is a wrong diagram shown to a room of people. The lesson-scoped
stages are where it can go wrong quietly -- S3 is finished for one lesson and
unstarted for five, and the next step is S3 again, not S4.

The v2 checkout is stubbed with a temporary one, so these tests read nothing
from and write nothing to curriculum_developer_tool_v2.

Run with: python tests/test_flow_map.py
"""
import os
import sys
import tempfile
import xml.dom.minidom
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import flow_map, v2_bridge  # noqa: E402


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


class _Record:
    """Stands in for a v2 SkillRunRecord."""

    def __init__(self, stage_id, status="approved", lesson_id=None):
        self.stage_id = stage_id
        self.status = status
        self.lesson_id = lesson_id


GATES = {
    "Sp": ("soft", "instructor"),
    "S0": ("soft", "course"),
    "S1": ("hard", "course"),
    "S2": ("hard", "course"),
    "S3": ("hard", "lesson"),
    "S4": ("soft", "lesson"),
}


@contextmanager
def _fake_v2(project="demo", lessons=("lesson1", "lesson2", "lesson3"), seed_s0=True):
    """A throwaway v2 checkout with the skill definitions and one project."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for stage_id, (gate, scope) in GATES.items():
            skill_dir = root / "content" / "skills" / stage_id
            skill_dir.mkdir(parents=True)
            (skill_dir / "skill.yaml").write_text(
                f'id: {stage_id}\nversion: "0.1.0"\nscope: {scope}\napproval_gate: {gate}\n',
                encoding="utf-8",
            )

        project_dir = root / "content" / "projects" / project
        (project_dir / "fixtures").mkdir(parents=True)
        lesson_block = "".join(f"- {lesson}\n" for lesson in lessons)
        (project_dir / "project.yaml").write_text(
            f"id: {project}\ntitle: Demo Project\nlesson_ids:\n{lesson_block}",
            encoding="utf-8",
        )
        if seed_s0:
            (project_dir / "fixtures" / "s0_intake.json").write_text("{}", encoding="utf-8")

        with _patched(v2_bridge, "V2_ROOT", root):
            yield root


def _flow(runs, **kwargs):
    with _fake_v2(**kwargs):
        with _patched(v2_bridge, "list_runs", lambda slug: list(runs)):
            return flow_map.build_flow("demo", flow_map._stage_meta())


# --- where the project is -------------------------------------------------


def test_s0_is_done_when_its_fixture_was_seeded():
    flow = _flow([])
    stage = flow.stages[0]
    assert stage.id == "S0", stage.id
    assert stage.state == flow_map.DONE, stage.state
    assert stage.headline == "seeded at intake", stage.headline


def test_s0_is_not_done_without_the_fixture():
    flow = _flow([], seed_s0=False)
    assert flow.stages[0].state == flow_map.TODO
    assert flow.next_stage == "S0", flow.next_stage


def test_pending_run_is_not_counted_as_approved():
    flow = _flow([_Record("S1", status="pending")])
    s1 = next(s for s in flow.stages if s.id == "S1")
    assert s1.state == flow_map.PARTIAL, s1.state
    assert s1.headline == "awaiting approval", s1.headline
    assert flow.next_stage == "S1", flow.next_stage


def test_lesson_stage_reports_a_count_against_the_manifest():
    flow = _flow([_Record("S1"), _Record("S2"), _Record("S3", lesson_id="lesson1")])
    s3 = next(s for s in flow.stages if s.id == "S3")
    assert s3.state == flow_map.PARTIAL, s3.state
    assert s3.headline == "1 of 3 lessons", s3.headline


# --- what runs next -------------------------------------------------------


def test_next_step_is_the_same_stage_for_the_next_lesson():
    """A half-done S3 goes back to S3, not on to S4."""
    flow = _flow([_Record("S1"), _Record("S2"), _Record("S3", lesson_id="lesson1")])
    assert flow.next_stage == "S3", flow.next_stage
    assert flow.next_lesson == "lesson2", flow.next_lesson
    assert flow.next_gate == "hard", flow.next_gate


def test_next_lesson_skips_whatever_is_already_approved():
    """Lessons are not necessarily approved in manifest order."""
    flow = _flow(
        [
            _Record("S1"),
            _Record("S2"),
            _Record("S3", lesson_id="lesson1"),
            _Record("S3", lesson_id="lesson2"),
        ]
    )
    assert flow.next_lesson == "lesson3", flow.next_lesson


def test_a_finished_project_has_nothing_queued():
    runs = [_Record("S1"), _Record("S2")]
    for lesson in ("lesson1", "lesson2", "lesson3"):
        runs.append(_Record("S3", lesson_id=lesson))
        runs.append(_Record("S4", lesson_id=lesson))
    flow = _flow(runs)
    assert flow.next_stage == "", flow.next_stage
    assert all(s.state == flow_map.DONE for s in flow.stages), flow.stages
    assert not any(s.active for s in flow.stages)


def test_exactly_one_stage_is_marked_active():
    flow = _flow([_Record("S1")])
    active = [s.id for s in flow.stages if s.active]
    assert active == ["S2"], active


# --- the drawing ----------------------------------------------------------


def test_guard_notes_come_from_the_chain_config():
    steps = flow_map.load_chain("classify-screen-roadmap")
    notes = {step["skill"]: flow_map._guard_note(step) for step in steps}
    assert notes["idea.level_classification"] == "always runs", notes
    assert notes["idea.feasibility"] == "skipped if level_3", notes
    assert notes["curriculum.roadmap"] == "skipped if not_feasible", notes


def test_svg_is_well_formed_and_names_the_next_step():
    steps = flow_map.load_chain("screen-then-roadmap")
    with _fake_v2():
        meta = flow_map._stage_meta()
        with _patched(v2_bridge, "list_runs", lambda slug: [_Record("S1")]):
            flow = flow_map.build_flow("demo", meta)
        svg = flow_map.render_svg(flow, steps, meta)

    xml.dom.minidom.parseString(svg)  # raises if malformed
    assert "NEXT UP" in svg
    assert "Next up: S2" in svg
    assert "stops for your approval" in svg, "a hard gate has to say that it stops"


def test_every_stage_label_reaches_the_svg():
    steps = flow_map.load_chain("screen-then-roadmap")
    with _fake_v2():
        meta = flow_map._stage_meta()
        with _patched(v2_bridge, "list_runs", lambda slug: []):
            flow = flow_map.build_flow("demo", meta)
        svg = flow_map.render_svg(flow, steps, meta)

    for stage_id, label in flow_map.STAGE_LABELS.items():
        assert f">{stage_id}<" in svg, stage_id
        assert label in svg, label


def test_the_five_questions_are_read_from_the_questionnaire():
    """The diagram must not keep its own copy of the intake questions."""
    from pipeline import questionnaire

    steps = flow_map.load_chain("screen-then-roadmap")
    with _fake_v2():
        meta = flow_map._stage_meta()
        with _patched(v2_bridge, "list_runs", lambda slug: []):
            flow = flow_map.build_flow("demo", meta)
        svg = flow_map.render_svg(flow, steps, meta)

    assert len(questionnaire.QUESTIONS) == 5, "the band is drawn for five cards"
    for question in questionnaire.QUESTIONS:
        assert question["id"].replace("_", " ") in svg, question["id"]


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
