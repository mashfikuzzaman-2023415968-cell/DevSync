"""Money notifications and emails (spec §12, §1.6; D192, D213, D214).

Each function runs in the caller's SYSTEM transaction, after its state change, so a notification
exists exactly when the change committed. Preferences apply through `notifications.notify`
(D163). Amounts: a member is only ever told their own amount; the client is told the totals.
Links follow D192: reviews and countdowns open the Milestones tab on the milestone, payments and
splits the Payments tab, a member's payment their earnings.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import task_queue
from app.core.logging import get_logger
from app.core.money import format_taka
from app.core.money_types import PayoutCase
from app.db.context import DbContext
from app.db.session import open_session
from app.models.formation import MemberStatus, Team, TeamMember
from app.models.identity import User, UserRole, UserStatus
from app.models.money import Dispute, MilestoneSubmission, Payout
from app.models.projects import Milestone, Project
from app.services.notifications import EmailSpec, notify, notify_once

log = get_logger(__name__)
DHAKA = ZoneInfo("Asia/Dhaka")
EARNINGS_LINK = "/dev/earnings"
# "Sent once" for waiting-for-funding: any earlier notification for the milestone counts (D213).
EVER = datetime(2000, 1, 1, tzinfo=UTC)


def milestone_link(project_id: uuid.UUID, milestone_id: uuid.UUID) -> str:
    return f"/w/{project_id}/milestones?milestone={milestone_id}"


def payments_link(project_id: uuid.UUID) -> str:
    return f"/w/{project_id}/payments"


def _when(at: datetime) -> str:
    """'12 Oct 2026, 3:00 PM' in Asia/Dhaka (emails and bodies show local time, §0.2)."""
    local = at.astimezone(DHAKA)
    hour = local.strftime("%I").lstrip("0") or "12"
    return f"{local.day} {local.strftime('%b %Y')}, {hour}:{local.strftime('%M %p')}"


async def team_developers(db: AsyncSession, team: Team) -> list[uuid.UUID]:
    """The active members' user ids, in a stable order."""
    return sorted(
        await db.scalars(
            select(TeamMember.developer_id).where(
                TeamMember.team_id == team.id, TeamMember.status == MemberStatus.ACTIVE
            )
        ),
        key=str,
    )


async def lead_developer(db: AsyncSession, team: Team) -> uuid.UUID | None:
    return await db.scalar(
        select(TeamMember.developer_id).where(
            TeamMember.team_id == team.id,
            TeamMember.status == MemberStatus.ACTIVE,
            TeamMember.is_lead.is_(True),
        )
    )


async def _each(
    db: AsyncSession,
    users: Iterable[uuid.UUID],
    kind: str,
    *,
    title: str,
    body: str,
    link: str,
    email: EmailSpec | None,
    at: datetime,
) -> int:
    told = 0
    for user_id in dict.fromkeys(users):  # once each, in order
        if await notify(db, user_id, kind, title=title, body=body, link=link, email=email, at=at):
            told += 1
    return told


# --------------------------------------------------------------------------- review


async def submitted(
    db: AsyncSession, project: Project, milestone: Milestone, sub: MilestoneSubmission
) -> None:
    """The lead submitted: the client reviews (in-app and email)."""
    deadline = _when(sub.auto_approve_at) if sub.auto_approve_at else "the deadline"
    await notify(
        db, project.client_id, "MILESTONE_SUBMITTED",
        title=f"Milestone submitted: “{milestone.name}”",
        body=f"Review it before {deadline}, or it is approved automatically.",
        link=milestone_link(project.id, milestone.id),
        email=EmailSpec("milestone_submitted", {"project": project.title,
                                                "milestone": milestone.name,
                                                "deadline": deadline}),
        at=sub.submitted_at,
    )  # fmt: skip


async def auto_approval_soon(
    db: AsyncSession, project: Project, milestone: Milestone, sub: MilestoneSubmission,
    now: datetime,
) -> bool:  # fmt: skip
    """Two days before the automatic approval, once per round (D213: `warned_at` is stamped in
    the same transaction, so a preference switched off can't make the job send it again)."""
    if sub.warned_at is not None or sub.auto_approve_at is None:
        return False
    sub.warned_at = now
    deadline = _when(sub.auto_approve_at)
    return await notify(
        db, project.client_id, "AUTO_APPROVAL_SOON",
        title=f"“{milestone.name}” approves itself on {deadline}",
        body="Review it before then, or it is approved automatically at 4 stars.",
        link=milestone_link(project.id, milestone.id),
        email=EmailSpec("auto_approval_soon", {"project": project.title,
                                               "milestone": milestone.name,
                                               "deadline": deadline}),
        at=now,
    )  # fmt: skip


