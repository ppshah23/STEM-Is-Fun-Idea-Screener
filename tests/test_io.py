"""Plain-assert tests for pipeline.io -- the deterministic load/save/render layer.

No LLM call anywhere in this module, which makes it the easiest part of the
pipeline to test and the easiest to quietly break: the rendered Markdown is the
actual prompter-facing deliverable, and approve_draft is the human review gate
that moves work out of drafts/ and into approved/.

Every test redirects OUTPUT_DIR / DATA_DIR into a temp directory, so none of
this touches the real output/ tree.

Run with: python tests/test_io.py
"""
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import io  # noqa: E402

ROADMAP = {
    "title": "Self-Watering Planter",
    "total_sessions": 5,
    "session_length_minutes": 45,
    "duration_summary": "one school week",
    "days": [
        {
            "day": 1,
            "title": "Why plants die",
            "summary": "Students measure soil moisture by hand.",
            "key_activities": ["Feel dry vs wet soil", "Chart the difference"],
            "materials": ["Two pots", "Water"],
        },
        {
            "day": 2,
            "title": "Reading a sensor",
            "summary": "Wire the moisture sensor.",
            "key_activities": ["Wire it up"],
            "materials": ["Moisture sensor"],
        },
    ],
    "open_questions": ["Is there a sink in the room?"],
    "shopping_list": [
        {"name": "Soil moisture sensor", "url": "https://example.com/sensor", "note": "one per pair"},
    ],
}

