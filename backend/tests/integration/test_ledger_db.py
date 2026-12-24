"""The ledger in the database (spec §7.6, §9.12.1, §14.11, §14.13 row 10, §14.15; migration 0017;
D181–D184, D188, D200, D202, D203, D206). Everything runs against the real roles:

- `post_transaction()` is the only writer: the app and worker roles have SELECT only; the
  ledger is append-only even for the migrator; a transaction whose entries don't sum to 0 fails
  at commit;
- the definer's rules: who may post which kind (web CLIENT deposits and funds its own project
  only; everything else SYSTEM), each kind's accounts and signs, no 0 entries, deposit bounds,
  the wallet ceiling, releases settle the escrow, `FEE` and `PENALTY_REFUND` never alone, a
  repeated key returns the original (§9.12.1 row 6) and a reused key with other entries fails;
- §9.12.1's postings with its exact paisa (rows 0–5 and 7), and the invariants that can be
  checked on the ledger alone (1, 2, 5, 6) after each posting test;
- RLS: owners, the project's client for escrow and bonus accounts, admins; members never see
  escrow or bonus entries; project money rows for participants only; alerts for admins only;
- the guard triggers: escrow amounts fixed once funded and §8's moves only (nothing leaves
  FROZEN but back to FUNDED), decided submissions immutable, split shares valid and settled
  splits immutable, a money row's project matching its milestone.
"""

from __future__ import annotations

import json
import re
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import create_engine, select, text, update
from sqlalchemy.exc import DBAPIError, IntegrityError, ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Environment
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, TeamMember
from app.models.money import (
    Account,
    AccountBalance,
    AlertSeverity,
    ContributionSplit,
    Dispute,
    DisputeCategory,
    Escrow,
    EscrowStatus,
    LedgerEntry,
    LedgerTransaction,
    MilestoneSubmission,
    Payout,
    PayoutCase,
    PlatformAlert,
    SplitStatus,
    SubmissionDecision,
)
from app.models.projects import Milestone, Project, ProjectStatus
from tests.helpers import stack_available
from tests.integration.test_rls_bids import as_user, make_user
from tests.integration.test_rls_formation import _world

pytestmark = pytest.mark.integration
DbErrors = (ProgrammingError, DBAPIError, IntegrityError)
NOW = datetime(2026, 11, 29, 6, tzinfo=UTC)

POST = text(
    "SELECT post_transaction(:kind, :rt, CAST(:rid AS uuid), :key, CAST(:entries AS jsonb), "
    ":note, CAST(:acting AS uuid), CAST(:at AS timestamptz))"
)


@pytest.fixture(autouse=True)
def _require_stack(monkeypatch: pytest.MonkeyPatch, migrated: str) -> None:
    if not stack_available():
        pytest.skip("needs the test compose stack")
    monkeypatch.setenv("DEVSYNC_ENV", Environment.TEST.value)


# --------------------------------------------------------------------------- helpers


def user(uid: uuid.UUID) -> dict[str, str]:
    return {"type": "USER", "user_id": str(uid)}


def escrow(milestone: uuid.UUID) -> dict[str, str]:
    return {"type": "ESCROW", "milestone_id": str(milestone)}


def bonus(project: uuid.UUID) -> dict[str, str]:
    return {"type": "BONUS", "project_id": str(project)}


PLATFORM = {"type": "PLATFORM"}
EXTERNAL = {"type": "EXTERNAL"}


def e(account: dict[str, str], amount: int) -> dict[str, Any]:
    return {"account": account, "amount_paisa": amount}


def key() -> str:
    return f"test:{uuid.uuid4()}"


def system() -> Any:
    return open_session(DbContext.system(), job=True)


async def post(
    db: AsyncSession,
    kind: str,
    ref_type: str,
    ref_id: uuid.UUID | None,
    entries: list[dict[str, Any]],
    *,
    idem: str | None = None,
    acting: uuid.UUID | None = None,
) -> uuid.UUID:
    return (
        await db.execute(
            POST,
            {
                "kind": kind,
                "rt": ref_type,
                "rid": ref_id,
                "key": idem or key(),
                "entries": json.dumps(entries),
                "note": "test",
                "acting": acting,
                "at": NOW,
            },
        )
    ).scalar_one()


async def system_post(
    kind: str,
    ref_type: str,
    ref_id: uuid.UUID | None,
    entries: list[dict[str, Any]],
    *,
    idem: str | None = None,
) -> uuid.UUID:
    async with system() as db:
        txn = await post(db, kind, ref_type, ref_id, entries, idem=idem)
        await db.commit()
    return txn


@asynccontextmanager
async def refused(ctx: DbContext, match: str | None = None) -> AsyncIterator[AsyncSession]:
    """A session whose statement must fail (and whose transaction is thrown away)."""
    async with open_session(ctx, job=ctx.role == "SYSTEM") as db:
        try:
            yield db
            await db.flush()
            await db.commit()
        except DbErrors as exc:
            if match is not None and not re.search(match, str(exc)):
                pytest.fail(f"refused, but not because of {match!r}: {exc}")
            return
        pytest.fail("the database accepted what it must refuse")


