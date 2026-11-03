"""Render one project's journey -- intake, interview, screener, Architect -- as an SVG.

    python -m pipeline.flow_map --project night_light
    python -m pipeline.flow_map --all

Answers the question the stage board cannot. pipeline/stage_board.py compares
projects against each other; this compares one project against the pipeline it
still has to walk, and says what runs next.

Nothing here is restated by hand:
  - the five intake questions come from pipeline/questionnaire.py
  - the screener steps and their guards come from config/chains/
  - stage order, versions and gates come from v2's content/skills/*/skill.yaml
  - the project's position comes from v2's own run records

so the drawing cannot drift from the pipeline the way a hand-drawn one would.
Reads from curriculum_developer_tool_v2; writes only into this repo.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

from . import questionnaire, v2_bridge

REPO = Path(__file__).resolve().parent.parent

# Sp is instructor-scope (one pedagogy profile per teacher, not per project) and
# no project has ever run it, so it is named in the band subtitle rather than
# given a column that would always read "not started".
TRACK = ("S0", "S1", "S2", "S3", "S4")
LESSON_SCOPED = frozenset({"S3", "S4"})

STAGE_LABELS = {
    "S0": "intake",
    "S1": "domain plan",
    "S2": "lesson architecture",
    "S3": "lesson content",
    "S4": "slide outline",
}

# Short human labels for the screener skills. The chain config supplies the ids
# and the order; it has no prose a reader would want.
SKILL_BLURBS = {
    "idea.level_classification": ("Which path is this?", "Guided, Driven or Review"),
    "idea.feasibility": ("Can it actually work?", "Time, materials, safety, teacher"),
    "curriculum.roadmap": ("Draft the days", "A day-by-day plan"),
    "curriculum.review": ("Review what exists", "For a finished curriculum"),
}

INK = "#1f2328"
QUIET = "#6b7280"
EDGE = "#9ca3af"
GRID = "#e5e7eb"
ACCENT = "#2563eb"
TINT = "#f3f4f6"
BACKGROUND = "#ffffff"

DONE = "done"
PARTIAL = "partial"
TODO = "todo"

W = 760
PAD = 24
INNER_X = 40
INNER_W = 680

# Band 1 -- the human half, before any skill runs.
Z1_Y, Z1_H = 72, 204
B1_Y, B1_H = 112, 120
# Band 2 -- the screener chain.
Z2_Y, Z2_H = 300, 156
B2_Y, B2_H = 340, 96
# Band 3 -- the Architect track.
Z3_Y, Z3_H = 480, 216
COL_Y, COL_H = 576, 68
COL_W = 116
COL_STEP = 140
# The callout.
PANEL_Y, PANEL_H = 720, 100
HEIGHT = 868


@dataclass
class Stage:
    id: str
    state: str
    headline: str
    gate: str
    version: str
    active: bool = False


@dataclass
class Flow:
    project: str
    note: str
    stages: list[Stage] = field(default_factory=list)
    next_stage: str = ""
    next_lesson: str = ""
    next_gate: str = ""
    runs: int = 0


def _stage_meta() -> dict[str, dict]:
    """Gate, version and scope straight from v2's skill definitions."""
    meta: dict[str, dict] = {}
    for stage_id in ("Sp",) + TRACK:
        path = v2_bridge.V2_ROOT / "content" / "skills" / stage_id / "skill.yaml"
        if not path.is_file():
            continue
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        meta[stage_id] = {
            "gate": str(data.get("approval_gate") or "?"),
            "version": str(data.get("version") or "?"),
            "scope": str(data.get("scope") or ""),
        }
    return meta


def _project_meta(project: str) -> tuple[str, list[str]]:
    path = v2_bridge.V2_ROOT / "content" / "projects" / project / "project.yaml"
    if not path.is_file():
        return "", []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return str(data.get("title") or ""), [str(x) for x in (data.get("lesson_ids") or [])]


def list_projects() -> list[str]:
    found: set[str] = set()
    for parent in (v2_bridge.V2_ROOT / "runs", v2_bridge.V2_ROOT / "content" / "projects"):
        if parent.is_dir():
            found.update(p.name for p in parent.iterdir() if p.is_dir())
    return sorted(found)


