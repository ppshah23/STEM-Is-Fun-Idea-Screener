"""Render the Curriculum Architect stage board as an SVG, from real run records.

    python -m pipeline.stage_board
    python -m pipeline.stage_board --out docs/diagrams/architect-stage-board.svg

Why a generator rather than a drawing: the board answers "which project sits at
which stage", and that answer changes every time a stage is approved. A
hand-drawn picture is wrong the moment someone runs S3 again. This reads the
same run records `orchestrator_v2 list-runs` reads, so the file on disk and the
pipeline cannot disagree.

Output is a standalone SVG with an explicit background, so it renders the same
in a browser, in a Markdown preview, and against a dark page.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

import yaml

from . import v2_bridge

STAGES = ("S1", "S2", "S3", "S4")
# S1/S2 describe the whole course; S3/S4 are produced once per lesson, which is
# why only those two columns carry a count.
LESSON_SCOPED = frozenset({"S3", "S4"})

STAGE_LABELS = {
    "S1": "domain plan",
    "S2": "lesson architecture",
    "S3": "lesson content",
    "S4": "slide outline",
}

# Light-theme hex rather than CSS custom properties: this file is read outside
# any app that would define them.
INK = "#1f2328"
QUIET = "#6b7280"
EDGE = "#9ca3af"
GRID = "#e5e7eb"
ACCENT = "#2563eb"
TINT = "#f3f4f6"
BACKGROUND = "#ffffff"

# Geometry, mirroring the diagram on the status page.
COL_X = {"S1": 192, "S2": 332, "S3": 472, "S4": 612}
COL_W = 124
ROW_0 = 146
ROW_STEP = 56
RULE_Y = 114

DONE = "done"
PARTIAL = "partial"
NONE = "none"


@dataclass
class Cell:
    state: str
    text: str


@dataclass
class Row:
    project: str
    note: str
    cells: dict[str, Cell] = field(default_factory=dict)


def list_projects() -> list[str]:
    """Every project with a run folder or a content folder, de-duplicated."""
    found: set[str] = set()
    for parent in (v2_bridge.V2_ROOT / "runs", v2_bridge.V2_ROOT / "content" / "projects"):
        if parent.is_dir():
            found.update(p.name for p in parent.iterdir() if p.is_dir())
    return sorted(found)


def _project_meta(project: str) -> tuple[str, int]:
    """Title and declared lesson count, or sensible blanks when absent."""
    path = v2_bridge.V2_ROOT / "content" / "projects" / project / "project.yaml"
    if not path.is_file():
        return "", 0
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return str(data.get("title") or ""), len(data.get("lesson_ids") or [])


def build_row(project: str) -> Row:
    runs = v2_bridge.list_runs(project)
    title, declared_lessons = _project_meta(project)

    # A project created during a MOCK_MODE walkthrough carries a placeholder
    # title; saying so is more useful than printing the placeholder.
    if "MOCK_MODE" in title:
        note = "placeholder content"
    elif not runs:
        note = "no runs yet"
    else:
        note = title or "no title recorded"

    row = Row(project=project, note=note)
    for stage in STAGES:
        stage_runs = [r for r in runs if r.stage_id == stage]
        approved = [r for r in stage_runs if r.status == "approved"]

        if stage in LESSON_SCOPED:
            done = len({r.lesson_id for r in approved if r.lesson_id})
            total = declared_lessons or len({r.lesson_id for r in stage_runs if r.lesson_id})
            if not done:
                row.cells[stage] = Cell(NONE, "not started")
            else:
                state = DONE if total and done >= total else PARTIAL
                row.cells[stage] = Cell(state, f"{done} of {total or done} lessons")
        elif approved:
            row.cells[stage] = Cell(DONE, "approved")
        elif stage_runs:
            row.cells[stage] = Cell(PARTIAL, "awaiting approval")
        else:
            row.cells[stage] = Cell(NONE, "not started")
    return row


def _text(x, y, content, *, size=13, fill=INK, weight=None, anchor=None) -> str:
    attrs = [f'x="{x}"', f'y="{y}"', f'font-size="{size}"', f'fill="{fill}"']
    if weight:
        attrs.append(f'font-weight="{weight}"')
    if anchor:
        attrs.append(f'text-anchor="{anchor}"')
    joined = " ".join(attrs)
    return f"<text {joined}>{escape(content)}</text>"


def _cell_box(x: int, y: int, state: str) -> str:
    if state == DONE:
        return (
            f'<rect x="{x}" y="{y - 20}" width="{COL_W}" height="40" rx="8" '
            f'fill="{ACCENT}" fill-opacity="0.12" stroke="{ACCENT}" stroke-width="2"/>'
        )
    if state == PARTIAL:
        return (
            f'<rect x="{x}" y="{y - 20}" width="{COL_W}" height="40" rx="8" '
            f'fill="{TINT}" stroke="{EDGE}" stroke-width="1.25"/>'
        )
    return ""


def _progress(row: Row) -> tuple[int, int]:
    """How far a project got, for ordering. Furthest first reads best."""
    done = sum(1 for c in row.cells.values() if c.state == DONE)
    started = sum(1 for c in row.cells.values() if c.state != NONE)
    return done, started


def _headline(rows: list[Row]) -> str:
    reached = [r.project for r in rows if r.cells["S4"].state == DONE]
    if len(reached) == 1:
        return f"Only {reached[0]} reaches S4, and no project has run on a live model"
    if reached:
        return f"{len(reached)} projects reach S4; none has run on a live model"
    return "No project has reached S4, and none has run on a live model"


def render_svg(rows: list[Row], *, total_runs: int) -> str:
    last_row_y = ROW_0 + ROW_STEP * (len(rows) - 1) if rows else ROW_0
    key_y = last_row_y + 52
    note_y = last_row_y + 78
    height = note_y + 24
    title = _headline(rows)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 760 {height}" '
        f'width="760" height="{height}" role="img" aria-label="{escape(title)}" '
        f'font-family="system-ui, -apple-system, Segoe UI, sans-serif">',
        f'<rect width="760" height="{height}" fill="{BACKGROUND}"/>',
        '<defs><marker id="stage-arrow" viewBox="0 0 10 10" refX="9" refY="5" '
        'markerWidth="6" markerHeight="6" orient="auto-start-reverse">'
        f'<path d="M0 0L10 5L0 10z" fill="{EDGE}"/></marker></defs>',
        _text(24, 28, title, size=15, weight="600"),
        _text(
            24,
            48,
            "Curriculum Architect stages, in fixed order, with a human approving each one",
            size=11.5,
            fill=QUIET,
        ),
    ]

    # Arrows sit in the gaps between stage columns, never across one.
    for left, right in zip(STAGES, STAGES[1:]):
        x0 = COL_X[left] + COL_W + 2
        x1 = COL_X[right] - 2
        parts.append(
            f'<path d="M{x0} 94H{x1}" fill="none" stroke="{EDGE}" '
            'stroke-width="1.25" marker-end="url(#stage-arrow)"/>'
        )

    for stage in STAGES:
        mid = COL_X[stage] + COL_W // 2
        parts.append(_text(mid, 90, stage, weight="600", anchor="middle"))
        parts.append(
            _text(mid, 106, STAGE_LABELS[stage], size=11.5, fill=QUIET, anchor="middle")
        )

    parts.append(
        f'<line x1="24" x2="736" y1="{RULE_Y}" y2="{RULE_Y}" stroke="{EDGE}" stroke-width="1.25"/>'
    )

    for index, row in enumerate(rows):
        y = ROW_0 + ROW_STEP * index
        if index:
            sep = y - ROW_STEP // 2
            parts.append(f'<line x1="24" x2="736" y1="{sep}" y2="{sep}" stroke="{GRID}"/>')
        parts.append(_text(24, y - 2, row.project, weight="600"))
        parts.append(_text(24, y + 13, row.note, size=11.5, fill=QUIET))
        for stage in STAGES:
            cell = row.cells[stage]
            box = _cell_box(COL_X[stage], y, cell.state)
            if box:
                parts.append(box)
            fill = INK if cell.state != NONE else QUIET
            mid = COL_X[stage] + COL_W // 2
            parts.append(_text(mid, y + 4, cell.text, size=11.5, fill=fill, anchor="middle"))

    parts.append(
        f'<rect x="24" y="{key_y - 10}" width="16" height="12" rx="3" fill="{ACCENT}" '
        f'fill-opacity="0.12" stroke="{ACCENT}" stroke-width="2"/>'
    )
    parts.append(_text(48, key_y, "approved and complete", size=11.5, fill=QUIET))
    parts.append(
        f'<rect x="216" y="{key_y - 10}" width="16" height="12" rx="3" fill="{TINT}" '
        f'stroke="{EDGE}" stroke-width="1.25"/>'
    )
    parts.append(_text(240, key_y, "partly complete", size=11.5, fill=QUIET))
    parts.append(
        _text(
            24,
            note_y,
            f"All {total_runs} runs replay a stored fixture; no stage has run against a live model.",
            size=11.5,
            fill=QUIET,
        )
    )
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="stage_board", description="Render the Architect stage board from run records"
    )
    parser.add_argument(
        "--out",
        default="docs/diagrams/architect-stage-board.svg",
        help="Where to write the SVG, relative to this repo",
    )
    args = parser.parse_args(argv)

    projects = list_projects()
    if not projects:
        print("No v2 projects found; nothing to draw.", file=sys.stderr)
        return 1

    rows = sorted(
        (build_row(p) for p in projects),
        key=lambda r: (_progress(r), r.project),
        reverse=True,
    )
    total_runs = sum(len(v2_bridge.list_runs(p)) for p in projects)

    out = Path(__file__).parent.parent / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_svg(rows, total_runs=total_runs), encoding="utf-8")
    print(f"Wrote {out} ({len(rows)} projects, {total_runs} runs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
