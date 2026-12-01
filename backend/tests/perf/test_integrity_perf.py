"""`integrity.scan` at scale (spec §11 "integrity.scan 10 min", plan "Tests by layer: perf"):
every rule `integrity.findings` runs (R1–R4, B1–B3, self-dealing) over a market of 5,000 reviews,
1,500 completed projects and 20,000 bids finishes well inside the job's 10-minute limit
(asserted: under 10 seconds, the median of 3 runs after a warm-up). The data is synthetic and
seeded; the rule functions are the ones the job calls.

Modules driven: `app/algorithms/integrity.py`, `app/services/integrity.py` (`findings`).
"""

from __future__ import annotations

import statistics
import time
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import numpy as np
import pytest

from app.algorithms import integrity as ig
from app.services import integrity

pytestmark = pytest.mark.perf

NOW = datetime(2026, 12, 1, tzinfo=UTC)
CLIENTS, DEVS, PROJECTS, REVIEWS, BIDS = 500, 2_000, 1_500, 5_000, 20_000
LIMIT_SECONDS = 10


def _market(seed: int = 2026) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    clients = [f"c{i}" for i in range(CLIENTS)]
    devs = [f"d{i}" for i in range(DEVS)]
    people = clients + devs

    def when(max_days: int) -> datetime:
        return NOW - timedelta(days=int(rng.integers(1, max_days)))

    projects, teams, pairs = [], [], []
    for p in range(PROJECTS):
        client = clients[int(rng.integers(CLIENTS))]
        team = tuple(devs[int(i)] for i in rng.choice(DEVS, size=3, replace=False))
        stars = {d: tuple(Decimal(int(rng.integers(3, 6))) / 5 for _ in range(3)) for d in team}
        projects.append(ig.ClientProject(f"p{p}", client, when(700), stars))
        peers = tuple(Decimal(int(rng.integers(2, 6))) / 5 for _ in range(6))
        teams.append(ig.TeamEvidence(f"p{p}", team, peers, Decimal("0.7"), int(rng.integers(3))))
        pairs.extend((client, d) for d in team)
    ratings = [
        ig.Rating(
            f"r{i}",
            people[int(a)],
            people[int(b)],
            Decimal(int(rng.integers(1, 6))),
            when(365),
            f"p{int(rng.integers(PROJECTS))}",
        )
        for i, (a, b) in enumerate(rng.integers(len(people), size=(REVIEWS, 2)))
        if a != b
    ]
    bids = [
        ig.BidRecord(
            f"b{i}",
            f"p{int(rng.integers(PROJECTS))}",
            clients[int(rng.integers(CLIENTS))],
            devs[int(rng.integers(DEVS))],
            when(365),
            bool(rng.random() < 0.1),
            f"n{int(rng.integers(5_000))}",
        )
        for i in range(BIDS)
    ]
    return {
        "projects": projects,
        "teams": teams,
        "ratings": ratings,
        "created": {u: NOW - timedelta(days=int(rng.integers(30, 900))) for u in people},
        "bids": bids,
        "fingerprints": {u: frozenset({f"f{u}"}) for u in people},
        "phones": {u: f"+8801{i:09d}" for i, u in enumerate(people)},
        "pairs": pairs,
    }


def test_every_rule_over_five_thousand_reviews_is_fast() -> None:
    data = _market()
    integrity.findings(data, NOW)  # warm-up
    times = []
    for _ in range(3):
        started = time.perf_counter()
        integrity.findings(data, NOW)
        times.append(time.perf_counter() - started)
    assert statistics.median(times) < LIMIT_SECONDS, times
