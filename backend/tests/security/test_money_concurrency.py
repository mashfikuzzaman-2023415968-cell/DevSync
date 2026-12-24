"""Money under concurrency (spec §14.11 "locks in one order", §16.4 Money; D182, D186, D202, D207).

The services are called at the same instant with `asyncio.gather`, each in its own session (as
two requests would be):
- two approvals of one submission (different Idempotency-Keys) → one release, the other 409;
- an approval against a request for changes → exactly one decision, a consistent milestone;
- two fundings of one milestone → one ESCROW_FUND, the other 409;
- deposits at the daily cap → exactly the cap's worth succeed, the rest are DEPOSIT_LIMIT;
- postings over the same two accounts in opposite entry orders → both commit, no deadlock.
After each, the ledger verifies.

Modules driven: `app/services/submissions.py`, `app/services/escrow.py`, `app/services/wallet.py`,
`app/services/ledger.py`.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from app.core.authz import Principal
from app.core.config import get_settings
from app.core.errors import DomainError
from app.core.money_types import DEPOSITS_PER_DAY, LedgerKind
from app.db.context import DbContext
from app.db.session import open_session
from app.schemas.money import ApproveIn, ChangesIn, UnmetCriterion
from app.services import escrow as escrow_svc
from app.services import ledger, ledger_verify, wallet
from app.services import submissions as submissions_svc
from app.services.context import Ctx
from tests.agreements import UNMET
from tests.helpers import Api
from tests.security.formation_world import _job, _sql
from tests.security.test_funding_api import ready  # noqa: F401 - fixture
from tests.security.test_submissions_api import live, submit  # noqa: F401 - fixtures

pytestmark = [pytest.mark.security, pytest.mark.api]


def _principal(uid: uuid.UUID, role: str) -> Principal:
    return Principal(user_id=uid, role=role, status="ACTIVE", session_id=uuid.uuid4(),
                     totp_verified=False, step_up_until=None)  # fmt: skip


async def _as(uid: uuid.UUID, role: str, fn: Callable[[Ctx], Awaitable[Any]]) -> Any:
    """One request: the caller's own session and context; a refusal is returned, not raised."""
    async with open_session(DbContext(user_id=uid, role=role)) as db:
        ctx = Ctx(db=db, settings=get_settings(), principal=_principal(uid, role),
                  now=datetime.now(UTC))  # fmt: skip
        try:
            return await fn(ctx)
        except DomainError as exc:
            return exc


def _code(result: Any) -> str:
    """The refusal's ErrorCode value (a StrEnum), or "OK" for a result."""
    return str(result.code) if isinstance(result, DomainError) else "OK"


async def _verified() -> bool:
    async with open_session(DbContext.system(), job=True) as db:
        return (await ledger_verify.check(db)).ok


def _client(url: str, pid: str) -> uuid.UUID:
    return uuid.UUID(str(_sql(url, "SELECT client_id FROM projects WHERE id = :p", p=pid)[0][0]))


def _count(url: str, kind: str, ref: str) -> int:
    return int(_sql(url, "SELECT count(*) FROM ledger_transactions WHERE kind = :k "
                         "AND reference_id = :r", k=kind, r=ref)[0][0])  # fmt: skip


