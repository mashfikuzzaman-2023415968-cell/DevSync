"""Attack injection (spec §18.3, §17 Phase 11 "each integrity rule fires on its injected pattern
and not on clean simulator data", §19 E4; D237, D259; FR-REV-2).

Each rule fires on its own injected attack and on nothing in the clean market (seed 2026, the
stage-2 seed); the market is deterministic per seed; ground truth names every attacker; and the
E4 smoke passes. Modules: `app.algorithms.simulator`, `scripts/e4_smoke.py`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

import pytest

from app.algorithms import simulator as sim

pytestmark = pytest.mark.unit
SEED = 2026


def test_the_clean_market_raises_nothing() -> None:
    assert sim.market_findings(sim.review_market(SEED)) == []
    assert sim.market_findings(sim.review_market(7)) == []


@pytest.mark.parametrize("rule", sim.ATTACKS)
def test_each_rule_fires_on_its_injected_pattern_alone(rule: str) -> None:
    market = sim.review_market(SEED, sim.AttackParams(rules=frozenset({rule})))
    found = sim.market_findings(market)
    assert rule in {f.rule for f in found}
    (truth,) = market.truth[rule]
    # Other rules may catch the same attacker (a churner bids on one client only: B3 too), but
    # nothing touches an honest account.
    assert all(set(f.subject_ids) & truth for f in found)
    assert any(set(f.subject_ids) & truth for f in found)
    for d in sim.detection(market, found):
        if d.rule == rule:
            assert (d.precision, d.recall) == (1.0, 1.0)


def test_the_market_is_deterministic_per_seed() -> None:
    a = sim.review_market(SEED, sim.AttackParams())
    b = sim.review_market(SEED, sim.AttackParams())
    assert a == b
    assert sim.review_market(SEED + 1) != sim.review_market(SEED)


def test_defences_drop_only_the_flagged_clients_slots() -> None:
    market = sim.review_market(SEED, sim.AttackParams(rules=frozenset({"R3"})))
    ring = next(iter(market.truth["R3"]))
    off = sim.developer_records(market, market.target)
    on = sim.developer_records(market, market.target, excluded_clients=ring)
    assert len(off) == len(on)
    assert all(r.internal_slots == () for r in on if r.client_key in ring)
    assert all(r.internal_slots for r in on if r.client_key not in ring)


def _smoke() -> Any:
    path = Path(__file__).resolve().parents[2] / "scripts" / "e4_smoke.py"
    spec = importlib.util.spec_from_file_location("e4_smoke", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_e4_smoke_passes_and_reports_every_rule() -> None:
    ok, lines = _smoke().run(SEED)
    assert ok, lines
    assert lines[-1] == "e4-smoke: PASS"
    assert sum(1 for line in lines if "precision=" in line) == len(sim.ATTACKS)


def test_the_e4_smoke_fails_when_defences_would_not_help(monkeypatch: pytest.MonkeyPatch) -> None:
    smoke = _smoke()
    monkeypatch.setattr(smoke.simulator, "market_findings", lambda _m: [])
    ok, lines = smoke.run(SEED)
    assert not ok
    assert lines[-1] == "e4-smoke: FAIL"
