"""The content rules every multiple-choice question meets (spec §7.2, §13.2; D281). PURE.

Shared by the bank build (`scripts/build_question_bank.py`) and the admin CSV import, so a
question is judged the same way wherever it comes from. Pipeline concerns (status, source,
review records, execution checks) stay with the build script.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MAX_SNIPPET_LINES = 25
MAX_SNIPPET_CHARS = 1500
MAX_EXPLANATION = 600
TEXT_RANGE = (5, 1000)
BANNED_OPTIONS = re.compile(r"\b(all|none|both|neither) of (the )?(above|these)\b", re.IGNORECASE)
SCRIPT_TAG = re.compile(r"<\s*script", re.IGNORECASE)


def normalise(text: str) -> str:
    """NFC, lower case, punctuation as spaces, single spaces: for distinctness and duplicates."""
    text = unicodedata.normalize("NFC", text).lower()
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", text)).strip()


def content_errors(q: dict[str, Any]) -> list[str]:
    """Every content problem with one question (`text`, `options`, `correct_index`,
    `difficulty`, optional `code_snippet` and `explanation`), in words; [] when it is fine."""
    errors: list[str] = []
    if q.get("difficulty") not in (1, 2, 3):
        errors.append("difficulty must be 1, 2 or 3")
    text = q.get("text")
    if not isinstance(text, str) or not TEXT_RANGE[0] <= len(text) <= TEXT_RANGE[1]:
        errors.append("text must be 5–1000 characters")
    snippet = q.get("code_snippet")
    if snippet is not None:
        if not isinstance(snippet, str) or len(snippet) > MAX_SNIPPET_CHARS:
            errors.append("code_snippet must be text of at most 1,500 characters")
        elif len(snippet.rstrip("\n").split("\n")) > MAX_SNIPPET_LINES:
            errors.append(f"code_snippet longer than {MAX_SNIPPET_LINES} lines")
        elif SCRIPT_TAG.search(snippet):
            errors.append("code_snippet must not contain a script tag")
    options = q.get("options")
    if not isinstance(options, list) or len(options) != 4:  # noqa: PLR2004 - always four
        errors.append("exactly 4 options")
    elif any(not isinstance(o, str) or not o.strip() for o in options):
        errors.append("options must be non-empty text")
    else:
        if len({normalise(o) for o in options}) != 4:  # noqa: PLR2004
            errors.append("options must be distinct")
        errors += [f"banned option wording: {o!r}" for o in options if BANNED_OPTIONS.search(o)]
    if q.get("correct_index") not in (0, 1, 2, 3):
        errors.append("correct_index must be 0–3")
    explanation = q.get("explanation")
    if explanation is not None and (
        not isinstance(explanation, str) or len(explanation) > MAX_EXPLANATION
    ):
        errors.append("explanation must be text of at most 600 characters")
    return errors
