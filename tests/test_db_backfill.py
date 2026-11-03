"""Plain-assert tests for db.backfill -- the Postgres mirror of output/.

output/ is the source of truth; this module resyncs the database to whatever
is on disk and is documented as safe to re-run. Two things make that claim
true, and both are testable without a database: the SQL is an upsert keyed on
the output filename stem, and the created_at column is parsed back out of that
stem rather than invented.

No connection is opened. A recording fake stands in for the psycopg2 cursor,
so these assert on the SQL and parameters the module builds, and OUTPUT_DIR is
redirected to a temp tree.

Run with: python tests/test_db_backfill.py
"""
import json
import os
import sys
import tempfile
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

import psycopg2.extras  # noqa: E402

from db import backfill  # noqa: E402


class _FakeCursor:
    """Records execute() calls instead of talking to Postgres."""

    def __init__(self):
        self.executed = []

    def execute(self, sql, params=None):
        self.executed.append((" ".join(sql.split()), params))

    @property
    def one(self):
        assert len(self.executed) == 1, f"expected one statement, got {len(self.executed)}"
        return self.executed[0]


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def _output_tree(**files: dict):
    """A temp OUTPUT_DIR. Keys are "<subdir>/<stem>", values the JSON payload."""
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        for key, payload in files.items():
            subdir, _, stem = key.partition("/")
            (root / subdir).mkdir(parents=True, exist_ok=True)
            (root / subdir / f"{stem}.json").write_text(json.dumps(payload), encoding="utf-8")
        with _patched(backfill, "OUTPUT_DIR", root):
            yield root


ASSESSMENT = {
    "summary": "s",
    "verdict": "feasible",
    "overall_score": 88,
    "safety_override": False,
    "checks": {"safety": {"score": 95, "pass": True, "notes": "n", "weight": None}},
    "blocking_issues": [],
    "open_questions": ["q"],
    "suggested_changes": [],
    "suggested_parts": [{"name": "n", "url": "u", "note": "x"}],
    "mock": False,
}

CLASSIFICATION = {
    "summary": "s",
    "level": "level_2",
    "level_label": "Driven",
    "existing_artifact_override": False,
    "matrix": {"level_2": {"net_score": 30}},
    "signals": {"goal_clarity": {"score": 80, "notes": "n"}},
    "mock": False,
}

ROADMAP = {
    "title": "t",
    "total_sessions": 5,
    "session_length_minutes": 45,
    "duration_summary": "a week",
    "days": [{"day": 1}],
    "open_questions": [],
    "shopping_list": [],
}

REVIEW = {
    "summary": "s",
    "strengths": [],
    "cut_candidates": [],
    "add_candidates": [],
    "adjust_candidates": [],
    "open_questions": [],
    "restructured_outline": [],
}


# --------------------------------------------------------------------------
# created_at comes from the filename, not from when the backfill happened to run
# --------------------------------------------------------------------------

def test_the_timestamp_prefix_is_parsed_back_out_of_the_filename():
    parsed = backfill._parse_timestamp("20260101T123456Z_build-a-robot", fallback_mtime=0)
    assert parsed == datetime(2026, 1, 1, 12, 34, 56, tzinfo=timezone.utc)


def test_the_parsed_timestamp_is_timezone_aware_utc():
    parsed = backfill._parse_timestamp("20260101T000000Z_x", fallback_mtime=0)
    assert parsed.tzinfo is not None
    assert parsed.utcoffset().total_seconds() == 0


def test_a_name_without_a_timestamp_falls_back_to_the_files_mtime():
    # Older output (e.g. output/roadmaps/20260903_coffee-bean-scale.json) has no
    # full timestamp prefix, so it must still mirror rather than crash.
    mtime = datetime(2026, 9, 3, 8, 30, tzinfo=timezone.utc).timestamp()
    parsed = backfill._parse_timestamp("20260903_coffee-bean-scale", fallback_mtime=mtime)
    assert parsed == datetime.fromtimestamp(mtime, tz=timezone.utc)


def test_a_partial_or_malformed_prefix_also_falls_back():
    for stem in ("notatimestamp_x", "2026_x", "20260101T0000Z_x", "20260101T000000_x"):
        parsed = backfill._parse_timestamp(stem, fallback_mtime=0)
        assert parsed == datetime.fromtimestamp(0, tz=timezone.utc), stem


