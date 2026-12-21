"""Money notifications and emails (spec §12, §1.6; D192, D213, D214).

Covered: a submission tells the client (in-app and email, with the deadline); a request for
changes tells every member; an approval tells the team, then each member is told only their own
amount (in-app and email; no teammate's amount anywhere in what they receive) and the client the
totals; a milestone left ready but unfunded tells the client once; the 2-day warning goes out
once per round, inside the window only, even when re-run; a split proposal tells the other
members; an objection tells the lead and the client, a quality dispute the team and the admins.

Modules driven: `app/services/money_notify.py`, `app/services/submissions.py`,
`app/services/splits.py`, `app/services/disputes.py`.
"""

from __future__ import annotations

import uuid
from datetime import datetime, timedelta
from typing import Any

import pytest

from app.core.money import format_taka
from app.services import money_notify
from app.services import submissions as submissions_svc
from tests.agreements import UNMET
from tests.helpers import Api
from tests.security.formation_world import BASE, _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_splits_api import ids, propose, split
from tests.security.test_submissions_api import approve, live, other_member, submit  # noqa: F401
from tests.security.test_team_api import as_dev

pytestmark = [pytest.mark.security, pytest.mark.api]


def _notes(url: str, user_id: str, kind: str, link_part: str) -> list[tuple[str, str]]:
    rows = _sql(
        url,
        "SELECT title, body FROM notifications WHERE user_id = :u AND type = :t "
        "AND link_path LIKE :l ORDER BY created_at",
        u=user_id, t=kind, l=f"%{link_part}%",
    )  # fmt: skip
    return [(str(r[0]), str(r[1])) for r in rows]


def _emails(url: str, user_id: str, template: str, milestone_name: str) -> list[dict[str, Any]]:
    rows = _sql(
        url,
        "SELECT o.payload FROM email_outbox o JOIN users u ON u.email = o.to_email "
        "WHERE u.id = :u AND o.template = :t AND o.payload->>'milestone' = :m",
        u=user_id, t=template, m=milestone_name,
    )  # fmt: skip
    return [dict(r[0]) for r in rows]


def _client(url: str, pid: str) -> str:
    return str(_sql(url, "SELECT client_id FROM projects WHERE id = :p", p=pid)[0][0])


def _members(url: str, pid: str) -> list[str]:
    return [
        str(r[0])
        for r in _sql(
            url,
            "SELECT m.developer_id FROM team_members m JOIN teams t ON t.id = m.team_id "
            "WHERE t.project_id = :p AND m.status = 'ACTIVE'",
            p=pid,
        )
    ]


