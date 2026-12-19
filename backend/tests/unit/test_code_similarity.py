"""Code similarity (D331): renaming, comments and layout hide nothing; different solutions stay
apart; the winnowing guarantee holds; hostile sources cost no more than their length."""

from __future__ import annotations

import time
from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms import code_similarity as cs
from app.core.coding_rules import CODING_LANGUAGES, SIMILARITY_MIN_TOKENS, SIMILARITY_THRESHOLD

pytestmark = pytest.mark.unit

ORIGINAL = '''
def balanced(text):
    """Is every bracket closed?"""
    pairs = {")": "(", "]": "[", "}": "{"}
    stack = []
    for ch in text:
        if ch in pairs.values():
            stack.append(ch)
        elif ch in pairs:
            if not stack or stack.pop() != pairs[ch]:
                return False
    return not stack

print("yes" if balanced(input()) else "no")
'''
RENAMED = """
# my own work
def check(line):
    "Checks the line"
    table = {'a': 'b',   'c': 'd', 'e': 'f'}   # brackets
    seen = []
    for c in line:
        if c in table.values():
            seen.append(c)

        elif c in table:
            if not seen or seen.pop() != table[c]:
                return False
    return not seen
print('YES' if check(input()) else 'NO')
"""
OTHER = """
import re
s = input()
before = None
while before != s:
    before, s = s, re.sub(r"\\(\\)|\\[\\]|\\{\\}", "", s)
total = 0
for i in range(len(s)):
    total += 1
    if total > 100:
        break
print({0: "yes"}.get(total, "no"))
"""


def _alike(a: str, b: str, language: str = "python") -> Decimal:
    return cs.similarity(cs.fingerprint(a, language), cs.fingerprint(b, language))


def _match(a: str, b: str) -> bool:
    return cs.is_match(
        cs.fingerprint(a, "python"), cs.fingerprint(b, "python"),
        threshold=SIMILARITY_THRESHOLD, min_tokens=SIMILARITY_MIN_TOKENS,
    )  # fmt: skip


def test_the_method_is_the_published_one() -> None:
    assert (cs.GRAM, cs.WINDOW) == (5, 4)
    assert {lang.key for lang in CODING_LANGUAGES.values()} == cs.LANGUAGES


def test_a_renamed_copy_matches_and_a_different_solution_does_not() -> None:
    assert _alike(ORIGINAL, RENAMED) == 1
    assert _match(ORIGINAL, RENAMED)
    assert _alike(ORIGINAL, OTHER) < Decimal("0.3")
    assert not _match(ORIGINAL, OTHER)


def test_short_solutions_never_match() -> None:
    short = "print(sum(map(int, input().split())))"
    assert _alike(short, short) == 1
    assert not _match(short, short)
    tokens = ["ID"] * SIMILARITY_MIN_TOKENS
    enough = cs.Fingerprint(len(tokens), cs.winnow(tokens))
    below = cs.Fingerprint(len(tokens) - 1, enough.prints)
    for pair, expected in (((enough, enough), True), ((enough, below), False)):
        assert cs.is_match(*pair, threshold=Decimal(1), min_tokens=len(tokens)) is expected


def test_the_threshold_itself_matches() -> None:
    a = cs.Fingerprint(100, frozenset(range(17)))
    b = cs.Fingerprint(100, frozenset(range(20)))
    assert cs.similarity(a, b) == Decimal("0.85")
    assert cs.is_match(a, b, threshold=SIMILARITY_THRESHOLD, min_tokens=60)
    assert not cs.is_match(a, cs.Fingerprint(100, frozenset(range(21))),
                           threshold=SIMILARITY_THRESHOLD, min_tokens=60)  # fmt: skip


@pytest.mark.parametrize(
    ("language", "source", "tokens"),
    [
        ("python", "x = rb'a#b' # c", ["ID", "=", "LIT"]),
        ("python", 'f("""a\n"b" #""", 1.5e3)', ["ID", "(", "LIT", ",", "LIT", ")"]),
        ("python", "if a != b: return None", ["if", "ID", "!=", "ID", ":", "return", "None"]),
        ("javascript", "const f = (a) => `x ${a}`; // c", [
            "const", "ID", "=", "(", "ID", ")", "=>", "LIT", ";"]),
        ("javascript", "/* a\n b */ i++", ["ID", "++"]),
        ("cpp", 'auto s = R"x(a)"b)x"; /* open', ["auto", "ID", "=", "LIT", ";"]),
        ("cpp", "std::cout << 'a' << \"b\\\"c\";", [
            "ID", "::", "ID", "<<", "LIT", "<<", "LIT", ";"]),
        ("python", "'unfinished\nx", ["LIT", "ID"]),
        ("python", "'''unfinished\nx", ["LIT"]),
        ("python", "", []),
    ],
)  # fmt: skip
def test_tokens(language: str, source: str, tokens: list[str]) -> None:
    assert cs.normalise(source, language) == tokens


def test_nothing_to_compare_is_no_similarity() -> None:
    assert _alike("", "") == 0
    assert _alike("a = 1", ORIGINAL) == 0  # under one 5-gram
    assert len(cs.fingerprint("a = 1 + 2", "python").prints) == 1


@pytest.mark.parametrize("language", sorted(cs.LANGUAGES))
@pytest.mark.parametrize("piece", ['"""', "'''", "/*", '"', "`", 'R"(', 'R"', "\\", "'\\", "#"])
def test_hostile_sources_take_linear_time(language: str, piece: str) -> None:
    source = (piece * 65_536)[:65_536]
    started = time.perf_counter()
    cs.fingerprint(source, language)
    assert time.perf_counter() - started < 2


code = st.text(alphabet="ab1 \n\"'#/*()=+`\\R", max_size=200)
language = st.sampled_from(sorted(cs.LANGUAGES))


@given(code, code, language)
def test_similarity_is_symmetric_and_bounded(a: str, b: str, lang: str) -> None:
    x, y = cs.fingerprint(a, lang), cs.fingerprint(b, lang)
    assert cs.similarity(x, y) == cs.similarity(y, x)
    assert 0 <= cs.similarity(x, y) <= 1
    assert cs.similarity(x, x) == (1 if x.prints else 0)


tokens_list = st.lists(st.sampled_from(["ID", "LIT", "(", ")", "=", "for"]), max_size=40)


@given(tokens_list, tokens_list, tokens_list, tokens_list,
       st.lists(st.sampled_from(["ID", "LIT", "+", "if"]), min_size=8, max_size=30))  # fmt: skip
def test_eight_shared_tokens_always_share_a_fingerprint(
    a: list[str], b: list[str], c: list[str], d: list[str], shared: list[str]
) -> None:
    assert cs.winnow(a + shared + b) & cs.winnow(c + shared + d)