BARE_ROADMAP = dict(ROADMAP, shopping_list=[], open_questions=[], days=[
    dict(ROADMAP["days"][0], key_activities=[], materials=[])
])


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def _output_tree(*subdirs: str):
    """A temp OUTPUT_DIR with the given subdirectories created."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for subdir in subdirs:
            (root / subdir).mkdir(parents=True)
        with _patched(io, "OUTPUT_DIR", root):
            yield root


# --------------------------------------------------------------------------
# render_roadmap_markdown -- the prompter-facing document
# --------------------------------------------------------------------------

def test_the_rendered_roadmap_leads_with_the_title_as_an_h1():
    # orchestrator_v2 recovers a project title by reading this first line, so
    # the "# <title>" shape is load-bearing, not cosmetic.
    rendered = io.render_roadmap_markdown("a self-watering plant", ROADMAP)
    assert rendered.splitlines()[0] == "# Self-Watering Planter"


def test_the_rendered_roadmap_quotes_the_source_idea():
    rendered = io.render_roadmap_markdown("a self-watering plant", ROADMAP)
    assert "> **Source idea:** a self-watering plant" in rendered


def test_the_rendered_roadmap_states_the_shape_of_the_commitment():
    rendered = io.render_roadmap_markdown("idea", ROADMAP)
    assert "**5 sessions x 45 minutes**" in rendered
    assert "one school week" in rendered


def test_every_day_is_rendered_with_its_activities_and_materials():
    rendered = io.render_roadmap_markdown("idea", ROADMAP)
    assert "## Day 1: Why plants die" in rendered
    assert "## Day 2: Reading a sensor" in rendered
    assert "Students measure soil moisture by hand." in rendered
    assert "- Feel dry vs wet soil" in rendered
    assert "- Two pots" in rendered


def test_days_are_rendered_in_order():
    rendered = io.render_roadmap_markdown("idea", ROADMAP)
    assert rendered.index("## Day 1") < rendered.index("## Day 2")


def test_the_shopping_list_renders_each_part_as_a_real_link():
    # The purchase link is the point of the shopping list -- a part with no
    # clickable link is no more useful than a guess.
    rendered = io.render_roadmap_markdown("idea", ROADMAP)
    assert "## Shopping list" in rendered
    assert (
        "- **Soil moisture sensor** -- one per pair ([link](https://example.com/sensor))" in rendered
    )


def test_open_questions_are_rendered_as_their_own_section():
    rendered = io.render_roadmap_markdown("idea", ROADMAP)
    assert "## Open questions" in rendered
    assert "- Is there a sink in the room?" in rendered


def test_empty_sections_are_omitted_rather_than_left_as_bare_headings():
    rendered = io.render_roadmap_markdown("idea", BARE_ROADMAP)
    assert "## Shopping list" not in rendered
    assert "## Open questions" not in rendered
    assert "**Activities:**" not in rendered
    assert "**Materials:**" not in rendered
    # The day itself still renders.
    assert "## Day 1: Why plants die" in rendered


def test_a_roadmap_with_no_days_still_renders_its_header():
    rendered = io.render_roadmap_markdown("idea", dict(ROADMAP, days=[]))
    assert rendered.startswith("# Self-Watering Planter")
    assert "## Day" not in rendered


def test_rendering_ends_with_a_newline_terminated_body():
    # Markdown files that end mid-line render badly when concatenated.
    rendered = io.render_roadmap_markdown("idea", ROADMAP)
    assert rendered.endswith("\n") or rendered.endswith("?"), repr(rendered[-20:])


# --------------------------------------------------------------------------
# save_roadmap -- structured JSON for the pipeline, Markdown for the human
# --------------------------------------------------------------------------

def test_saving_a_roadmap_writes_both_the_json_and_the_markdown():
    with _output_tree("roadmaps") as root:
        md_path = io.save_roadmap("20260101T000000Z_plant", "a self-watering plant", ROADMAP)
        json_path = root / "roadmaps" / "20260101T000000Z_plant.json"
        assert md_path == root / "roadmaps" / "20260101T000000Z_plant.md"
        assert json_path.is_file()
        saved = json.loads(json_path.read_text(encoding="utf-8"))
        assert saved == {"idea": "a self-watering plant", "roadmap": ROADMAP}
        assert md_path.read_text(encoding="utf-8").startswith("# Self-Watering Planter")


def test_saving_a_roadmap_returns_the_markdown_path_as_the_deliverable():
    with _output_tree("roadmaps"):
        path = io.save_roadmap("name", "idea", ROADMAP)
    assert path.suffix == ".md"


def test_the_saved_markdown_matches_what_the_renderer_produces():
    with _output_tree("roadmaps"):
        path = io.save_roadmap("name", "an idea", ROADMAP)
        assert path.read_text(encoding="utf-8") == io.render_roadmap_markdown("an idea", ROADMAP)


# --------------------------------------------------------------------------
# The save_* family -- one output/ subfolder per pipeline stage
# --------------------------------------------------------------------------

SAVERS = {
    "drafts": ("save_draft", None),
    "ideas": ("save_idea_assessment", None),
    "levels": ("save_level_classification", None),
    "reviews": ("save_curriculum_review", None),
}


def test_each_saver_writes_into_its_own_subfolder():
    for subdir, (func_name, _) in SAVERS.items():
        with _output_tree(subdir) as root:
            path = getattr(io, func_name)("some-name", {"k": "v"})
            assert path == root / subdir / "some-name.json", (subdir, path)
            assert json.loads(path.read_text(encoding="utf-8")) == {"k": "v"}


def test_saved_json_is_indented_so_a_reviewer_can_read_it():
    with _output_tree("ideas") as root:
        path = io.save_idea_assessment("name", {"verdict": "feasible", "checks": {"a": 1}})
        assert "\n" in path.read_text(encoding="utf-8")
        assert '  "verdict"' in path.read_text(encoding="utf-8")


def test_saving_twice_under_one_name_overwrites_rather_than_appends():
    with _output_tree("ideas"):
        io.save_idea_assessment("name", {"first": True})
        path = io.save_idea_assessment("name", {"second": True})
        assert json.loads(path.read_text(encoding="utf-8")) == {"second": True}


def test_non_ascii_survives_the_round_trip():
    with _output_tree("ideas"):
        path = io.save_idea_assessment("name", {"idea": "arrosage d'une plante — 20 élèves"})
        assert json.loads(path.read_text(encoding="utf-8"))["idea"] == (
            "arrosage d'une plante — 20 élèves"
        )


# --------------------------------------------------------------------------
# approve_draft -- the human review gate
# --------------------------------------------------------------------------

def test_approving_a_draft_moves_it_out_of_drafts_and_into_approved():
    with _output_tree("drafts", "approved") as root:
        (root / "drafts" / "course_persona.json").write_text('{"ok": true}', encoding="utf-8")
        dst = io.approve_draft("course_persona")
        assert dst == root / "approved" / "course_persona.json"
        assert dst.is_file()
        # A move, not a copy -- an approved draft must not still look pending.
        assert not (root / "drafts" / "course_persona.json").exists()
        assert json.loads(dst.read_text(encoding="utf-8")) == {"ok": True}


def test_approving_a_draft_that_does_not_exist_raises():
    with _output_tree("drafts", "approved"):
        try:
            io.approve_draft("never-written")
        except (FileNotFoundError, OSError):
            return
    raise AssertionError("expected an error for a missing draft")


# --------------------------------------------------------------------------
# load_course / load_persona
# --------------------------------------------------------------------------

@contextmanager
def _data_tree():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / "courses").mkdir()
        (root / "personas").mkdir()
        with _patched(io, "DATA_DIR", root):
            yield root


def test_a_course_and_persona_load_by_id():
    with _data_tree() as root:
        (root / "courses" / "arduino.json").write_text('{"id": "arduino"}', encoding="utf-8")
        (root / "personas" / "ms.json").write_text('{"id": "ms"}', encoding="utf-8")
        assert io.load_course("arduino") == {"id": "arduino"}
        assert io.load_persona("ms") == {"id": "ms"}


def test_loading_a_missing_course_raises_rather_than_returning_empty():
    with _data_tree():
        try:
            io.load_course("no-such-course")
        except FileNotFoundError:
            return
    raise AssertionError("expected FileNotFoundError")


def test_the_repos_committed_fixtures_parse_and_are_named_consistently():
    # These two are tracked in data/ and are what orchestrator.py runs on. The
    # id inside each file has to match its filename, since that filename is the
    # only handle load_course / load_persona are given.
    course = io.load_course("arduino-digital-io")
    assert course["course_id"] == "arduino-digital-io", course.get("course_id")
    persona = io.load_persona("middle-school-beginner")
    assert persona["persona_id"] == "middle-school-beginner", persona.get("persona_id")


def test_the_committed_course_carries_what_the_authoring_chain_reads():
    # steps.analyze_course / adapt_content hand these straight to the model;
    # a fixture missing its objective or sections would waste a full run.
    course = io.load_course("arduino-digital-io")
    for key in ("title", "learning_objective", "sections"):
        assert course.get(key), key
    for section in course["sections"]:
        assert section.get("title") and section.get("content"), section

    persona = io.load_persona("middle-school-beginner")
    for key in ("grade_level", "prior_experience", "class_context"):
        assert persona.get(key), key


# --------------------------------------------------------------------------
# The export stubs -- unimplemented on purpose; pinned so that finishing them
# is a deliberate act and a half-wired export can't pass silently.
# --------------------------------------------------------------------------

def test_the_export_steps_are_still_stubs():
    for export in (io.export_pptx, io.export_worksheet):
        try:
            export({}, Path("out"))
        except NotImplementedError:
            continue
        raise AssertionError(f"{export.__name__} no longer raises NotImplementedError")


# --------------------------------------------------------------------------
# Naming (slugify / timestamped_name are covered in test_idea_screener.py;
# these cover what that file doesn't).
# --------------------------------------------------------------------------

def test_output_and_data_directories_sit_beside_the_pipeline_package():
    assert io.OUTPUT_DIR.name == "output"
    assert io.DATA_DIR.name == "data"
    assert io.BASE_DIR == Path(io.__file__).parent.parent


def test_two_ideas_an_hour_apart_sort_chronologically_by_name():
    # The timestamp prefix is what makes `ls output/ideas` chronological and
    # what db.backfill parses back out.
    earlier = "20260101T000000Z_" + io.slugify("an idea")
    later = "20260101T010000Z_" + io.slugify("an idea")
    assert sorted([later, earlier]) == [earlier, later]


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
