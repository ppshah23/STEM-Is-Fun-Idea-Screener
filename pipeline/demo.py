"""One command that runs the whole skill layer and shows every output.

    python -m pipeline.demo
    python -m pipeline.demo --idea "a desk lamp that dims when the room is quiet"
    python -m pipeline.demo --refs                 # paths instead of payloads
    python -m pipeline.demo --architect            # also walk S1 -> S2 -> S3
    python -m pipeline.demo --live                 # don't force MOCK_MODE

This is a driver, not a third CLI: it prints each command and then calls
skillctl.main() / orchestrator_v2.main() in-process, so what you see is
exactly what those commands print when you type them yourself.

The Curriculum Architect half is opt-in (--architect) for two reasons: it
writes project and run state inside the curriculum_developer_tool_v2 checkout,
and every stage there has a human approval gate. This script never approves a
stage for you -- it shows you the stage output and waits for a keystroke. If
stdin is not interactive it stops at the gate instead of advancing.
"""

from __future__ import annotations

import os
import sys

# pipeline.agent builds an Anthropic client at import time unless MOCK_MODE is
# set, so this has to happen before the pipeline imports below -- which is why
# --live is read off sys.argv here rather than from the parsed args.
if "--live" not in sys.argv:
    os.environ.setdefault("MOCK_MODE", "1")

import argparse  # noqa: E402
import random  # noqa: E402

from . import handoff, orchestrator_v2, skillctl, v2_bridge  # noqa: E402
from .errors import ChainError  # noqa: E402

DEFAULT_IDEA = "a self-watering planter that texts you when it is thirsty"
DEFAULT_PROJECT = "demo_walkthrough"
LESSON = "lesson1"

# pipeline/mock.py randomizes scores and picks enum values at random, so an
# unseeded walkthrough halts at a `when` guard roughly half the time -- a
# correct result, but a confusing first look. Seeding makes the walkthrough
# reproducible; --seed 0 (or any other value) draws a different mock run.
DEFAULT_SEED = 3


def _rule(title: str) -> None:
    print()
    print("#" * 78)
    print(f"# {title}")
    print("#" * 78)


def _quote(arg: str) -> str:
    return f'"{arg}"' if " " in arg else arg


def _skillctl(*argv: str) -> int:
    print()
    print("$ python -m pipeline.skillctl " + " ".join(_quote(a) for a in argv))
    print()
    return skillctl.main(list(argv))


def _architect(*argv: str) -> int:
    print()
    print("$ python -m pipeline.orchestrator_v2 " + " ".join(_quote(a) for a in argv))
    print()
    return orchestrator_v2.main(list(argv))


def _run_chain(chain: str, idea: str) -> handoff.ChainRun | None:
    """Run a chain the way skillctl does, but keep the ChainRun.

    skillctl's run-chain exits 0 for a halted chain as well as a succeeded
    one, and the walkthrough needs to tell those apart so it can explain a
    halt instead of leaving a step with no output unaccounted for.
    """
    print()
    print(
        f"$ python -m pipeline.skillctl run-chain {chain} "
        f'--set "idea_text={idea}"'
    )
    print()
    try:
        run = handoff.run_chain(chain, {"idea_text": idea})
    except ChainError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return None
    print(run.summary())

    if run.status == handoff.STATUS_HALTED:
        print(
            "\nNote: the chain stopped early because a `when` guard in "
            f"config/chains/{chain}.json\nwas not satisfied -- that is the guard "
            "working, not a failure. The skipped\nstep has a run record but no "
            "output payload. Re-run with a different --seed\nto get a draw that "
            "goes all the way through."
        )
    return run


# --------------------------------------------------------------------------
# Idea Screener
# --------------------------------------------------------------------------


def run_idea_screener(idea: str, *, refs_only: bool) -> int:
    outputs = ["outputs", "--refs"] if refs_only else ["outputs"]

    _rule("1. What skills exist, and which are ready")
    _skillctl("inventory")

    _rule("2. Are the configured handoffs wired legally?")
    _skillctl("chains")
    for chain in ("screen-then-roadmap", "classify-screen-roadmap"):
        if _skillctl("validate-chain", chain) != 0:
            print(f"\nStopping: chain {chain} does not validate.", file=sys.stderr)
            return 1

    _rule("3. Two skills handing off -- screen-then-roadmap")
    run = _run_chain("screen-then-roadmap", idea)
    if run is None or run.status == handoff.STATUS_FAILED:
        print("\nStopping: the chain failed. Its run record has the error.", file=sys.stderr)
        return 1
    _skillctl(*outputs, run.chain_id)

    _rule("4. The same skills rewired by config alone -- classify-screen-roadmap")
    run = _run_chain("classify-screen-roadmap", idea)
    if run is None or run.status == handoff.STATUS_FAILED:
        print("\nStopping: the chain failed. Its run record has the error.", file=sys.stderr)
        return 1
    _skillctl(*outputs, run.chain_id)

    _rule("5. Everything that just ran")
    _skillctl("executions", "--limit", "8", "--verbose")
    return 0


# --------------------------------------------------------------------------
# Curriculum Architect
# --------------------------------------------------------------------------


