"""Plain-assert tests for pipeline.level_matrix's routing and audit trail.

test_level_matrix.py already covers the signal thresholds and the three
headline routing outcomes. This file covers what that one doesn't: the
datum-fallback construction (ties and negatives must land on Level 1), the
precedence between the two candidates, the labels the web app displays, and
the matrix dict itself -- which exists so the decision is auditable rather
than just asserted, and is written to output/levels/ and mirrored into
Postgres by db.backfill.

Run with: python tests/test_level_matrix_routing.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline.level_matrix import (  # noqa: E402
    HIGH_THRESHOLD,
    LEVEL_LABELS,
    LOW_THRESHOLD,
    PUGH_ROWS,
    classify_level,
)
from pipeline.schemas import LEVEL_SIGNAL_DIMENSIONS  # noqa: E402

DRIVEN_SIGNALS = ("relevant_experience", "goal_clarity", "decision_ownership", "guidance_request")


def _signals(default: int = 50, **overrides) -> dict:
    """All 5 signals default to the dead zone unless overridden."""
    return {
        dim: {"score": overrides.get(dim, default), "notes": f"note for {dim}"}
        for dim in LEVEL_SIGNAL_DIMENSIONS
    }


# --------------------------------------------------------------------------
# Level 1 is the datum: never computed, only fallen back to.
# --------------------------------------------------------------------------

def test_level_1_is_not_a_candidate_row():
    # It's the implicit baseline every candidate is scored against.
    assert "level_1" not in PUGH_ROWS
    assert set(PUGH_ROWS) == {"level_2", "level_3"}


def test_a_candidate_that_merely_ties_the_datum_loses():
    # net_score > 0, not >= 0 -- an ambiguous message stays Guided.
    result = classify_level(_signals())
    assert result["matrix"]["level_2"]["net_score"] == 0
    assert result["matrix"]["level_3"]["net_score"] == 0
    assert result["level"] == "level_1"


def test_every_signal_low_falls_back_to_the_datum():
    result = classify_level(_signals(0))
    assert result["matrix"]["level_2"]["net_score"] < 0
    assert result["level"] == "level_1"
    assert result["existing_artifact_override"] is False


def test_a_single_strong_driven_signal_is_enough_to_leave_the_datum():
    # Any positive net score beats the datum by construction.
    result = classify_level(_signals(goal_clarity=HIGH_THRESHOLD))
    assert result["matrix"]["level_2"]["net_score"] > 0
    assert result["level"] == "level_2"


def test_one_strong_signal_can_be_cancelled_by_a_weak_one_of_equal_weight():
    # goal_clarity 30 vs relevant_experience 25 + ... -- pick two equal weights
    # so the cancellation is exact. guidance_request and relevant_experience
    # are both 25.
    assert PUGH_ROWS["level_2"]["relevant_experience"] == PUGH_ROWS["level_2"]["guidance_request"]
    result = classify_level(
        _signals(relevant_experience=HIGH_THRESHOLD, guidance_request=LOW_THRESHOLD)
    )
    assert result["matrix"]["level_2"]["net_score"] == 0
    assert result["level"] == "level_1"


# --------------------------------------------------------------------------
# Precedence between the two candidates
# --------------------------------------------------------------------------

def test_an_existing_artifact_outranks_a_strong_driven_profile():
    # Someone who already built the thing wants review, not a fresh roadmap --
    # however confident and clear they sound.
    result = classify_level(
        _signals(100, existing_artifact=100)
    )
    assert result["matrix"]["level_2"]["net_score"] > 0, "driven row should also be positive"
    assert result["matrix"]["level_3"]["net_score"] > 0
    assert result["level"] == "level_3"
    assert result["existing_artifact_override"] is True


def test_the_override_flag_tracks_the_level_3_row_not_the_raw_signal():
    # A dead-zone artifact signal (36-64) scores 0, so it must not trip the gate.
    for score in (LOW_THRESHOLD + 1, 50, HIGH_THRESHOLD - 1):
        result = classify_level(_signals(existing_artifact=score))
        assert result["existing_artifact_override"] is False, score
        assert result["level"] != "level_3", score


def test_a_low_artifact_signal_actively_argues_against_level_3():
    result = classify_level(_signals(existing_artifact=0))
    assert result["matrix"]["level_3"]["net_score"] < 0
    assert result["existing_artifact_override"] is False


def test_only_the_artifact_signal_can_move_the_level_3_row():
    # Its row weights every other signal at 0, so a confident prompter with
    # nothing built can never be routed to review.
    result = classify_level(_signals(100, existing_artifact=0))
    criteria = result["matrix"]["level_3"]["criteria"]
    for dim in DRIVEN_SIGNALS:
        assert criteria[dim]["weighted"] == 0, dim
    assert result["level"] == "level_2"


# --------------------------------------------------------------------------
# The audit trail -- what gets written to output/levels/ and into Postgres
# --------------------------------------------------------------------------

def test_the_matrix_shows_a_row_per_candidate_and_a_cell_per_signal():
    result = classify_level(_signals(70))
    assert set(result["matrix"]) == set(PUGH_ROWS)
    for candidate, row in result["matrix"].items():
        assert set(row["criteria"]) == set(LEVEL_SIGNAL_DIMENSIONS), candidate
        for dim, cell in row["criteria"].items():
            assert set(cell) == {"score", "relative", "weight", "weighted"}, (candidate, dim)


def test_each_cell_shows_its_own_arithmetic():
    result = classify_level(_signals(70, guidance_request=10))
    for candidate, row in result["matrix"].items():
        for dim, cell in row["criteria"].items():
            assert cell["weight"] == PUGH_ROWS[candidate][dim], (candidate, dim)
            assert cell["weighted"] == cell["relative"] * cell["weight"], (candidate, dim)


def test_a_rows_net_score_is_the_sum_of_its_cells():
    result = classify_level(_signals(80, decision_ownership=20, existing_artifact=90))
    for candidate, row in result["matrix"].items():
        expected = sum(cell["weighted"] for cell in row["criteria"].values())
        assert row["net_score"] == expected, candidate


def test_the_relative_column_is_only_ever_minus_one_zero_or_one():
    for score in (0, LOW_THRESHOLD, LOW_THRESHOLD + 1, 50, HIGH_THRESHOLD - 1, HIGH_THRESHOLD, 100):
        result = classify_level(_signals(score))
        for row in result["matrix"].values():
            for cell in row["criteria"].values():
                assert cell["relative"] in (-1, 0, 1), (score, cell)


def test_the_dead_zone_spans_exactly_the_scores_between_the_thresholds():
    for score in range(0, 101):
        relative = classify_level(_signals(score))["matrix"]["level_2"]["criteria"][
            "goal_clarity"
        ]["relative"]
        if score >= HIGH_THRESHOLD:
            assert relative == 1, score
        elif score <= LOW_THRESHOLD:
            assert relative == -1, score
        else:
            assert relative == 0, score


def test_the_raw_signals_are_carried_through_for_the_reviewer():
    signals = _signals(60, goal_clarity=95)
    result = classify_level(signals)
    assert result["signals"] == signals
    assert result["signals"]["goal_clarity"]["notes"] == "note for goal_clarity"


def test_every_result_carries_the_display_label_for_its_level():
    cases = (
        _signals(),  # level_1
        _signals(100, existing_artifact=0),  # level_2
        _signals(existing_artifact=100),  # level_3
    )
    seen = set()
    for signals in cases:
        result = classify_level(signals)
        assert result["level_label"] == LEVEL_LABELS[result["level"]]
        seen.add(result["level"])
    # The three cases really do cover all three levels.
    assert seen == {"level_1", "level_2", "level_3"}, seen


def test_the_result_shape_is_stable():
    # db.backfill_levels reads exactly these keys.
    result = classify_level(_signals())
    assert set(result) == {
        "level",
        "level_label",
        "existing_artifact_override",
        "matrix",
        "signals",
    }


def test_a_missing_signal_is_an_error_not_a_silent_zero():
    partial = _signals(70)
    del partial["goal_clarity"]
    try:
        classify_level(partial)
    except KeyError:
        return
    raise AssertionError("a signal missing from the model's output should raise")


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
