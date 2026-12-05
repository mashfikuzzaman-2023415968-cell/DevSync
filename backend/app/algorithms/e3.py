"""Experiment E3, fairness against top-rated (spec §19 E3; D280). PURE and seeded.

A market of `pool` simulated developers with a latent (true) quality; a newcomer's observed
performance understates it (no history yet), an experienced developer's is close to it. Each of
`jobs` simulated jobs samples candidates from the pool, one skill per slot, and is staffed twice:
by DevSync (the optimiser with the fairness dial, newcomer minimum `min_newcomers`) and by the
baseline (greedy top competency + performance within budget and slots, `baselines.greedy_team`).
Reported per method: newcomer share of places, the Gini coefficient of selection counts over the
whole pool, mean fitness (§9.4, the same function for both) and mean latent quality of the people
picked. The optimiser is injected (`solve`), so tests can use a cheap one.
"""

from __future__ import annotations

import random
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from app.algorithms.baselines import greedy_team
from app.algorithms.fairness import apply_fairness, gini
from app.algorithms.fitness import NEG_INF, Candidate, Problem, fitness, preset_weights

Solve = Callable[[Problem], tuple[tuple[int, ...], float]]
NEWCOMER_SHARE = 0.35


@dataclass(frozen=True)
class SimDev:
    id: str
    latent: float
    competency: float
    teamwork: float
    performance: float
    newcomer: bool


@dataclass(frozen=True)
class MethodResult:
    jobs_staffed: int
    infeasible_teams: int
    places: int
    newcomer_share: float
    gini: float
    mean_fitness: float
    mean_latent: float


@dataclass(frozen=True)
class E3Result:
    seed: int
    jobs: int
    pool: int
    devsync: MethodResult
    top_rated: MethodResult


def _pool(rng: random.Random, n: int) -> list[SimDev]:
    out = []
    for i in range(n):
        latent = rng.uniform(0.35, 0.95)
        newcomer = rng.random() < NEWCOMER_SHARE
        # Observed scores: experienced ones track the latent quality; a newcomer's performance
        # sits near the platform default whatever their real quality (§9.0).
        noise = rng.uniform(-0.08, 0.08)
        perf = 0.5 + rng.uniform(-0.05, 0.05) if newcomer else min(0.95, max(0.3, latent + noise))
        comp = min(0.95, max(0.3, latent + rng.uniform(-0.12, 0.12)))
        out.append(SimDev(f"d{i:04d}", latent, comp, rng.uniform(0.3, 0.95), perf, newcomer))
    return out


def _job(rng: random.Random, pool: list[SimDev], min_newcomers: int) -> Problem:
    n_slots = rng.randint(2, 4)
    slots = {f"s{j}": 1 for j in range(n_slots)}
    picked = rng.sample(pool, k=min(len(pool), rng.randint(3 * n_slots, 5 * n_slots)))
    cands = []
    for i, d in enumerate(picked):
        slot = f"s{i % n_slots}"
        cands.append(Candidate(
            bid_id=f"b{i:03d}", developer_id=d.id, slot_id=slot, competency=d.competency,
            teamwork=d.teamwork, performance=d.performance, days=rng.randint(5, 30),
            price_paisa=rng.randint(10, 40) * 100_000, newcomer=d.newcomer,
            skills=frozenset({slot}),
        ))  # fmt: skip
    cheapest = sum(sorted(c.price_paisa for c in cands if c.slot_id == s)[0] for s in slots)
    problem = Problem(candidates=tuple(cands), slots=slots, deadline_days=30,
                      budget_after_fee_paisa=int(cheapest * 1.6),
                      weights=preset_weights("balanced"), min_newcomers=min_newcomers,
                      required_skills=frozenset(slots))  # fmt: skip
    return problem


@dataclass
class _Tally:
    picks: Counter[str] = field(default_factory=Counter)
    fits: list[float] = field(default_factory=list)
    latents: list[float] = field(default_factory=list)
    newcomers: int = 0
    staffed: int = 0
    infeasible: int = 0

    def add(self, problem: Problem, team: tuple[int, ...], by_id: dict[str, SimDev]) -> None:
        self.staffed += 1
        # Scored without the newcomer minimum, the same for both methods: the baseline ignores it
        # by design, and a team past the deadline or budget is counted, not averaged in as −∞.
        f = fitness(replace(problem, min_newcomers=0), team)
        if f > NEG_INF:
            self.fits.append(f)
        else:
            self.infeasible += 1
        for i in team:
            d = by_id[problem.candidates[i].developer_id]
            self.picks[d.id] += 1
            self.latents.append(d.latent)
            self.newcomers += int(d.newcomer)

    def result(self, pool: list[SimDev]) -> MethodResult:
        places = sum(self.picks.values())
        return MethodResult(
            jobs_staffed=self.staffed, infeasible_teams=self.infeasible, places=places,
            newcomer_share=round(self.newcomers / places, 4) if places else 0.0,
            gini=round(gini([self.picks.get(d.id, 0) for d in pool]), 4),
            mean_fitness=round(sum(self.fits) / len(self.fits), 4) if self.fits else 0.0,
            mean_latent=round(sum(self.latents) / len(self.latents), 4) if self.latents else 0.0,
        )  # fmt: skip


def e3_compare(seed: int, jobs: int, solve: Solve, *, pool: int = 80,
               min_newcomers: int = 1) -> E3Result:  # fmt: skip
    """Staff `jobs` simulated jobs both ways and compare (deterministic for a seed and solver)."""
    if jobs < 1 or pool < 10:  # noqa: PLR2004 - a market needs a few people
        raise ValueError("at least 1 job and a pool of 10")
    rng = random.Random(seed)  # noqa: S311 - simulation, not security
    devs = _pool(rng, pool)
    by_id = {d.id: d for d in devs}
    ours, theirs = _Tally(), _Tally()
    for _ in range(jobs):
        problem = _job(rng, devs, min_newcomers)
        fair = apply_fairness(problem, min_newcomers, solve)
        if fair.fitness > NEG_INF and fair.team:
            ours.add(problem, tuple(fair.team), by_id)
        baseline = greedy_team(problem)
        if baseline:
            theirs.add(problem, baseline, by_id)
    return E3Result(seed=seed, jobs=jobs, pool=pool, devsync=ours.result(devs),
                    top_rated=theirs.result(devs))  # fmt: skip
