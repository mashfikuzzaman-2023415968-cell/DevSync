"""Γⁿ and Γₘⁿ from real evidence (spec §9.1.4–9.1.5; D228, D244; FR-REP-2).

The plan's worked example (`docs/plans/phase-11.md`), every edge (no expected weeks, no replies,
no DONE tasks, no assigned tasks, no client review, no peer reviews), the reply score's 24/72-hour
boundaries, and properties: every result stays in [0, 1] and more evidence never lowers it.
Modules: `app.algorithms.communication`, `app.algorithms.teamwork`.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.algorithms import communication as comm
from app.algorithms import teamwork as team

pytestmark = pytest.mark.unit
H = 3600
Q = Decimal("0.0001")


def q(value: Decimal) -> Decimal:
    return value.quantize(Q)


def test_FR_REP_2_the_worked_example() -> None:  # noqa: N802
    ev = comm.CommunicationEvidence(
        expected_weeks=3, on_time_checkins=2, reply_seconds=(30 * H, 36 * H, 40 * H),
        done_tasks=4, done_kept=3, started_on_time=True,
    )  # fmt: skip
    assert q(comm.reply_score(ev.reply_seconds)) == Decimal("0.7500")
    assert comm.claims_match(4, 3, True) == Decimal("0.875")
    e = comm.evidence_score(ev)
    assert q(e) == Decimal("0.7333")
    assert q(comm.gamma_comm(e, Decimal("0.75"))) == Decimal("0.7400")
    peer = (Decimal("0.8") * 1 + Decimal("0.6") * Decimal("0.75")) / Decimal("1.4")
    assert q(team.gamma_team(peer, team.help_score(3))) == Decimal("0.7893")


@pytest.mark.parametrize(
    ("expected", "on_time", "ratio"),
    [(0, 0, "1"), (4, 0, "0"), (4, 2, "0.5"), (4, 4, "1"), (2, 3, "1")],
)
def test_checkin_ratio(expected: int, on_time: int, ratio: str) -> None:
    assert comm.checkin_ratio(expected, on_time) == Decimal(ratio)


@pytest.mark.parametrize(
    ("seconds", "score"),
    [
        ((), "0.5"),
        ((0,), "1"),
        ((24 * H,), "1"),
        ((24 * H + 36,), "0.9998"),  # 24.01 h
        ((48 * H,), "0.5"),
        ((72 * H - 36,), "0.0002"),
        ((72 * H,), "0"),
        ((100 * H,), "0"),
        ((10 * H, 100 * H), "0.3542"),  # median 55 h of an even count
    ],
)
def test_reply_score_boundaries(seconds: tuple[int, ...], score: str) -> None:
    assert q(comm.reply_score(seconds)) == Decimal(score).quantize(Q)


@pytest.mark.parametrize(
    ("done", "kept", "started", "score"),
    [
        (0, 0, None, "0.5"),
        (0, 0, True, "0.75"),
        (0, 0, False, "0.25"),
        (4, 4, True, "1"),
        (4, 0, False, "0"),
        (2, 1, None, "0.5"),
    ],
)
def test_claims_match(done: int, kept: int, started: bool | None, score: str) -> None:
    assert comm.claims_match(done, kept, started) == Decimal(score)


def test_without_a_client_review_gamma_is_the_evidence() -> None:
    assert comm.gamma_comm(Decimal("0.42"), None) == Decimal("0.42")


def test_without_peer_reviews_peer_counts_as_half() -> None:
    assert team.gamma_team(None, Decimal(0)) == Decimal("0.4")
    assert team.gamma_team(None, Decimal(1)) == Decimal("0.6")


@pytest.mark.parametrize(
    ("blockers", "reviews", "score"), [(0, 0, "0"), (4, 0, "0.5"), (8, 0, "1"), (20, 3, "1")]
)
def test_help_score(blockers: int, reviews: int, score: str) -> None:
    assert team.help_score(blockers, reviews) == Decimal(score)


@pytest.mark.parametrize(
    "call",
    [
        lambda: comm.checkin_ratio(-1, 0),
        lambda: comm.reply_score([-1]),
        lambda: comm.claims_match(2, 3, True),
        lambda: comm.claims_match(-1, 0, True),
        lambda: comm.gamma_comm(Decimal("1.1"), None),
        lambda: comm.gamma_comm(Decimal("0.5"), Decimal("-0.1")),
        lambda: team.help_score(-1),
        lambda: team.gamma_team(Decimal(2), Decimal(0)),
        lambda: team.gamma_team(None, Decimal("1.5")),
    ],
)
def test_invalid_inputs_are_refused(call: object) -> None:
    with pytest.raises(ValueError, match="must"):
        call()  # type: ignore[operator]


units = st.decimals(min_value=0, max_value=1, places=4)


@pytest.mark.property
@given(
    expected=st.integers(0, 20), on_time=st.integers(0, 25),
    replies=st.lists(st.integers(0, 200 * H), max_size=8),
    done=st.integers(0, 20), kept_share=units, started=st.sampled_from([True, False, None]),
    r=st.one_of(st.none(), units),
)  # fmt: skip
def test_gamma_comm_stays_in_range(
    *,
    expected: int, on_time: int, replies: list[int], done: int, kept_share: Decimal,
    started: bool | None, r: Decimal | None,
) -> None:  # fmt: skip
    kept = int(kept_share * done)
    ev = comm.CommunicationEvidence(expected, on_time, tuple(replies), done, kept, started)
    e = comm.evidence_score(ev)
    assert Decimal(0) <= e <= 1
    assert Decimal(0) <= comm.gamma_comm(e, r) <= 1


@pytest.mark.property
@given(peer=st.one_of(st.none(), units), blockers=st.integers(0, 30))
def test_gamma_team_stays_in_range_and_help_never_hurts(peer: Decimal | None, blockers: int
                                                        ) -> None:  # fmt: skip
    low = team.gamma_team(peer, team.help_score(blockers))
    high = team.gamma_team(peer, team.help_score(blockers + 1))
    assert Decimal(0) <= low <= high <= 1
