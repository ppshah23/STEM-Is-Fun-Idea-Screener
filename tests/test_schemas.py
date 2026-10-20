"""Plain-assert tests for pipeline.schemas and pipeline.mock.

These two belong together: the schemas are what the API enforces on Claude's
output, and pipeline.mock's whole contract is "produce something that satisfies
one of them" so MOCK_MODE can stand in for any step without a hand-written fake
per step. A schema that drifts out of shape breaks structured output at runtime
(a 400 from the API, or a step reading a key the model was never asked for), and
nothing else in the repo checks the schemas themselves.

The invariants enforced here -- every object lists every property as required,
and sets additionalProperties: False -- are what the codebase relies on to let
steps.py read raw["checks"] and friends without defensive .get() calls.

Run with: python tests/test_schemas.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import level_matrix, mock, schemas, scoring  # noqa: E402

# Every top-level schema / shared sub-shape the module exposes.
ALL_SCHEMAS = {
    name: value
    for name, value in vars(schemas).items()
    if name.isupper() and isinstance(value, dict)
}

# The ones actually handed to the API as output_schema (via steps.py).
STEP_SCHEMAS = {
    "IDEA_FEASIBILITY": schemas.IDEA_FEASIBILITY,
    "IDEA_LEVEL_SIGNALS": schemas.IDEA_LEVEL_SIGNALS,
    "CURRICULUM_ROADMAP": schemas.CURRICULUM_ROADMAP,
    "CURRICULUM_REVIEW": schemas.CURRICULUM_REVIEW,
    "CURRICULUM_INTERVIEW_TURN": schemas.CURRICULUM_INTERVIEW_TURN,
}


def _objects(schema: dict, path: str):
    """Yield (path, subschema) for every object node, depth-first."""
    if not isinstance(schema, dict):
        return
    if schema.get("type") == "object":
        yield path, schema
        for key, child in schema.get("properties", {}).items():
            yield from _objects(child, f"{path}.{key}")
    if schema.get("type") == "array":
        yield from _objects(schema.get("items", {}), f"{path}[]")


def _enums(schema: dict, path: str):
    """Yield (path, enum values) for every enum node, depth-first."""
    if not isinstance(schema, dict):
        return
    if "enum" in schema:
        yield path, schema["enum"]
    for key, child in schema.get("properties", {}).items():
        yield from _enums(child, f"{path}.{key}")
    if schema.get("type") == "array":
        yield from _enums(schema.get("items", {}), f"{path}[]")


def _all_objects():
    for name, schema in ALL_SCHEMAS.items():
        yield from _objects(schema, name)


# --------------------------------------------------------------------------
# Structural invariants. These hold for every object in every schema, so a new
# schema added to the module is checked automatically.
# --------------------------------------------------------------------------

def test_the_module_exposes_the_schemas_the_pipeline_uses():
    # Guards against a rename leaving steps.py pointing at nothing.
    for name in STEP_SCHEMAS:
        assert name in ALL_SCHEMAS, name


def test_every_object_requires_every_property_it_declares():
    # steps.py reads raw["summary"], raw["checks"] etc. directly -- an optional
    # property would make those KeyError at runtime instead of at the API.
    for path, obj in _all_objects():
        properties = set(obj.get("properties", {}))
        required = set(obj.get("required", []))
        assert properties == required, (
            f"{path}: optional={sorted(properties - required)} "
            f"required-but-undeclared={sorted(required - properties)}"
        )


def test_every_object_forbids_additional_properties():
    # Strict structured output: the API rejects extra keys rather than letting
    # an invented field reach the pipeline.
    for path, obj in _all_objects():
        assert obj.get("additionalProperties") is False, path


def test_every_object_declares_at_least_one_property():
    for path, obj in _all_objects():
        assert obj.get("properties"), path


def test_every_enum_is_non_empty_and_has_no_duplicates():
    found = 0
    for name, schema in ALL_SCHEMAS.items():
        for path, values in _enums(schema, name):
            found += 1
            assert values, path
            assert len(values) == len(set(values)), (path, values)
    assert found, "expected at least one enum in the schemas"


def test_scored_dimensions_all_share_the_score_plus_notes_shape():
    # Both scoring.py and level_matrix.py index raw[dim]["score"] / ["notes"].
    for schema, dimensions in (
        (schemas.IDEA_FEASIBILITY["properties"]["checks"], schemas.CHECK_DIMENSIONS),
        (schemas.IDEA_LEVEL_SIGNALS["properties"]["signals"], schemas.LEVEL_SIGNAL_DIMENSIONS),
    ):
        assert set(schema["properties"]) == set(dimensions)
        for dim in dimensions:
            assert set(schema["properties"][dim]["properties"]) == {"score", "notes"}, dim
            assert schema["properties"][dim]["properties"]["score"]["type"] == "integer", dim


def test_dimension_lists_have_no_duplicates():
    for dimensions in (schemas.CHECK_DIMENSIONS, schemas.LEVEL_SIGNAL_DIMENSIONS):
        assert len(dimensions) == len(set(dimensions)), dimensions


# --------------------------------------------------------------------------
# The schemas have to line up with the deterministic modules that consume them.
# --------------------------------------------------------------------------

def test_the_pugh_matrix_scores_exactly_the_signals_the_schema_asks_for():
    # Same class of contract as scoring.WEIGHTS vs CHECK_DIMENSIONS: a signal
    # in the schema with no row weight would be scored for nothing, and a row
    # weight with no signal would KeyError in classify_level.
    for candidate, weights in level_matrix.PUGH_ROWS.items():
        assert set(weights) == set(schemas.LEVEL_SIGNAL_DIMENSIONS), candidate


def test_level_labels_cover_every_level_the_matrix_can_return():
    assert set(level_matrix.LEVEL_LABELS) == set(level_matrix.PUGH_ROWS) | {"level_1"}


def test_the_shared_shopping_item_shape_is_reused_not_duplicated():
    # Both the screener's suggested_parts and the roadmap's shopping_list are
    # rendered by the same code in io.render_roadmap_markdown.
    parts = schemas.IDEA_FEASIBILITY["properties"]["suggested_parts"]["items"]
    shopping = schemas.CURRICULUM_ROADMAP["properties"]["shopping_list"]["items"]
    assert parts is schemas.SHOPPING_ITEM
    assert shopping is schemas.SHOPPING_ITEM
    assert set(schemas.SHOPPING_ITEM["properties"]) == {"name", "url", "note"}


def test_review_candidate_lists_all_use_the_shared_review_item_shape():
    for field in ("cut_candidates", "add_candidates", "adjust_candidates"):
        assert schemas.CURRICULUM_REVIEW["properties"][field]["items"] is schemas.REVIEW_ITEM, field


def test_restructured_slides_only_allow_real_template_layouts():
    # RESTRUCTURED_SLIDE_LAYOUTS is hand-synced with the style guide; the enum
    # has to be that list, not a copy that can drift from it.
    assert schemas.RESTRUCTURED_SLIDE["properties"]["layout"]["enum"] is (
        schemas.RESTRUCTURED_SLIDE_LAYOUTS
    )
    assert schemas.RESTRUCTURED_SLIDE["properties"]["type"]["enum"] is (
        schemas.RESTRUCTURED_SLIDE_TYPES
    )


def test_an_interview_turn_can_only_be_asking_or_ready():
    # app.py and the frontend branch on exactly these two.
    assert schemas.CURRICULUM_INTERVIEW_TURN["properties"]["status"]["enum"] == ["asking", "ready"]


# --------------------------------------------------------------------------
# pipeline.mock -- MOCK_MODE's stand-in for any schema-constrained call.
# --------------------------------------------------------------------------

def _assert_satisfies(value, schema: dict, path: str):
    """Recursively check a generated value against the schema that made it."""
    kind = schema.get("type")
    if kind == "object":
        assert isinstance(value, dict), path
        assert set(value) == set(schema["properties"]), (
            f"{path}: missing={sorted(set(schema['properties']) - set(value))} "
            f"extra={sorted(set(value) - set(schema['properties']))}"
        )
        for key, child in schema["properties"].items():
            _assert_satisfies(value[key], child, f"{path}.{key}")
    elif kind == "array":
        assert isinstance(value, list), path
        for index, item in enumerate(value):
            _assert_satisfies(item, schema.get("items", {"type": "string"}), f"{path}[{index}]")
    elif kind == "integer":
        assert isinstance(value, int) and not isinstance(value, bool), path
        assert schema.get("minimum", 0) <= value <= schema.get("maximum", 100), (path, value)
    elif kind == "string":
        assert isinstance(value, str), path
        if "enum" in schema:
            assert value in schema["enum"], (path, value)


def test_mock_output_satisfies_every_schema_a_step_can_ask_for():
    for name, schema in STEP_SCHEMAS.items():
        _assert_satisfies(mock.generate_mock(schema), schema, name)


def test_mock_output_is_regenerated_not_cached():
    # Scores are randomized so repeat mock runs exercise different verdict
    # bands; a cached object would quietly stop doing that.
    first = mock.generate_mock(schemas.IDEA_FEASIBILITY)
    second = mock.generate_mock(schemas.IDEA_FEASIBILITY)
    assert first is not second
    assert first["checks"] is not second["checks"]


def test_mock_scores_stay_inside_the_declared_range():
    # Run enough samples that an off-by-one range bug shows up.
    for _ in range(50):
        generated = mock.generate_mock(schemas.IDEA_FEASIBILITY)
        for dim in schemas.CHECK_DIMENSIONS:
            score = generated["checks"][dim]["score"]
            assert 0 <= score <= 100, (dim, score)


def test_mock_feasibility_output_feeds_the_real_scorer():
    # The end-to-end MOCK_MODE promise: a mocked screener run must get all the
    # way through pipeline.scoring without a hand-written fixture.
    for _ in range(20):
        generated = mock.generate_mock(schemas.IDEA_FEASIBILITY)
        scored = scoring.score_idea_feasibility(generated["checks"])
        assert scored["verdict"] in {v for _, v in scoring.VERDICT_BANDS}
        assert 0 <= scored["overall_score"] <= 100


def test_mock_signal_output_feeds_the_real_level_matrix():
    for _ in range(20):
        generated = mock.generate_mock(schemas.IDEA_LEVEL_SIGNALS)
        classified = level_matrix.classify_level(generated["signals"])
        assert classified["level"] in level_matrix.LEVEL_LABELS
        assert classified["level_label"] == level_matrix.LEVEL_LABELS[classified["level"]]


def test_mock_marks_its_strings_as_placeholders():
    # So a mocked run is never mistaken for a real one in saved output.
    generated = mock.generate_mock(schemas.IDEA_FEASIBILITY)
    assert "MOCK_MODE" in generated["summary"], generated["summary"]


def test_mock_arrays_are_populated_rather_than_empty():
    # An empty list would skip the very rendering paths MOCK_MODE exists to exercise.
    generated = mock.generate_mock(schemas.CURRICULUM_ROADMAP)
    assert generated["days"], generated
    assert generated["shopping_list"], generated


def test_mock_respects_enums():
    for _ in range(25):
        turn = mock.generate_mock(schemas.CURRICULUM_INTERVIEW_TURN)
        assert turn["status"] in ("asking", "ready"), turn["status"]


def test_mock_handles_a_schema_node_it_has_no_rule_for():
    assert mock.generate_mock({"type": "null"}) is None
    assert mock.generate_mock({}) is None


def test_mock_defaults_untyped_array_items_to_strings():
    generated = mock.generate_mock({"type": "array"})
    assert generated and all(isinstance(item, str) for item in generated), generated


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
