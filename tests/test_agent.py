"""Plain-assert tests for pipeline.agent.run_skill -- the one function that
calls Claude.

Every agentic step in the pipeline goes through here, so this is where a
mistake is most expensive and least visible: a dropped cache_control costs
money on every call, a first-vs-last text block mix-up silently parses a
mid-search aside as the final answer, and a swallowed max_tokens truncation
hands a half-built JSON object to the rest of the pipeline.

No network is touched. The Anthropic client is replaced with a fake that
records the request and returns a canned response, so these assert on the
request the pipeline *builds* and on how it reads the reply back.

Run with: python tests/test_agent.py
"""
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import agent, schemas  # noqa: E402


class _Block:
    def __init__(self, type_: str, text: str = ""):
        self.type = type_
        self.text = text


class _Response:
    def __init__(self, blocks, stop_reason="end_turn"):
        self.content = blocks
        self.stop_reason = stop_reason


class _Stream:
    def __init__(self, response):
        self._response = response

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def get_final_message(self):
        return self._response


class _Messages:
    def __init__(self, response, calls):
        self._response = response
        self._calls = calls

    def stream(self, **kwargs):
        self._calls.append(kwargs)
        return _Stream(self._response)


class _FakeClient:
    def __init__(self, response):
        self.calls = []
        self.messages = _Messages(response, self.calls)


@contextmanager
def _patched(module, name, value):
    original = getattr(module, name)
    setattr(module, name, value)
    try:
        yield
    finally:
        setattr(module, name, original)


@contextmanager
def _live(response):
    """run_skill with MOCK_MODE off and a fake client in place of Anthropic."""
    client = _FakeClient(response)
    with _patched(agent, "MOCK_MODE", False), _patched(agent, "client", client):
        yield client


def _json_response(payload: dict, stop_reason="end_turn") -> _Response:
    return _Response([_Block("text", json.dumps(payload))], stop_reason)


SKILL = "# A skill playbook\n\nScore things carefully."
PAYLOAD = {"verdict": "ok", "score": 7}


def _run(client_response, **kwargs):
    """Run one call against a fake response; returns (result, request kwargs)."""
    with _live(client_response) as client:
        result = agent.run_skill(skill_text=SKILL, task="Do the thing", context={"a": 1}, **kwargs)
    return result, client.calls[0]


# --------------------------------------------------------------------------
# MOCK_MODE -- the offline path, used by every test suite in this repo and by
# anyone without an API key.
# --------------------------------------------------------------------------

def test_mock_mode_never_builds_a_client():
    # The module-level guard: constructing anthropic.Anthropic() without a key
    # raises, so MOCK_MODE has to short-circuit before that.
    assert agent.MOCK_MODE is True, "tests set MOCK_MODE=1 before importing"
    assert agent.client is None


def test_mock_mode_returns_schema_shaped_output_without_calling_out():
    result = agent.run_skill(
        skill_text=SKILL, task="t", context={}, output_schema=schemas.IDEA_FEASIBILITY
    )
    assert set(result) == set(schemas.IDEA_FEASIBILITY["properties"])


def test_mock_mode_without_a_schema_says_so_rather_than_guessing():
    result = agent.run_skill(skill_text=SKILL, task="t", context={})
    assert result["mock"] is True
    assert "MOCK_MODE" in result["note"]


# --------------------------------------------------------------------------
# The request the pipeline builds
# --------------------------------------------------------------------------

def test_the_skill_playbook_is_cached_as_the_system_prompt():
    # The skill text is stable across calls and the task isn't -- that split is
    # the whole reason prompt caching pays off here.
    _, request = _run(_json_response(PAYLOAD))
    system = request["system"]
    assert system[0]["text"] == SKILL
    assert system[0]["cache_control"] == {"type": "ephemeral"}, system[0]


def test_the_task_and_context_travel_as_the_user_message():
    _, request = _run(_json_response(PAYLOAD))
    content = request["messages"][0]["content"]
    assert request["messages"][0]["role"] == "user"
    assert content.startswith("Do the thing")
    # The context is embedded as readable JSON, not repr().
    assert '"a": 1' in content, content


def test_a_schema_is_enforced_by_the_api_when_one_is_given():
    _, request = _run(_json_response(PAYLOAD), output_schema=schemas.IDEA_FEASIBILITY)
    output_config = request["output_config"]
    assert output_config["format"]["type"] == "json_schema"
    assert output_config["format"]["schema"] is schemas.IDEA_FEASIBILITY


