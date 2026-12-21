"""The project agreement: versions, acceptances and the client's edits (§25.5.1–2, D370, D405).

- A version is written once and hashed (`core/canonical.py`); a change is a new version and the one
  before is SUPERSEDED. Only SYSTEM writes here, always inside the caller's transaction and after
  its lock on the project, so an agreement can't exist without the change that made it.
- Publishing writes version 1 with the client's acceptance. Accepting an invitation accepts the
  version shown. The agreement is ACCEPTED when every place is filled and the client and every
  ACTIVE member accepted it; "Start project" needs that.
- After the start it changes only through a plan change, a dispute outcome or a budget raise.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.algorithms.cpm import CpmResult, MilestoneInput, compute_cpm
from app.core.agreement_text import CURRENT as STANDARD_TERMS_VERSION
from app.core.agreement_text import STANDARD_TERMS
from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.canonical import sha256_hex
from app.core.errors import DomainError, ErrorCode, InvalidStateTransition, NotFoundError
from app.core.fair_work_types import AgreementRole, AgreementStatus, PolicyKind
from app.core.money import milestone_gross
from app.core.settings_cache import active_settings
from app.db.context import DbContext
from app.db.session import open_session
from app.models.agreements import AgreementAcceptance, ProjectAgreement
from app.models.formation import MemberStatus, Team, TeamMember, TeamStatus
from app.models.identity import User
from app.models.policies import PolicyDocument
from app.models.projects import Milestone, MilestoneDependency, Project, ProjectSlot, ProjectStatus
from app.repositories.bids import active_bidder_ids
from app.schemas.agreements import (
    AgreementEditIn,
    AgreementMilestone,
    AgreementOut,
    AgreementPerson,
    AgreementTerms,
    AgreementVersionRow,
    AgreementVersions,
    StandardTerm,
)
from app.services import activity, policies
from app.services.context import Ctx
from app.services.notifications import EmailSpec, notify, notify_users

MIN_SCOPE = 50  # §25.5.1: what the team is asked to build, in the client's words
CURRENT = ProjectAgreement.status != AgreementStatus.SUPERSEDED.value
# Project columns that are terms of the agreement under the same name.
PROJECT_TERMS = (
    "client_provides",
    "response_hours",
    "review_days",
    "funding_days",
    "notice_days",
    "ip_ownership",
    "source_code_included",
    "portfolio_use",
    "confidentiality",
    "return_or_delete_on_end",
    "confidentiality_notes",
    "extra_terms",
)
LABELS = {
    "title": "Title",
    "description": "Description",
    "scope": "Scope of work",
    "client_provides": "What the client provides",
    "budget_paisa": "Total budget",
    "platform_fee_bp": "Platform fee",
    "start_date": "Start date",
    "deadline_days": "Deadline",
    "review_days": "Review time",
    "funding_days": "Funding time",
    "auto_approve_days": "Automatic approval",
    "response_hours": "Response time",
    "notice_days": "Notice before leaving",
    "ip_ownership": "Ownership of the work",
    "source_code_included": "Source code",
    "portfolio_use": "Use in a portfolio",
    "confidentiality": "Confidentiality",
    "return_or_delete_on_end": "Returning or deleting material",
    "confidentiality_notes": "Confidentiality notes",
    "extra_terms": "Extra terms",
    "policy_version": "Rights and dispute policy version",
    "standard_terms": "Standard terms",
}
MILESTONE_LABELS = {
    "name": "name",
    "description": "description",
    "gross_paisa": "amount",
    "share_bp": "share",
    "duration_days": "duration",
    "finish_day": "planned finish",
    "deliverables": "deliverables",
    "acceptance_criteria": "acceptance criteria",
    "revisions_included": "revisions included",
}


def _system() -> Any:
    return open_session(DbContext.system(), job=True)


def link(project_id: uuid.UUID) -> str:
    return f"/projects/{project_id}/agreement"


# --------------------------------------------------------------------------- the terms


async def plan(db: AsyncSession, project_id: uuid.UUID) -> tuple[list[Milestone], CpmResult]:
    """The milestones in plan order and their schedule."""
    milestones = list(
        await db.scalars(
            select(Milestone)
            .where(Milestone.project_id == project_id)
            .order_by(Milestone.position, Milestone.id)
        )
    )
    preds: dict[uuid.UUID, list[str]] = {m.id: [] for m in milestones}
    for d in await db.scalars(
        select(MilestoneDependency).where(MilestoneDependency.project_id == project_id)
    ):
        preds[d.successor_id].append(str(d.predecessor_id))
    cpm = compute_cpm(
        [MilestoneInput(str(m.id), m.duration_days, tuple(sorted(preds[m.id])), m.name)
         for m in milestones]
    )  # fmt: skip
    return milestones, cpm


async def _build(db: AsyncSession, project: Project, policy_version: int) -> dict[str, Any]:
    """The terms as they are now, from the project and its plan."""
    milestones, cpm = await plan(db, project.id)
    settings = await active_settings(db)
    extra = sum(m.fixed_gross_paisa or 0 for m in milestones)
    fee = project.platform_fee_bp
    terms = AgreementTerms(
        title=project.title,
        description=project.description,
        scope=project.requirements,
        budget_paisa=project.budget_paisa,
        platform_fee_bp=settings.pay.platform_fee_bp if fee is None else fee,
        start_date=project.start_date,
        deadline_days=project.deadline_days,
        auto_approve_days=settings.pay.auto_approve_days,
        policy_version=policy_version,
        standard_terms=STANDARD_TERMS_VERSION,
        **{name: getattr(project, name) for name in PROJECT_TERMS},
        milestones=[
            AgreementMilestone(
                id=m.id,
                name=m.name,
                description=m.description,
                share_bp=m.share_bp,
                gross_paisa=milestone_gross(
                    project.budget_paisa, extra, m.share_bp, m.fixed_gross_paisa
                ),
                change_order=m.change_order,
                duration_days=m.duration_days,
                finish_day=cpm.nodes[str(m.id)].ef,
                deliverables=m.deliverables,
                acceptance_criteria=m.acceptance_criteria,
                revisions_included=m.revisions_included,
            )
            for m in milestones
        ],
    )
    return terms.model_dump(mode="json")


def changes(old: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """What differs between two versions, in words a person can check against the text."""
    out = [
        label
        for key, label in LABELS.items()
        if old.get(key, 1 if key == "standard_terms" else None) != new.get(key)
    ]
    before = {m["id"]: m for m in old["milestones"]}
    after = {m["id"]: m for m in new["milestones"]}
    for mid, m in after.items():
        if mid not in before:
            out.append(f"New milestone “{m['name']}”")
            continue
        parts = [w for k, w in MILESTONE_LABELS.items() if before[mid].get(k) != m.get(k)]
        if parts:
            out.append(f"“{m['name']}”: {', '.join(parts)}")
    out.extend(f"“{m['name']}” removed" for mid, m in before.items() if mid not in after)
    return out


# --------------------------------------------------------------------------- versions


async def current(
    db: AsyncSession, project_id: uuid.UUID, *, lock: bool = False
) -> ProjectAgreement | None:
    stmt = select(ProjectAgreement).where(ProjectAgreement.project_id == project_id, CURRENT)
    return await db.scalar(stmt.with_for_update() if lock else stmt)


async def _policy(db: AsyncSession, now: datetime) -> PolicyDocument:
    """The rights policy in force, which the agreement names by version."""
    doc = await db.scalar(
        select(PolicyDocument)
        .where(PolicyDocument.kind == PolicyKind.RIGHTS_POLICY, policies.in_force(now))
        .order_by(PolicyDocument.version.desc())
        .limit(1)
    )
    if doc is None:  # migration 0021 publishes version 1
        raise NotFoundError
    return doc


async def write_version(
    db: AsyncSession,
    project: Project,
    *,
    actor: uuid.UUID | None,
    now: datetime,
    reason: str | None = None,
    accepted: bool = False,
) -> ProjectAgreement | None:
    """Write the terms as they are now as the next version; None when nothing in them changed. The
    caller holds the project's lock and has already made (and flushed) the change itself.
    `accepted`: both sides agreed to this very change (a plan change) or a decision made it."""
    old = await current(db, project.id, lock=True)
    policy = await _policy(db, now)
    # A running project keeps the policy version it was agreed with.
    if old is not None and project.status not in (ProjectStatus.DRAFT, ProjectStatus.BIDDING):
        policy = await db.get(PolicyDocument, old.policy_document_id) or policy
    terms = await _build(db, project, policy.version)
    if old is not None:
        # A setting changed since must not slip into an agreement through someone's edit.
        terms["auto_approve_days"] = old.terms["auto_approve_days"]
        if old.terms == terms or not changes(old.terms, terms):
            return None
        old.status = AgreementStatus.SUPERSEDED.value
        await db.flush()  # one current version at a time (unique index)
    agreement = ProjectAgreement(
        project_id=project.id,
        version=1 if old is None else old.version + 1,
        terms=terms,
        sha256=sha256_hex(terms),
        status=(AgreementStatus.ACCEPTED if accepted else AgreementStatus.PROPOSED).value,
        reason=reason,
        policy_document_id=policy.id,
        created_by=actor,
        created_at=now,
        accepted_at=now if accepted else None,
    )
    db.add(agreement)
    await db.flush()
    if old is not None:
        activity.record_system(
            db, project_id=project.id, type="agreement.changed", entity_type="AGREEMENT",
            entity_id=agreement.id, actor_id=actor, subject_id=None,
            data={"agreement_id": agreement.id, "version": agreement.version}, at=now,
        )  # fmt: skip
    await write_audit(
        db,
        action="agreement.proposed" if old is None else "agreement.changed",
        entity_type="project_agreement",
        entity_id=agreement.id,
        actor_id=actor,
        actor_role="SYSTEM" if actor is None else None,
        after={"project_id": str(project.id), "version": agreement.version,
               "sha256": agreement.sha256, "status": agreement.status},
    )  # fmt: skip
    return agreement


async def record_acceptance(
    db: AsyncSession,
    agreement: ProjectAgreement,
    user_id: uuid.UUID,
    role: AgreementRole,
    now: datetime,
) -> bool:
    """One row per person and version; False when they already accepted it."""
    done = await db.scalar(
        insert(AgreementAcceptance)
        .values(agreement_id=agreement.id, user_id=user_id, role=role.value, accepted_at=now)
        .on_conflict_do_nothing(constraint="uq_agreement_acceptances_user")
        .returning(AgreementAcceptance.id)
    )
    if done is None:
        return False
    await write_audit(
        db,
        action="agreement.accepted",
        entity_type="project_agreement",
        entity_id=agreement.id,
        actor_id=user_id,
        actor_role="CLIENT" if role is AgreementRole.CLIENT else "DEVELOPER",
        after={"version": agreement.version, "sha256": agreement.sha256},
    )
    return True


async def _team(db: AsyncSession, project_id: uuid.UUID) -> Team | None:
    return await db.scalar(
        select(Team).where(Team.project_id == project_id, Team.status != TeamStatus.CANCELLED)
    )


async def _members(db: AsyncSession, project_id: uuid.UUID) -> list[uuid.UUID]:
    """The developers whose acceptance counts: the ACTIVE members (COMPLETED once it's over)."""
    team = await _team(db, project_id)
    if team is None:
        return []
    return list(
        await db.scalars(
            select(TeamMember.developer_id)
            .where(
                TeamMember.team_id == team.id,
                TeamMember.status.in_([MemberStatus.ACTIVE, MemberStatus.COMPLETED]),
            )
            .order_by(TeamMember.joined_at, TeamMember.id)
        )
    )


async def _lead(db: AsyncSession, project_id: uuid.UUID) -> uuid.UUID | None:
    team = await _team(db, project_id)
    if team is None:
        return None
    return await db.scalar(
        select(TeamMember.developer_id).where(
            TeamMember.team_id == team.id,
            TeamMember.is_lead.is_(True),
            TeamMember.status == MemberStatus.ACTIVE,
        )
    )


async def _accepted(db: AsyncSession, agreement: ProjectAgreement) -> dict[uuid.UUID, datetime]:
    rows = await db.execute(
        select(AgreementAcceptance.user_id, AgreementAcceptance.accepted_at).where(
            AgreementAcceptance.agreement_id == agreement.id
        )
    )
    return dict(rows.tuples().all())


async def _waiting(
    db: AsyncSession, project: Project, agreement: ProjectAgreement
) -> list[uuid.UUID]:
    """The client and the ACTIVE members who haven't accepted this version. Nobody is waited for
    in a version made without them (`legacy`) or already in force."""
    if agreement.status == AgreementStatus.ACCEPTED.value:
        return []
    done = await _accepted(db, agreement)
    everyone = [project.client_id, *await _members(db, project.id)]
    return [uid for uid in everyone if uid not in done]


async def settle(
    db: AsyncSession, project: Project, agreement: ProjectAgreement, now: datetime
) -> bool:
    """PROPOSED → ACCEPTED once the last person needed accepted it and every place is filled."""
    if agreement.status != AgreementStatus.PROPOSED.value:
        return False
    places = await db.scalar(
        select(func.coalesce(func.sum(ProjectSlot.count), 0)).where(
            ProjectSlot.project_id == project.id
        )
    )
    members = await _members(db, project.id)
    if len(members) < int(places or 0) or await _waiting(db, project, agreement):
        return False
    agreement.status = AgreementStatus.ACCEPTED.value
    agreement.accepted_at = now
    await db.flush()
    activity.record_system(
        db, project_id=project.id, type="agreement.accepted", entity_type="AGREEMENT",
        entity_id=agreement.id, actor_id=None, subject_id=None,
        data={"agreement_id": agreement.id, "version": agreement.version}, at=now,
    )  # fmt: skip
    lead = await _lead(db, project.id)
    for user_id in [project.client_id, *([lead] if lead else [])]:
        await notify(
            db,
            user_id,
            "AGREEMENT_ACCEPTED",
            title="Everyone accepted the agreement",
            body=f"The client and every member accepted the agreement for “{project.title}”.",
            link=link(project.id),
        )
    return True


async def accept_for_all(db: AsyncSession, project_id: uuid.UUID, now: datetime) -> bool:
    """Record everyone still missing (the demo seed and the test-only route, never a user's
    request). False without an agreement."""
    project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
    agreement = await current(db, project_id, lock=True) if project is not None else None
    if project is None or agreement is None:
        return False
    for uid in await _waiting(db, project, agreement):
        role = AgreementRole.CLIENT if uid == project.client_id else AgreementRole.MEMBER
        await record_acceptance(db, agreement, uid, role, now)
    await settle(db, project, agreement, now)
    return True


async def _names(db: AsyncSession, ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    wanted = set(ids)
    if not wanted:
        return {}
    rows = await db.execute(select(User.id, User.display_name).where(User.id.in_(wanted)))
    return dict(rows.tuples().all())


async def blockers(db: AsyncSession, project: Project) -> list[str]:
    """Why the agreement stops "Start project", in sentences for the client's screen."""
    agreement = await current(db, project.id)
    if agreement is None:
        return ["This project has no agreement yet."]
    waiting = await _waiting(db, project, agreement)
    names = await _names(db, waiting)
    return [
        "Accept the agreement."
        if uid == project.client_id
        else f"{names.get(uid, 'A member')} needs to accept the agreement."
        for uid in waiting
    ]


async def current_numbers(
    db: AsyncSession, project_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, int]:
    rows = await db.execute(
        select(ProjectAgreement.project_id, ProjectAgreement.version).where(
            ProjectAgreement.project_id.in_(set(project_ids)), CURRENT
        )
    )
    return dict(rows.tuples().all())


async def require_accepted(db: AsyncSession, project: Project, now: datetime) -> ProjectAgreement:
    """ "Start project" needs an agreement everyone in the team accepted (§25.5.2)."""
    agreement = await current(db, project.id, lock=True)
    if agreement is None:
        raise DomainError(
            "This project has no agreement yet.",
            code=ErrorCode.AGREEMENT_NOT_ACCEPTED,
            extra={"waiting_for": []},
        )
    await settle(db, project, agreement, now)
    if agreement.status != AgreementStatus.ACCEPTED.value:
        waiting = await _waiting(db, project, agreement)
        names = await _names(db, waiting)
        who = [names.get(uid, "A member") for uid in waiting]
        raise DomainError(
            f"The agreement isn't accepted by everyone yet. Waiting for: {', '.join(who)}.",
            code=ErrorCode.AGREEMENT_NOT_ACCEPTED,
            extra={"waiting_for": who, "version": agreement.version},
        )
    return agreement


# --------------------------------------------------------------------------- reading


async def _visible(ctx: Ctx, project_id: uuid.UUID, version: int | None) -> ProjectAgreement:
    """The version if row-level security shows it to the caller: participants and admins read
    every version; a developer who may bid or is invited reads the current one; others get 404."""
    where = CURRENT if version is None else ProjectAgreement.version == version
    found = await ctx.db.scalar(
        select(ProjectAgreement).where(ProjectAgreement.project_id == project_id, where)
    )
    if found is None:
        raise NotFoundError
    return found


async def _out(ctx: Ctx, agreement: ProjectAgreement) -> AgreementOut:
    async with _system() as db:
        project = await db.get(Project, agreement.project_id)
        if project is None:
            raise NotFoundError
        members = await _members(db, project.id)
        inside = ctx.uid == project.client_id or ctx.uid in members or ctx.principal.is_admin
        done = await _accepted(db, agreement)
        waiting = await _waiting(db, project, agreement) if inside else []
        names = await _names(db, [*done, *waiting]) if inside else {}
        before = await db.scalar(
            select(ProjectAgreement).where(
                ProjectAgreement.project_id == project.id,
                ProjectAgreement.version == agreement.version - 1,
            )
        )

        def person(uid: uuid.UUID) -> AgreementPerson:
            client = uid == project.client_id
            return AgreementPerson(
                user_id=uid,
                name=names.get(uid, "Former member"),
                role=(AgreementRole.CLIENT if client else AgreementRole.MEMBER).value,
                accepted_at=done.get(uid),
            )

        accepted_by = sorted(done, key=lambda uid: (done[uid], str(uid))) if inside else []
        text = STANDARD_TERMS[int(agreement.terms.get("standard_terms", 1))]
        return AgreementOut(
            project_id=project.id,
            version=agreement.version,
            current=agreement.status != AgreementStatus.SUPERSEDED.value,
            status=agreement.status,
            legacy=agreement.legacy,
            reason=agreement.reason,
            changed=changes(before.terms, agreement.terms) if before is not None else [],
            sha256=agreement.sha256,
            created_at=agreement.created_at,
            accepted_at=agreement.accepted_at,
            terms=AgreementTerms.model_validate(agreement.terms),
            standard_terms=[StandardTerm(**t._asdict()) for t in text],
            accepted_by=[person(uid) for uid in accepted_by],
            waiting_for=[person(uid) for uid in waiting],
            you_accepted=ctx.uid in done,
            can_accept=ctx.uid in waiting
            and agreement.status == AgreementStatus.PROPOSED.value
            and project.status == ProjectStatus.TEAM_PENDING,
            can_edit=ctx.uid == project.client_id
            and agreement.status != AgreementStatus.SUPERSEDED.value
            and project.status == ProjectStatus.BIDDING,
        )


async def read(ctx: Ctx, project_id: uuid.UUID, version: int | None = None) -> AgreementOut:
    return await _out(ctx, await _visible(ctx, project_id, version))


async def versions(ctx: Ctx, project_id: uuid.UUID) -> AgreementVersions:
    """Newest first. A bidder sees the current version's row only, without a comparison."""
    rows = list(
        await ctx.db.scalars(
            select(ProjectAgreement)
            .where(ProjectAgreement.project_id == project_id)
            .order_by(ProjectAgreement.version.desc())
        )
    )
    if not rows:
        raise NotFoundError
    terms = {r.version: r.terms for r in rows}
    return AgreementVersions(
        items=[
            AgreementVersionRow(
                version=r.version,
                status=r.status,
                legacy=r.legacy,
                reason=r.reason,
                changed=changes(terms[r.version - 1], r.terms) if r.version - 1 in terms else [],
                created_at=r.created_at,
                accepted_at=r.accepted_at,
            )
            for r in rows
        ]
    )


# --------------------------------------------------------------------------- accepting


def check_version(agreement: ProjectAgreement, version: int) -> None:
    if agreement.version != version:
        raise DomainError(
            f"The agreement changed: version {agreement.version} is the current one. Read it "
            "before you accept.",
            code=ErrorCode.VERSION_CONFLICT,
            extra={"current_version": agreement.version},
        )


async def accept(ctx: Ctx, project_id: uuid.UUID, version: int) -> AgreementOut:
    """The client or an ACTIVE member accepts the current version (a second time changes
    nothing)."""
    authorize(ctx.principal, "agreement.accept")
    async with _system() as db:
        project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
        if project is None:
            raise NotFoundError
        client = project.client_id == ctx.uid
        if not client and ctx.uid not in await _members(db, project.id):
            raise NotFoundError
        agreement = await current(db, project.id, lock=True)
        if agreement is None:
            raise NotFoundError
        check_version(agreement, version)
        if ctx.uid not in await _accepted(db, agreement):
            if agreement.status != AgreementStatus.PROPOSED.value:
                raise InvalidStateTransition(
                    agreement.status, [], "This agreement is already in force."
                )
            role = AgreementRole.CLIENT if client else AgreementRole.MEMBER
            await record_acceptance(db, agreement, ctx.uid, role, ctx.now)
            await settle(db, project, agreement, ctx.now)
            await db.commit()
    return await read(ctx, project_id)


async def tell_members(
    db: AsyncSession, project: Project, agreement: ProjectAgreement, *, but: Sequence[uuid.UUID]
) -> None:
    """The members (and invited developers) learn that the agreement changed."""
    team = await _team(db, project.id)
    if team is None:
        return
    people = await db.scalars(
        select(TeamMember.developer_id).where(
            TeamMember.team_id == team.id,
            TeamMember.status.in_([MemberStatus.ACTIVE, MemberStatus.INVITED]),
        )
    )
    for user_id in sorted(set(people) - set(but)):
        await notify(
            db,
            user_id,
            "AGREEMENT_CHANGED",
            title="The agreement changed",
            body=f"The agreement for “{project.title}” changed: read version {agreement.version}.",
            link=link(project.id),
            email=_email(project.title, agreement.version),
        )


def _email(title: str, version: int) -> EmailSpec:
    return EmailSpec("agreement_changed", {"project": title, "version": str(version)})


async def after_client_change(
    db: AsyncSession, project: Project, *, client_id: uuid.UUID, reason: str, now: datetime
) -> ProjectAgreement | None:
    """The client changed terms on their own (an edit in BIDDING, a budget raise): a new version
    with their acceptance. Before the start the members accept it; after it, it only adds money
    for them, so it is in force at once (D405)."""
    started = project.status not in (
        ProjectStatus.BIDDING,
        ProjectStatus.FORMING,
        ProjectStatus.TEAM_PENDING,
    )
    agreement = await write_version(
        db, project, actor=client_id, now=now, reason=reason, accepted=started
    )
    if agreement is not None:
        await record_acceptance(db, agreement, client_id, AgreementRole.CLIENT, now)
        await tell_members(db, project, agreement, but=[client_id])
    return agreement


# --------------------------------------------------------------------------- editing


def next_items(
    kind: str, old: list[dict[str, str]], wanted: Sequence[tuple[str | None, str]], used: set[str]
) -> list[dict[str, str]]:
    """The new list with ids: a kept item keeps its id, a new one gets the number after the highest
    ever used, so an id in an old dispute or review never points at another text."""
    known = {item["id"] for item in old}
    ids = [i for i, _text in wanted if i is not None]
    if len(set(ids)) != len(ids) or not set(ids) <= known:
        raise ValueError("Use the ids of this milestone's items, once each.")
    if len({text.casefold() for _i, text in wanted}) != len(wanted):
        raise ValueError("Each item once.")
    top = max((int(i[1:]) for i in used | known), default=0)
    out = []
    for item_id, text in wanted:
        top += item_id is None
        out.append({"id": item_id or f"{kind}{top}", "text": text})
    return out


async def used_ids(db: AsyncSession, project_id: uuid.UUID) -> dict[str, set[str]]:
    """Every deliverable and criterion id each milestone ever had, over all versions."""
    out: dict[str, set[str]] = {}
    rows = await db.scalars(
        select(ProjectAgreement).where(ProjectAgreement.project_id == project_id)
    )
    for terms in [row.terms for row in rows]:
        for m in terms["milestones"]:
            items = [*m["deliverables"], *m["acceptance_criteria"]]
            out.setdefault(m["id"], set()).update(i["id"] for i in items)
    return out


def _bad(field: str, message: str) -> DomainError:
    return DomainError(message, code=ErrorCode.VALIDATION_ERROR, fields={field: message})


async def edit(
    ctx: Ctx, project_id: uuid.UUID, body: AgreementEditIn, if_match: int | None
) -> AgreementOut:
    """The client changes the terms while bidding is open (§25.5.2): a new version, and everyone
    with a live bid is told."""
    authorize(ctx.principal, "agreement.edit")
    async with _system() as db:
        project = await db.scalar(select(Project).where(Project.id == project_id).with_for_update())
        if project is None or project.client_id != ctx.uid:
            raise NotFoundError
        if project.status != ProjectStatus.BIDDING:
            raise InvalidStateTransition(
                project.status.value, [], "The agreement can be edited while bidding is open."
            )
        if if_match is not None and if_match != project.version:
            raise DomainError(
                "This project changed since you loaded it. Reload and try again.",
                code=ErrorCode.VERSION_CONFLICT,
            )
        for name in PROJECT_TERMS:
            value = getattr(body, name)
            if value is not None:
                setattr(project, name, value)
        rows = {
            m.id: m
            for m in await db.scalars(select(Milestone).where(Milestone.project_id == project.id))
        }
        used = await used_ids(db, project.id)
        for index, change in enumerate(body.milestones):
            m = rows.get(change.id)
            if m is None:
                raise _bad(f"milestones.{index}.id", "Choose this project's milestones.")
            seen = used.get(str(m.id), set())
            for field, kind in (("deliverables", "d"), ("acceptance_criteria", "c")):
                items = getattr(change, field)
                if items is None:
                    continue
                try:
                    new = next_items(
                        kind,
                        getattr(m, field),
                        [(i.id, i.text) for i in items],
                        {i for i in seen if i.startswith(kind)},
                    )
                except ValueError as exc:
                    raise _bad(f"milestones.{index}.{field}", str(exc)) from exc
                setattr(m, field, new)
            if change.revisions_included is not None:
                m.revisions_included = change.revisions_included
        await db.flush()
        agreement = await after_client_change(
            db, project, client_id=ctx.uid, reason=body.reason, now=ctx.now
        )
        if agreement is None:
            raise _bad("reason", "Nothing in the agreement would change.")
        project.version += 1
        title, version = project.title, agreement.version
        bidders = await active_bidder_ids(db, project.id)
        await db.commit()
    await tell_bidders(bidders, project_id, title, version)
    return await read(ctx, project_id)


async def tell_bidders(
    bidders: Iterable[uuid.UUID], project_id: uuid.UUID, title: str, version: int
) -> None:
    await notify_users(
        bidders,
        "AGREEMENT_CHANGED",
        title="A project you bid on changed its agreement",
        body=f"The agreement for “{title}” changed: read version {version} before you are chosen.",
        link=link(project_id),
        once=False,
        email=_email(title, version),
    )


def as_system(ctx: Ctx, db: AsyncSession) -> Ctx:
    """The same person and time on a SYSTEM session. For a service that checks the owner itself
    and must write an agreement in the same transaction as its own change."""
    return replace(ctx, db=db)
