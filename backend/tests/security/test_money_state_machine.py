"""Stateful fuzzing of a milestone's money (spec §16.6 stateful runs, §17 Phase 10; D184–D188).

A Hypothesis state machine walks one started project (the client added money and started it with
the bonus pool) through random money requests:
- deposits of any size (valid and invalid);
- the lead submitting either milestone;
- the client requesting changes, or approving with any rating from 0 to 6;
- funding the second milestone, with the right or a wrong amount;
- the lead proposing random shares.

The model knows which requests must succeed. After every step: no 5xx, each accepted or refused
request matches the model (an approval only of a pending round with a rating of 1–5, a
submission only of a funded milestone in progress), and `ledger.verify`'s six invariants hold.
It runs as one long walk: a started project takes a formation run to build, so a fresh one per
example would be far too slow. It lives here, beside the fixtures that build that project, with
the `fuzz` marker of `tests/api/test_schemathesis.py`, so `make fuzz` runs it.

Modules driven: `app/services/{wallet,escrow,submissions,payouts,splits}.py`.
"""

from __future__ import annotations

import os
from typing import Any

import pytest
from hypothesis import HealthCheck, settings
from hypothesis import strategies as st
from hypothesis.stateful import RuleBasedStateMachine, invariant, rule, run_state_machine_as_test

from app.db.context import DbContext
from app.db.session import open_session
from app.services import ledger_verify
from tests.agreements import NO_COMPONENTS, UNMET
from tests.helpers import Api
from tests.security.formation_world import BASE, _job
from tests.security.money_world import key
from tests.security.test_funding_api import payments, ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live  # noqa: F401 - fixture
from tests.security.test_team_api import as_dev

pytestmark = pytest.mark.fuzz

STEPS = int(os.environ.get("FUZZ_MONEY_STEPS", "40"))
TEAM = 2  # the shared fixture's team (a lead and one member)


async def _ledger_ok() -> bool:
    async with open_session(DbContext.system(), job=True) as db:
        return (await ledger_verify.check(db)).ok


def _no_server_error(r: Any) -> None:
    assert r.status_code < 500, (r.status_code, r.text)


class MoneyLifecycle(RuleBasedStateMachine):
    """`client` and `lead` are set by the test before the run (the shared fixtures)."""

    client: Api
    lead: Api
    world: dict[str, Any]

    def _milestone(self, mid: str) -> dict[str, Any]:
        view = payments(self.client, self.world["pid"])
        return next(m for m in view["milestones"] if m["milestone_id"] == mid)

    def _mids(self) -> list[str]:
        return [self.world["design"]["milestone_id"], self.world["build"]["milestone_id"]]

    @rule(amount=st.integers(-1_000, 150_000_000))
    def deposit(self, amount: int) -> None:
        r = self.client.post(f"{BASE}/wallet/deposit", json={"amount_paisa": amount}, headers=key())
        _no_server_error(r)
        if not 10_000 <= amount <= 100_000_000:
            assert r.status_code == 422, r.text
        else:
            assert r.status_code in (201, 429), r.text  # 429: the daily cap (D183)

    @rule(which=st.integers(0, 1))
    def submit(self, which: int) -> None:
        mid = self._mids()[which]
        m = self._milestone(mid)
        expected = m["status"] in ("ACTIVE", "CHANGES_REQUESTED") and m["escrow_status"] in (
            "FUNDED", "FROZEN")  # fmt: skip
        r = self.lead.post(f"{BASE}/milestones/{mid}/submissions",
                           json={"description": "Delivered for review.",
                                 "third_party_components": NO_COMPONENTS})  # fmt: skip
        _no_server_error(r)
        assert (r.status_code == 201) == expected, (m["status"], m["escrow_status"], r.text)

    @rule(which=st.integers(0, 1), rating=st.integers(0, 6), changes=st.booleans())
    def review(self, which: int, rating: int, changes: bool) -> None:
        mid = self._mids()[which]
        m = self._milestone(mid)
        pending = m["submission"]
        if pending is None:
            return  # nothing to review: covered by the API tests' 409s
        if changes:
            body = {"reason": "BUGS", "comment": "Please fix the totals.", "unmet_criteria": UNMET}
            r = self.client.post(f"{BASE}/submissions/{pending['id']}/request-changes",
                                 json=body)  # fmt: skip
            _no_server_error(r)
            assert r.status_code == 200, r.text
            return
        r = self.client.post(f"{BASE}/submissions/{pending['id']}/approve",
                             json={"rating": rating}, headers=key())  # fmt: skip
        _no_server_error(r)
        assert (r.status_code == 200) == (1 <= rating <= 5), (rating, r.text)
        if not 1 <= rating <= 5:
            assert r.status_code == 422

    @rule(off_by=st.sampled_from([0, 0, 1, -1]))
    def fund(self, off_by: int) -> None:
        mid = self.world["build"]["milestone_id"]
        m = self._milestone(mid)
        r = self.client.post(f"{BASE}/milestones/{mid}/escrow/fund",
                             json={"expected_gross_paisa": m["gross_paisa"] + off_by},
                             headers=key())  # fmt: skip
        _no_server_error(r)
        if not m["can_fund"]:
            assert r.status_code == 409, r.text
        elif off_by:
            assert r.status_code == 409, r.text  # AMOUNT_CHANGED
        else:
            assert r.status_code in (200, 409), r.text  # 409: INSUFFICIENT_FUNDS

    @rule(which=st.integers(0, 1), first=st.integers(-5, 10_005))
    def propose_split(self, which: int, first: int) -> None:
        mid = self._mids()[which]
        view = self.lead.get(f"{BASE}/milestones/{mid}/split")
        _no_server_error(view)
        split = view.json()
        if len(split["members"]) != TEAM:
            return
        shares = [
            {"member_id": split["members"][0]["member_id"], "share_bp": first},
            {"member_id": split["members"][1]["member_id"], "share_bp": 10_000 - first},
        ]
        headers = {"If-Match": str(split["version"])} if split["status"] == "PROPOSED" else {}
        r = self.lead.post(f"{BASE}/milestones/{mid}/split", json={"shares": shares},
                           headers=headers)  # fmt: skip
        _no_server_error(r)
        if not 0 <= first <= 10_000:
            assert r.status_code == 422, r.text

    @invariant()
    def ledger_is_exact(self) -> None:
        assert _job(_ledger_ok())


def test_money_lifecycle_state_machine(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
) -> None:
    MoneyLifecycle.client, MoneyLifecycle.lead, MoneyLifecycle.world = api, api2, live
    as_dev(api2, live["lead"])
    run_state_machine_as_test(
        MoneyLifecycle,
        settings=settings(
            max_examples=1,
            stateful_step_count=STEPS,
            deadline=None,
            suppress_health_check=list(HealthCheck),
        ),
    )