async def deposit(client: uuid.UUID, amount: int) -> uuid.UUID:
    return await system_post(
        "DEPOSIT", "user", client, [e(EXTERNAL, -amount), e(user(client), amount)]
    )


async def balance_of(account: dict[str, str]) -> int:
    """The balance of an account named by owner (SYSTEM reads everything)."""
    cond: Any
    async with system() as db:
        kind = account["type"]
        if kind == "USER":
            cond = Account.owner_id == uuid.UUID(account["user_id"])
        elif kind == "ESCROW":
            cond = Account.milestone_id == uuid.UUID(account["milestone_id"])
        elif kind == "BONUS":
            cond = Account.project_id == uuid.UUID(account["project_id"])
        else:
            cond = Account.owner_type == kind
        value = await db.scalar(
            select(AccountBalance.balance_paisa)
            .join(Account, Account.id == AccountBalance.account_id)
            .where(Account.owner_type == kind, cond)
        )
    return int(value or 0)


async def assert_ledger_invariants() -> None:
    """§9.12.1 invariants 1, 2, 5 and 6 over the whole ledger (3 and 4 need the escrow and payout
    rows: `ledger.verify`)."""
    async with system() as db:
        unbalanced = (
            await db.execute(
                text(
                    "SELECT transaction_id FROM ledger_entries GROUP BY transaction_id "
                    "HAVING sum(amount_paisa) <> 0 OR count(*) < 2"
                )
            )
        ).all()
        mismatched = (
            await db.execute(
                text(
                    "SELECT b.account_id FROM account_balances b LEFT JOIN ("
                    " SELECT account_id, sum(amount_paisa) AS s FROM ledger_entries"
                    " GROUP BY account_id) x ON x.account_id = b.account_id"
                    " WHERE b.balance_paisa <> coalesce(x.s, 0)"
                )
            )
        ).all()
        total = await db.scalar(
            text("SELECT coalesce(sum(balance_paisa), 0) FROM account_balances")
        )
        negative = await db.scalar(
            text(
                "SELECT count(*) FROM account_balances b JOIN accounts a ON a.id = b.account_id "
                "WHERE a.owner_type <> 'EXTERNAL' AND b.balance_paisa < 0"
            )
        )
    assert unbalanced == [], "invariant 1"
    assert mismatched == [], "invariant 2"
    assert total == 0, "invariant 5"
    assert negative == 0, "invariant 6"


async def money_world() -> dict[str, Any]:
    """The formation world, IN_PROGRESS with both members ACTIVE and milestone "M2" (share
    20 % of ৳120,000), the running example of §9.12.1."""
    w = await _world()
    async with as_user(w["client"], "CLIENT") as db:
        m2 = Milestone(project_id=w["pid"], name="M2", duration_days=5, share_bp=2000, position=0)
        other = Milestone(
            project_id=w["pid"], name="M3", duration_days=5, share_bp=8000, position=1
        )
        db.add_all([m2, other])
        await db.flush()
        w["m2"], w["m3"] = m2.id, other.id
        await db.commit()
    async with system() as db:
        await db.execute(
            update(Project)
            .where(Project.id == w["pid"])
            .values(status=ProjectStatus.IN_PROGRESS, budget_paisa=12_000_000)
        )
        await db.execute(
            update(TeamMember)
            .where(TeamMember.team_id == w["team"])
            .values(status=MemberStatus.ACTIVE)
        )
        w["member_b"] = await db.scalar(
            select(TeamMember.id).where(
                TeamMember.team_id == w["team"], TeamMember.developer_id == w["dev_b"]
            )
        )
        await db.commit()
    return w


async def funded_world(*, with_bonus: bool = True) -> dict[str, Any]:
    """§9.12.1 rows 0 and 1: the bonus pool (1,200,000) and M2's escrow (G 2,400,000; F 120,000;
    A 2,280,000), from a client deposit of exactly what they need."""
    w = await money_world()
    need = 2_400_000 + (1_200_000 if with_bonus else 0)
    await deposit(w["client"], need)
    if with_bonus:
        await system_post(
            "BONUS_FUND",
            "project",
            w["pid"],
            [e(user(w["client"]), -1_200_000), e(bonus(w["pid"]), 1_200_000)],
            idem=f"bonus-fund:{w['pid']}",
        )
    await system_post(
        "ESCROW_FUND",
        "milestone",
        w["m2"],
        [e(user(w["client"]), -2_400_000), e(PLATFORM, 120_000), e(escrow(w["m2"]), 2_280_000)],
        idem=f"fund:{w['m2']}",
    )
    return w


# --------------------------------------------------------------------------- §9.12.1 postings


