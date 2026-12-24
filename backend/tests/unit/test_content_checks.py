"""What public review text may not contain (§25.3.5), and what it may: a false alarm would stop
an honest review."""

from __future__ import annotations

import pytest

from app.core.content_checks import ProblemKind, find_problems, message
from app.core.review_types import client_scores

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(
    ("text", "kind"),
    [
        ("-----BEGIN RSA " + "PRIVATE KEY-----", ProblemKind.CREDENTIAL),
        ("use " + "ghp_" + "a1B2" * 9, ProblemKind.CREDENTIAL),
        ("key " + "sk-" + "abcd1234" * 4, ProblemKind.CREDENTIAL),
        ("AKIA" + "ABCDEFGH12345678", ProblemKind.CREDENTIAL),
        ("xoxb-" + "1234567890-abc", ProblemKind.CREDENTIAL),
        ("The Password: hunter2 works", ProblemKind.CREDENTIAL),
        ("password=letmein", ProblemKind.CREDENTIAL),
        ("write to rahim.u+x@example.com.bd now", ProblemKind.EMAIL),
        ("call 01712345678", ProblemKind.PHONE),
        ("call 01712-345678", ProblemKind.PHONE),
        ("call +880 1712 345678.", ProblemKind.PHONE),
        ("call 8801712345678", ProblemKind.PHONE),
        ("call +1 415 555 2671", ProblemKind.PHONE),
        ("NID 1234567890", ProblemKind.ID_NUMBER),
        ("NID 5012345678901.", ProblemKind.ID_NUMBER),
        ("NID 19905012345678901", ProblemKind.ID_NUMBER),
    ],
)
def test_refuses(text: str, kind: ProblemKind) -> None:
    assert [p.kind for p in find_problems(text)] == [kind]


@pytest.mark.parametrize(
    "text",
    [
        "Released v2.10.3 on 21 Dec 2026", "Paid ৳12,500 of 1,00,000", "The password screen broke",
        "See https://example.com/a?page=2 and https://example.com/o/1234567890",
        "Order 123456789 was late", "10.0.0.1:8443", "Took 14 days, not 5 as agreed",
        "We agreed on 2026-12-21 at 10:30", "He never answered. Terrible client!", "",
    ],
)  # fmt: skip
def test_lets_ordinary_text_pass(text: str) -> None:
    assert find_problems(text) == []


def test_the_message_names_what_to_remove_but_not_the_secret() -> None:
    problems = find_problems("mail a@b.co, 01712345678, password=letmein")
    assert [p.kind.value for p in problems] == ["EMAIL", "PHONE", "CREDENTIAL"]
    said = message(problems)
    assert said.startswith("Remove an email address, a phone number and a password or key.")
    assert "letmein" not in said


def test_long_text_is_quick() -> None:
    assert find_problems("1" * 4000) == []
    find_problems("a." * 2000 + "@")


def test_old_client_scores_are_mapped_and_nothing_is_invented() -> None:
    old = client_scores(1, {"clarity": 4, "fairness": 5, "timely_approvals": 3})
    assert old == {"requirement_clarity": 4, "fairness": 5, "payment_reliability": 3}
    new = {"payment_reliability": 5, "communication": 4, "requirement_clarity": 3, "fairness": 2}
    assert client_scores(2, new) == new
    with pytest.raises(ValueError, match="unknown"):
        client_scores(3, new)