def load_chain(name: str) -> list[dict]:
    path = REPO / "config" / "chains" / f"{name}.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("steps") or []


def _guard_note(step: dict) -> str:
    """A step's `when` clause, in a reader's words."""
    for clause in step.get("when") or []:
        values = clause.get("not_in") or []
        if values:
            return "skipped if " + " or ".join(str(v) for v in values)
    return "always runs"


def build_flow(project: str, meta: dict[str, dict]) -> Flow:
    runs = v2_bridge.list_runs(project)
    title, lessons = _project_meta(project)

    if "MOCK_MODE" in title:
        note = "placeholder content from a mocked run"
    elif not title:
        note = "no project manifest yet"
    else:
        note = title

    flow = Flow(project=project, note=note, runs=len(runs))

    for stage_id in TRACK:
        info = meta.get(stage_id, {})
        gate = info.get("gate", "?")
        version = info.get("version", "?")

        if stage_id == "S0":
            # S0 has no run record: create-project seeds its envelope directly.
            seeded = (
                v2_bridge.V2_ROOT
                / "content"
                / "projects"
                / project
                / "fixtures"
                / "s0_intake.json"
            ).is_file()
            flow.stages.append(
                Stage(
                    stage_id,
                    DONE if seeded else TODO,
                    "seeded at intake" if seeded else "not started",
                    gate,
                    version,
                )
            )
            continue

        stage_runs = [r for r in runs if r.stage_id == stage_id]
        approved = [r for r in stage_runs if r.status == "approved"]

        if stage_id in LESSON_SCOPED:
            done_ids = {r.lesson_id for r in approved if r.lesson_id}
            total = len(lessons) or len({r.lesson_id for r in stage_runs if r.lesson_id})
            if not done_ids:
                state, headline = TODO, "not started"
            elif total and len(done_ids) >= total:
                state, headline = DONE, f"all {total} lessons"
            else:
                state, headline = PARTIAL, f"{len(done_ids)} of {total or len(done_ids)} lessons"
        elif approved:
            state, headline = DONE, "approved"
        elif stage_runs:
            state, headline = PARTIAL, "awaiting approval"
        else:
            state, headline = TODO, "not started"

        flow.stages.append(Stage(stage_id, state, headline, gate, version))

    for stage in flow.stages:
        if stage.state == DONE:
            continue
        stage.active = True
        flow.next_stage = stage.id
        flow.next_gate = stage.gate
        if stage.id in LESSON_SCOPED:
            already = {
                r.lesson_id
                for r in runs
                if r.stage_id == stage.id and r.status == "approved" and r.lesson_id
            }
            pending = [lesson for lesson in lessons if lesson not in already]
            flow.next_lesson = pending[0] if pending else ""
        break

    return flow


def as_dict(flow: Flow) -> dict:
    """One project's position, shaped for JSON."""
    return {
        "id": flow.project,
        "note": flow.note,
        "runs": flow.runs,
        "next_stage": flow.next_stage,
        "next_lesson": flow.next_lesson,
        "next_gate": flow.next_gate,
        "stages": [
            {
                "id": stage.id,
                "label": STAGE_LABELS.get(stage.id, ""),
                "state": stage.state,
                "headline": stage.headline,
                "gate": stage.gate,
                "version": stage.version,
                "active": stage.active,
            }
            for stage in flow.stages
        ],
    }


def project_summaries() -> list[dict]:
    """Every v2 project and where it sits. Reads the same run records the SVG
    is drawn from, so the API and the diagram cannot disagree. Read-only."""
    meta = _stage_meta()
    return [as_dict(build_flow(project, meta)) for project in list_projects()]


def _text(x, y, content, *, size=13, fill=INK, weight=None, anchor=None) -> str:
    attrs = [f'x="{x}"', f'y="{y}"', f'font-size="{size}"', f'fill="{fill}"']
    if weight:
        attrs.append(f'font-weight="{weight}"')
    if anchor:
        attrs.append(f'text-anchor="{anchor}"')
    return f'<text {" ".join(attrs)}>{escape(content)}</text>'


def _box(x, y, w, h, *, fill="none", stroke=EDGE, width=1.25) -> str:
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="{width}"/>'
    )