def test_timestamps_round_trip_from_the_names_pipeline_io_writes():
    from pipeline import io

    stem = io.timestamped_name("build a robot")
    parsed = backfill._parse_timestamp(stem, fallback_mtime=0)
    # Parsed back to within the one-second resolution of the filename format.
    assert abs((datetime.now(timezone.utc) - parsed).total_seconds()) < 120, parsed


# --------------------------------------------------------------------------
# The SQL: an upsert keyed on id, which is what makes re-running safe
# --------------------------------------------------------------------------

def test_the_statement_is_an_insert_with_on_conflict_update():
    cur = _FakeCursor()
    backfill._upsert(cur, "ideas", {"id": "x", "verdict": "feasible"})
    sql, _ = cur.one
    assert sql.startswith("INSERT INTO ideas (id, verdict) VALUES (%s, %s)"), sql
    assert "ON CONFLICT (id) DO UPDATE SET" in sql, sql


def test_the_conflict_update_touches_every_column_except_the_key():
    cur = _FakeCursor()
    backfill._upsert(cur, "ideas", {"id": "x", "verdict": "feasible", "overall_score": 88})
    sql, _ = cur.one
    updates = sql.split("DO UPDATE SET")[1]
    assert "verdict = EXCLUDED.verdict" in updates
    assert "overall_score = EXCLUDED.overall_score" in updates
    assert "id = EXCLUDED.id" not in updates, updates


def test_one_placeholder_is_emitted_per_column():
    cur = _FakeCursor()
    row = {"id": "x", "a": 1, "b": 2, "c": 3}
    backfill._upsert(cur, "t", row)
    sql, params = cur.one
    assert sql.count("%s") == len(row)
    assert len(params) == len(row)


def test_values_are_passed_as_parameters_not_interpolated_into_the_sql():
    # The row values come from JSON on disk; splicing them into the statement
    # would make a filename or an idea string able to alter the query.
    cur = _FakeCursor()
    backfill._upsert(cur, "ideas", {"id": "x", "idea_text": "Robert'); DROP TABLE ideas;--"})
    sql, params = cur.one
    assert "DROP TABLE" not in sql, sql
    assert "Robert'); DROP TABLE ideas;--" in params


def test_lists_and_dicts_are_wrapped_as_json_for_postgres():
    cur = _FakeCursor()
    backfill._upsert(cur, "ideas", {"id": "x", "checks": {"a": 1}, "issues": ["b"], "score": 5})
    _, params = cur.one
    by_type = {type(p).__name__ for p in params}
    assert "Json" in by_type, by_type
    json_params = [p for p in params if isinstance(p, psycopg2.extras.Json)]
    assert len(json_params) == 2, params


def test_scalars_are_left_alone():
    cur = _FakeCursor()
    backfill._upsert(cur, "ideas", {"id": "x", "score": 88, "flag": True, "text": "t"})
    _, params = cur.one
    assert params == ["x", 88, True, "t"]


# --------------------------------------------------------------------------
# The per-folder backfillers
# --------------------------------------------------------------------------

def test_every_output_folder_that_mirrors_has_a_backfiller():
    assert set(backfill.BACKFILLERS) == {
        "ideas",
        "levels",
        "reviews",
        "roadmaps",
        "drafts",
        "executions",
    }
    for name, func in backfill.BACKFILLERS.items():
        assert callable(func), name


EXECUTION = {
    "execution_id": "a1b2c3d4e5f6",
    "skill": {
        "id": "idea.feasibility",
        "version": "1.0.0",
        "fingerprint": "deadbeef0000",
        "toolchain": "idea_screener",
    },
    "status": "succeeded",
    "timing": {
        "started_at": "2026-01-01T00:00:00+00:00",
        "ended_at": "2026-01-01T00:00:02+00:00",
        "duration_ms": 2000,
    },
    "error": None,
    "inputs": {"ref": "output/executions/a1b2c3d4e5f6/input.json",
               "digest": {"keys": ["idea_text"], "size": 1}},
    "outputs": {"ref": "output/executions/a1b2c3d4e5f6/output.json",
                "artifacts": ["output/ideas/20260101T000000Z_a-plant.json"]},
    "chain": {
        "chain_id": "c0ffee",
        "chain_name": "screen-then-roadmap",
        "chain_version": "1.0.0",
        "step_id": "screen",
        "step_index": 0,
    },
    "environment": {"mock_mode": True, "provider": None},
}


