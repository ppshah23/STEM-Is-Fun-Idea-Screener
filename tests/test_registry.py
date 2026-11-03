"""Plain-assert tests for the skill registry -- the inventory as code.

What matters here is that the inventory stays honest: every skill marked
ready really has the four things that make it runnable (both contracts, a
handler, a version), every skill marked otherwise says why in `notes`, and
the fingerprint actually moves when behaviour changes. A registry that
claims a skill is ready when it isn't is worse than no registry.

No model calls and no v2 checkout needed -- the Architect entries fall back to
a pinned version when the sibling repo is absent.

Run with: python tests/test_registry.py
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
os.environ["MOCK_MODE"] = "1"

from pipeline import registry  # noqa: E402
from pipeline.errors import SkillNotFound  # noqa: E402


def test_every_skill_has_a_known_readiness():
    for skill in registry.all_skills():
        assert skill.readiness in (
            registry.READY,
            registry.NEEDS_CLARIFICATION,
            registry.FUTURE,
        ), skill


def test_every_skill_has_a_known_toolchain():
    for skill in registry.all_skills():
        assert skill.toolchain in (
            registry.IDEA_SCREENER,
            registry.CURRICULUM_ARCHITECT,
        ), skill


def test_skill_ids_are_unique():
    ids = [s.id for s in registry.all_skills()]
    assert len(ids) == len(set(ids)), ids


def test_ready_skills_have_everything_needed_to_run():
    for skill in registry.ready_skills():
        assert skill.input_schema is not None, f"{skill.id} has no input contract"
        assert skill.output_schema is not None, f"{skill.id} has no output contract"
        assert skill.handler is not None, f"{skill.id} has no handler"
        assert callable(skill.handler), f"{skill.id} handler is not callable"


def test_ready_skills_have_a_real_version():
    for skill in registry.ready_skills():
        assert skill.version != "0.0.0", f"{skill.id} is ready at a 0.0.0 version"
        assert len(skill.version.split(".")) == 3, skill.version


def test_non_ready_skills_explain_themselves():
    """A readiness mark without a reason is not actionable."""
    for skill in registry.all_skills():
        if skill.is_ready:
            continue
        assert skill.notes.strip(), f"{skill.id} is '{skill.readiness}' with no notes"


def test_non_ready_skills_have_no_handler():
    """Belt and braces: nothing unvalidated should be reachable."""
    for skill in registry.all_skills():
        if not skill.is_ready:
            assert skill.handler is None, f"{skill.id} is not ready but has a handler"


def test_declared_playbooks_exist_on_disk():
    for skill in registry.all_skills():
        path = skill.playbook_path()
        if path is None:
            continue
        assert path.is_file(), f"{skill.id} names a missing playbook: {path}"


def test_both_toolchains_have_ready_skills():
    """The inventory covers both halves, which is the point of the exercise."""
    toolchains = {s.toolchain for s in registry.ready_skills()}
    assert toolchains == {registry.IDEA_SCREENER, registry.CURRICULUM_ARCHITECT}, toolchains


def test_consumes_references_resolve():
    known = set(registry.registry())
    for skill in registry.all_skills():
        for upstream in skill.consumes:
            assert upstream in known, f"{skill.id} consumes unknown skill '{upstream}'"


def test_architect_stages_declare_their_approval_gate():
    """v2 gates every stage on a human; the registry must say so."""
    for stage in (
        "architect.s1_domain_plan",
        "architect.s2_lesson_architecture",
        "architect.s3_lesson_content",
    ):
        assert registry.get(stage).approval_gate == "hard", stage


def test_get_raises_a_typed_error_for_an_unknown_skill():
    try:
        registry.get("idea.nonexistent")
    except SkillNotFound as exc:
        assert "idea.nonexistent" in str(exc)
        # The message lists what IS registered, so a typo is self-correcting.
        assert "idea.feasibility" in str(exc)
    else:
        raise AssertionError("expected SkillNotFound")


def test_fingerprint_is_stable_across_calls():
    skill = registry.get("idea.feasibility")
    assert skill.fingerprint() == skill.fingerprint()


def test_fingerprint_differs_between_skills():
    seen = {s.id: s.fingerprint() for s in registry.ready_skills()}
    assert len(set(seen.values())) == len(seen), seen


def test_fingerprint_tracks_the_playbook_text():
    """Editing a playbook without bumping the version must still be visible."""
    skill = registry.get("idea.feasibility")
    path = skill.playbook_path()
    original = path.read_bytes()
    before = skill.fingerprint()
    try:
        path.write_bytes(original + b"\n<!-- fingerprint probe -->\n")
        assert skill.fingerprint() != before
    finally:
        path.write_bytes(original)
    assert skill.fingerprint() == before


def test_fingerprint_tracks_the_contracts():
    """Two skills differing only by contract must fingerprint differently."""
    base = registry.get("idea.feasibility")
    tweaked = registry.Skill(
        id=base.id,
        version=base.version,
        title=base.title,
        toolchain=base.toolchain,
        readiness=base.readiness,
        scope=base.scope,
        playbook=base.playbook,
        input_schema={"type": "object", "properties": {"other": {"type": "string"}}},
        output_schema=base.output_schema,
        handler=base.handler,
    )
    assert tweaked.fingerprint() != base.fingerprint()


def test_architect_versions_report_where_they_came_from():
    skill = registry.get("architect.s1_domain_plan")
    assert "skill.yaml" in skill.version_source or "unavailable" in skill.version_source


def test_by_readiness_partitions_the_registry():
    total = sum(len(registry.by_readiness(r)) for r in (
        registry.READY, registry.NEEDS_CLARIFICATION, registry.FUTURE
    ))
    assert total == len(registry.all_skills())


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
