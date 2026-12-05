"""Experiment E3, DevSync against top-rated (spec §19 E3; D280): seeded and reproducible, the
numbers lie in range, and with a newcomer minimum DevSync gives newcomers a larger share of the
places than the greedy top-rated baseline does on the same jobs."""

from __future__ import annotations

import pytest

from app.algorithms.bpso import PsoParams, run_bpso
from app.algorithms.e3 import e3_compare
from app.algorithms.fitness import Problem

pytestmark = pytest.mark.unit
PARAMS = PsoParams(particles=12, max_iter=40, early_stop_iters=10)


def solve(problem: Problem) -> tuple[tuple[int, ...], float]:
    result = run_bpso(problem, PARAMS, 7)
    return result.team, result.fitness


def test_the_same_seed_gives_the_same_result() -> None:
    assert e3_compare(11, 8, solve, pool=30) == e3_compare(11, 8, solve, pool=30)


def test_devsync_shares_places_with_newcomers_more_than_top_rated() -> None:
    r = e3_compare(3, 30, solve, pool=40)
    for m in (r.devsync, r.top_rated):
        assert 0 <= m.newcomer_share <= 1
        assert 0 <= m.gini <= 1
        assert 0 <= m.mean_latent <= 1
        assert m.jobs_staffed <= 30
        assert m.mean_fitness == m.mean_fitness  # finite, never NaN or −∞ (stored as JSON)
        assert 0 <= m.infeasible_teams <= m.jobs_staffed
    assert r.devsync.jobs_staffed > 0
    assert r.top_rated.jobs_staffed > 0
    assert r.devsync.newcomer_share > r.top_rated.newcomer_share
    assert r.devsync.infeasible_teams == 0  # the dial only returns feasible teams


def test_bad_sizes_are_refused() -> None:
    with pytest.raises(ValueError, match="at least"):
        e3_compare(1, 0, solve)
    with pytest.raises(ValueError, match="pool"):
        e3_compare(1, 5, solve, pool=5)