async def test_rows_0_and_1_fund_the_bonus_pool_and_the_escrow() -> None:
    platform_before = await balance_of(PLATFORM)
    w = await funded_world()
    assert await balance_of(user(w["client"])) == 0
    assert await balance_of(bonus(w["pid"])) == 1_200_000
    assert await balance_of(escrow(w["m2"])) == 2_280_000
    assert await balance_of(PLATFORM) - platform_before == 120_000
    await assert_ledger_invariants()


async def test_row_2_normal_release_empties_the_escrow() -> None:
    w = await funded_world()
    await system_post(
        "RELEASE",
        "milestone",
        w["m2"],
        [e(escrow(w["m2"]), -2_280_000), e(user(w["dev_a"]), 1_368_000),
         e(user(w["dev_b"]), 912_000)],
        idem=f"release:{w['m2']}:r1",
    )  # fmt: skip
    assert await balance_of(escrow(w["m2"])) == 0
    assert await balance_of(user(w["dev_a"])) == 1_368_000
    assert await balance_of(user(w["dev_b"])) == 912_000
    await assert_ledger_invariants()


async def test_rows_3_and_7_reward_then_bonus_return() -> None:
    w = await funded_world()
    await system_post(
        "RELEASE",
        "milestone",
        w["m2"],
        [e(escrow(w["m2"]), -2_280_000), e(user(w["dev_a"]), 1_368_000),
         e(user(w["dev_b"]), 912_000)],
    )  # fmt: skip
    await system_post(
        "REWARD",
        "milestone",
        w["m2"],
        [e(bonus(w["pid"]), -75_854), e(user(w["dev_a"]), 75_854)],
        idem=f"reward:{w['m2']}:{w['member_a']}",
    )
    assert await balance_of(bonus(w["pid"])) == 1_124_146
    await system_post(
        "BONUS_RETURN",
        "project",
        w["pid"],
        [e(bonus(w["pid"]), -1_124_146), e(user(w["client"]), 1_124_146)],
        idem=f"bonus-return:{w['pid']}",
    )
    assert await balance_of(bonus(w["pid"])) == 0
    assert await balance_of(user(w["client"])) == 1_124_146
    assert await balance_of(user(w["dev_a"])) == 1_368_000 + 75_854
    await assert_ledger_invariants()


async def test_row_4_penalty_refunds_the_rest_inside_the_release() -> None:
    w = await funded_world()
    await system_post(
        "RELEASE",
        "milestone",
        w["m2"],
        [e(escrow(w["m2"]), -2_280_000), e(user(w["dev_a"]), 679_328),
         e(user(w["dev_b"]), 452_885), e(user(w["client"]), 1_147_787)],
    )  # fmt: skip
    assert await balance_of(user(w["client"])) == 1_147_787
    assert await balance_of(escrow(w["m2"])) == 0
    await assert_ledger_invariants()


async def test_row_5_dispute_partial_refers_to_the_dispute() -> None:
    w = await funded_world()
    async with system() as db:
        dispute = Dispute(
            process_version=1,
            project_id=w["pid"], milestone_id=w["m2"], opened_by=w["client"],
            respondent_id=w["dev_a"],
            category=DisputeCategory.MILESTONE_QUALITY, claim="The screens don't match the brief.",
            requested_outcome="Partial refund",
        )  # fmt: skip
        db.add(dispute)
        await db.flush()
        dispute_id = dispute.id
        await db.commit()
    await system_post(
        "DISPUTE_PARTIAL",
        "dispute",
        dispute_id,
        [e(escrow(w["m2"]), -2_280_000), e(user(w["dev_a"]), 820_800),
         e(user(w["dev_b"]), 547_200), e(user(w["client"]), 912_000)],
        idem=f"dispute:{dispute_id}",
    )  # fmt: skip
    assert await balance_of(user(w["client"])) == 912_000
    await assert_ledger_invariants()


async def test_row_6_a_repeated_key_returns_the_original_and_writes_nothing() -> None:
    w = await funded_world()
    entries = [e(escrow(w["m2"]), -2_280_000), e(user(w["dev_a"]), 1_368_000),
               e(user(w["dev_b"]), 912_000)]  # fmt: skip
    idem = f"release:{w['m2']}:r1"
    first = await system_post("RELEASE", "milestone", w["m2"], entries, idem=idem)
    again = await system_post("RELEASE", "milestone", w["m2"], entries, idem=idem)
    assert again == first
    async with system() as db:
        assert (
            await db.scalar(
                select(LedgerTransaction.id).where(LedgerTransaction.idempotency_key == idem)
            )
            == first
        )
    assert await balance_of(user(w["dev_a"])) == 1_368_000
    # The same key with other entries is refused.
    other = [e(escrow(w["m2"]), -1), e(user(w["dev_a"]), 1)]
    async with refused(DbContext.system(), "another transaction") as db:
        await post(db, "RELEASE", "milestone", w["m2"], other, idem=idem)
    await assert_ledger_invariants()


