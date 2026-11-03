"""Plain-assert tests for pipeline.redaction.

Execution records outlive the runs they describe and get pasted into tickets,
so the thing worth pinning is that a credential or a teacher's email cannot
survive a trip through `redact`, at any nesting depth, under any key -- while
the scores and session counts the reporting layer reads come through
untouched.

Pure functions, so no API key and no model call.

Run with: python tests/test_redaction.py
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from pipeline import redaction  # noqa: E402
from pipeline.redaction import PLACEHOLDER  # noqa: E402


def test_an_anthropic_key_is_redacted_from_free_text():
    text = "ANTHROPIC_API_KEY=sk-ant-api03-AAAAAAAAAAAAAAAAAAAAAAAA failed to authenticate"
    out = redaction.redact_text(text)
    assert "sk-ant" not in out, out
    assert PLACEHOLDER in out


def test_an_openai_style_key_is_redacted():
    out = redaction.redact_text("using sk-AAAAAAAAAAAAAAAAAAAAAAAAAAAA now")
    assert "sk-A" not in out, out


def test_a_bearer_token_is_redacted():
    out = redaction.redact_text("Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456")
    assert "abcdefghij" not in out, out


def test_an_aws_access_key_is_redacted():
    out = redaction.redact_text("key AKIAIOSFODNN7EXAMPLE in the log")
    assert "AKIAIOSFODNN7EXAMPLE" not in out, out


def test_a_github_token_is_redacted():
    out = redaction.redact_text("ghp_AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    assert "ghp_A" not in out, out


def test_an_email_is_redacted():
    out = redaction.redact_text("reach me at teacher@school.edu about this")
    assert "teacher@school.edu" not in out, out
    assert "about this" in out


def test_a_phone_number_is_redacted():
    out = redaction.redact_text("call 555-123-4567 to confirm")
    assert "555-123-4567" not in out, out


def test_a_session_count_is_not_mistaken_for_a_phone_number():
    """The reporting layer reads these; a false positive would corrupt them."""
    assert redaction.redact_text("5 sessions x 45 minutes") == "5 sessions x 45 minutes"
    assert redaction.redact_text("total_sessions: 12") == "total_sessions: 12"
    assert redaction.redact_text("scored 72 of 100") == "scored 72 of 100"


def test_a_sensitive_key_is_redacted_whatever_its_value():
    out = redaction.redact({"api_key": "not-even-key-shaped", "verdict": "feasible"})
    assert out["api_key"] == PLACEHOLDER
    assert out["verdict"] == "feasible"


def test_key_matching_is_case_insensitive_and_substring():
    out = redaction.redact({"ANTHROPIC_API_KEY": "x", "teacher_name": "y", "School": "z"})
    assert all(v == PLACEHOLDER for v in out.values()), out


def test_redaction_reaches_arbitrary_nesting():
    payload = {
        "steps": [
            {"inputs": {"intake": {"contact_email": "a@b.com"}}},
            {"inputs": {"note": "key sk-ant-api03-BBBBBBBBBBBBBBBBBBBBBBBB here"}},
        ]
    }
    out = redaction.redact(payload)
    assert out["steps"][0]["inputs"]["intake"]["contact_email"] == PLACEHOLDER
    assert "sk-ant" not in out["steps"][1]["inputs"]["note"]


def test_keys_are_preserved_so_the_shape_still_reads():
    out = redaction.redact({"intake": {"email": "a@b.com", "grade_band": "6-8"}})
    assert set(out["intake"]) == {"email", "grade_band"}
    assert out["intake"]["grade_band"] == "6-8"


def test_numbers_and_booleans_pass_through_unchanged():
    out = redaction.redact({"overall_score": 72, "safety_override": False, "weight": None})
    assert out == {"overall_score": 72, "safety_override": False, "weight": None}


def test_a_cycle_cannot_stop_the_record_from_being_written():
    """redact runs inside the executor's `finally`; it must always return."""
    node: dict = {"name": "root"}
    node["self"] = node
    out = redaction.redact(node)
    assert out["name"] == "root"


def test_a_long_string_digest_is_truncated_and_counted():
    digest = redaction.summarize_for_log("x" * 500, max_chars=50)
    assert digest.startswith("x" * 50)
    assert "500 chars" in digest


def test_a_short_string_digest_is_kept_whole():
    assert redaction.summarize_for_log("a self-watering plant") == "a self-watering plant"


def test_a_string_digest_is_redacted_before_truncation():
    digest = redaction.summarize_for_log("mail teacher@school.edu now")
    assert "teacher@school.edu" not in digest


def test_a_dict_digest_reports_shape_not_content():
    """The payload itself lives in the referenced file, not in the record."""
    digest = redaction.summarize_for_log({"idea_text": "secret plan", "intake": None})
    assert digest == {"keys": ["idea_text", "intake"], "size": 2}
    assert "secret plan" not in str(digest)


def test_a_list_digest_reports_only_its_length():
    assert redaction.summarize_for_log([1, 2, 3]) == {"items": 3}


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
