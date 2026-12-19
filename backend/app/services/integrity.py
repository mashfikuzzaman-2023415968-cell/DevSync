"""Integrity flags and reviewer trust (spec §9.14–9.15, §7.7; D229, D230, D246, D251, D256).

- **Flags are explanations, not verdicts** (D230): each names its rule, its subjects and the
  evidence; an OPEN flag for the same rule and subjects is refreshed, never duplicated (D251);
  admins are told once per new flag. Only Phase 12's admin confirms or dismisses one.
- **Reviewer trust** (§9.14) from real inputs: account age, completed projects, verified
  (D246), the share of the reviewer's earlier reviews not marked INCONSISTENT (1 for a first
  review), × 0 for a confirmed colluder, × 0.5 with an open flag. Stored with its components in
  `reviewer_trust`, refreshed by `integrity.scan` and before each reputation update.

Everything here runs in the caller's SYSTEM session.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms import integrity as ig
from app.algorithms.review_rules import normalize
from app.algorithms.trust import Reviewer, TrustParams, reviewer_trust
from app.core import task_queue
from app.core.audit import write_audit
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.logging import get_logger
from app.core.notification_types import NotificationType
from app.core.redis import get_redis
from app.db.context import DbContext
from app.db.session import open_session
from app.models.bidding import Bid, BidStatus
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import DeviceSeen, User, UserRole, UserStatus
from app.models.money import Payout
from app.models.profiles import Certificate, DeveloperProfile, VerificationStatus
from app.models.projects import Project, ProjectStatus
from app.models.reputation import ReputationSnapshot
from app.models.reviews import (
    FlagRule,
    FlagStatus,
    IntegrityFlag,
    MilestoneRating,
    Review,
    ReviewerTrust,
    ReviewKind,
    ReviewStatus,
    ReviewVisibility,
)
from app.schemas.platform_settings import PlatformSettingsValues
from app.services import notifications, platform_settings

log = get_logger(__name__)

Q4 = Decimal("0.0001")
# Rules whose confirmation marks the accounts as colluders (trust × 0, §9.14).
COLLUSION_RULES = frozenset({FlagRule.R1, FlagRule.R2, FlagRule.R3, FlagRule.R4,
                             FlagRule.SELF_DEALING})  # fmt: skip


def subject_key(ids: Iterable[uuid.UUID]) -> str:
    """The flag's identity beside its rule (D251): the sorted subject ids."""
    return "|".join(sorted(str(i) for i in set(ids)))


async def upsert_flag(
    db: AsyncSession,
    rule: FlagRule,
    subject_type: str,
    subject_ids: Sequence[uuid.UUID],
    details: dict[str, Any],
    *,
    now: datetime,
    tell_admins: bool = True,
    key: str | None = None,
) -> tuple[uuid.UUID, bool]:
    """Raise a flag, or refresh the OPEN one for the same rule and subjects (D251). Returns
    (flag id, created). Admins are told about a new flag here unless the caller tells them once
    for a whole run (`scan`, D262). `key` replaces the subjects as its identity where one subject
    can have several findings (D337)."""
    ids = sorted(set(subject_ids), key=str)
    key = key or subject_key(ids)
    existing = await db.scalar(
        select(IntegrityFlag).where(
            IntegrityFlag.rule == rule,
            IntegrityFlag.subject_key == key,
            IntegrityFlag.status == FlagStatus.OPEN,
        )
    )
    if existing is not None:
        existing.details = details
        existing.last_seen_at = now
        await db.flush()
        return existing.id, False
    flag = IntegrityFlag(rule=rule, subject_type=subject_type, subject_ids=ids, subject_key=key,
                         details=details, last_seen_at=now)  # fmt: skip
    db.add(flag)
    await db.flush()
    if tell_admins:
        await _tell_admins(db, 1, now)
    return flag.id, True


