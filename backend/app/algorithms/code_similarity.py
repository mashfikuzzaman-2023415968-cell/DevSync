"""How alike two solutions are (D331): the method of MOSS (Schleimer, Wilkerson and Aiken,
"Winnowing: Local Algorithms for Document Fingerprinting", 2003).

1. Normalise: comments and whitespace go, every identifier becomes `ID` and every literal `LIT`,
   so renaming variables or changing texts and numbers hides nothing.
2. Hash every run of 5 tokens, and keep the smallest hash of every 4 neighbours (winnowing). Two
   sources that share 8 tokens in a row therefore always share a fingerprint.
3. Compare the two sets of fingerprints by Jaccard similarity: shared / all.

The result only asks an admin to look; it decides nothing. The tokenizers are small on purpose:
they need to treat two copies alike, not to understand the language. Every pattern is linear in
the source, also for unfinished strings and comments, as sources come from users.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from typing import Final

GRAM: Final = 5
WINDOW: Final = 4
_PRIME: Final = (1 << 61) - 1
_BASE: Final = 1_000_003

_C_COMMENT = r"//[^\n]*|/\*.*?(?:\*/|\Z)"
_QUOTED = r""""(?:[^"\\\n]|\\.)*"?|'(?:[^'\\\n]|\\.)*'?"""
_NUMBER = r"(?:\d|\.\d)[\w.]*"
_WORD = r"[^\W\d]\w*"
_OPERATOR = r"[-+*/%&|^=<>!]=|\*\*|//|&&|\|\||<<|>>|=>|->|::|\+\+|--|\S"


def _scanner(comment: str, literal: str) -> re.Pattern[str]:
    return re.compile(
        rf"(?P<skip>\s+|{comment})|(?P<lit>{literal}|{_NUMBER})|(?P<word>{_WORD})"
        rf"|(?P<op>{_OPERATOR})",
        re.DOTALL,
    )


_SCANNERS: Final = {
    "python": _scanner(
        r"#[^\n]*",
        r'(?:\b[rRbBuUfF]{1,2})?(?:"""(?:[^\\]|\\.)*?(?:"""|\Z)'
        rf"|'''(?:[^\\]|\\.)*?(?:'''|\Z)|{_QUOTED})",
    ),
    "javascript": _scanner(_C_COMMENT, rf"`(?:[^`\\]|\\.)*`?|{_QUOTED}"),
    "cpp": _scanner(_C_COMMENT, rf'\bR"(?P<d>[^()\\\s]{{0,16}})\(.*?(?:\)(?P=d)"|\Z)|{_QUOTED}'),
}


def _words(text: str) -> frozenset[str]:
    return frozenset(text.split())


_KEYWORDS: Final = {
    "python": _words(
        "and as assert async await break class continue def del elif else except False finally for "
        "from global if import in is lambda None nonlocal not or pass raise return True try while "
        "with yield"
    ),
    "javascript": _words(
        "async await break case catch class const continue default delete do else export extends "
        "false finally for function if import in instanceof let new null of return super switch "
        "this throw true try typeof undefined var void while yield"
    ),
    "cpp": _words(
        "auto bool break case catch char class const constexpr continue default delete do double "
        "else enum false float for if include int long namespace new nullptr operator private "
        "protected public return short signed sizeof static struct switch template this throw true "
        "try typedef typename unsigned using virtual void while"
    ),
}
LANGUAGES: Final = frozenset(_SCANNERS)


@dataclass(frozen=True)
class Fingerprint:
    tokens: int
    prints: frozenset[int]


def _tokens(source: str, language: str) -> Iterator[str]:
    keywords = _KEYWORDS[language]
    for m in _SCANNERS[language].finditer(source):
        if m.lastgroup == "word":
            yield m.group() if m.group() in keywords else "ID"
        elif m.group("lit") is not None:
            yield "LIT"
        elif m.group("op") is not None:
            yield m.group()


def normalise(source: str, language: str) -> list[str]:
    """The tokens that are compared; `language` is a `CODING_LANGUAGES` key."""
    return list(_tokens(source, language))


@lru_cache(maxsize=4096)
def _token_value(token: str) -> int:
    """The same on every machine and in every process, unlike Python's `hash` of a text."""
    digest = hashlib.blake2b(token.encode("utf-8", "surrogatepass"), digest_size=8).digest()
    return int.from_bytes(digest, "big") % _PRIME


def winnow(tokens: list[str]) -> frozenset[int]:
    """The fingerprints: the smallest hash of each window of neighbouring 5-grams."""
    values = [_token_value(t) for t in tokens]
    grams: list[int] = []
    for start in range(len(values) - GRAM + 1):
        h = 0
        for v in values[start : start + GRAM]:
            h = (h * _BASE + v) % _PRIME
        grams.append(h)
    if not grams:
        return frozenset()
    return frozenset(
        min(grams[start : start + WINDOW]) for start in range(max(1, len(grams) - WINDOW + 1))
    )


def fingerprint(source: str, language: str) -> Fingerprint:
    tokens = normalise(source, language)
    return Fingerprint(len(tokens), winnow(tokens))


def similarity(a: Fingerprint, b: Fingerprint) -> Decimal:
    """Jaccard similarity of the fingerprints, 0 to 1; 0 when either source has none."""
    if not a.prints or not b.prints:
        return Decimal(0)
    shared = len(a.prints & b.prints)
    return Decimal(shared) / Decimal(len(a.prints) + len(b.prints) - shared)


def is_match(a: Fingerprint, b: Fingerprint, *, threshold: Decimal, min_tokens: int) -> bool:
    """Alike enough for an admin to look. Short solutions converge naturally, so both sides need
    `min_tokens`."""
    return min(a.tokens, b.tokens) >= min_tokens and similarity(a, b) >= threshold