def _tinted(x, y, w, h) -> str:
    return (
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{ACCENT}" '
        f'fill-opacity="0.12" stroke="{ACCENT}" stroke-width="2"/>'
    )


def _approx_width(text: str, size: float = 11.5) -> float:
    """Rough advance width. Enough to centre a glyph and a label together."""
    return len(text) * size * 0.5


def _check(x, y) -> str:
    return (
        f'<path d="M{x} {y}l3.5 3.5l6 -7" fill="none" stroke="{ACCENT}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def _arrow_h(x0, x1, y) -> str:
    return (
        f'<path d="M{x0} {y}H{x1}" fill="none" stroke="{EDGE}" stroke-width="1.25" '
        'marker-end="url(#flow-arrow)"/>'
    )


def _arrow_v(x, y0, y1) -> str:
    return (
        f'<path d="M{x} {y0}V{y1}" fill="none" stroke="{EDGE}" stroke-width="1.25" '
        'marker-end="url(#flow-arrow)"/>'
    )


def _human_band() -> list[str]:
    parts = [
        _box(PAD, Z1_Y, W - 2 * PAD, Z1_H),
        _text(INNER_X, Z1_Y + 26, "1 · Before any skill runs", weight="600"),
    ]
    box_w = (INNER_W - 2 * 28) // 3
    xs = [INNER_X + i * (box_w + 28) for i in range(3)]

    cards = [
        ("Five questions", [q["id"].replace("_", " ") for q in questionnaire.QUESTIONS]),
        (
            "Talk it through",
            [
                "The interview asks one question",
                "at a time and comes back with",
                "status: asking each time",
            ],
        ),
        (
            "You say when it's enough",
            [
                "status: ready is yours to give.",
                "The playbook tells the AI not to",
                "end the interview on its own.",
            ],
        ),
    ]

    for x, (heading, lines) in zip(xs, cards):
        parts.append(_box(x, B1_Y, box_w, B1_H))
        parts.append(_text(x + 16, B1_Y + 24, heading, weight="600"))
        for index, line in enumerate(lines):
            parts.append(_text(x + 16, B1_Y + 43 + index * 16, line, size=11.5))

    mid = B1_Y + B1_H // 2
    parts.append(_arrow_h(xs[0] + box_w + 3, xs[1] - 3, mid))
    parts.append(_arrow_h(xs[1] + box_w + 3, xs[2] - 3, mid))

    # The real control flow: "not ready yet" sends you back for more questions.
    back_y = B1_Y + B1_H + 20
    c2 = xs[1] + box_w // 2
    c3 = xs[2] + box_w // 2
    parts.append(
        f'<path d="M{c3} {B1_Y + B1_H}V{back_y}H{c2}V{B1_Y + B1_H + 2}" fill="none" '
        f'stroke="{EDGE}" stroke-width="1.25" marker-end="url(#flow-arrow)"/>'
    )
    parts.append(
        _text(
            (c2 + c3) // 2,
            back_y + 14,
            "not yet — keep talking",
            size=11.5,
            fill=QUIET,
            anchor="middle",
        )
    )
    return parts


def _screener_band(steps: list[dict]) -> list[str]:
    parts = [
        _box(PAD, Z2_Y, W - 2 * PAD, Z2_H),
        _text(INNER_X, Z2_Y + 26, "2 · Idea Screener — the handoff", weight="600"),
        _text(
            INNER_X + 268,
            Z2_Y + 26,
            "this order is configuration, not code",
            size=11.5,
            fill=QUIET,
        ),
    ]
    count = max(len(steps), 1)
    gap = 28
    box_w = (INNER_W - gap * (count - 1)) // count
    xs = [INNER_X + i * (box_w + gap) for i in range(count)]

    for x, step in zip(xs, steps):
        skill = str(step.get("skill") or "")
        heading, blurb = SKILL_BLURBS.get(skill, (skill, ""))
        parts.append(_box(x, B2_Y, box_w, B2_H))
        parts.append(_text(x + 16, B2_Y + 24, heading, weight="600"))
        parts.append(_text(x + 16, B2_Y + 43, skill, size=11.5))
        parts.append(_text(x + 16, B2_Y + 59, blurb, size=11.5, fill=QUIET))
        parts.append(_text(x + 16, B2_Y + 79, _guard_note(step), size=11.5, fill=QUIET))

    mid = B2_Y + B2_H // 2
    for left, right in zip(xs, xs[1:]):
        parts.append(_arrow_h(left + box_w + 3, right - 3, mid))
    return parts


def _architect_band(flow: Flow, meta: dict[str, dict]) -> list[str]:
    sp_scope = meta.get("Sp", {}).get("scope") or "instructor"
    parts = [
        _box(PAD, Z3_Y, W - 2 * PAD, Z3_H),
        _text(
            INNER_X,
            Z3_Y + 26,
            "3 · Curriculum Architect — where this project is",
            weight="600",
        ),
        _text(
            INNER_X,
            Z3_Y + 42,
            f"Fixed order, a human approves each one. Sp is {sp_scope}-scope; no project has run it.",
            size=11.5,
            fill=QUIET,
        ),
    ]

    for index, stage in enumerate(flow.stages):
        x = INNER_X + index * COL_STEP
        centre = x + COL_W // 2

        parts.append(_text(centre, Z3_Y + 70, stage.id, weight="600", anchor="middle"))
        parts.append(
            _text(
                centre,
                Z3_Y + 85,
                STAGE_LABELS.get(stage.id, ""),
                size=11.5,
                fill=QUIET,
                anchor="middle",
            )
        )

        if stage.state == DONE:
            parts.append(_tinted(x, COL_Y, COL_W, COL_H))
        elif stage.state == PARTIAL:
            parts.append(_box(x, COL_Y, COL_W, COL_H, fill=TINT))
        else:
            parts.append(_box(x, COL_Y, COL_W, COL_H, fill=BACKGROUND, stroke=GRID))

        if stage.active:
            parts.append(
                f'<rect x="{x - 4}" y="{COL_Y - 4}" width="{COL_W + 8}" height="{COL_H + 8}" '
                f'rx="11" fill="none" stroke="{ACCENT}" stroke-width="2"/>'
            )

        fill = INK if stage.state != TODO else QUIET
        if stage.state == DONE:
            # Centre the check and the label as one unit, so a long headline
            # like "seeded at intake" cannot push past the column edge.
            half = _approx_width(stage.headline) / 2
            parts.append(_check(centre + 8 - half - 15, COL_Y + 22))
            parts.append(
                _text(centre + 8, COL_Y + 27, stage.headline, size=11.5, fill=fill,
                      anchor="middle")
            )
        else:
            parts.append(
                _text(centre, COL_Y + 27, stage.headline, size=11.5, fill=fill, anchor="middle")
            )
        parts.append(
            _text(
                centre,
                COL_Y + 49,
                f"{stage.gate} gate · v{stage.version}",
                size=11.5,
                fill=QUIET,
                anchor="middle",
            )
        )

        if index:
            previous_x = INNER_X + (index - 1) * COL_STEP
            parts.append(_arrow_h(previous_x + COL_W + 3, x - 3, COL_Y + COL_H // 2))

        if stage.active:
            pin_y = COL_Y + COL_H + 12
            parts.append(_tinted(x, pin_y, COL_W, 22))
            parts.append(
                _text(centre, pin_y + 15, "NEXT UP", size=11.5, weight="600", anchor="middle")
            )
    return parts


def _panel(flow: Flow) -> list[str]:
    if not flow.next_stage:
        headline = "Nothing queued — this project has walked the whole track"
        lines = [
            "Every stage is approved, so the next move is an export, not another stage.",
            f"{flow.runs} run records stand behind that.",
        ]
    else:
        target = flow.next_stage
        if flow.next_lesson:
            target = f"{target} for {flow.next_lesson}"
        headline = f"Next up: {target}"
        lesson_flag = f" --lesson {flow.next_lesson}" if flow.next_lesson else ""
        lines = [
            f"orchestrator_v2 run-skill {flow.next_stage} --project {flow.project}{lesson_flag}",
            (
                "Its gate is hard, so the chain runs that step and stops for your approval."
                if flow.next_gate == "hard"
                else "Its gate is soft, so it carries on without stopping for approval."
            ),
        ]

    parts = [
        f'<rect x="{PAD}" y="{PANEL_Y}" width="{W - 2 * PAD}" height="{PANEL_H}" rx="8" '
        f'fill="{ACCENT}" fill-opacity="0.12" stroke="{ACCENT}" stroke-width="2"/>',
        _text(INNER_X, PANEL_Y + 30, headline, weight="600"),
    ]
    for index, line in enumerate(lines):
        parts.append(_text(INNER_X, PANEL_Y + 54 + index * 18, line, size=11.5))
    return parts


def render_svg(flow: Flow, steps: list[dict], meta: dict[str, dict]) -> str:
    if flow.next_stage:
        target = flow.next_stage + (f" for {flow.next_lesson}" if flow.next_lesson else "")
        title = f"{flow.project} — next up: {target}"
    else:
        title = f"{flow.project} — every stage approved"

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {HEIGHT}" '
        f'width="{W}" height="{HEIGHT}" role="img" aria-label="{escape(title)}" '
        'font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        f'<rect width="{W}" height="{HEIGHT}" fill="{BACKGROUND}"/>',
        '<defs><marker id="flow-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        f'<path d="M0 0L10 5L0 10z" fill="{EDGE}"/></marker></defs>',
        _text(PAD, 28, title, size=15, weight="600"),
        _text(PAD, 48, flow.note, size=11.5, fill=QUIET),
    ]

    parts += _human_band()
    parts.append(_arrow_v(W // 2, Z1_Y + Z1_H, Z2_Y - 2))
    parts += _screener_band(steps)
    parts.append(_arrow_v(W // 2, Z2_Y + Z2_H, Z3_Y - 2))
    parts += _architect_band(flow, meta)
    parts += _panel(flow)
    parts.append(
        _text(
            PAD,
            HEIGHT - 16,
            f"Read from v2's run records and skill.yaml files. All {flow.runs} runs replay "
            "a stored fixture; none used a live model.",
            size=11.5,
            fill=QUIET,
        )
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def _default_project(projects: list[str], meta: dict[str, dict]) -> str:
    """Prefer a project mid-flight -- a finished one has no next step to point at."""
    flows = [build_flow(p, meta) for p in projects]
    live = [f for f in flows if f.next_stage and f.runs]
    pool = live or [f for f in flows if f.runs] or flows
    return max(pool, key=lambda f: (f.runs, f.project)).project


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="flow_map",
        description="Render one project's position in the pipeline, and what runs next",
    )
    parser.add_argument("--project", help="Project slug (default: furthest-along live project)")
    parser.add_argument("--all", action="store_true", help="Render one SVG per project")
    parser.add_argument("--chain", default="classify-screen-roadmap", help="Chain config to draw")
    parser.add_argument("--out", help="Output path, relative to this repo (single project only)")
    args = parser.parse_args(argv)

    projects = list_projects()
    if not projects:
        print("No v2 projects found; nothing to draw.", file=sys.stderr)
        return 1

    meta = _stage_meta()
    if not meta:
        print("No v2 skill definitions found; cannot read gates or versions.", file=sys.stderr)
        return 1

    try:
        steps = load_chain(args.chain)
    except FileNotFoundError:
        available = sorted(p.stem for p in (REPO / "config" / "chains").glob("*.json"))
        print(
            f"Unknown chain {args.chain!r}. Available: {', '.join(available)}",
            file=sys.stderr,
        )
        return 1

    if args.all:
        targets = projects
    elif args.project:
        if args.project not in projects:
            print(
                f"Unknown project {args.project!r}. Known: {', '.join(projects)}",
                file=sys.stderr,
            )
            return 1
        targets = [args.project]
    else:
        targets = [_default_project(projects, meta)]

    for project in targets:
        flow = build_flow(project, meta)
        relative = (
            args.out if args.out and not args.all else f"docs/diagrams/flow-{project}.svg"
        )
        out = REPO / relative
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(render_svg(flow, steps, meta), encoding="utf-8")
        print(f"Wrote {out}  (next: {flow.next_stage or 'complete'}, {flow.runs} runs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