async def test_refund_returns_an_unstarted_escrow_to_the_client() -> None:
    w = await funded_world(with_bonus=False)
    await system_post(
        "REFUND",
        "milestone",
        w["m2"],
        [e(escrow(w["m2"]), -2_280_000), e(user(w["client"]), 2_280_000)],
        idem=f"refund:{w['m2']}",
    )
    assert await balance_of(escrow(w["m2"])) == 0
    await assert_ledger_invariants()


async def test_a_fee_of_zero_has_no_entry() -> None:
    w = await money_world()
    await deposit(w["client"], 10_000)
    await system_post(
        "ESCROW_FUND",
        "milestone",
        w["m2"],
        [e(user(w["client"]), -15), e(escrow(w["m2"]), 15)],
    )
    assert await balance_of(escrow(w["m2"])) == 15
    await assert_ledger_invariants()


# --------------------------------------------------------------------------- refusals


@pytest.mark.parametrize(
    ("name", "match"),
    [
        ("unbalanced", "sum to 0"),
        ("zero", "0 is never written"),
        ("float", "whole paisa"),
        ("unknown_user", "unknown user account"),
        ("unknown_escrow", "unknown escrow account"),
        ("one_entry", "2 to 60"),
        ("same_account_twice", "appears once"),
        ("wrong_sign", "breaks the rules"),
        ("other_milestone", "breaks the rules"),
        ("fee_to_a_user", "breaks the rules"),
        ("release_not_settled", "settled in full"),
        ("reward_to_platform", "breaks the rules"),
        ("bonus_return_to_a_member", "breaks the rules"),
    ],
)
async def test_the_definer_refuses_broken_postings(name: str, match: str) -> None:
    w = await funded_world()
    m2, pid, client, a = w["m2"], w["pid"], w["client"], w["dev_a"]
    cases: dict[str, tuple[str, str, uuid.UUID, list[dict[str, Any]]]] = {
        "unbalanced": ("RELEASE", "milestone", m2, [e(escrow(m2), -2_280_000), e(user(a), 1)]),
        "zero": ("RELEASE", "milestone", m2, [e(escrow(m2), -2_280_000), e(user(a), 2_280_000),
                                               e(user(w["dev_b"]), 0)]),
        "float": ("RELEASE", "milestone", m2, [{"account": escrow(m2), "amount_paisa": -1.5},
                                                {"account": user(a), "amount_paisa": 1.5}]),
        "unknown_user": ("RELEASE", "milestone", m2, [e(escrow(m2), -2_280_000),
                                                       e(user(uuid.uuid4()), 2_280_000)]),
        "unknown_escrow": ("RELEASE", "milestone", m2, [e(escrow(uuid.uuid4()), -5),
                                                         e(user(a), 5)]),
        "one_entry": ("RELEASE", "milestone", m2, [e(escrow(m2), -1)]),
        "same_account_twice": ("RELEASE", "milestone", m2, [e(escrow(m2), -2_280_000),
                                                             e(user(a), 1_000_000),
                                                             e(user(a), 1_280_000)]),
        "wrong_sign": ("RELEASE", "milestone", m2, [e(escrow(m2), 5), e(user(a), -5)]),
        "other_milestone": ("RELEASE", "milestone", w["m3"], [e(escrow(m2), -2_280_000),
                                                               e(user(a), 2_280_000)]),
        "fee_to_a_user": ("ESCROW_FUND", "milestone", w["m3"], [e(user(client), -100),
                                                                 e(user(a), 100)]),
        "release_not_settled": ("RELEASE", "milestone", m2, [e(escrow(m2), -1_000),
                                                              e(user(a), 1_000)]),
        "reward_to_platform": ("REWARD", "milestone", m2, [e(bonus(pid), -5), e(PLATFORM, 5)]),
        "bonus_return_to_a_member": ("BONUS_RETURN", "project", pid, [e(bonus(pid), -5),
                                                                      e(user(a), 5)]),
    }  # fmt: skip
    kind, rt, rid, entries = cases[name]
    async with refused(DbContext.system(), match) as db:
        await post(db, kind, rt, rid, entries)
    await assert_ledger_invariants()


@pytest.mark.parametrize("kind", ["FEE", "PENALTY_REFUND", "NOT_A_KIND"])
async def test_fee_and_penalty_refund_are_never_posted_alone(kind: str) -> None:
    w = await funded_world()
    async with refused(DbContext.system(), "never posted|unknown ledger kind") as db:
        await post(db, kind, "milestone", w["m2"],
                   [e(escrow(w["m2"]), -10), e(user(w["client"]), 10)])  # fmt: skip


async def test_an_overdraft_fails_the_balance_check() -> None:
    w = await money_world()
    await deposit(w["client"], 10_000)
    async with refused(DbContext.system(), "balance_nonneg") as db:
        await post(
            db,
            "ESCROW_FUND",
            "milestone",
            w["m2"],
            [e(user(w["client"]), -2_400_000), e(PLATFORM, 120_000),
             e(escrow(w["m2"]), 2_280_000)],
        )  # fmt: skip
    assert await balance_of(user(w["client"])) == 10_000


