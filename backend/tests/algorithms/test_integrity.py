"""§9.15's integrity rules at their boundaries (D230, D248; FR-REV-2).

R1: 2 vs 3 projects, the 60-day window ± a day, a rating just under 4.5, 1 vs 2 other clients.
R2: all-maximum peer scores with Π̂ just under / at 0.6, or a late milestone. R3: rings of 2,
3, 8 and 9 accounts; a ring leaking more than 20 % of its ratings; a ring rating each other 4/5.
R4: 13 vs 14 days old, 2 vs 3 reviews. B1: 3 accounts within 10 minutes vs 10 min + 1 s, by
device and by network. B2: 3 vs 4 withdrawals. B3: 4 vs 5 bids, one vs two clients.
SELF_DEALING: a shared device, phones equal but for the last two digits, and neither.
Module: `app.algorithms.integrity`.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.algorithms import integrity as ig

pytestmark = pytest.mark.unit
NOW = datetime(2026, 12, 1, tzinfo=UTC)
FIVE, FOUR = Decimal(1), Decimal("0.75")
JUST_UNDER = ig.HIGH - Decimal("0.0001")


def proj(i: int, client: str, dev: str, days_ago: int, value: Decimal = FIVE) -> ig.ClientProject:
    return ig.ClientProject(f"p{i}", client, NOW - timedelta(days=days_ago), {dev: (value, value)})


# --------------------------------------------------------------------------- R1


def test_r1_fires_on_three_high_projects_in_60_days() -> None:
    found = ig.r1_repeat_pairs([proj(i, "c", "d", 10 * i) for i in range(1, 4)], NOW)
    assert [f.subject_ids for f in found] == [("c", "d")]
    assert found[0].details["projects"] == ["p1", "p2", "p3"]


@pytest.mark.parametrize(
    ("projects", "fires"),
    [
        ([proj(1, "c", "d", 5), proj(2, "c", "d", 6)], False),  # 2 projects
        ([proj(1, "c", "d", 5), proj(2, "c", "d", 6), proj(3, "c", "d", 60)], True),
        ([proj(1, "c", "d", 5), proj(2, "c", "d", 6), proj(3, "c", "d", 61)], False),
        ([proj(1, "c", "d", 5), proj(2, "c", "d", 6), proj(3, "c", "d", 7, JUST_UNDER)], False),
        ([proj(1, "c", "d", 5), proj(2, "c", "d", 6), proj(3, "c", "d", 7),
          proj(4, "x", "d", 200)], True),  # 1 other client
        ([proj(1, "c", "d", 5), proj(2, "c", "d", 6), proj(3, "c", "d", 7),
          proj(4, "x", "d", 200), proj(5, "y", "d", 300)], False),  # 2 other clients
    ],
)  # fmt: skip
def test_r1_boundaries(projects: list[ig.ClientProject], fires: bool) -> None:
    assert bool(ig.r1_repeat_pairs(projects, NOW)) is fires


# --------------------------------------------------------------------------- R2


@pytest.mark.parametrize(
    ("values", "pi_hat", "late", "fires"),
    [
        ((FIVE, FIVE), Decimal("0.5999"), 0, True),
        ((FIVE, FIVE), Decimal("0.6"), 0, False),
        ((FIVE, FIVE), Decimal("0.9"), 1, True),
        ((FIVE, FOUR), Decimal("0.1"), 2, False),  # not all maximum
        ((FIVE,), Decimal("0.1"), 2, False),  # one peer score isn't a team
        ((FIVE, FIVE), None, 0, False),
    ],
)
def test_r2_boundaries(
    values: tuple[Decimal, ...], pi_hat: Decimal | None, late: int, fires: bool
) -> None:
    team = ig.TeamEvidence("p", ("a", "b"), values, pi_hat, late)
    assert bool(ig.r2_reciprocal_inflation([team])) is fires


# --------------------------------------------------------------------------- R3


def ring(n: int, value: Decimal = FIVE, prefix: str = "u") -> list[ig.Rating]:
    users = [f"{prefix}{i}" for i in range(n)]
    return [
        ig.Rating(f"{a}-{b}", a, b, value, NOW - timedelta(days=3), "p")
        for a in users for b in users if a != b
    ]  # fmt: skip


@pytest.mark.parametrize(("size", "fires"), [(2, False), (3, True), (8, True), (9, False)])
def test_r3_ring_sizes(size: int, fires: bool) -> None:
    found = ig.r3_rings(ring(size), NOW)
    assert bool(found) is fires
    if fires:
        assert len(found[0].subject_ids) == size
        assert found[0].details["edges"]


def test_r3_ignores_a_ring_that_rates_mostly_outside_or_not_highly() -> None:
    leaky = ring(3) + [
        ig.Rating(f"out{i}", "u0", f"x{i}", FOUR, NOW - timedelta(days=2), "q") for i in range(3)
    ]
    assert ig.r3_rings(leaky, NOW) == []  # u0 keeps 2 of 5 ratings inside
    assert ig.r3_rings(ring(4, FOUR), NOW) == []
    old = [ig.Rating(r.review_id, r.reviewer, r.reviewee, r.value, NOW - timedelta(days=400), "p")
           for r in ring(3)]  # fmt: skip
    assert ig.r3_rings(old, NOW) == []


# --------------------------------------------------------------------------- R4


@pytest.mark.parametrize(
    ("age", "reviews", "fires"), [(13, 3, True), (14, 3, False), (13, 2, False)]
)
def test_r4_boundaries(age: int, reviews: int, fires: bool) -> None:
    created = {"new": NOW - timedelta(days=age)}
    ratings = [ig.Rating(f"r{i}", "new", f"t{i}", FIVE, NOW, "p") for i in range(reviews)]
    assert bool(ig.r4_new_accounts(created, ratings, NOW)) is fires


# --------------------------------------------------------------------------- B1–B3


def bid(i: int, dev: str, *, minutes: float = 0, project: str = "p", client: str = "c",
        withdrawn: bool = False, net: str | None = None) -> ig.BidRecord:  # fmt: skip
    return ig.BidRecord(f"b{i}", project, client, dev, NOW + timedelta(minutes=minutes),
                        withdrawn, net)  # fmt: skip


def test_b1_by_device_and_by_network() -> None:
    fps = {d: frozenset({"fp1"}) for d in ("a", "b", "c")}
    within = [bid(1, "a"), bid(2, "b", minutes=5), bid(3, "c", minutes=10)]
    found = ig.b1_coordinated_bids(within, fps)
    assert [f.subject_ids for f in found] == [("a", "b", "c")]
    late = [bid(1, "a"), bid(2, "b", minutes=5), bid(3, "c", minutes=10 + 1 / 60)]
    assert ig.b1_coordinated_bids(late, fps) == []
    by_net = [bid(i, d, net="n1") for i, d in enumerate(("a", "b", "c"))]
    assert ig.b1_coordinated_bids(by_net, {})[0].details["shared"] == "network"
    assert ig.b1_coordinated_bids([bid(1, "a"), bid(2, "b")], fps) == []


@pytest.mark.parametrize(("withdrawn", "fires"), [(3, False), (4, True)])
def test_b2_bid_churn(withdrawn: int, fires: bool) -> None:
    bids = [bid(i, "d", withdrawn=True) for i in range(withdrawn)] + [bid(99, "d")]
    assert bool(ig.b2_bid_churn(bids)) is fires


def test_b3_captive_bidding() -> None:
    five = [bid(i, "d", project=f"p{i}") for i in range(5)]
    assert ig.b3_captive_bidding(five)[0].subject_ids == ("c", "d")
    assert ig.b3_captive_bidding(five[:4]) == []
    assert ig.b3_captive_bidding([*five, bid(9, "d", project="q", client="other")]) == []


# --------------------------------------------------------------------------- self-dealing


def test_self_dealing() -> None:
    fps = {"c": frozenset({"f1"}), "d": frozenset({"f1"}), "e": frozenset({"f2"})}
    phones = {"c": "+8801711000011", "e": "+8801711000099", "f": "+8801811000011"}
    found = ig.self_dealing([("c", "d"), ("c", "e"), ("c", "f"), ("c", "c")], fps, phones)
    assert [(f.subject_ids, f.details["shared_device"], f.details["phone_pattern"])
            for f in found] == [(("c", "d"), True, False), (("c", "e"), False, True)]  # fmt: skip
    assert "+880" not in str(found)  # no phone number in the evidence
    assert not ig.phones_match("+8801711", None)
    assert not ig.phones_match("+88017110000", "+880171100001")