async def self_dealers(client_id: uuid.UUID, developer_ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    """The bidders a CONFIRMED `SELF_DEALING` flag names together with this client (D273). Read
    in a SYSTEM session: flags are admin-only. Open or dismissed flags exclude nobody."""
    if not developer_ids:
        return set()
    async with open_session(DbContext.system(), job=True) as db:
        rows = await db.scalars(
            select(IntegrityFlag.subject_ids).where(
                IntegrityFlag.rule == FlagRule.SELF_DEALING,
                IntegrityFlag.status == FlagStatus.CONFIRMED,
                IntegrityFlag.subject_ids.contains([client_id]),
            )
        )
        named = {u for ids in rows for u in ids}
    return named & set(developer_ids)


async def _tell_admins(db: AsyncSession, new_flags: int, now: datetime) -> None:
    """§12 "Integrity flag": every active admin, in-app, once per run (D262)."""
    admins = await db.scalars(
        select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
    )
    what = "A new integrity flag" if new_flags == 1 else f"{new_flags} new integrity flags"
    for admin in admins.all():
        await notifications.notify(
            db, admin, NotificationType.INTEGRITY_FLAG,
            title=f"{what} to review",
            body="Patterns worth a look were found. Nothing changes until you decide.",
            link="/admin/flags", at=now,
        )  # fmt: skip
        # Written as it goes: the preference read opens its own session, and a transaction left
        # idle across many of them would pass the 10 s idle limit (D263).
        await db.flush()


@dataclass(frozen=True)
class FlagState:
    """Who and what is under an OPEN flag, and who is a confirmed colluder."""

    open_users: frozenset[uuid.UUID]
    open_reviews: frozenset[uuid.UUID]
    colluders: frozenset[uuid.UUID]


async def flag_state(db: AsyncSession) -> FlagState:
    rows = await db.execute(
        select(IntegrityFlag.rule, IntegrityFlag.subject_type, IntegrityFlag.subject_ids,
               IntegrityFlag.status)
        .where(IntegrityFlag.status.in_((FlagStatus.OPEN, FlagStatus.CONFIRMED)),
               IntegrityFlag.rule != FlagRule.CODE_SIMILARITY)  # never reputation (D331)
    )  # fmt: skip
    open_users: set[uuid.UUID] = set()
    open_reviews: set[uuid.UUID] = set()
    colluders: set[uuid.UUID] = set()
    for rule, subject_type, subjects, status in rows.all():
        if status is FlagStatus.OPEN:
            (open_reviews if subject_type == "REVIEW" else open_users).update(
                subjects if subject_type in ("REVIEW", "USER") else ()
            )
        elif rule in COLLUSION_RULES and subject_type == "USER":
            colluders.update(subjects)
    return FlagState(frozenset(open_users), frozenset(open_reviews), frozenset(colluders))


def trust_params(settings: PlatformSettingsValues) -> TrustParams:
    t = settings.trust
    return TrustParams(
        age_weight=t.age_weight, age_full_days=t.age_full_days,
        completed_weight=t.completed_weight, completed_full=t.completed_full,
        verified_weight=t.verified_weight, consistency_weight=t.consistency_weight,
        min_trust=t.min_trust, open_flag_factor=t.open_flag_factor,
    )  # fmt: skip


async def _verified(db: AsyncSession, user: User) -> bool:
    """D246: phone and email verified, and a complete profile or a verified certificate (a
    developer) or a verified payment method (a client)."""
    if user.phone_verified_at is None or user.email_verified_at is None:
        return False
    if user.role == UserRole.CLIENT:
        return user.payment_verified_at is not None
    profile = await db.scalar(select(DeveloperProfile).where(DeveloperProfile.user_id == user.id))
    if profile is not None and (profile.headline or profile.bio):
        return True
    cert = await db.scalar(
        select(Certificate.id)
        .where(Certificate.user_id == user.id, Certificate.status == VerificationStatus.VERIFIED)
        .limit(1)
    )
    return cert is not None


async def _completed(db: AsyncSession, user: User) -> int:
    if user.role == UserRole.CLIENT:
        n = await db.scalar(
            select(func.count())
            .select_from(Project)
            .where(Project.client_id == user.id, Project.status == ProjectStatus.COMPLETED)
        )
    else:
        n = await db.scalar(
            select(func.count())
            .select_from(TeamMember)
            .where(TeamMember.developer_id == user.id, TeamMember.status == MemberStatus.COMPLETED)
        )
    return int(n or 0)


async def _consistency_history(db: AsyncSession, user_id: uuid.UUID) -> Decimal:
    """The share of the reviewer's reviews not marked INCONSISTENT; 1 with none yet."""
    rows = list(await db.scalars(select(Review.flags).where(Review.reviewer_id == user_id)))
    if not rows:
        return Decimal(1)
    kept = sum(1 for flags in rows if "INCONSISTENT" not in (flags or []))
    return (Decimal(kept) / Decimal(len(rows))).quantize(Q4)


async def refresh_trust(
    db: AsyncSession,
    user_ids: Iterable[uuid.UUID],
    settings: PlatformSettingsValues,
    *,
    now: datetime,
    state: FlagState | None = None,
) -> dict[uuid.UUID, Decimal]:
    """Compute and store each user's §9.14 trust; returns {user: trust}."""
    flags = state or await flag_state(db)
    params = trust_params(settings)
    out: dict[uuid.UUID, Decimal] = {}
    for uid in sorted(set(user_ids), key=str):
        user = await db.get(User, uid)
        if user is None:
            continue
        reviewer = Reviewer(
            age_days=max(0, (now - user.created_at).days),
            completed=await _completed(db, user),
            verified=await _verified(db, user),
            consistency_history=await _consistency_history(db, uid),
            confirmed_colluder=uid in flags.colluders,
            open_flag=uid in flags.open_users,
        )
        value = reviewer_trust(reviewer, params).quantize(Q4)
        components = {
            "age_days": reviewer.age_days, "completed": reviewer.completed,
            "verified": reviewer.verified,
            "consistency_history": str(reviewer.consistency_history),
            "confirmed_colluder": reviewer.confirmed_colluder, "open_flag": reviewer.open_flag,
        }  # fmt: skip
        await db.execute(
            insert(ReviewerTrust)
            .values(user_id=uid, value=value, components=components, computed_at=now)
            .on_conflict_do_update(
                index_elements=["user_id"],
                set_={"value": value, "components": components, "computed_at": now},
            )
        )
        out[uid] = value
    return out


# --------------------------------------------------------------------------- the scan (D230)

DIRTY_KEY = "integrity:dirty"
DIRTY_MEMBER = "scan"
DEBOUNCE_SECONDS = 120
_REMOVE_IF_SAME = """
local s = redis.call('ZSCORE', KEYS[1], ARGV[1])
if s and tonumber(s) == tonumber(ARGV[2]) then return redis.call('ZREM', KEYS[1], ARGV[1]) end
return 0
"""


async def mark_dirty(now: datetime) -> None:
    """After a review is submitted: scan within a couple of minutes (D165's debounce). Only the
    first mark of a burst is kept; the dispatcher clears it before queuing the scan, so an event
    arriving meanwhile marks again and is picked up by the next one: never lost."""
    try:
        await get_redis().zadd(DIRTY_KEY, {DIRTY_MEMBER: now.timestamp()}, nx=True)
    except RedisError as exc:  # the nightly scan still catches it
        log.warning("integrity_mark_failed", error=type(exc).__name__)


async def dispatch_if_due(now: datetime) -> bool:
    """Scheduler, every minute: queue a scan when the first unscanned review is ≥ 2 min old."""
    redis = get_redis()
    score = await redis.zscore(DIRTY_KEY, DIRTY_MEMBER)
    if score is None or float(score) > now.timestamp() - DEBOUNCE_SECONDS:
        return False
    if not await redis.eval(_REMOVE_IF_SAME, 1, DIRTY_KEY, DIRTY_MEMBER, repr(float(score))):
        return False
    task_queue.enqueue("integrity.scan")
    return True


def _s(value: uuid.UUID) -> str:
    return str(value)


async def _inputs(db: AsyncSession, now: datetime) -> dict[str, Any]:
    """Everything the rules read, as plain values (revealed reviews only: a hidden review is
    never evidence, D225)."""
    reviews = (
        await db.execute(
            select(Review.id, Review.reviewer_id, Review.reviewee_id, Review.overall,
                   Review.created_at, Review.project_id, Review.kind)
            .where(Review.visibility == ReviewVisibility.VISIBLE,
                   Review.status != ReviewStatus.INVALIDATED)
        )
    ).all()  # fmt: skip
    ratings = [
        ig.Rating(_s(i), _s(a), _s(b), normalize(o), at, _s(p)) for i, a, b, o, at, p, _k in reviews
    ]
    completed = (
        await db.execute(
            select(Project.id, Project.client_id, Project.completed_at)
            .where(Project.status == ProjectStatus.COMPLETED, Project.completed_at.is_not(None))
        )
    ).all()  # fmt: skip
    client_rating: dict[tuple[str, str], list[Decimal]] = defaultdict(list)
    for _i, _a, b, o, _at, p, k in reviews:
        if k is ReviewKind.CLIENT_TO_DEV:
            client_rating[(_s(p), _s(b))].append(normalize(o))
    for pid, devs, rating in (
        await db.execute(
            select(MilestoneRating.project_id, MilestoneRating.developer_ids,
                   MilestoneRating.rating)
        )
    ).all():  # fmt: skip
        for d in devs:
            client_rating[(_s(pid), _s(d))].append(normalize(rating))
    members = defaultdict(list)
    for pid, dev in (
        await db.execute(
            select(Team.project_id, TeamMember.developer_id)
            .join(TeamMember, TeamMember.team_id == Team.id)
            .where(TeamMember.status == MemberStatus.COMPLETED)
        )
    ).all():  # fmt: skip
        members[_s(pid)].append(_s(dev))
    projects = [
        ig.ClientProject(_s(pid), _s(client), at,
                         {d: tuple(client_rating[(_s(pid), d)]) for d in members[_s(pid)]})
        for pid, client, at in completed
        if at is not None
    ]  # fmt: skip
    payouts = defaultdict(list)
    for pid, policy in (await db.execute(select(Payout.project_id, Payout.policy))).all():
        payouts[_s(pid)].append(policy)
    peers = defaultdict(list)
    for _i, _a, _b, o, _at, p, k in reviews:
        if k is ReviewKind.DEV_TO_DEV:
            peers[_s(p)].append(normalize(o))
    teams = []
    for pid, _client, _done in completed:
        pol = payouts[_s(pid)]
        pis = [Decimal(str(x["pi_hat"])) for x in pol if x.get("pi_hat") is not None]
        teams.append(ig.TeamEvidence(
            _s(pid), tuple(members[_s(pid)]), tuple(peers[_s(pid)]),
            (sum(pis, Decimal(0)) / len(pis)) if pis else None,
            sum(1 for x in pol if x.get("on_time") is False),
        ))  # fmt: skip
    bids = [
        ig.BidRecord(_s(bid), _s(pid), _s(client), _s(dev), at, status is BidStatus.WITHDRAWN,
                     net.hex() if net else None)
        for bid, pid, client, dev, at, status, net in (
            await db.execute(
                select(Bid.id, Bid.project_id, Project.client_id, Bid.developer_id, Bid.created_at,
                       Bid.status, Bid.network_hash)
                .join(Project, Project.id == Bid.project_id)
            )
        ).all()
    ]  # fmt: skip
    fingerprints: dict[str, set[str]] = defaultdict(set)
    for uid, fp in (
        await db.execute(select(DeviceSeen.user_id, DeviceSeen.fingerprint_hash))
    ).all():
        fingerprints[_s(uid)].add(bytes(fp).hex())
    users = (
        await db.execute(
            select(User.id, User.created_at, User.phone_e164, User.phone_verified_at)
        )
    ).all()  # fmt: skip
    return {
        "ratings": ratings, "projects": projects, "teams": teams, "bids": bids,
        "fingerprints": {k: frozenset(v) for k, v in fingerprints.items()},
        "created": {_s(u): c for u, c, _p, _v in users},
        "phones": {_s(u): p for u, _c, p, v in users if p and v is not None},
        "pairs": {(b.client, b.developer) for b in bids}
        | {(p.client, d) for p in projects for d in p.ratings},
    }  # fmt: skip


def findings(data: dict[str, Any], now: datetime) -> list[ig.Finding]:
    """Every rule over the loaded data, in a fixed order (PURE given `data`)."""
    return [
        *ig.r1_repeat_pairs(data["projects"], now),
        *ig.r2_reciprocal_inflation(data["teams"]),
        *ig.r3_rings(data["ratings"], now),
        *ig.r4_new_accounts(data["created"], data["ratings"], now),
        *ig.b1_coordinated_bids(data["bids"], data["fingerprints"]),
        *ig.b2_bid_churn(data["bids"]),
        *ig.b3_captive_bidding(data["bids"]),
        *ig.self_dealing(data["pairs"], data["fingerprints"], data["phones"]),
    ]


async def scan(now: datetime) -> dict[str, int]:
    """`integrity.scan` (D230): run every rule, raise or refresh flags, refresh every
    reviewer's trust. One SYSTEM transaction; re-running finds the same flags (D251)."""
    async with open_session(DbContext.system(), job=True) as db:
        await db.execute(
            select(func.pg_advisory_xact_lock(func.hashtextextended("integrity.scan", 0)))
        )
        _version, settings = await platform_settings.get_active(db)
        data = await _inputs(db, now)
        created = refreshed = 0
        for f in findings(data, now):
            _id, new = await upsert_flag(
                db, FlagRule(f.rule), f.subject_type, [uuid.UUID(s) for s in f.subject_ids],
                {**f.details}, now=now, tell_admins=False,
            )  # fmt: skip
            created += new
            refreshed += not new
        reviewers = {uuid.UUID(r.reviewer) for r in data["ratings"]}
        trust = await refresh_trust(db, reviewers, settings, now=now)
        await db.commit()
    if created:  # after the commit: the scan's locks never wait on the number of admins (D263)
        async with open_session(DbContext.system(), job=True) as db:
            await _tell_admins(db, created, now)
            await db.commit()
    log.info("integrity_scan", created=created, refreshed=refreshed, trust=len(trust))
    return {"flags_created": created, "flags_refreshed": refreshed, "trust_refreshed": len(trust)}


# --------------------------------------------------------------------------- Phase 12 (D235)

MIN_REASON = 20


async def _affected_projects(db: AsyncSession, flag: IntegrityFlag) -> list[uuid.UUID]:
    """COMPLETED projects whose reputation a decision on this flag can change: those with a
    review by (or a milestone rated by) a flagged user, or the flagged review's project. None for a
    coding flag: it never touches reputation (D331)."""
    if flag.rule is FlagRule.CODE_SIMILARITY:
        return []
    subjects = list(flag.subject_ids)
    if flag.subject_type == "REVIEW":
        rows = await db.scalars(select(Review.project_id).where(Review.id.in_(subjects)))
    else:
        rows = await db.scalars(
            select(Review.project_id).where(Review.reviewer_id.in_(subjects))
            .union(select(Project.id).where(Project.client_id.in_(subjects),
                                            Project.status == ProjectStatus.COMPLETED))
        )  # fmt: skip
    ids = set(rows.all())
    if not ids:
        return []
    done = await db.scalars(
        select(Project.id).where(Project.id.in_(ids), Project.status == ProjectStatus.COMPLETED)
    )
    return sorted(done.all(), key=str)


async def _decide(
    db: AsyncSession, flag_id: uuid.UUID, status: FlagStatus, *, reason: str,
    admin_id: uuid.UUID, now: datetime,
) -> tuple[IntegrityFlag, list[uuid.UUID]]:  # fmt: skip
    if len(reason.strip()) < MIN_REASON:
        raise DomainError("Give a reason of at least 20 characters.",
                          code=ErrorCode.VALIDATION_ERROR)  # fmt: skip
    flag = await db.scalar(
        select(IntegrityFlag).where(IntegrityFlag.id == flag_id).with_for_update()
    )
    if flag is None:
        raise NotFoundError
    if flag.status is not FlagStatus.OPEN:
        raise InvalidStateTransition(flag.status.value, [], "This flag was already decided.")
    flag.status, flag.decided_by, flag.reason, flag.decided_at = (
        status, admin_id, reason.strip(), now,
    )  # fmt: skip
    await db.flush()
    return flag, await _affected_projects(db, flag)


async def confirm_flag(
    flag_id: uuid.UUID, reason: str, admin_id: uuid.UUID, now: datetime, *, sanction: bool = False
) -> list[uuid.UUID]:
    """An admin confirms a flag: a collusion rule's users weigh 0 from now on (§9.14 "× 0 for a
    confirmed colluder"), the flagged reviews stop counting, and every affected project's
    reputation is recalculated after the commit. `sanction` is recorded for Phase 12's account
    actions. A coding flag instead voids its session, in the same transaction (D331). Returns the
    affected projects."""
    from app.services import coding_void  # noqa: PLC0415 - jobs import this module first

    voided = None
    async with open_session(DbContext.system(), job=True) as db:
        flag, projects = await _decide(
            db, flag_id, FlagStatus.CONFIRMED, reason=reason, admin_id=admin_id, now=now
        )
        await write_audit(
            db, action="integrity.confirm", entity_type="integrity_flag", entity_id=flag.id,
            actor_id=admin_id, actor_role="ADMIN",
            after={"rule": flag.rule.value, "sanction": sanction, "projects": len(projects)},
        )  # fmt: skip
        if flag.rule is FlagRule.CODE_SIMILARITY:
            voided = await coding_void.for_flag(db, flag, admin_id=admin_id, now=now)
        await db.commit()
    if voided is not None:
        await coding_void.tell(voided, blocked_until=coding_void.lifts_at(now))
    for p in projects:
        task_queue.enqueue("reputation.update_project", str(p))
    return projects


async def dismiss_flag(flag_id: uuid.UUID, reason: str, admin_id: uuid.UUID, now: datetime
                       ) -> list[uuid.UUID]:  # fmt: skip
    """An admin dismisses a flag: the weights it held back are restored by recalculating every
    affected project after the commit."""
    async with open_session(DbContext.system(), job=True) as db:
        flag, projects = await _decide(
            db, flag_id, FlagStatus.DISMISSED, reason=reason, admin_id=admin_id, now=now
        )
        await write_audit(
            db, action="integrity.dismiss", entity_type="integrity_flag", entity_id=flag.id,
            actor_id=admin_id, actor_role="ADMIN",
            after={"rule": flag.rule.value, "projects": len(projects)},
        )  # fmt: skip
        await db.commit()
    for p in projects:
        task_queue.enqueue("reputation.update_project", str(p))
    return projects


@dataclass(frozen=True)
class Effect:
    developer_id: uuid.UUID
    before: dict[str, str]
    after: dict[str, str]


async def flag_effect(flag_id: uuid.UUID, now: datetime) -> list[Effect]:
    """§9.15's "effect on reputation (before/after)" for the admin queue: each affected
    developer's snapshot now and as it would be if the flag were confirmed. Computed by the real
    update inside a transaction that is always rolled back: nothing is written (D235)."""
    from app.services import reputation_update  # noqa: PLC0415 - it imports this module

    fields = ("omega", "x", "xm", "beta", "mu", "t", "c", "p")

    async def snapshots(
        db: AsyncSession, devs: Iterable[uuid.UUID]
    ) -> dict[uuid.UUID, dict[str, str]]:
        rows = await db.scalars(
            select(ReputationSnapshot).where(ReputationSnapshot.developer_id.in_(list(devs)))
        )
        return {s.developer_id: {f: str(getattr(s, f)) for f in fields} for s in rows.all()}

    async with open_session(DbContext.system(), job=True) as db:
        flag = await db.get(IntegrityFlag, flag_id)
        if flag is None:
            raise NotFoundError
        projects = await _affected_projects(db, flag)
        devs = sorted(
            set(await db.scalars(
                select(TeamMember.developer_id).join(Team, Team.id == TeamMember.team_id)
                .where(Team.project_id.in_(projects), TeamMember.status == MemberStatus.COMPLETED)
            )),
            key=str,
        )  # fmt: skip
        before = await snapshots(db, devs)
        if flag.status is FlagStatus.OPEN:
            flag.status = FlagStatus.CONFIRMED
            flag.decided_at = now
            flag.reason = "Preview of the effect (rolled back)."
            await db.flush()
        for p in projects:
            await reputation_update.run(db, p, now=now)
        after = await snapshots(db, devs)
        await db.rollback()
    return [Effect(d, before.get(d, {}), after.get(d, {})) for d in devs]