# --------------------------------------------------------------------------- the web branch


async def test_a_client_deposits_into_their_own_wallet_within_the_bounds() -> None:
    client = await make_user("CLIENT")
    async with as_user(client, "CLIENT") as db:
        txn = await post(db, "DEPOSIT", "user", client,
                         [e(EXTERNAL, -10_000), e(user(client), 10_000)])  # fmt: skip
        await post(db, "DEPOSIT", "user", client,
                   [e(EXTERNAL, -100_000_000), e(user(client), 100_000_000)])  # fmt: skip
        await db.commit()
    async with system() as db:
        row = await db.get(LedgerTransaction, txn)
        assert row is not None
        assert row.created_by == client
    assert await balance_of(user(client)) == 100_010_000
    for amount in (9_999, 100_000_001):
        async with refused(DbContext(user_id=client, role="CLIENT"), "breaks the rules") as db:
            await post(db, "DEPOSIT", "user", client,
                       [e(EXTERNAL, -amount), e(user(client), amount)])  # fmt: skip
    await assert_ledger_invariants()


async def test_the_web_session_posts_only_its_own_deposits_and_fundings() -> None:
    w = await funded_world()
    client, dev = w["client"], w["dev_a"]
    cases = [
        # someone else's wallet
        (DbContext(user_id=client, role="CLIENT"), "DEPOSIT", "user", dev,
         [e(EXTERNAL, -10_000), e(user(dev), 10_000)], "breaks the rules"),
        # a developer, an admin
        (DbContext(user_id=dev, role="DEVELOPER"), "DEPOSIT", "user", dev,
         [e(EXTERNAL, -10_000), e(user(dev), 10_000)], "only the money services"),
        (DbContext(user_id=w["admin"], role="ADMIN"), "DEPOSIT", "user", w["admin"],
         [e(EXTERNAL, -10_000), e(user(w["admin"]), 10_000)], "only the money services"),
        # SYSTEM-only kinds
        (DbContext(user_id=client, role="CLIENT"), "RELEASE", "milestone", w["m2"],
         [e(escrow(w["m2"]), -2_280_000), e(user(client), 2_280_000)], "may not post"),
        (DbContext(user_id=client, role="CLIENT"), "BONUS_RETURN", "project", w["pid"],
         [e(bonus(w["pid"]), -1_200_000), e(user(client), 1_200_000)], "may not post"),
        # fundings are SYSTEM writes only (D202), even by the project's own client
        (DbContext(user_id=client, role="CLIENT"), "ESCROW_FUND", "milestone", w["m3"],
         [e(user(client), -100), e(escrow(w["m3"]), 100)], "may not post"),
        (DbContext(user_id=client, role="CLIENT"), "BONUS_FUND", "project", w["pid"],
         [e(user(client), -100), e(bonus(w["pid"]), 100)], "may not post"),
        # another client's project
        (DbContext(user_id=w["other_client"], role="CLIENT"), "ESCROW_FUND", "milestone",
         w["m3"], [e(user(w["other_client"]), -100), e(escrow(w["m3"]), 100)],
         "may not post"),
        # a guest
        (DbContext.guest(), "DEPOSIT", "user", client,
         [e(EXTERNAL, -10_000), e(user(client), 10_000)], "only the money services"),
    ]  # fmt: skip
    for ctx, kind, rt, rid, entries, match in cases:
        async with refused(ctx, match) as db:
            await post(db, kind, rt, rid, entries)


async def test_the_wallet_ceiling_is_enforced() -> None:
    client = await make_user("CLIENT")
    async with system() as db:
        for _ in range(200):  # 200 × ৳10,00,000 = 20,000,000,000 paisa, the ceiling
            await post(db, "DEPOSIT", "user", client,
                       [e(EXTERNAL, -100_000_000), e(user(client), 100_000_000)])  # fmt: skip
        await db.commit()
    async with refused(DbContext.system(), "wallet is full") as db:
        await post(db, "DEPOSIT", "user", client,
                   [e(EXTERNAL, -10_000), e(user(client), 10_000)])  # fmt: skip
    assert await balance_of(user(client)) == 20_000_000_000


# --------------------------------------------------------------------------- grants, append-only


@pytest.mark.parametrize("role", ["CLIENT", "SYSTEM"])
async def test_runtime_roles_cannot_write_the_ledger_directly(role: str) -> None:
    w = await funded_world()
    async with system() as db:
        txn = await db.scalar(select(LedgerTransaction.id).limit(1))
        acc = await db.scalar(select(Account.id).where(Account.owner_id == w["client"]))
    ctx = DbContext.system() if role == "SYSTEM" else DbContext(user_id=w["client"], role="CLIENT")
    statements = [
        text("INSERT INTO ledger_entries (transaction_id, account_id, amount_paisa) "
             "VALUES (:t, :a, 5)").bindparams(t=txn, a=acc),
        text("UPDATE account_balances SET balance_paisa = balance_paisa + 5 WHERE account_id = :a")
        .bindparams(a=acc),
        text("INSERT INTO ledger_transactions (kind, reference_type, idempotency_key) "
             "VALUES ('DEPOSIT', 'user', :k)").bindparams(k=key()),
        text("INSERT INTO accounts (owner_type) VALUES ('PLATFORM')"),
        text("DELETE FROM ledger_entries"),
    ]  # fmt: skip
    for stmt in statements:
        async with refused(ctx, "permission denied") as db:
            await db.execute(stmt)