def test_executions_are_mirrored_keyed_on_the_execution_id():
    # Keyed on the execution id, not a timestamped stem: a retry is its own
    # attempt and must be its own row rather than overwriting the first.
    cur = _FakeCursor()
    with _output_tree(**{"executions/a1b2c3d4e5f6": EXECUTION}):
        count = backfill.backfill_executions(cur)
    assert count == 1
    sql, params = cur.one
    assert "INSERT INTO executions" in sql
    assert params[0] == "a1b2c3d4e5f6"
    assert "idea.feasibility" in params
    assert "succeeded" in params


def test_a_mirrored_execution_carries_its_chain_position():
    cur = _FakeCursor()
    with _output_tree(**{"executions/a1b2c3d4e5f6": EXECUTION}):
        backfill.backfill_executions(cur)
    _, params = cur.one
    assert "c0ffee" in params
    assert "screen" in params
    assert 0 in params


def test_a_failed_execution_mirrors_its_error_code():
    failed = {
        **EXECUTION,
        "execution_id": "f00f00",
        "status": "failed",
        "error": {
            "code": "output_contract_violation",
            "type": "OutputContractViolation",
            "message": "did not match",
            "details": ["summary: required"],
        },
    }
    cur = _FakeCursor()
    with _output_tree(**{"executions/f00f00": failed}):
        backfill.backfill_executions(cur)
    _, params = cur.one
    assert "output_contract_violation" in params
    assert "failed" in params


def test_an_execution_without_a_chain_still_mirrors():
    loose = {**EXECUTION, "execution_id": "loose1", "chain": None}
    cur = _FakeCursor()
    with _output_tree(**{"executions/loose1": loose}):
        count = backfill.backfill_executions(cur)
    assert count == 1


def test_mirroring_executions_never_carries_a_payload():
    """The record holds references; the payload stays in output/."""
    cur = _FakeCursor()
    with _output_tree(**{"executions/a1b2c3d4e5f6": EXECUTION}):
        backfill.backfill_executions(cur)
    _, params = cur.one
    rendered = " ".join(str(p) for p in params)
    assert "output/executions/a1b2c3d4e5f6/input.json" in rendered
    # The digest records shape, not content.
    assert "idea_text" in rendered


def test_ideas_are_mirrored_keyed_on_the_filename_stem():
    cur = _FakeCursor()
    with _output_tree(**{"ideas/20260101T000000Z_a-plant": {"idea": "a plant", "assessment": ASSESSMENT}}):
        count = backfill.backfill_ideas(cur)
    assert count == 1
    sql, params = cur.one
    assert "INSERT INTO ideas" in sql
    assert params[0] == "20260101T000000Z_a-plant"
    assert "a plant" in params


def test_an_older_shaped_idea_file_is_skipped_rather_than_crashing_the_run():
    # Early output predates fields like safety_override; one stale file must not
    # abort the mirror for everything after it.
    cur = _FakeCursor()
    files = {
        "ideas/20260101T000000Z_old": {"idea": "x", "assessment": {"summary": "s"}},
        "ideas/20260102T000000Z_new": {"idea": "y", "assessment": ASSESSMENT},
    }
    with _output_tree(**files):
        count = backfill.backfill_ideas(cur)
    assert count == 1, "only the well-formed file should be counted"
    assert len(cur.executed) == 1


def test_levels_reviews_and_roadmaps_each_mirror_their_own_table():
    cases = (
        (backfill.backfill_levels, "levels/20260101T000000Z_x", {"idea": "i", "classification": CLASSIFICATION}, "levels"),
        (backfill.backfill_reviews, "reviews/20260101T000000Z_x", {"curriculum": "c", "review": REVIEW}, "reviews"),
        (backfill.backfill_roadmaps, "roadmaps/20260101T000000Z_x", {"idea": "i", "roadmap": ROADMAP}, "roadmaps"),
    )
    for func, key, payload, table in cases:
        cur = _FakeCursor()
        with _output_tree(**{key: payload}):
            count = func(cur)
        assert count == 1, table
        sql, _ = cur.one
        assert f"INSERT INTO {table}" in sql, table