def _latest_run(project: str, stage_id: str, lesson_id: str | None = None):
    """The newest run of one stage, by creation time.

    Not by list order: v2's list_skill_runs sorts by filename, and a run id is
    `<stage>-<random hex>`, so file order stops being time order as soon as a
    stage has run twice -- which it has by the second walkthrough of a reused
    project. S3 runs are per lesson, so the lesson has to narrow it too.
    """
    runs = [
        record
        for record in v2_bridge.list_runs(project)
        if record.stage_id == stage_id
        and (lesson_id is None or record.lesson_id == lesson_id)
    ]
    if not runs:
        return None
    return max(runs, key=lambda record: record.created_at)


def _show_stage_output(project: str, run_id: str) -> None:
    path = v2_bridge.V2_ROOT / "runs" / project / f"{run_id}.md"
    print()
    print(f"--- {path} ---")
    print()
    if path.is_file():
        print(path.read_text(encoding="utf-8"))
    else:
        print("(no rendered markdown for this run; see the .json beside it)")


def _ask_approval(project: str, run_id: str) -> bool:
    """Human gate. Never auto-approves, and never approves non-interactively."""
    if not sys.stdin.isatty():
        print(
            "\nStdin is not interactive, so this script will not approve for you.\n"
            "Review the output above, then run:\n"
            f"  python -m pipeline.orchestrator_v2 approve-run --project {project} {run_id}"
        )
        return False
    answer = input(f"\nApprove {run_id} and continue? [y/N] ").strip().lower()
    return answer in ("y", "yes")


def run_architect(project: str) -> int:
    print(
        f"\nNote: this creates project and run state for {project!r} inside the\n"
        f"curriculum_developer_tool_v2 checkout at {v2_bridge.V2_ROOT}.\n"
        "Both content/projects/ and runs/ are gitignored there. Delete those two\n"
        f"{project!r} folders to undo it."
    )

    if not (v2_bridge.V2_ROOT / "content" / "projects" / project).is_dir():
        _rule(f"6. Create the Architect project {project}")
        if _architect(
            "create-project", project,
            "--title", "Demo Walkthrough Project",
            "--product-line", "explorer",
            "--domains", "arduino,electronics",
        ) != 0:
            return 1
    else:
        print(f"\nReusing the existing {project!r} project.")

    stages = [
        ("S1", "s1_domain_plan", []),
        ("S2", "s2_lesson_architecture", ["seed-fixture", "S2", "--project", project]),
        ("S3", "s3_lesson_content", ["seed-fixture", "S3", "--project", project, "--lesson", LESSON]),
    ]

    for index, (stage_id, label, seed_argv) in enumerate(stages, start=7):
        _rule(f"{index}. Stage {stage_id} ({label}) -- run, review, then approve")

        if seed_argv:
            # provider=fake replays a fixture, and S2/S3 fixtures are derived
            # from the approved upstream run rather than shipped.
            if _architect(*seed_argv) != 0:
                return 1

        run_argv = ["run-skill", stage_id, "--project", project, "--provider", "fake"]
        if stage_id == "S3":
            run_argv += ["--lesson", LESSON]
        if _architect(*run_argv) != 0:
            return 1

        record = _latest_run(project, stage_id, LESSON if stage_id == "S3" else None)
        if record is None:
            print(f"No {stage_id} run found after running it.", file=sys.stderr)
            return 1

        _show_stage_output(project, record.id)

        if record.status == "approved":
            print(f"{record.id} is already approved; continuing.")
            continue

        if not _ask_approval(project, record.id):
            print(f"\nStopped at the {stage_id} gate. Nothing downstream ran.")
            return 0

        if _architect("approve-run", "--project", project, record.id) != 0:
            return 1

    print("\nAll three stages ran and were approved by you.")
    return 0


# --------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="demo", description="Run the skill layer end to end and show every output"
    )
    parser.add_argument("--idea", default=DEFAULT_IDEA, help="Idea text to screen")
    parser.add_argument("--refs", action="store_true", help="Print output paths, not payloads")
    parser.add_argument(
        "--architect",
        action="store_true",
        help="Also walk the Curriculum Architect stages S1 -> S2 -> S3 (writes into v2)",
    )
    parser.add_argument("--project", default=DEFAULT_PROJECT, help="Architect project id")
    parser.add_argument(
        "--seed", type=int, default=DEFAULT_SEED, help="Seed for MOCK_MODE payloads"
    )
    parser.add_argument(
        "--live", action="store_true", help="Do not force MOCK_MODE (needs an API key)"
    )
    args = parser.parse_args(argv)

    mocked = os.environ.get("MOCK_MODE") == "1"
    mode = f"MOCK_MODE=1, seed={args.seed} (no API key needed)" if mocked else "live"
    print(f"Idea Screener / Curriculum Architect walkthrough -- {mode}")
    if mocked:
        random.seed(args.seed)

    status = run_idea_screener(args.idea, refs_only=args.refs)
    if status != 0:
        return status

    if args.architect:
        status = run_architect(args.project)

    return status


if __name__ == "__main__":
    raise SystemExit(main())