async def test_the_ledger_is_append_only_even_for_the_migrator(migrated: str) -> None:
    w = await funded_world()
    async with system() as db:
        payout = Payout(
            project_id=w["pid"], milestone_id=w["m2"], member_id=w["member_a"],
            developer_id=w["dev_a"], share_bp=6000, base_paisa=1_368_000, paid_paisa=1_368_000,
            payout_case=PayoutCase.BASE, policy={"case": "BASE"}, settings_version=6,
        )  # fmt: skip
        db.add(payout)
        await db.flush()
        payout_id = payout.id
        txn = await db.scalar(
            select(LedgerTransaction.id).where(
                LedgerTransaction.idempotency_key == f"fund:{w['m2']}"
            )
        )
        await db.commit()
    engine = create_engine(migrated)
    for stmt in (
        "UPDATE ledger_entries SET amount_paisa = amount_paisa WHERE transaction_id = :t",
        "DELETE FROM ledger_entries WHERE transaction_id = :t",
        "UPDATE ledger_transactions SET note = 'forged' WHERE id = :t",
        "DELETE FROM ledger_transactions WHERE id = :t",
        "TRUNCATE ledger_entries CASCADE",
        "TRUNCATE ledger_transactions CASCADE",
        "UPDATE payouts SET base_paisa = base_paisa WHERE id = :p",
        "DELETE FROM payouts WHERE id = :p",
        "UPDATE accounts SET owner_type = owner_type WHERE project_id = :pid",
    ):
        with engine.connect() as conn, pytest.raises(DBAPIError, match="append-only"):
            conn.execute(text(stmt), {"t": txn, "p": payout_id, "pid": w["pid"]})
    engine.dispose()


def test_an_unbalanced_transaction_fails_at_commit(migrated: str) -> None:
    """Only the definer posts, but even the owner can't commit entries that don't sum to 0."""
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tx = conn.begin()
        acc = conn.execute(
            text("SELECT id FROM accounts WHERE owner_type = 'PLATFORM'")
        ).scalar_one()
        txn = conn.execute(
            text("INSERT INTO ledger_transactions (kind, reference_type, idempotency_key) "
                 "VALUES ('FEE', 'test', :k) RETURNING id"), {"k": key()}
        ).scalar_one()  # fmt: skip
        conn.execute(
            text("INSERT INTO ledger_entries (transaction_id, account_id, amount_paisa) "
                 "VALUES (:t, :a, 7)"), {"t": txn, "a": acc}
        )  # fmt: skip
        with pytest.raises(DBAPIError, match="unbalanced"):
            tx.commit()
    engine.dispose()


# --------------------------------------------------------------------------- RLS


async def _visible_entries(uid: uuid.UUID, role: str, txn: uuid.UUID) -> int:
    async with as_user(uid, role) as db:
        return len(
            (
                await db.scalars(select(LedgerEntry.id).where(LedgerEntry.transaction_id == txn))
            ).all()
        )


async def test_ledger_rows_are_seen_by_their_owners_and_the_projects_client() -> None:
    w = await funded_world()
    release = await system_post(
        "RELEASE",
        "milestone",
        w["m2"],
        [e(escrow(w["m2"]), -2_280_000), e(user(w["dev_a"]), 1_368_000),
         e(user(w["dev_b"]), 912_000)],
    )  # fmt: skip
    # The client reads the escrow side (not the members' wallets); each member their own entry
    # only — never the escrow's, which would reveal a teammate's amount (D181).
    assert await _visible_entries(w["client"], "CLIENT", release) == 1
    assert await _visible_entries(w["dev_a"], "DEVELOPER", release) == 1
    assert await _visible_entries(w["dev_b"], "DEVELOPER", release) == 1
    assert await _visible_entries(w["admin"], "ADMIN", release) == 3
    assert await _visible_entries(w["other_client"], "CLIENT", release) == 0
    assert await _visible_entries(w["outsider"], "DEVELOPER", release) == 0
    async with as_user(w["dev_a"], "DEVELOPER") as db:
        owners = (await db.scalars(select(Account.owner_type))).all()
        assert set(owners) == {"USER"}
        assert await db.scalar(select(LedgerTransaction.id).where(LedgerTransaction.id == release))
    async with as_user(w["client"], "CLIENT") as db:
        kinds = {
            a.owner_type
            for a in (await db.scalars(select(Account).where(Account.project_id == w["pid"]))).all()
        }
        assert kinds == {"ESCROW", "BONUS"}
    async with as_user(w["other_client"], "CLIENT") as db:
        assert (await db.scalars(select(Account).where(Account.project_id == w["pid"]))).all() == []


