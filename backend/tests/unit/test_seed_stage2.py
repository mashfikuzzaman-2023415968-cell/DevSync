"""Stage-2 demo seed data (spec §18.4, DECISIONS D93): deterministic persona histories with
readable, unique project names, and a golden fixture that keeps every ordering-system bidder
eligible and the §18.1 stories true."""

from __future__ import annotations

import itertools
import json
import uuid
from datetime import datetime, timedelta
from decimal import Decimal

import pytest

from app.algorithms import code_similarity as cs
from app.algorithms.weeks import DHAKA
from app.core.coding_rules import (
    CODING_LANGUAGES,
    SIMILARITY_THRESHOLD,
    STDIN_MAX_BYTES,
    problem_with_tests,
    utf8_size,
)
from app.core.github_rules import stats_by_member
from app.services.github_sync import as_events
from scripts import seed_demo, seed_integrations

pytestmark = pytest.mark.unit

BIDDERS = ["arif", "nusrat", "tanvir", "farhan", "sadia", "rafi", "zahid", "imran", "shakib"]


def test_stage2_market_is_deterministic() -> None:
    a, b = seed_demo.stage2_market(), seed_demo.stage2_market()
    assert a == b
    assert {d.key for d in a.developers} == {*BIDDERS, "rafsan"}


def test_every_persona_is_a_seeded_developer() -> None:
    keys = {d.key for d in seed_demo.stage2_market().developers}
    assert keys <= set(seed_demo.EXPERIENCED) | set(seed_demo.NEWCOMERS)


def test_project_labels_are_unique_and_readable() -> None:
    used: set[str] = set()
    labels = [seed_demo._label("FRONTEND", used, n) for n in range(10)]
    assert len(set(labels)) == 10
    assert labels[0] == "Clinic booking site"
    assert labels[4] == "Clinic booking site (2)"
    assert all(0 < len(label) <= 120 for label in labels)


def test_golden_fixture_keeps_bidders_eligible_and_stories_true() -> None:
    golden = json.loads(seed_demo.GOLDEN_FILE.read_text(encoding="utf-8"))
    for key in BIDDERS:
        assert Decimal(golden[key]["p"]) >= Decimal("0.45"), key
        assert Decimal(golden[key]["c"]) >= Decimal("0.40"), key
    assert golden["imran"]["mu"] == "0.000"
    assert (golden["arif"]["completed_projects"], golden["arif"]["distinct_clients"]) == (8, 5)
    assert golden["zahid"]["completed_projects"] == 3  # not a newcomer (D93)
    assert golden["rafsan"]["completed_projects"] == 1
    assert min(golden, key=lambda k: golden[k]["t"]) == "shakib"


def test_repair_demo_bids_cover_every_slot_and_leave_a_replacement() -> None:
    """Every place has a bidder, the declining place has a second bidder to replace them, and
    every bidder is an experienced, seeded developer (no newcomer evidence needed)."""
    slots = {slot for _slug, slot, _d, _p in seed_demo.REPAIR_BIDS}
    assert slots == set(seed_demo.REPAIR_SLOTS)
    testing = [b for b in seed_demo.REPAIR_BIDS if b[1] == seed_demo.REPAIR_DECLINES_SLOT]
    assert len(testing) >= 2
    for slug, _slot, days, price in seed_demo.REPAIR_BIDS:
        assert slug in seed_demo.EXPERIENCED
        assert slug not in seed_demo.NEWCOMERS
        assert 0 < days <= 30
        assert price > 0


def test_repair_demo_fits_its_budget_and_avoids_the_ordering_period() -> None:
    """The cheapest full team is within the budget, and the project starts long after the
    ordering project's 30 days, so no reservation overlaps it (D116 stays unchanged)."""
    cheapest: dict[str, int] = {}
    for _slug, slot, _days, price in seed_demo.REPAIR_BIDS:
        cheapest[slot] = min(price, cheapest.get(slot, price))
    assert sum(cheapest.values()) < 12_000_000
    assert seed_demo.REPAIR_START_DAYS > 3 + 30 + 30
    skills = {s for *_rest, needs in seed_demo.REPAIR_PLAN for s in needs}
    assert skills == set(seed_demo.REPAIR_SLOTS)
    assert sum(share for _n, _d, share, _p, _s in seed_demo.REPAIR_PLAN) == 10_000


# ------------------------------------------------------------------- Phase 13 (D327, D342, D362)

CHALLENGES = seed_integrations.load_challenges()


def test_the_seeded_challenges_are_the_planned_six_within_every_limit() -> None:
    assert [(c["skill"], c["purpose"], c["title"]) for c in CHALLENGES] == [
        ("FastAPI", "PRACTICE", "Sum of a list"),
        ("FastAPI", "ASSESSMENT", "Merge overlapping intervals"),
        ("FastAPI", "ASSESSMENT", "Top k frequent words"),
        ("Node.js", "PRACTICE", "Reverse the words"),
        ("Node.js", "ASSESSMENT", "Balanced brackets"),
        ("Node.js", "ASSESSMENT", "Group anagrams"),
    ]
    for c in CHALLENGES:
        hidden = [t["hidden"] for t in c["tests"]]
        assert hidden == [False] * 2 + [True] * (4 if c["purpose"] == "ASSESSMENT" else 3)
        assert problem_with_tests(hidden) is None
        language = {"FastAPI": "python", "Node.js": "javascript"}[c["skill"]]
        assert CODING_LANGUAGES[c["language_id"]].key == language
        for t in c["tests"]:
            assert max(utf8_size(t["stdin"]), utf8_size(t["expected_stdout"])) <= STDIN_MAX_BYTES


def test_the_seeded_solutions_do_not_look_like_each_other() -> None:
    """FR-SKILL: independent solutions stay below the similarity threshold (D331)."""
    prints = [
        cs.fingerprint(c["solution"], "javascript" if c["skill"] == "Node.js" else "python")
        for c in CHALLENGES
    ]
    for a, b in itertools.combinations(prints, 2):
        assert cs.similarity(a, b) < SIMILARITY_THRESHOLD


def test_the_recorded_github_data_follows_the_story_and_never_the_future() -> None:
    ids = {slug: uuid.uuid4() for slug in ("arif", "farhan", "nusrat", "imran")}
    project, start = uuid.uuid4(), datetime(2026, 12, 8, tzinfo=DHAKA)
    day12 = start + timedelta(days=12, hours=9)
    rows = seed_integrations.recorded_events(project, ids, start, day12)
    keys = [(r.kind, r.external_id) for r in rows]
    assert len(set(keys)) == len(keys)
    assert all(start <= r.occurred_at <= day12 for r in rows)
    assert all((r.merged_at is not None) == (r.state == "MERGED") for r in rows)
    stats = stats_by_member(as_events(rows), start)
    merged = {slug: stats[uid].merged_prs for slug, uid in ids.items()}
    assert merged == {"arif": 3, "farhan": 3, "nusrat": 1, "imran": 1}
    # Nusrat's last activity stays on day 3 (INACTIVE_MEMBER, §18.2).
    last = max(r.occurred_at for r in rows if r.developer_id == ids["nusrat"])
    assert last < start + timedelta(days=4)
    early = start + timedelta(days=5)
    some = seed_integrations.recorded_events(project, ids, start, early)
    assert some
    assert all(r.occurred_at <= early and (r.merged_at or early) <= early for r in some)
