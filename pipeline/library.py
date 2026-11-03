"""Everything the Idea Screener has saved, grouped by the idea it came from.

`output/` keeps one folder per artifact kind and no index: a screening lands in
`output/ideas/`, its level in `output/levels/`, its roadmap in
`output/roadmaps/`, each under its own timestamped filename generated at the
moment it was written. Those timestamps differ even within one session, so the
filenames cannot be joined. The one thing all three payloads carry is the
verbatim idea text, so that is the join key here.

This is deliberately separate from `pipeline/flow_map.py`. That module reports
Curriculum Architect projects, which have stages and run records; these have
neither. Nothing in the codebase turns one into the other -- see
docs/ARCHITECTURE_FINDINGS.md -- which is exactly why they have to be listed
side by side rather than merged into one notion of "project".
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import io

KINDS = ("roadmaps", "ideas", "levels", "reviews")


@dataclass
class Entry:
    id: str
    idea: str
    title: str
    saved: str
    artifacts: list[str] = field(default_factory=list)
    mock: bool = False
    verdict: str = ""
    score: int | None = None
    level: str = ""
    level_label: str = ""
    sessions: int | None = None
    days: int | None = None
    shopping: int | None = None
    intake: bool = False

    def as_dict(self) -> dict:
        return {"kind": "idea", **self.__dict__}


def _read(subdir: str) -> list[tuple[Path, dict]]:
    folder = io.OUTPUT_DIR / subdir
    if not folder.is_dir():
        return []
    out: list[tuple[Path, dict]] = []
    for path in sorted(folder.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            # A half-written or hand-edited file should not take the list down.
            continue
        if isinstance(data, dict):
            out.append((path, data))
    return out


def _saved_at(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat()


def _key(idea: str) -> str:
    return " ".join(str(idea).split()).strip().lower()


def entries() -> list[dict]:
    """Every saved idea, newest first, with whatever the screener recorded."""
    found: dict[str, Entry] = {}

    def entry_for(idea: str, path: Path) -> Entry:
        key = _key(idea)
        existing = found.get(key)
        if existing is None:
            existing = Entry(
                id=path.stem,
                idea=str(idea).strip(),
                title=str(idea).strip(),
                saved=_saved_at(path),
            )
            found[key] = existing
        else:
            # Keep the most recent write as the entry's timestamp.
            existing.saved = max(existing.saved, _saved_at(path))
        return existing

    # Roadmaps first: the richest artifact, and the one whose title is worth
    # showing in place of the raw idea text.
    for path, data in _read("roadmaps"):
        idea = data.get("idea")
        if not idea:
            continue
        entry = entry_for(idea, path)
        entry.id = path.stem
        entry.artifacts.append("roadmap")
        roadmap = data.get("roadmap") or {}
        if isinstance(roadmap, dict):
            if roadmap.get("title"):
                entry.title = str(roadmap["title"])
            entry.sessions = roadmap.get("total_sessions")
            entry.days = len(roadmap.get("days") or []) or None
            entry.shopping = len(roadmap.get("shopping_list") or []) or None
        if "MOCK_MODE" in json.dumps(data):
            entry.mock = True

    for path, data in _read("ideas"):
        idea = data.get("idea")
        if not idea:
            continue
        entry = entry_for(idea, path)
        entry.artifacts.append("screen")
        assessment = data.get("assessment") or {}
        if isinstance(assessment, dict):
            entry.intake = bool(data.get("intake"))
            entry.verdict = str(assessment.get("verdict") or "")
            score = assessment.get("overall_score")
            entry.score = score if isinstance(score, int) else entry.score
            if assessment.get("mock"):
                entry.mock = True

    for path, data in _read("levels"):
        idea = data.get("idea")
        if not idea:
            continue
        entry = entry_for(idea, path)
        entry.artifacts.append("level")
        classification = data.get("classification") or {}
        if isinstance(classification, dict):
            entry.level = str(classification.get("level") or "")
            entry.level_label = str(classification.get("level_label") or "")

    for path, data in _read("reviews"):
        idea = data.get("idea") or data.get("curriculum_text")
        if not idea:
            continue
        entry_for(idea, path).artifacts.append("review")

    ordered = sorted(found.values(), key=lambda e: e.saved, reverse=True)
    return [e.as_dict() for e in ordered]