def test_two_approvals_release_once(
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = uuid.UUID(submit(api2, mid).json()["id"])
    client = _client(migration_url, live["pid"])

    async def both() -> list[Any]:
        return list(await asyncio.gather(*(
            _as(client, "CLIENT", lambda c: submissions_svc.approve(
                c, sub, ApproveIn(rating=5), str(uuid.uuid4())))
            for _ in range(2)
        )))  # fmt: skip

    results = _job(both())
    # The second waits for the first's locks, then finds the round decided (D182).
    assert sorted(_code(r) for r in results) == ["INVALID_STATE", "OK"]
    assert _count(migration_url, "RELEASE", mid) == 1
    assert _job(_verified())


def test_approval_against_changes_decides_once(
    api2: Api,
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    mid = live["design"]["milestone_id"]
    sub = uuid.UUID(submit(api2, mid).json()["id"])
    client = _client(migration_url, live["pid"])

    async def race() -> list[Any]:
        return list(await asyncio.gather(
            _as(client, "CLIENT", lambda c: submissions_svc.approve(
                c, sub, ApproveIn(rating=4), str(uuid.uuid4()))),
            _as(client, "CLIENT", lambda c: submissions_svc.request_changes(
                c, sub, ChangesIn(reason="BUGS", comment="The totals are wrong.",
                    unmet_criteria=[UnmetCriterion(**u) for u in UNMET]))),
        ))  # fmt: skip

    results = _job(race())
    assert sum(_code(r) == "OK" for r in results) == 1
    decision, status = _sql(
        migration_url,
        "SELECT s.decision::text, m.status::text FROM milestone_submissions s "
        "JOIN milestones m ON m.id = s.milestone_id WHERE s.id = :s",
        s=str(sub),
    )[0]
    assert (decision, status) in {("APPROVED", "PAID"), ("CHANGES", "CHANGES_REQUESTED")}
    assert _count(migration_url, "RELEASE", mid) == (1 if decision == "APPROVED" else 0)
    assert _job(_verified())


def test_two_fundings_fund_once(
    live: dict[str, Any],  # noqa: F811 - the shared fixture
    migration_url: str,
) -> None:
    build = live["build"]
    client = _client(migration_url, live["pid"])
    gross = int(build["gross_paisa"])

    async def topped_up_then_both() -> list[Any]:
        await _as(client, "CLIENT", lambda c: wallet.deposit(c, 2 * gross, str(uuid.uuid4())))
        return list(await asyncio.gather(*(
            _as(client, "CLIENT", lambda c: escrow_svc.fund_milestone(
                c, uuid.UUID(build["milestone_id"]), gross, str(uuid.uuid4())))
            for _ in range(2)
        )))  # fmt: skip

    results = _job(topped_up_then_both())
    assert sum(_code(r) == "OK" for r in results) == 1
    assert _count(migration_url, "ESCROW_FUND", build["milestone_id"]) == 1
    assert _job(_verified())


def test_deposits_at_the_daily_cap(api: Api) -> None:
    client = uuid.UUID(api.sign_in_as("CLIENT").user_id)
    amount = 10_000

    async def run() -> list[Any]:
        for _ in range(DEPOSITS_PER_DAY - 2):
            await _as(client, "CLIENT", lambda c: wallet.deposit(c, amount, str(uuid.uuid4())))
        return list(await asyncio.gather(*(
            _as(client, "CLIENT", lambda c: wallet.deposit(c, amount, str(uuid.uuid4())))
            for _ in range(5)
        )))  # fmt: skip

    results = _job(run())
    assert sum(_code(r) == "OK" for r in results) == 2
    assert {_code(r) for r in results if _code(r) != "OK"} == {"DEPOSIT_LIMIT"}
    balance = api.get("/api/v1/wallet").json()["balance_paisa"]
    assert balance == DEPOSITS_PER_DAY * amount


def _deposit_entries(user: uuid.UUID, reverse: bool = False) -> list[ledger.Entry]:
    entries = [ledger.Entry(ledger.EXTERNAL, -10_000), ledger.Entry(ledger.user(user), 10_000)]
    return entries[::-1] if reverse else entries


def test_opposite_entry_orders_in_one_posting_do_not_deadlock(api: Api) -> None:
    """Parallel postings over the same accounts, their entries listed in opposite orders: the
    definer locks balance rows by account id within a posting, so both commit."""
    user = uuid.UUID(api.sign_in_as("CLIENT").user_id)

    async def post(reverse: bool) -> uuid.UUID | None:
        async with open_session(DbContext.system(), job=True) as db:
            txn = await ledger.post(
                db, LedgerKind.DEPOSIT, reference_type="user", reference_id=user,
                key=f"concurrency:{user}:{reverse}", entries=_deposit_entries(user, reverse),
                at=datetime.now(UTC),
            )  # fmt: skip
            await db.commit()
            return txn

    async def both() -> list[Any]:
        return list(await asyncio.gather(post(False), post(True)))

    assert all(t is not None for t in _job(both()))
    assert _job(_verified())


def test_a_lock_cycle_between_two_money_writes_is_refused_cleanly(api: Api) -> None:
    """D221: two transactions each post to the same two new wallets in opposite orders (A then B,
    B then A). Creating an account on first use can make them wait on each other; PostgreSQL then
    aborts one. That one is refused as "try again" (DEPENDENCY_UNAVAILABLE), writes nothing, and
    succeeds when retried with the same keys; the ledger stays exact."""
    a = uuid.UUID(api.sign_in_as("CLIENT").user_id)
    b = uuid.UUID(api.sign_in_as("CLIENT").user_id)

    async def transaction(order: list[uuid.UUID], tag: str) -> str:
        try:
            async with open_session(DbContext.system(), job=True) as db:
                for user in order:
                    await ledger.post(
                        db, LedgerKind.DEPOSIT, reference_type="user", reference_id=user,
                        key=f"cycle:{tag}:{user}", entries=_deposit_entries(user),
                        at=datetime.now(UTC),
                    )  # fmt: skip
                await db.commit()
            return "OK"
        except DomainError as exc:
            return str(exc.code)

    async def both() -> list[str]:
        return list(await asyncio.gather(transaction([a, b], "ab"), transaction([b, a], "ba")))

    outcomes = _job(both())
    assert set(outcomes) <= {"OK", "DEPENDENCY_UNAVAILABLE"}
    assert "OK" in outcomes
    for tag, order, outcome in (("ab", [a, b], outcomes[0]), ("ba", [b, a], outcomes[1])):
        if outcome != "OK":  # nothing was written; the same keys succeed now
            assert _job(transaction(order, tag)) == "OK"
    assert _job(_verified())

    async def balances() -> list[int]:
        async with open_session(DbContext.system(), job=True) as db:
            return [await ledger.balance(db, ledger.user(u)) for u in (a, b)]

    assert _job(balances()) == [20_000, 20_000]  # each wallet: one deposit per transaction
