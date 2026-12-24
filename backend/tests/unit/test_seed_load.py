"""The load seed refuses anything but the load stack's database (D459), and its ledger rule
(D489) drops only Phase 10's "a milestone was paid" rule."""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

import pytest

from scripts import ledger_check, seed_load

pytestmark = pytest.mark.unit


class _Db:
    def __init__(self, name: str) -> None:
        self.name = name

    async def scalar(self, _stmt: object) -> str:
        return self.name


def _database_named(name: str) -> Any:
    @asynccontextmanager
    async def _open(*_a: object, **_k: object) -> Any:
        yield _Db(name)

    return _open


@pytest.mark.parametrize("flag", [None, "", "0", "true", "yes"])
async def test_refused_without_the_load_stack_flag(
    monkeypatch: pytest.MonkeyPatch, flag: str | None
) -> None:
    if flag is None:
        monkeypatch.delenv("LOAD_STACK", raising=False)
    else:
        monkeypatch.setenv("LOAD_STACK", flag)
    monkeypatch.setattr(seed_load, "open_session", _database_named("devsync_load"))
    with pytest.raises(SystemExit, match="LOAD_STACK=1"):
        await seed_load.refuse_unless_load_database()


@pytest.mark.parametrize("name", ["devsync", "devsync_test", "devsync_demo", "devsync_load2", ""])
async def test_refused_on_any_other_database(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    monkeypatch.setenv("LOAD_STACK", "1")
    monkeypatch.setattr(seed_load, "open_session", _database_named(name))
    with pytest.raises(SystemExit, match="is not 'devsync_load'"):
        await seed_load.refuse_unless_load_database()


async def test_allowed_only_on_the_load_database_with_the_flag(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOAD_STACK", "1")
    monkeypatch.setattr(seed_load, "open_session", _database_named("devsync_load"))
    await seed_load.refuse_unless_load_database()  # no exit


def _totals(milestones: int, problems: list[str]) -> ledger_check.Totals:
    t = ledger_check.Totals()
    t.milestones = milestones
    t.problems = list(problems)
    return t


def test_load_ledger_rule_drops_only_the_nothing_paid_problem() -> None:
    real = "m1: client paid 100 ≠ fee 5 + payments 0 + refunds 0 + escrow left 90"
    got = seed_load.load_ledger_problems(_totals(6, [ledger_check.NOTHING_PAID, real]))
    assert got == [real]


def test_load_ledger_rule_needs_funded_milestones() -> None:
    got = seed_load.load_ledger_problems(_totals(0, [ledger_check.NOTHING_PAID]))
    assert got == ["no funded milestone: the check would prove nothing"]


def test_load_ledger_rule_passes_clean_totals() -> None:
    assert seed_load.load_ledger_problems(_totals(3, [ledger_check.NOTHING_PAID])) == []


def test_profiles_keep_the_arithmetic_of_the_plan() -> None:
    full = seed_load.PROFILES["full"]
    assert full.mixed_teams * (seed_load.SLOT_SKILLS + 1) == 200  # 160 developers + 40 clients
    assert full.soak_teams * (seed_load.SLOT_SKILLS + 1) == 100
    assert full.spike_devs + full.spike_clients == 400
    assert full.formation_clients * full.formation_per_client == 30
    assert full.soak_bidders == 300
    smoke = seed_load.PROFILES["smoke"]
    for name in full.__dataclass_fields__:
        assert 0 < getattr(smoke, name) <= getattr(full, name)


def test_every_scenario_has_its_account_groups() -> None:
    assert set(seed_load.SCENARIO_GROUPS) == {"mixed", "spike", "soak", "limits", "chaos"}
    assert seed_load.SCENARIO_GROUPS["soak"] == ("soak", "soak_bidders")
    assert seed_load.SCENARIO_GROUPS["limits"] == ("limits", "limits_client")