async def changes_requested(
    db: AsyncSession, project: Project, team: Team, milestone: Milestone, now: datetime
) -> None:
    """The team hears that changes were requested (the reason and comment are on the tab)."""
    headline = "Changes requested"
    await _each(
        db, await team_developers(db, team), "MILESTONE_CHANGES_REQUESTED",
        title=f"Changes requested: “{milestone.name}”",
        body="The client asked for changes. Their reason is on the milestone.",
        link=milestone_link(project.id, milestone.id),
        email=EmailSpec("milestone_decision", {
            "project": project.title, "milestone": milestone.name, "headline": headline,
            "detail": "The client's reason is on the milestone.",
        }),
        at=now,
    )  # fmt: skip


async def approved(
    db: AsyncSession,
    project: Project,
    team: Team,
    milestone: Milestone,
    *,
    auto: bool,
    released: bool,
    now: datetime,
) -> None:
    """The team (and, when automatic, the client) hears of the approval."""
    if auto:
        kind, title = "MILESTONE_AUTO_APPROVED", f"Approved automatically: “{milestone.name}”"
        detail = "It was approved automatically at 4 stars after the review period."
    else:
        kind, title = "MILESTONE_APPROVED", f"Milestone approved: “{milestone.name}”"
        detail = "The client approved it."
    if not released:
        detail += " The payment is on hold until the split dispute is decided."
    users = await team_developers(db, team)
    if auto:
        users.append(project.client_id)
    await _each(
        db, users, kind, title=title, body=detail,
        link=milestone_link(project.id, milestone.id),
        email=EmailSpec("milestone_decision", {
            "project": project.title, "milestone": milestone.name,
            "headline": "Approved automatically" if auto else "Approved", "detail": detail,
        }),
        at=now,
    )  # fmt: skip


# --------------------------------------------------------------------------- payments


def member_amount(p: Payout) -> int:
    """What this member received for the milestone: the payment plus any reward."""
    return p.paid_paisa + max(p.adjustment_paisa, 0)


async def payments(
    db: AsyncSession,
    project: Project,
    milestone: Milestone,
    rows: list[Payout],
    *,
    refund_paisa: int,
    rewards_paisa: int,
    now: datetime,
) -> None:
    """Each member is told their own amount only; the client the totals (§1.6, D192)."""
    for p in sorted(rows, key=lambda r: str(r.member_id)):
        amount = member_amount(p)
        if amount <= 0:
            continue
        if p.payout_case is PayoutCase.REWARD:
            kind = "PAYMENT_REWARD"
            detail = f"It includes a reward of {format_taka(p.adjustment_paisa)}."
        elif p.payout_case is PayoutCase.PENALTY:
            kind = "PAYMENT_PENALTY"
            detail = "It was reduced because of the rating and the revisions."
        else:
            kind, detail = "PAYMENT_RELEASED", "It was paid in full."
        await notify(
            db, p.developer_id, kind,
            title=f"You were paid {format_taka(amount)}",
            body=f"For “{milestone.name}”. {detail}",
            link=EARNINGS_LINK,
            email=EmailSpec("payment_member", {
                "project": project.title, "milestone": milestone.name,
                "amount": format_taka(amount), "detail": detail,
            }),
            at=now,
        )  # fmt: skip
    paid = sum(p.paid_paisa for p in rows)
    parts = []
    if rewards_paisa:
        parts.append(f"Rewards from the bonus pool: {format_taka(rewards_paisa)}.")
    if refund_paisa:
        parts.append(f"{format_taka(refund_paisa)} came back to your wallet.")
    detail = " ".join(parts)
    await notify(
        db, project.client_id, "PAYMENTS_RELEASED_CLIENT",
        title=f"Payment released: “{milestone.name}”",
        body=f"The team was paid {format_taka(paid)}. {detail}".strip(),
        link=payments_link(project.id),
        email=EmailSpec("payments_client", {
            "project": project.title, "milestone": milestone.name, "paid": format_taka(paid),
            "detail": detail,
        }),
        at=now,
    )  # fmt: skip


