"""What public review text may not contain (§25.3.5, policy 12.1; pure, no I/O).

Credentials and private information are refused before anything is saved, with the words to
remove. The patterns are narrow on purpose: versions, amounts, dates, links and order numbers
pass. They don't judge opinions; a harsh review is not a content problem."""

from __future__ import annotations

import enum
import re
from dataclasses import dataclass


class ProblemKind(enum.StrEnum):
    CREDENTIAL = "CREDENTIAL"
    EMAIL = "EMAIL"
    PHONE = "PHONE"
    ID_NUMBER = "ID_NUMBER"


@dataclass(frozen=True)
class ContentProblem:
    kind: ProblemKind
    words: str


# Every quantifier is bounded, so a long text can't make a pattern run away.
_CREDENTIAL = (
    re.compile(r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{16,255}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{16,255}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,255}"),
    re.compile(r"\bAKIA[A-Z0-9]{16}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,255}"),
    re.compile(r"\b(?:password|passwd|pwd)\s{0,3}[:=]\s{0,3}\S{1,100}", re.IGNORECASE),
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]{1,63}(?:\.[A-Za-z0-9-]{1,63}){1,5}")
_SEP = r"[ \-]?"
# +<country> with 8–15 digits, or a Bangladeshi mobile number (01[3-9] and eight more digits).
_PHONE = re.compile(
    rf"(?<![\w+])(?:\+\d(?:{_SEP}\d){{7,14}}|(?:00)?(?:880{_SEP})?0?1[3-9](?:{_SEP}\d){{8}})(?!\d)"
)
# National ID numbers have 10, 13 or 17 digits. A comma or point beside them means an amount.
_ID = re.compile(r"(?<![\w.,/=+-])(?:\d{17}|\d{13}|\d{10})(?![\w/]|[.,]\d)")
_URL = re.compile(r"https?://\S{1,2000}", re.IGNORECASE)


def find_problems(text: str) -> list[ContentProblem]:
    """Every problem in reading order, each stretch of text once."""
    found: list[tuple[int, int, ContentProblem]] = []

    def add(kind: ProblemKind, pattern: re.Pattern[str], source: str) -> None:
        for m in pattern.finditer(source):
            if any(m.start() < end and start < m.end() for start, end, _p in found):
                continue
            found.append((m.start(), m.end(), ContentProblem(kind, m.group())))

    for pattern in _CREDENTIAL:
        add(ProblemKind.CREDENTIAL, pattern, text)
    add(ProblemKind.EMAIL, _EMAIL, text)
    # Digits inside a link are an address, not a phone number; blanked at the same length.
    no_links = _URL.sub(lambda m: " " * len(m.group()), text)
    add(ProblemKind.PHONE, _PHONE, no_links)
    add(ProblemKind.ID_NUMBER, _ID, no_links)
    return [p for _start, _end, p in sorted(found, key=lambda f: f[0])]


_WHAT = {
    ProblemKind.CREDENTIAL: "a password or key",
    ProblemKind.EMAIL: "an email address",
    ProblemKind.PHONE: "a phone number",
    ProblemKind.ID_NUMBER: "a number that looks like a national ID",
}


def message(problems: list[ContentProblem]) -> str:
    """What to remove, without repeating the secret itself (it would land in logs)."""
    kinds = list(dict.fromkeys(_WHAT[p.kind] for p in problems))
    listed = kinds[0] if len(kinds) == 1 else f"{', '.join(kinds[:-1])} and {kinds[-1]}"
    return f"Remove {listed}. This text is public."