async def test_project_money_rows_are_for_participants_and_admins() -> None:
    w = await funded_world()
    async with system() as db:
        esc = Escrow(project_id=w["pid"], milestone_id=w["m3"])
        sub = MilestoneSubmission(
            project_id=w["pid"], milestone_id=w["m2"], round=1, submitted_by=w["dev_a"],
            description="Done", submitted_at=NOW,
        )  # fmt: skip
        # Its own type and entity: never a real "ledger.invariant" alert in the gate's database.
        alert = PlatformAlert(type="test.visibility", severity=AlertSeverity.LOW,
                              entity_type="test", entity_id=uuid.uuid4(), message="test",
                              last_seen_at=NOW)  # fmt: skip
        db.add_all([esc, sub, alert])
        await db.flush()
        ids = {"escrow": esc.id, "submission": sub.id, "alert": alert.id}
        await db.commit()
    for model, row in ((Escrow, ids["escrow"]), (MilestoneSubmission, ids["submission"])):
        for uid, role, visible in (
            (w["client"], "CLIENT", True), (w["dev_a"], "DEVELOPER", True),
            (w["admin"], "ADMIN", True), (w["other_client"], "CLIENT", False),
            (w["outsider"], "DEVELOPER", False),
        ):  # fmt: skip
            async with as_user(uid, role) as db:
                seen = await db.scalar(select(model.id).where(model.id == row)) is not None
                assert seen is visible, (model.__tablename__, role, visible)
    for uid, role, visible in ((w["admin"], "ADMIN", True), (w["client"], "CLIENT", False),
                               (w["dev_a"], "DEVELOPER", False)):  # fmt: skip
        async with as_user(uid, role) as db:
            seen = await db.scalar(select(PlatformAlert.id).where(PlatformAlert.id == ids["alert"]))
            assert (seen is not None) is visible
    # Web sessions never write money rows, not even participants.
    async with refused(DbContext(user_id=w["client"], role="CLIENT"), "row-level security") as db:
        db.add(Escrow(project_id=w["pid"], milestone_id=w["m2"]))
    # An UPDATE that RLS hides changes nothing (no error, 0 rows).
    async with as_user(w["dev_a"], "DEVELOPER") as db:
        result = await db.execute(
            update(MilestoneSubmission)
            .where(MilestoneSubmission.id == ids["submission"])
            .values(decision=SubmissionDecision.APPROVED, rating=5, decided_at=NOW)
            .execution_options(synchronize_session=False)
        )
        assert result.rowcount == 0  # type: ignore[attr-defined]
        await db.commit()
    async with system() as db:
        decision = await db.scalar(
            select(MilestoneSubmission.decision).where(MilestoneSubmission.id == ids["submission"])
        )
    assert decision == SubmissionDecision.PENDING


async def test_former_members_keep_reading_their_own_payouts() -> None:
    w = await funded_world()
    async with system() as db:
        payout = Payout(
            project_id=w["pid"], milestone_id=w["m2"], member_id=w["member_a"],
            developer_id=w["dev_a"], share_bp=6000, base_paisa=1_368_000, paid_paisa=1_368_000,
            payout_case=PayoutCase.BASE, policy={"case": "BASE"}, settings_version=6,
        )  # fmt: skip
        db.add(payout)
        await db.flush()
        pid = payout.id
        await db.execute(
            update(TeamMember)
            .where(TeamMember.id == w["member_a"])
            .values(status=MemberStatus.LEFT)
        )
        await db.commit()
    async with as_user(w["dev_a"], "DEVELOPER") as db:
        assert await db.scalar(select(Payout.id).where(Payout.id == pid)) == pid
    async with as_user(w["outsider"], "DEVELOPER") as db:
        assert await db.scalar(select(Payout.id).where(Payout.id == pid)) is None


# --------------------------------------------------------------------------- guard triggers


async def test_a_funded_escrow_keeps_its_amounts_and_frozen_never_releases() -> None:
    # Funded for real (rows 0-1), so the escrow row matches the ledger: the shared test database
    # must always pass `ledger.verify` (the gate runs it after the E2E).
    w = await funded_world()
    async with system() as db:
        esc = Escrow(project_id=w["pid"], milestone_id=w["m2"])
        db.add(esc)
        await db.flush()
        esc.status, esc.funded_at = EscrowStatus.FUNDED, NOW
        esc.gross_paisa, esc.fee_paisa, esc.amount_paisa = 2_400_000, 120_000, 2_280_000
        await db.flush()
        eid = esc.id
        await db.commit()
    async with refused(DbContext.system(), "keeps its amounts") as db:
        await db.execute(update(Escrow).where(Escrow.id == eid).values(amount_paisa=1))
    async with system() as db:
        await db.execute(
            update(Escrow).where(Escrow.id == eid)
            .values(status=EscrowStatus.FROZEN, frozen_reason="Dispute opened")
        )  # fmt: skip
        await db.commit()
    for target in (EscrowStatus.RELEASED, EscrowStatus.PARTIALLY_RELEASED, EscrowStatus.REFUNDED):
        async with refused(DbContext.system(), "not allowed") as db:
            await db.execute(
                update(Escrow).where(Escrow.id == eid).values(status=target, frozen_reason=None)
            )
    async with refused(DbContext.system(), "not allowed") as db:
        await db.execute(
            update(Escrow).where(Escrow.id == eid)
            .values(status=EscrowStatus.UNFUNDED, frozen_reason=None, funded_at=None)
        )  # fmt: skip