def test_without_a_schema_the_json_instruction_is_added_to_the_task_instead():
    _, request = _run(_json_response(PAYLOAD))
    assert "format" not in request["output_config"]
    assert "single JSON object only" in request["messages"][0]["content"]


def test_the_json_instruction_is_omitted_when_the_schema_already_guarantees_it():
    _, request = _run(_json_response(PAYLOAD), output_schema=schemas.IDEA_FEASIBILITY)
    assert "single JSON object only" not in request["messages"][0]["content"]


def test_effort_defaults_to_high_and_is_passed_through_when_set():
    _, default = _run(_json_response(PAYLOAD))
    assert default["output_config"]["effort"] == "high"
    _, tuned = _run(_json_response(PAYLOAD), effort="medium")
    assert tuned["output_config"]["effort"] == "medium"


def test_web_search_is_opt_in():
    _, without = _run(_json_response(PAYLOAD))
    assert "tools" not in without
    _, with_search = _run(_json_response(PAYLOAD), web_search=True)
    assert with_search["tools"] == [agent.WEB_SEARCH_TOOL]
    assert agent.WEB_SEARCH_TOOL["name"] == "web_search"


def test_thinking_and_model_are_set_on_every_call():
    _, request = _run(_json_response(PAYLOAD))
    assert request["model"] == agent.MODEL
    assert request["thinking"] == {"type": "adaptive"}
    assert request["max_tokens"] == 64000


# --------------------------------------------------------------------------
# Reading the reply back
# --------------------------------------------------------------------------

def test_a_json_reply_is_parsed_into_a_dict():
    result, _ = _run(_json_response(PAYLOAD))
    assert result == PAYLOAD


def test_the_last_text_block_wins_not_the_first():
    # With web_search on, Claude can narrate mid-search before answering. The
    # final structured answer is the last text block; taking the first would
    # parse the aside instead (and usually raise, which is the lucky case).
    response = _Response(
        [
            _Block("text", '{"verdict": "an aside mid-search"}'),
            _Block("text", json.dumps(PAYLOAD)),
        ]
    )
    result, _ = _run(response, web_search=True)
    assert result == PAYLOAD


def test_non_text_blocks_are_skipped():
    response = _Response(
        [
            _Block("server_tool_use"),
            _Block("web_search_tool_result"),
            _Block("text", json.dumps(PAYLOAD)),
        ]
    )
    result, _ = _run(response, web_search=True)
    assert result == PAYLOAD


def test_a_truncated_reply_raises_instead_of_returning_half_an_object():
    try:
        _run(_json_response(PAYLOAD, stop_reason="max_tokens"))
    except RuntimeError as exc:
        assert "max_tokens" in str(exc)
        return
    raise AssertionError("a max_tokens stop_reason must raise, not return")


def test_truncation_is_checked_before_parsing():
    # Truncated output usually isn't valid JSON either; the error the caller
    # sees should name the real cause rather than a JSON syntax complaint.
    response = _Response([_Block("text", '{"half": "an obj')], stop_reason="max_tokens")
    try:
        _run(response)
    except RuntimeError:
        return
    except ValueError as exc:
        raise AssertionError(f"reported a parse error instead of truncation: {exc}")
    raise AssertionError("expected RuntimeError")


def test_a_reply_with_no_text_at_all_raises():
    try:
        _run(_Response([_Block("server_tool_use")]))
    except ValueError as exc:
        assert "no text content" in str(exc)
        return
    raise AssertionError("expected ValueError")


def test_unparseable_json_raises_with_the_text_around_the_failure():
    # The whole point of the error message: show enough of the reply to tell a
    # prose preamble from a genuinely malformed object.
    response = _Response([_Block("text", 'Sure! Here you go: {"verdict": oops}')])
    try:
        _run(response)
    except ValueError as exc:
        message = str(exc)
        assert "wasn't valid JSON" in message, message
        assert "oops" in message, message
        return
    raise AssertionError("expected ValueError")


def test_a_json_array_reply_is_returned_as_parsed():
    # run_skill is annotated -> dict, but json.loads doesn't enforce that; this
    # records the current behaviour so a future narrowing is a deliberate change.
    result, _ = _run(_Response([_Block("text", "[1, 2, 3]")]))
    assert result == [1, 2, 3]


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