def test_a_missing_output_folder_mirrors_nothing_instead_of_raising():
    cur = _FakeCursor()
    with _output_tree(**{"ideas/x": {"idea": "i", "assessment": ASSESSMENT}}):
        # levels/, reviews/ and roadmaps/ don't exist in this tree.
        assert backfill.backfill_levels(cur) == 0
        assert backfill.backfill_reviews(cur) == 0
        assert backfill.backfill_drafts(cur) == 0


def test_files_are_mirrored_in_sorted_order():
    # Sorted by stem means chronological, given the timestamp prefix.
    cur = _FakeCursor()
    files = {
        "ideas/20260103T000000Z_c": {"idea": "c", "assessment": ASSESSMENT},
        "ideas/20260101T000000Z_a": {"idea": "a", "assessment": ASSESSMENT},
        "ideas/20260102T000000Z_b": {"idea": "b", "assessment": ASSESSMENT},
    }
    with _output_tree(**files):
        backfill.backfill_ideas(cur)
    ids = [params[0] for _, params in cur.executed]
    assert ids == sorted(ids), ids


# --------------------------------------------------------------------------
# drafts/ and approved/ share one table, distinguished by status
# --------------------------------------------------------------------------

def test_a_draft_stem_splits_into_course_and_persona():
    cur = _FakeCursor()
    with _output_tree(**{"drafts/arduino-digital-io_middle-school-beginner": {"analysis": {}}}):
        count = backfill._backfill_draft_dir(cur, "drafts", "draft")
    assert count == 1
    _, params = cur.one
    assert "arduino-digital-io" in params
    assert "middle-school-beginner" in params
    assert "draft" in params


def test_a_draft_stem_with_no_underscore_leaves_the_persona_null():
    cur = _FakeCursor()
    with _output_tree(**{"drafts/justacourse": {"analysis": {}}}):
        backfill._backfill_draft_dir(cur, "drafts", "draft")
    sql, params = cur.one
    columns = sql.split("(")[1].split(")")[0].split(", ")
    row = dict(zip(columns, params))
    assert row["course_id"] == "justacourse"
    assert row["persona_id"] is None


def test_an_approved_draft_records_an_approval_time_and_a_draft_does_not():
    for subdir, status, expect_approved in (("drafts", "draft", False), ("approved", "approved", True)):
        cur = _FakeCursor()
        with _output_tree(**{f"{subdir}/c_p": {"analysis": {}}}):
            backfill._backfill_draft_dir(cur, subdir, status)
        sql, params = cur.one
        columns = sql.split("(")[1].split(")")[0].split(", ")
        row = dict(zip(columns, params))
        assert row["status"] == status
        assert (row["approved_at"] is not None) is expect_approved, (subdir, row["approved_at"])


def test_drafts_and_approved_are_mirrored_together_into_one_table():
    cur = _FakeCursor()
    with _output_tree(**{"drafts/a_b": {"analysis": {}}, "approved/c_d": {"analysis": {}}}):
        count = backfill.backfill_drafts(cur)
    assert count == 2
    statuses = set()
    for sql, params in cur.executed:
        assert "INSERT INTO drafts" in sql
        statuses.update(p for p in params if p in ("draft", "approved"))
    assert statuses == {"draft", "approved"}


def test_a_partially_written_draft_still_mirrors_with_nulls():
    # _backfill_draft_dir uses .get(), so a draft that stopped early in the
    # chain mirrors what it has rather than being skipped entirely.
    cur = _FakeCursor()
    with _output_tree(**{"drafts/c_p": {"analysis": {"done": True}}}):
        assert backfill._backfill_draft_dir(cur, "drafts", "draft") == 1
    sql, params = cur.one
    columns = sql.split("(")[1].split(")")[0].split(", ")
    row = dict(zip(columns, params))
    assert row["lesson_plan"] is None
    assert row["evaluation"] is None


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
