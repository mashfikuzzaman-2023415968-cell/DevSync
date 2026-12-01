"""The money flags and the payouts view (spec §10.2 Payments; D181, D199).

Covered: each flag is true exactly when its write succeeds and false right after it — fund (the
client, an unfunded milestone), submit (the lead only, a funded milestone in progress), review and
dispute (the client, a pending round); members and the client never get each other's flags; the
pending round is shown with its countdown. After the release the client sees every payout with
its policy; a member sees their own in full and a teammate's share, base and case only (no paid
amount, reward, adjustment or policy).

Modules driven: `app/services/payments.py`, `app/services/submissions.py` (`may_submit`,
`may_review`, `may_dispute`, `payouts_for_member`).
"""

from __future__ import annotations

from typing import Any

import pytest

from tests.helpers import Api
from tests.security.formation_world import _code
from tests.security.money_world import deposit
from tests.security.test_funding_api import fund, payments, ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import approve, live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]

FLAGS = ("can_fund", "can_submit", "can_review", "can_open_dispute")


def _m(view: dict[str, Any], milestone_id: str) -> dict[str, Any]:
    return next(m for m in view["milestones"] if m["milestone_id"] == milestone_id)


def _flags(view: dict[str, Any], milestone_id: str) -> dict[str, bool]:
    m = _m(view, milestone_id)
    return {f: m[f] for f in FLAGS if m[f]}


def test_flags_are_true_exactly_when_the_write_succeeds(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    pid, design, build = live["pid"], live["design"]["milestone_id"], live["build"]["milestone_id"]
    client, lead = payments(api, pid), payments(api2, pid)
    assert _flags(client, design) == {}  # funded at the start; nothing to review yet
    assert _flags(client, build) == {"can_fund": True}
    assert _flags(lead, design) == {"can_submit": True}
    assert _flags(lead, build) == {}  # not funded, not started
    as_dev(api2, other_member(live, migration_url))
    assert _flags(payments(api2, pid), design) == {}  # only the lead submits
    assert submit(api2, design).status_code == 403
    as_dev(api2, live["lead"])

    sub = submit(api2, design)
    assert sub.status_code == 201, sub.text
    assert _flags(payments(api2, pid), design) == {}
    assert submit(api2, design).status_code == 409
    client = payments(api, pid)
    assert _flags(client, design) == {"can_review": True, "can_open_dispute": True}
    pending = _m(client, design)["submission"]
    assert (pending["id"], pending["round"]) == (sub.json()["id"], 1)
    assert pending["auto_approve_at"] == sub.json()["auto_approve_at"]

    done = approve(api, sub.json()["id"], 5)
    assert done.status_code == 200, done.text
    after = payments(api, pid)
    assert _flags(after, design) == {}
    assert _m(after, design)["submission"] is None
    assert approve(api, sub.json()["id"], 5).status_code == 409
    gross = _m(after, build)["gross_paisa"]
    assert _flags(after, build) == {"can_fund": True}
    # The flag doesn't depend on the wallet: the dialog shows the shortfall (D199).
    short = fund(api, build, gross)
    assert (short.status_code, _code(short)) == (409, "INSUFFICIENT_FUNDS")
    assert short.json()["error"]["shortfall_paisa"] == gross - after["wallet_paisa"]
    assert _flags(payments(api, pid), build) == {"can_fund": True}
    deposit(api, gross - after["wallet_paisa"])
    assert fund(api, build, gross).status_code == 200
    assert _flags(payments(api, pid), build) == {}
    assert fund(api, build, gross).status_code == 409


def test_who_sees_which_payout(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    pid, design = live["pid"], live["design"]["milestone_id"]
    sub = submit(api2, design).json()
    assert approve(api, sub["id"], 5).status_code == 200
    everything = payments(api, pid)
    client = everything["payouts"]
    assert len(client) == 2
    # D220: the client sees how the pool was used; a member only what was funded.
    pool = everything["bonus_pool"]
    assert None not in (pool["rewards_paisa"], pool["remaining_paisa"], pool["returned_paisa"])
    assert all(p["milestone_id"] == design and p["policy"] is not None for p in client)
    for user in (live["lead"], other_member(live, migration_url)):
        as_dev(api2, user)
        view = payments(api2, pid)
        assert view["bonus_pool"]["funded_paisa"] == pool["funded_paisa"]
        assert (view["bonus_pool"]["rewards_paisa"], view["bonus_pool"]["remaining_paisa"],
                view["bonus_pool"]["returned_paisa"]) == (None, None, None)  # fmt: skip
        mine = view["payouts"]
        assert len(mine) == 2
        me = [p for p in mine if p["is_you"]]
        them = [p for p in mine if not p["is_you"]]
        assert len(me) == 1
        assert len(them) == 1
        own = next(p for p in client if p["member_id"] == me[0]["member_id"])
        assert (me[0]["paid_paisa"], me[0]["reward_paisa"]) == (
            own["paid_paisa"],
            own["reward_paisa"],
        )
        assert me[0]["policy"] is not None
        hidden = {
            k: them[0][k] for k in ("paid_paisa", "reward_paisa", "adjustment_paisa", "policy")
        }
        assert hidden == dict.fromkeys(hidden)  # a teammate's amounts never reach a member
        assert set(them[0]) >= {"share_bp", "base_paisa", "case", "name"}