def test_submit_changes_and_approval_notify_the_right_people(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid, name = live["design"]["milestone_id"], live["design"]["name"]
    client, members = _client(migration_url, live["pid"]), _members(migration_url, live["pid"])
    first = submit(api2, mid).json()
    assert len(_notes(migration_url, client, "MILESTONE_SUBMITTED", mid)) == 1
    mail = _emails(migration_url, client, "milestone_submitted", name)
    assert len(mail) == 1
    assert mail[0]["link"].endswith(f"/w/{live['pid']}/milestones?milestone={mid}")
    assert mail[0]["deadline"].endswith(("AM", "PM"))  # a Dhaka date and time
    r = api.post(
        f"{BASE}/submissions/{first['id']}/request-changes",
        json={"reason": "BUGS", "comment": "The totals are wrong.", "unmet_criteria": UNMET},
    )
    assert r.status_code == 200, r.text
    for dev in members:
        notes = _notes(migration_url, dev, "MILESTONE_CHANGES_REQUESTED", mid)
        assert len(notes) == 1
        assert "totals" not in notes[0][1]  # the comment stays on the milestone
    assert _notes(migration_url, client, "MILESTONE_CHANGES_REQUESTED", mid) == []

    second = submit(api2, mid).json()
    done = approve(api, second["id"], 5)
    assert done.status_code == 200, done.text
    for dev in members:
        assert len(_notes(migration_url, dev, "MILESTONE_APPROVED", mid)) == 1
    paid = {
        str(r[0]): int(r[1]) + max(int(r[2]), 0)
        for r in _sql(
            migration_url,
            "SELECT developer_id, paid_paisa, adjustment_paisa FROM payouts "
            "WHERE milestone_id = :m",
            m=mid,
        )
    }
    assert set(paid) == set(members)
    for dev, amount in paid.items():
        kinds = ("PAYMENT_RELEASED", "PAYMENT_REWARD", "PAYMENT_PENALTY")
        mine = [n for k in kinds for n in _notes(migration_url, dev, k, "/dev/earnings")
                if name in n[1]]  # fmt: skip
        assert len(mine) == 1
        assert format_taka(amount) in mine[0][0]
        mail = _emails(migration_url, dev, "payment_member", name)
        assert [m["amount"] for m in mail] == [format_taka(amount)]
        for other, theirs in paid.items():  # never a teammate's amount (D192)
            if other != dev and theirs != amount:
                assert format_taka(theirs) not in " ".join(mine[0]) + str(mail)
    total = _notes(migration_url, client, "PAYMENTS_RELEASED_CLIENT", live["pid"])
    assert len(total) == 1
    assert format_taka(sum(
        int(r[0]) for r in _sql(migration_url, "SELECT paid_paisa FROM payouts "
                                "WHERE milestone_id = :m", m=mid)
    )) in total[0][1]  # fmt: skip
    # The build milestone is ready but unfunded: the client hears once.
    build = live["build"]["milestone_id"]
    assert live["build"]["escrow_status"] == "UNFUNDED"  # the start funds the first only
    assert len(_notes(migration_url, client, "MILESTONE_WAITING_FUNDING", build)) == 1
    assert _notes(migration_url, client, "MILESTONE_WAITING_FUNDING", mid) == []


def test_the_two_day_warning_goes_out_once(
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    client = _client(migration_url, live["pid"])
    sub = submit(api2, mid).json()
    due = datetime.fromisoformat(sub["auto_approve_at"].replace("Z", "+00:00"))

    def warned() -> Any:
        return _sql(migration_url, "SELECT warned_at FROM milestone_submissions WHERE id = :s",
                    s=sub["id"])[0][0]  # fmt: skip

    _job(submissions_svc.warn_auto_approval_soon(due - timedelta(hours=48, minutes=1)))
    assert warned() is None
    assert _notes(migration_url, client, "AUTO_APPROVAL_SOON", mid) == []
    at = due - timedelta(hours=47)
    _job(submissions_svc.warn_auto_approval_soon(at))
    assert warned() is not None
    _job(submissions_svc.warn_auto_approval_soon(at + timedelta(hours=1)))  # re-run: nothing new
    assert len(_notes(migration_url, client, "AUTO_APPROVAL_SOON", mid)) == 1
    assert len(_emails(migration_url, client, "auto_approval_soon", live["design"]["name"])) == 1


def test_split_and_dispute_notifications(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    client = _client(migration_url, live["pid"])
    lead_dev, other = live["lead"].user_id, other_member(live, migration_url)
    lead, other_mid = ids(split(api2, mid))
    body = propose(api2, mid, {lead: 6000, other_mid: 4000}).json()
    assert len(_notes(migration_url, other.user_id, "SPLIT_PROPOSED", live["pid"])) == 1
    assert _notes(migration_url, lead_dev, "SPLIT_PROPOSED", live["pid"]) == []
    as_dev(api2, other)
    r = api2.post(
        f"{BASE}/splits/{body['split_id']}/object",
        json={"reason": "I built most of the screens; 40 % is too little."},
        headers={"If-Match": "1"},
    )
    assert r.status_code == 200, r.text
    for who in (lead_dev, client):
        assert len(_notes(migration_url, who, "SPLIT_OBJECTION", live["pid"])) == 1
        assert _notes(migration_url, who, "DISPUTE_OPENED", live["pid"]) == []  # told once
    assert _notes(migration_url, other.user_id, "SPLIT_OBJECTION", live["pid"]) == []
    # Admins hear from the queued job (D214), each once, even when the job is retried.
    dispute = str(_sql(migration_url, "SELECT id FROM disputes WHERE milestone_id = :m",
                       m=mid)[0][0])  # fmt: skip
    link = f"/admin/disputes/{dispute}"
    count = "SELECT count(*) FROM notifications WHERE type = 'DISPUTE_OPENED' AND link_path = :l"
    assert _sql(migration_url, count, l=link)[0][0] == 0  # nothing inside the request
    admins = _sql(migration_url, "SELECT count(*) FROM users WHERE role = 'ADMIN' "
                  "AND status = 'ACTIVE'")[0][0]  # fmt: skip
    assert _job(money_notify.tell_admins_of_dispute(uuid.UUID(dispute))) == admins
    assert _job(money_notify.tell_admins_of_dispute(uuid.UUID(dispute))) == 0
    assert _sql(migration_url, count, l=link)[0][0] == admins
    assert _job(money_notify.tell_admins_of_dispute(uuid.uuid4())) == 0  # unknown dispute


def test_a_quality_dispute_tells_the_team(
    api: Api,
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    client, members = _client(migration_url, live["pid"]), _members(migration_url, live["pid"])
    submit(api2, mid)
    r = api.post(
        f"{BASE}/__test__/disputes/old",
        json={"category": "MILESTONE_QUALITY", "milestone_id": mid,
              "claim": "Nothing works as described in the brief.", "requested_outcome": "Rework"},
    )  # fmt: skip
    assert r.status_code == 201, r.text
    # D299: everyone whose money is frozen is told once, linking to the case (/disputes/{id}).
    case = r.json()["id"]
    for dev in members:
        assert len(_notes(migration_url, dev, "DISPUTE_OPENED", case)) == 1
    assert _notes(migration_url, client, "DISPUTE_OPENED", case) == []  # the opener
