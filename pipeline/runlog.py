"""Execution records for skill runs.

One record per attempted skill execution, successful or not. Each carries:

  execution_id   uuid4 hex, unique per attempt (a retry is a new execution)
  skill          id, version, and behaviour fingerprint (see registry.Skill)
  status         succeeded | failed | skipped
  timing         started_at, ended_at, duration_ms
  error          null, or {code, type, message, details}
  inputs         reference to the saved input, plus a small redacted digest
  outputs        reference to the saved output, plus any business artifacts
  chain          null, or which chain/step this execution was part of

Storage follows the convention the rest of this pipeline already uses: files
under output/ are the source of truth, and db/ mirrors them for reporting.
A record is written to output/executions/<execution_id>.json and appended to
output/executions/index.jsonl, which is the cheap thing to tail or load.

On payloads and redaction. The record itself holds no payloads -- only paths
and a truncated digest -- so the teacher's idea text and the model's response
each live in one place. The executor does save a debugging copy of the input
and output beside the record, and those copies are redacted
(pipeline/redaction.py): they exist to explain a failure, and nothing about a
curriculum is lost by masking an email address or an API key. The deliverables
the pipeline already wrote (output/ideas/, output/roadmaps/, ...) are left
exactly as they are and linked as `artifacts`.
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import redaction
from .io import OUTPUT_DIR

EXECUTIONS_DIR = OUTPUT_DIR / "executions"
INDEX_PATH = EXECUTIONS_DIR / "index.jsonl"

STATUS_SUCCEEDED = "succeeded"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"


def new_execution_id() -> str:
    return uuid.uuid4().hex


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.replace(microsecond=0).isoformat()


def relative_ref(path: Path) -> str:
    """Store paths relative to the project root so records stay portable."""
    try:
        return str(path.relative_to(OUTPUT_DIR.parent)).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")


_relative = relative_ref


def execution_dir(execution_id: str) -> Path:
    return EXECUTIONS_DIR / execution_id


def save_payload(execution_id: str, name: str, payload: Any) -> str:
    """Write a redacted debugging copy of a payload; return its reference."""
    directory = execution_dir(execution_id)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.json"
    path.write_text(
        json.dumps(redaction.redact(payload), indent=2, default=str), encoding="utf-8"
    )
    return _relative(path)


def build_record(
    *,
    execution_id: str,
    skill_id: str,
    skill_version: str,
    skill_fingerprint: str,
    toolchain: str,
    status: str,
    started_at: datetime,
    ended_at: datetime,
    inputs: Any = None,
    input_ref: str | None = None,
    output_ref: str | None = None,
    artifacts: list[str] | None = None,
    error: BaseException | None = None,
    error_code: str | None = None,
    error_details: list[str] | None = None,
    chain: dict[str, Any] | None = None,
    provider: str | None = None,
    note: str | None = None,
) -> dict[str, Any]:
    record: dict[str, Any] = {
        "execution_id": execution_id,
        "skill": {
            "id": skill_id,
            "version": skill_version,
            "fingerprint": skill_fingerprint,
            "toolchain": toolchain,
        },
        "status": status,
        "timing": {
            "started_at": _iso(started_at),
            "ended_at": _iso(ended_at),
            "duration_ms": int((ended_at - started_at).total_seconds() * 1000),
        },
        "error": None,
        "inputs": {
            "ref": input_ref,
            # Small, redacted, and inline so `index.jsonl` alone is enough to
            # recognize a run without opening the referenced file.
            "digest": redaction.summarize_for_log(inputs) if inputs is not None else None,
        },
        "outputs": {
            "ref": output_ref,
            "artifacts": artifacts or [],
        },
        "chain": chain,
        "environment": {
            "mock_mode": os.environ.get("MOCK_MODE") == "1",
            "provider": provider,
        },
    }

    if error is not None:
        record["error"] = {
            "code": error_code or getattr(error, "code", "unknown"),
            "type": type(error).__name__,
            "message": redaction.redact_text(str(error)),
            "details": [redaction.redact_text(d) for d in (error_details or [])],
        }

    if note:
        record["note"] = redaction.redact_text(note)

    return record


def save(record: dict[str, Any]) -> Path:
    """Persist a record and append it to the index.

    The per-execution file is written first: if appending to the index fails,
    the record still exists on disk and db/backfill.py can find it by walking
    the directory.
    """
    EXECUTIONS_DIR.mkdir(parents=True, exist_ok=True)
    path = EXECUTIONS_DIR / f"{record['execution_id']}.json"
    path.write_text(json.dumps(record, indent=2, default=str), encoding="utf-8")

    with INDEX_PATH.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, default=str) + "\n")

    return path


def load(execution_id: str) -> dict[str, Any]:
    path = EXECUTIONS_DIR / f"{execution_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"No execution record for {execution_id}")
    return json.loads(path.read_text(encoding="utf-8"))


def recent(limit: int = 20, *, chain_id: str | None = None) -> list[dict[str, Any]]:
    """Most recent executions, newest first, read from the index."""
    if not INDEX_PATH.is_file():
        return []

    numbered: list[tuple[int, dict[str, Any]]] = []
    for position, line in enumerate(INDEX_PATH.read_text(encoding="utf-8").splitlines()):
        line = line.strip()
        if not line:
            continue
        try:
            numbered.append((position, json.loads(line)))
        except json.JSONDecodeError:
            # A partially-written final line shouldn't make the whole log
            # unreadable; the per-execution files remain authoritative.
            continue

    if chain_id is not None:
        numbered = [
            (p, r) for p, r in numbered if (r.get("chain") or {}).get("chain_id") == chain_id
        ]

    # `started_at` has second resolution, so runs in the same second tie. The
    # index is append-only, so a later line is the later run -- position is
    # the tiebreak that keeps "newest first" actually newest.
    numbered.sort(
        key=lambda item: (item[1].get("timing", {}).get("started_at", ""), item[0]),
        reverse=True,
    )
    return [record for _, record in numbered[:limit]]


def resolve_ref(ref: str) -> Path:
    """Inverse of relative_ref: a stored reference back to a real path."""
    path = Path(ref)
    return path if path.is_absolute() else OUTPUT_DIR.parent / path


def load_payload(ref: str | None) -> Any:
    """Read a referenced payload, or None if it was never written."""
    if not ref:
        return None
    path = resolve_ref(ref)
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))