def _submission(w: dict[str, Any], round_: int, description: str) -> MilestoneSubmission:
    return MilestoneSubmission(
        project_id=w["pid"],
        milestone_id=w["m2"],
        round=round_,
        submitted_by=w["dev_a"],
        description=description,
        submitted_at=NOW,
    )


async def test_a_decided_submission_never_changes() -> None:
    w = await money_world()
    async with system() as db:
        sub = _submission(w, 1, "Done")
        db.add(sub)
        await db.flush()
        sid = sub.id
        await db.commit()
    async with refused(DbContext.system(), "what was submitted") as db:
        await db.execute(
            update(MilestoneSubmission).where(MilestoneSubmission.id == sid).values(description="X")
        )
    async with system() as db:
        await db.execute(
            update(MilestoneSubmission).where(MilestoneSubmission.id == sid)
            .values(decision=SubmissionDecision.APPROVED, rating=5, decided_at=NOW)
        )  # fmt: skip
        await db.commit()
    async with refused(DbContext.system(), "decided submission") as db:
        await db.execute(
            update(MilestoneSubmission).where(MilestoneSubmission.id == sid).values(rating=1)
        )
    # A second PENDING round is refused while one is pending.
    async with system() as db:
        db.add(_submission(w, 2, "Again"))
        await db.commit()
    async with refused(DbContext.system(), "one_pending") as db:
        db.add(_submission(w, 3, "Third"))


@pytest.mark.parametrize(
    ("shares", "match"),
    [
        ("missing", "exactly the split"),
        ("extra", "exactly the split"),
        ("sum", "sum to 10000"),
        ("negative", "0 to 10000"),
        ("fraction", "0 to 10000"),
    ],
)
async def test_split_shares_are_checked(shares: str, match: str) -> None:
    w = await money_world()
    a, b = str(w["member_a"]), str(w["member_b"])
    bad: dict[str, dict[str, Any]] = {
        "missing": {a: 10000},
        "extra": {a: 5000, b: 4000, str(uuid.uuid4()): 1000},
        "sum": {a: 5000, b: 4999},
        "negative": {a: 10001, b: -1},
        "fraction": {a: 5000.5, b: 4999.5},
    }
    async with refused(DbContext.system(), match) as db:
        db.add(ContributionSplit(project_id=w["pid"], milestone_id=w["m2"],
                                 members=[w["member_a"], w["member_b"]], shares=bad[shares],
                                 status=SplitStatus.PROPOSED, deadline_at=NOW))  # fmt: skip


async def test_a_settled_split_never_changes_except_being_used() -> None:
    w = await money_world()
    a, b = w["member_a"], w["member_b"]
    async with system() as db:
        split = ContributionSplit(project_id=w["pid"], milestone_id=w["m2"], members=[a, b],
                                  shares={str(a): 6000, str(b): 4000},
                                  status=SplitStatus.AGREED)  # fmt: skip
        db.add(split)
        await db.flush()
        sid = split.id
        await db.commit()
    async with refused(DbContext.system(), "settled split") as db:
        await db.execute(
            update(ContributionSplit).where(ContributionSplit.id == sid)
            .values(shares={str(a): 5000, str(b): 5000})
        )  # fmt: skip
    async with system() as db:
        await db.execute(
            update(ContributionSplit).where(ContributionSplit.id == sid).values(used=True)
        )
        await db.commit()
    async with refused(DbContext.system(), "settled split") as db:
        await db.execute(
            update(ContributionSplit).where(ContributionSplit.id == sid).values(used=False)
        )


async def test_a_money_rows_project_is_its_milestones() -> None:
    w = await money_world()
    other = await money_world()
    async with refused(DbContext.system(), "does not match") as db:
        db.add(Escrow(project_id=other["pid"], milestone_id=w["m2"]))
    async with refused(DbContext.system(), "member of the project") as db:
        db.add(Payout(project_id=w["pid"], milestone_id=w["m2"], member_id=other["member_a"],
                      developer_id=other["dev_a"], share_bp=10000, base_paisa=1, paid_paisa=1,
                      payout_case=PayoutCase.BASE, policy={}, settings_version=6))  # fmt: skip
