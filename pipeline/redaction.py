"""Redaction for anything written to an execution record.

The run log's first defence is that it stores *references* to inputs and
outputs (file paths under output/) rather than the payloads themselves -- so
a teacher's idea text and a model's full response live in exactly one place
each, under the existing output/ conventions, and the log points at them.

What still goes inline is small: a digest of the inputs, the error message,
and the chain wiring. Those pass through `redact` first, because:

  - an API key can reach an error string (a provider echoing a request, a
    traceback holding os.environ), and run logs get pasted into tickets
  - free-text questionnaire answers are typed by teachers, who put school
    names, their own email, and occasionally a student's name in them

Redaction is deliberately blunt. A false positive costs a reader one lookup
in the referenced file; a false negative puts a credential in a log that
outlives the run.
"""

from __future__ import annotations

import re
from typing import Any

PLACEHOLDER = "[REDACTED]"

# Matched as a case-insensitive substring of a dict key. A key whose name
# claims to hold a secret is redacted whatever its value looks like.
SENSITIVE_KEY_PARTS = (
    "api_key",
    "apikey",
    "secret",
    "token",
    "password",
    "passwd",
    "authorization",
    "auth",
    "credential",
    "private_key",
    "session_id",
    "email",
    "e_mail",
    "phone",
    "address",
    "ssn",
    "dob",
    "date_of_birth",
    "teacher_name",
    "student_name",
    "student_names",
    "school",
    "district",
)

# Value-level patterns, applied to every string regardless of its key.
VALUE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # Anthropic and OpenAI style keys. Checked before the generic rule so the
    # prefix can't be partially matched.
    ("api_key", re.compile(r"\bsk-(?:ant-)?[A-Za-z0-9_\-]{16,}\b")),
    ("bearer", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b", re.IGNORECASE)),
    ("aws_key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("github_token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")),
    ("email", re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")),
    # US-style phone numbers, the shape a teacher would actually type. Guarded
    # on both ends so it can't eat a session count or a dollar figure.
    (
        "phone",
        re.compile(r"(?<![\d\-])(?:\+1[\s.\-]?)?\(?\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}(?![\d\-])"),
    ),
)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in SENSITIVE_KEY_PARTS)


def redact_text(value: str) -> str:
    """Replace every known secret/PII pattern in one string."""
    for _, pattern in VALUE_PATTERNS:
        value = pattern.sub(PLACEHOLDER, value)
    return value


def redact(value: Any, _depth: int = 0) -> Any:
    """Recursively redact a JSON-shaped value.

    Keys are preserved -- only values are replaced -- so the shape of a
    redacted record still tells you what was there.
    """
    if _depth > 24:
        # Defensive: an execution record is written in a `finally`, and a
        # cyclic or pathological structure must not be what stops it.
        return PLACEHOLDER

    if isinstance(value, str):
        return redact_text(value)

    if isinstance(value, dict):
        out: dict[Any, Any] = {}
        for key, item in value.items():
            if isinstance(key, str) and _is_sensitive_key(key):
                out[key] = PLACEHOLDER
            else:
                out[key] = redact(item, _depth + 1)
        return out

    if isinstance(value, (list, tuple)):
        return [redact(item, _depth + 1) for item in value]

    # int, float, bool, None pass through -- no secret survives as a number,
    # and coercing them would corrupt scores the reporting layer reads.
    return value


def summarize_for_log(value: Any, max_chars: int = 200) -> Any:
    """Build the small, redacted digest of an input that goes inline.

    Long strings are truncated to a recognizable head, collections to their
    size. Enough for a reader to recognize the run; the referenced file holds
    the rest.
    """
    if isinstance(value, str):
        redacted = redact_text(value)
        if len(redacted) > max_chars:
            return f"{redacted[:max_chars]}... ({len(redacted)} chars)"
        return redacted

    if isinstance(value, dict):
        if any(isinstance(k, str) and _is_sensitive_key(k) for k in value):
            return {k: summarize_for_log(v, max_chars) if not _is_sensitive_key(str(k))
                    else PLACEHOLDER for k, v in value.items()}
        return {"keys": sorted(str(k) for k in value), "size": len(value)}

    if isinstance(value, (list, tuple)):
        return {"items": len(value)}

    return redact(value)