async def waiting_for_funding(
    db: AsyncSession, project: Project, milestones: Iterable[Milestone]
) -> None:
    """A milestone is ready to start but unfunded: the client hears once (in-app)."""
    for m in milestones:
        await notify_once(
            db, project.client_id, "MILESTONE_WAITING_FUNDING",
            title=f"“{m.name}” is waiting for funding",
            body="Its earlier milestones are done. Fund it so the team can start.",
            link=milestone_link(project.id, m.id), since=EVER,
        )  # fmt: skip


# --------------------------------------------------------------------------- splits, disputes


async def split_proposed(
    db: AsyncSession,
    project: Project,
    milestone: Milestone,
    member_ids: Iterable[uuid.UUID],
    *,
    proposer: uuid.UUID,
    now: datetime,
) -> None:
    """The split's members (not the lead who proposed it) are asked to agree (in-app)."""
    developers = list(
        await db.scalars(select(TeamMember.developer_id).where(TeamMember.id.in_(list(member_ids))))
    )
    await _each(
        db, sorted((d for d in developers if d != proposer), key=str), "SPLIT_PROPOSED",
        title=f"Split proposed for “{milestone.name}”",
        body="Agree to it, or object before the deadline. Silence counts as agreement.",
        link=payments_link(project.id), email=None, at=now,
    )  # fmt: skip


async def split_objection(
    db: AsyncSession, project: Project, team: Team, milestone: Milestone, *, objector: uuid.UUID,
    now: datetime,
) -> set[uuid.UUID]:  # fmt: skip
    """The lead and the client hear of an objection (in-app). Returns who was told."""
    lead = await lead_developer(db, team)
    users = [u for u in (lead, project.client_id) if u is not None and u != objector]
    await _each(
        db, users, "SPLIT_OBJECTION",
        title=f"Split objection on “{milestone.name}”",
        body="A member objected to the split. The payment is on hold until an admin decides.",
        link=payments_link(project.id), email=None, at=now,
    )  # fmt: skip
    return set(users)


async def dispute_opened(
    db: AsyncSession,
    project: Project,
    team: Team,
    milestone: Milestone,
    *,
    opened_by: uuid.UUID,
    already_told: set[uuid.UUID],
    now: datetime,
) -> None:
    """D214: the other parties (the client and the active members) in-app and by email, except
    the opener and anyone a split objection already told; admins in-app."""
    parties = [project.client_id, *await team_developers(db, team)]
    users = [u for u in parties if u != opened_by and u not in already_told]
    await _each(
        db, users, "DISPUTE_OPENED", title=f"Dispute opened: “{milestone.name}”",
        body="The money for this milestone is on hold until an admin decides.",
        link=payments_link(project.id),
        email=EmailSpec("dispute_opened", {"project": project.title,
                                           "milestone": milestone.name}),
        at=now,
    )  # fmt: skip


def admin_dispute_link(dispute_id: uuid.UUID) -> str:
    return f"/admin/disputes/{dispute_id}"


async def tell_admins_of_dispute(dispute_id: uuid.UUID) -> int:
    """The `dispute.notify_admins` job (D214): every active admin in-app, once per dispute (a
    retried job finds the earlier row). Run after the opening committed, so a request never
    waits on the number of admins."""
    async with open_session(DbContext.system(), job=True) as db:
        found = (
            await db.execute(
                select(Dispute, Project.title, Milestone.name)
                .join(Project, Project.id == Dispute.project_id)
                .outerjoin(Milestone, Milestone.id == Dispute.milestone_id)
                .where(Dispute.id == dispute_id)
            )
        ).first()
        if found is None:
            return 0
        _dispute, title, name = found
        admins = await db.scalars(
            select(User.id).where(User.role == UserRole.ADMIN, User.status == UserStatus.ACTIVE)
        )
        told = 0
        for admin in sorted(admins, key=str):
            told += await notify_once(
                db, admin, "DISPUTE_OPENED",
                title=f"Dispute opened: “{name or title}”",
                body=f"On “{title}”. The milestone's escrow is frozen until an admin decides.",
                link=admin_dispute_link(dispute_id), since=EVER,
            )  # fmt: skip
        await db.commit()
    return told


def queue_admin_notice(dispute_id: uuid.UUID) -> None:
    """Queue `dispute.notify_admins` after the commit. Failing to queue loses only the admins'
    in-app notice: the dispute itself stands (Phase 12 lists open disputes)."""
    try:
        task_queue.enqueue("dispute.notify_admins", str(dispute_id))
    except Exception:
        log.warning("dispute_admin_notice_not_queued", dispute_id=str(dispute_id))
