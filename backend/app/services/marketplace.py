"""Marketplace search and recommendations (spec §10 Marketplace, §9.16). Read-only.

Search is full-text over the project title, summary **and the slots' skill names** (via
`plainto_tsquery`, §14.7) with whitelisted filters and keyset (cursor) pagination for every sort
order. It only lists projects still taking bids — `BIDDING` and before the bidding deadline — and
never exposes any bid data (§14.5).

Two developer filters (§10 `role=` and `hours=`):

* `role` — a slot skill name: only projects with a slot needing that skill (case-insensitive).
  It narrows on its own; `skills` keeps meaning "needs any of these".
* `hours` — the hours a week the developer can commit. A project is kept when that commitment
  fits their profile hours over the project's period (start date, or today when unset, plus the
  deadline days) next to their **confirmed** reservations — the §9.17 check that `recommended()`
  also uses, via the pure `algorithms/availability.py`. This needs the developer's own data, so
  it runs after the SQL page is read: the service reads further pages (at most
  `MAX_SCAN_BATCHES`) until the page is full, and the cursor continues after the last project it
  examined. A page can therefore come back short — even empty — with a `next_cursor` when many
  projects in a row don't fit.

Recommendations (§9.16) are open projects needing at least one of the developer's skills, whose
deadline is at least the developer's typical days for that skill (median of their past bids on
it; any deadline when they have none), and whose period fits their free hours; ranked by
skill-match count then newest, excluding projects already bid on. Cached 5 minutes per developer
(fails open without Redis), forgotten when the developer bids or withdraws and when any table it
reads changes (`core/cache_scopes.py`, D493).

The plain first page of `/public/projects` and one project's public view are cached for
everyone (D454): their content doesn't depend on the caller (the client's name on a project is
added afterwards, for signed-in callers only), and an entry never outlives the next bidding
deadline or reopened-slot expiry on it.
"""

from __future__ import annotations

import base64
import binascii
import json
import math
import re
import statistics
import unicodedata
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.algorithms import availability as avail
from app.algorithms.cpm import CpmError, MilestoneInput, compute_cpm
from app.core import cache
from app.core.clock import get_clock
from app.core.errors import DomainError, ErrorCode, NotFoundError
from app.core.redis import get_cache_redis
from app.db.context import DbContext
from app.db.session import open_session
from app.models.bidding import Bid, BidStatus
from app.models.identity import User
from app.models.profiles import ClientProfile, Skill
from app.models.projects import Milestone, MilestoneDependency, Project, ProjectSlot, ProjectStatus
from app.models.reviews import ClientReputation
from app.repositories import bids as bidrepo
from app.repositories import projects as projrepo
from app.schemas.common import Page
from app.schemas.marketplace import (
    CardClient,
    ProjectCard,
    ProjectClient,
    ProjectDetail,
    ProjectMilestone,
    ProjectSchedule,
    RecommendedProject,
    SlotCard,
)
from app.schemas.projects import CpmNodeOut, PlanEdge
from app.schemas.reviews import ClientRatingSummary
from app.services import client_reputation

log = structlog.get_logger(__name__)

SORTS = {"newest", "budget", "deadline"}
MAX_LIMIT = 100
RECOMMENDED_LIMIT = 12
RECOMMENDED_CANDIDATES = 200
RECOMMENDED_CACHE_SECONDS = 300
PUBLIC_LIST_TTL = 60
PUBLIC_PROJECT_TTL = 60
MAX_SCAN_BATCHES = 5  # pages read to fill one page when filtering by hours a week
DEFAULT_PROFILE_HOURS = 20  # a developer without a profile row (as in recommendations)


def _rec_scope(developer_id: uuid.UUID) -> str:
    return f"recommended:{developer_id}"


# --------------------------------------------------------------------------- cursors


def _encode_cursor(sort: str, value: str, project_id: uuid.UUID) -> str:
    raw = f"{sort}|{value}|{project_id}".encode()
    return base64.urlsafe_b64encode(raw).decode()


def _bad_cursor(exc: Exception | None = None) -> DomainError:
    err = DomainError(
        "That page cursor is invalid.",
        code=ErrorCode.VALIDATION_ERROR,
        fields={"cursor": "invalid"},
    )
    if exc is not None:
        err.__cause__ = exc
    return err


def _decode_cursor(cursor: str, sort: str) -> tuple[Any, uuid.UUID]:
    """The sort key value and id of the last row on the previous page, for this sort."""
    try:
        raw = base64.urlsafe_b64decode(cursor.encode()).decode()
        kind, value, pid = raw.split("|", 2)
        key: Any = datetime.fromisoformat(value) if kind == "newest" else int(value)
        project_id = uuid.UUID(pid)
    except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
        raise _bad_cursor(exc) from exc
    if kind != sort:  # a cursor from another sort order would skip or repeat rows
        raise _bad_cursor()
    return key, project_id


def _cursor_value(project: Project, sort: str) -> str:
    if sort == "budget":
        return str(project.budget_paisa)
    if sort == "deadline":
        return str(project.deadline_days)
    return project.created_at.isoformat()


async def _skill_names(
    db: AsyncSession, project_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[str]]:
    if not project_ids:
        return {}
    rows = await db.execute(
        select(ProjectSlot.project_id, Skill.name)
        .join(Skill, Skill.id == ProjectSlot.skill_id)
        .where(ProjectSlot.project_id.in_(project_ids))
        .order_by(Skill.name)
    )
    out: dict[uuid.UUID, list[str]] = {pid: [] for pid in project_ids}
    for pid, name in rows:
        if name not in out[pid]:
            out[pid].append(name)
    return out


async def _trust(db: AsyncSession, client_ids: list[uuid.UUID]) -> dict[uuid.UUID, CardClient]:
    """The stored stars of these clients in one query (D408)."""
    ids = set(client_ids)
    if not ids:
        return {}
    rows = await db.execute(
        select(
            ClientReputation.client_id,
            ClientReputation.completed_projects,
            ClientReputation.display_stars,
        ).where(ClientReputation.client_id.in_(ids))
    )
    out = {cid: CardClient(id=cid, new_client=True, stars=None) for cid in ids}
    for cid, completed, shown in rows.tuples():
        if completed > 0:
            out[cid] = CardClient(id=cid, new_client=False, stars=shown)
    return out


@dataclass(frozen=True)
class ClientFilter:
    """§25.3.7: narrows one developer's results; no client is blocked from receiving bids."""

    min_rating: Decimal | None = None
    min_projects: int | None = None
    no_open_disputes: bool = False
    include_new: bool = True

    @property
    def active(self) -> bool:
        return (
            self.min_rating is not None or bool(self.min_projects) or self.no_open_disputes
            or not self.include_new
        )  # fmt: skip

    def apply(self, stmt: Any) -> Any:
        """A client without a row, or without a completed project, is new: they pass the two
        minimums when new clients are included, and are left out when they aren't."""
        if not self.active:
            return stmt
        stmt = stmt.outerjoin(ClientReputation, ClientReputation.client_id == Project.client_id)
        new = func.coalesce(ClientReputation.completed_projects, 0) == 0
        known = [ClientReputation.completed_projects > 0]
        if self.min_rating is not None:
            known.append(ClientReputation.display_stars >= self.min_rating)
        if self.min_projects:
            known.append(ClientReputation.completed_projects >= self.min_projects)
        stmt = stmt.where(or_(new, and_(*known)) if self.include_new else and_(*known))
        if self.no_open_disputes:
            stmt = stmt.where(func.coalesce(ClientReputation.open_payment_disputes, 0) == 0)
        return stmt


def _card(project: Project, skills: list[str], now: datetime, open_places: int = 0,
          client: CardClient | None = None) -> ProjectCard:  # fmt: skip
    return ProjectCard(
        id=project.id,
        title=project.title,
        summary=project.summary,
        status=project.status.value,
        budget_paisa=project.budget_paisa,
        deadline_days=project.deadline_days,
        team_size=project.team_size,
        bidding_deadline=project.bidding_deadline,
        skills=skills,
        created_at=project.created_at,
        open_for_bids=(
            project.status == ProjectStatus.BIDDING
            and (project.bidding_deadline is None or project.bidding_deadline > now)
        )
        or open_places > 0,
        open_places=open_places,
        client_trust=client,
    )


async def _open_places(
    db: AsyncSession, ids: list[uuid.UUID], now: datetime
) -> dict[uuid.UUID, int]:
    """Reopened slots per project (D126): their places take bids for 48 h, no bid data shown."""
    if not ids:
        return {}
    rows = await db.execute(
        select(ProjectSlot.project_id, func.sum(ProjectSlot.count))
        .where(ProjectSlot.project_id.in_(ids), ProjectSlot.reopened_until > now)
        .group_by(ProjectSlot.project_id)
    )
    return {pid: int(n or 0) for pid, n in rows.tuples().all()}


def _taking_bids(now: datetime) -> Any:
    # An alias, correlated to the outer project only: callers may already join project_slots.
    slot = aliased(ProjectSlot)
    reopened = (
        select(slot.id)
        .where(slot.project_id == Project.id, slot.reopened_until > now)
        .correlate(Project)
        .exists()
    )
    bidding = (Project.status == ProjectStatus.BIDDING) & (
        Project.bidding_deadline.is_(None) | (Project.bidding_deadline > now)
    )
    live = Project.status.in_([ProjectStatus.TEAM_PENDING, ProjectStatus.IN_PROGRESS])
    return bidding | (live & reopened)


_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
MAX_SKILL_FILTERS = 20


def _clean(value: str) -> str:
    """Search text as profile one-line fields are cleaned: no control characters (PostgreSQL
    rejects NUL in text, which was a 500), NFC, trimmed."""
    return unicodedata.normalize("NFC", _CONTROL.sub("", value)).strip()


def _keyset(stmt: Any, sort: str, cursor: str | None) -> Any:
    """Order by (sort key, id) and start after the cursor's row, so every sort pages without
    gaps or repeats; a tampered cursor can only move the starting point."""
    key_col: Any
    if sort == "budget":
        key_col, descending = Project.budget_paisa, True
    elif sort == "deadline":
        key_col, descending = Project.deadline_days, False
    else:
        key_col, descending = Project.created_at, True
    if cursor is not None:
        key, c_id = _decode_cursor(cursor, sort)
        beyond = key_col < key if descending else key_col > key
        stmt = stmt.where(beyond | ((key_col == key) & (Project.id < c_id)))
    return stmt.order_by(key_col.desc() if descending else key_col.asc(), Project.id.desc())


async def search(
    db: AsyncSession,
    *,
    q: str | None = None,
    skills: list[str] | None = None,
    budget_min: int | None = None,
    budget_max: int | None = None,
    deadline_max: int | None = None,
    team_size: int | None = None,
    role: str | None = None,
    hours: int | None = None,
    client: ClientFilter = ClientFilter(),  # noqa: B008 - frozen
    developer_id: uuid.UUID | None = None,
    sort: str = "newest",
    cursor: str | None = None,
    limit: int = 20,
    now: datetime | None = None,
) -> Page[ProjectCard]:
    """One page of open projects matching the filters (see the module docstring for `role` and
    `hours`; `hours` needs the searching developer's id)."""
    if sort not in SORTS:
        raise DomainError(
            f"Unknown sort '{sort}'.", code=ErrorCode.VALIDATION_ERROR, fields={"sort": "invalid"}
        )
    limit = max(1, min(limit, MAX_LIMIT))
    q = _clean(q) if q else None
    skills = [name for name in (_clean(s) for s in skills or []) if name] or None
    if skills and len(skills) > MAX_SKILL_FILTERS:
        raise DomainError(
            f"Choose at most {MAX_SKILL_FILTERS} skills.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"skills": "too_many"},
        )
    role = _clean(role) if role else None
    if hours is not None and developer_id is None:
        raise ValueError("filtering by hours a week needs the developer")
    now = now or get_clock().now()

    stmt = select(Project).where(_taking_bids(now))
    if q:
        # Title + summary (the stored, GIN-indexed vector) plus the slots' skill names.
        skill_text = (
            select(func.string_agg(Skill.name, " "))
            .join(ProjectSlot, ProjectSlot.skill_id == Skill.id)
            .where(ProjectSlot.project_id == Project.id)
            .correlate(Project)
            .scalar_subquery()
        )
        vector = Project.search_vector.op("||")(
            func.to_tsvector("simple", func.coalesce(skill_text, ""))
        )
        stmt = stmt.where(vector.op("@@")(func.plainto_tsquery("simple", q)))
    if skills:
        stmt = stmt.where(_needs_skill(Skill.name.in_(skills)))
    if budget_min is not None:
        stmt = stmt.where(Project.budget_paisa >= budget_min)
    if budget_max is not None:
        stmt = stmt.where(Project.budget_paisa <= budget_max)
    if deadline_max is not None:
        stmt = stmt.where(Project.deadline_days <= deadline_max)
    if team_size is not None:
        stmt = stmt.where(Project.team_size == team_size)
    if role:
        stmt = stmt.where(_needs_skill(func.lower(Skill.name) == func.lower(role)))

    stmt = client.apply(stmt)

    keep: Callable[[Project], bool] | None = None
    if hours is not None and developer_id is not None:
        free = await _free_hours(db, developer_id)
        if hours > free.profile_hours:  # more than the profile allows: nothing can fit
            return Page[ProjectCard](items=[], next_cursor=None)
        keep = free.fitting(hours, now)

    page, next_cursor = await _scan(db, stmt, sort=sort, cursor=cursor, limit=limit, keep=keep)
    skill_map = await _skill_names(db, [p.id for p in page])
    places = await _open_places(db, [p.id for p in page], now)
    # Anonymous visitors aren't told anything about the client (D50).
    trust = await _trust(db, [p.client_id for p in page]) if developer_id is not None else {}
    items = [
        _card(p, skill_map.get(p.id, []), now, places.get(p.id, 0), trust.get(p.client_id))
        for p in page
    ]
    return Page[ProjectCard](items=items, next_cursor=next_cursor)


def _needs_skill(condition: Any) -> Any:
    """Projects with a slot whose skill matches `condition`."""
    return (
        select(ProjectSlot.id)
        .join(Skill, Skill.id == ProjectSlot.skill_id)
        .where(ProjectSlot.project_id == Project.id, condition)
        .exists()
    )


async def _scan(
    db: AsyncSession,
    stmt: Any,
    *,
    sort: str,
    cursor: str | None,
    limit: int,
    keep: Callable[[Project], bool] | None,
) -> tuple[list[Project], str | None]:
    """Read one page in keyset order. With a post-filter (`keep`), read further pages (at most
    MAX_SCAN_BATCHES) until the page is full; the next cursor continues after the last project
    examined, kept or not, so nothing is skipped or repeated."""
    page: list[Project] = []
    last: Project | None = None
    has_more = False
    after = cursor
    for _ in range(MAX_SCAN_BATCHES if keep else 1):
        rows = list((await db.scalars(_keyset(stmt, sort, after).limit(limit + 1))).all())
        has_more = len(rows) > limit
        batch = rows[:limit]
        for i, project in enumerate(batch):
            last = project
            if keep is None or keep(project):
                page.append(project)
            if len(page) == limit:
                has_more = has_more or i < len(batch) - 1
                break
        if len(page) == limit or not has_more or last is None:
            break
        after = _encode_cursor(sort, _cursor_value(last, sort), last.id)
    next_cursor = (
        _encode_cursor(sort, _cursor_value(last, sort), last.id)
        if has_more and last is not None
        else None
    )
    return page, next_cursor


# --------------------------------------------------------------------------- availability


class _FreeHours:
    """A developer's profile hours and confirmed reservations, for the §9.17 check."""

    def __init__(self, profile_hours: int, reservations: list[avail.Reservation]) -> None:
        self.profile_hours = profile_hours
        self.reservations = reservations

    def allows(self, project: Project, commitment: int, now: datetime) -> bool:
        """Whether `commitment` hours a week fit over the project's period."""
        start = project.start_date or now.date()
        period = avail.Period(start, start + timedelta(days=project.deadline_days))
        return avail.is_feasible(self.reservations, period, commitment, self.profile_hours)

    def fitting(self, commitment: int, now: datetime) -> Callable[[Project], bool]:
        """A filter keeping the projects `commitment` hours a week fit."""
        return lambda project: self.allows(project, commitment, now)


async def _free_hours(db: AsyncSession, developer_id: uuid.UUID) -> _FreeHours:
    hours = (await bidrepo.profile_hours_by_developer(db, [developer_id])).get(
        developer_id, DEFAULT_PROFILE_HOURS
    )
    reservations = [
        avail.Reservation(avail.Period(r.from_date, r.to_date), r.hours_per_week)
        for r in (await bidrepo.confirmed_reservations_by_developer(db, [developer_id])).get(
            developer_id, []
        )
    ]
    return _FreeHours(hours, reservations)


# --------------------------------------------------------------------------- recommendations


async def forget_recommendations(developer_id: uuid.UUID) -> None:
    """Drop a developer's cached recommendations (after they bid or withdraw; after the commit)."""
    await cache.invalidate(get_cache_redis(), _rec_scope(developer_id))


async def _typical_days(db: AsyncSession, developer_id: uuid.UUID) -> dict[uuid.UUID, int]:
    """Median days the developer asked for per skill, over all their past bids."""
    rows = await db.execute(
        select(ProjectSlot.skill_id, Bid.days_needed)
        .join(ProjectSlot, ProjectSlot.id == Bid.slot_id)
        .where(Bid.developer_id == developer_id)
    )
    per_skill: dict[uuid.UUID, list[int]] = defaultdict(list)
    for skill_id, days in rows:
        per_skill[skill_id].append(days)
    return {skill: int(statistics.median_low(days)) for skill, days in per_skill.items()}


async def recommended(
    db: AsyncSession, developer_id: uuid.UUID, now: datetime | None = None
) -> list[RecommendedProject]:
    """Open projects that fit the developer's skills, usual pace and free hours (§9.16)."""

    async def load() -> str:
        result = await _recommend(db, developer_id, now or get_clock().now())
        return json.dumps([r.model_dump(mode="json") for r in result])

    text = await cache.cached(
        get_cache_redis(),
        name="recommended",
        scope=_rec_scope(developer_id),
        parts=(),
        ttl_seconds=RECOMMENDED_CACHE_SECONDS,
        loader=load,
        also=("recommended",),
    )
    return await _fresh_trust(db, [RecommendedProject.model_validate(r) for r in json.loads(text)])


async def _fresh_trust(
    db: AsyncSession, found: list[RecommendedProject]
) -> list[RecommendedProject]:
    """The cached list with today's stars, so a card never disagrees with the profile (D408)."""
    trust = await _trust(db, [r.project.client_trust.id for r in found if r.project.client_trust])
    for r in found:
        if r.project.client_trust is not None:
            r.project.client_trust = trust[r.project.client_trust.id]
    return found


async def _recommend(
    db: AsyncSession, developer_id: uuid.UUID, now: datetime
) -> list[RecommendedProject]:
    skill_ids = await bidrepo.developer_skill_ids(db, developer_id)
    if not skill_ids:
        return []
    already = (
        select(Bid.project_id)
        .where(Bid.developer_id == developer_id, Bid.status == BidStatus.ACTIVE)
        .scalar_subquery()
    )
    rows = (
        await db.execute(
            select(Project, ProjectSlot.skill_id)
            .join(ProjectSlot, ProjectSlot.project_id == Project.id)
            .where(
                _taking_bids(now),
                ProjectSlot.skill_id.in_(skill_ids),
                Project.id.notin_(already),
            )
            .order_by(Project.created_at.desc())
            .limit(RECOMMENDED_CANDIDATES)
        )
    ).all()
    projects: dict[uuid.UUID, Project] = {}
    matched: dict[uuid.UUID, set[uuid.UUID]] = defaultdict(set)
    for project, skill_id in rows:
        projects[project.id] = project
        matched[project.id].add(skill_id)

    typical = await _typical_days(db, developer_id)
    free = await _free_hours(db, developer_id)
    commitment = min(DEFAULT_PROFILE_HOURS, free.profile_hours)
    picked: list[tuple[int, Project, list[uuid.UUID]]] = []
    for pid, project in projects.items():
        fitting = [
            s for s in matched[pid] if s not in typical or project.deadline_days >= typical[s]
        ]
        if not fitting:
            continue
        if not free.allows(project, commitment, now):
            continue
        picked.append((len(fitting), project, fitting))
    picked.sort(key=lambda t: (-t[0], -t[1].created_at.timestamp(), str(t[1].id)))
    picked = picked[:RECOMMENDED_LIMIT]

    skill_map = await _skill_names(db, [p.id for _, p, _ in picked])
    places = await _open_places(db, [p.id for _, p, _ in picked], now)
    trust = await _trust(db, [p.client_id for _, p, _ in picked])
    names = dict(
        (await db.execute(select(Skill.id, Skill.name).where(Skill.id.in_(skill_ids))))
        .tuples()
        .all()
    )
    return [
        RecommendedProject(
            project=_card(p, skill_map.get(p.id, []), now, places.get(p.id, 0), trust[p.client_id]),
            skill_match_count=n,
            matched_skills=sorted(names.get(s, "") for s in fitting),
            typical_days=min((typical[s] for s in fitting if s in typical), default=None),
        )
        for n, p, fitting in picked
    ]


def _schedule(
    milestones: list[Milestone], deps: list[MilestoneDependency]
) -> ProjectSchedule | None:
    """The CPM schedule of the published plan (the same computation as the baseline)."""
    preds: dict[uuid.UUID, list[str]] = {m.id: [] for m in milestones}
    for d in deps:
        preds.setdefault(d.successor_id, []).append(str(d.predecessor_id))
    try:
        result = compute_cpm(
            [
                MilestoneInput(
                    id=str(m.id),
                    duration_days=m.duration_days,
                    predecessors=tuple(preds.get(m.id, ())),
                    name=m.name,
                )
                for m in milestones
            ]
        )
    except CpmError:  # a published plan always schedules (§8 publish guards); fail closed
        log.warning("marketplace_schedule_unavailable", milestones=len(milestones))
        return None
    names = {str(m.id): m.name for m in milestones}
    return ProjectSchedule(
        duration=result.duration,
        nodes=[
            CpmNodeOut(
                key=key,
                name=names.get(key, ""),
                es=n.es,
                ef=n.ef,
                ls=n.ls,
                lf=n.lf,
                slack=n.slack,
                critical=n.critical,
            )
            for key, n in result.nodes.items()
        ],
        edges=[
            PlanEdge(predecessor=str(d.predecessor_id), successor=str(d.successor_id)) for d in deps
        ],
    )


async def _client(client_id: uuid.UUID) -> ProjectClient | None:
    """The project's client as bidders see them: organisation, else display name.

    Client profiles and user rows are owner-only under RLS, so this reads exactly those two
    columns in a SYSTEM session (like D50); only signed-in callers get here."""
    async with open_session(DbContext.system(), job=True) as sysdb:
        row = (
            await sysdb.execute(
                select(User.display_name, ClientProfile.organization)
                .outerjoin(ClientProfile, ClientProfile.user_id == User.id)
                .where(User.id == client_id)
            )
        ).first()
        if row is None:
            return None
        trust = await client_reputation.trust(sysdb, client_id)
        reputation = ClientRatingSummary(new_client=trust.new_client,
                                         rating_display=trust.stars,
                                         completed_projects=trust.completed_projects)  # fmt: skip
    display_name, organization = row
    name = (organization or "").strip() or display_name
    return ProjectClient(id=client_id, name=name, reputation=reputation, trust=trust)


async def public_first_page(db: AsyncSession, limit: int) -> str:
    """`/public/projects` without search text or cursor, as JSON. The same for every caller (the
    anonymous shape: no client trust), so one entry per page size serves everyone."""
    limit = max(1, min(limit, MAX_LIMIT))

    async def load() -> cache.Entry:
        now = get_clock().now()
        page = await search(db, limit=limit, now=now)
        return cache.Entry(page.model_dump_json(), await _seconds_until_change(db, page.items, now))

    return await cache.cached(
        get_cache_redis(),
        name="public_projects",
        scope="public-projects",
        parts=(str(limit),),
        ttl_seconds=PUBLIC_LIST_TTL,
        loader=load,
    )


async def public_project_json(db: AsyncSession, project_id: uuid.UUID, *, signed_in: bool) -> str:
    """One project's public view as JSON: the shared part from the cache, then — for signed-in
    callers only — who the client is (never cached, never shown to anonymous visitors)."""

    async def load() -> cache.Entry:
        now = get_clock().now()
        detail = await get_public(db, project_id, now, signed_in=False)
        return cache.Entry(detail.model_dump_json(), await _seconds_until_change(db, [detail], now))

    text = await cache.cached(
        get_cache_redis(),
        name="public_project",
        scope="public-project",
        parts=(str(project_id),),
        ttl_seconds=PUBLIC_PROJECT_TTL,
        loader=load,
    )
    if not signed_in:
        return text
    detail = ProjectDetail.model_validate_json(text)
    client_id = await db.scalar(select(Project.client_id).where(Project.id == project_id))
    if client_id is None:  # gone since it was cached
        raise NotFoundError
    detail.client = await _client(client_id)
    return detail.model_dump_json()


async def _seconds_until_change(
    db: AsyncSession, cards: Sequence[ProjectCard], now: datetime
) -> int:
    """Whole seconds until a card would change without any write: a bidding deadline passes or
    a reopened slot stops taking bids. At most the caller's TTL applies anyway."""
    moments = [
        c.bidding_deadline
        for c in cards
        if c.status == ProjectStatus.BIDDING.value
        and c.bidding_deadline is not None
        and c.bidding_deadline > now
    ]
    if cards:
        reopened = await db.scalar(
            select(func.min(ProjectSlot.reopened_until)).where(
                ProjectSlot.project_id.in_([c.id for c in cards]), ProjectSlot.reopened_until > now
            )
        )
        if reopened is not None:
            moments.append(reopened)
    if not moments:
        return PUBLIC_LIST_TTL
    return max(0, math.floor((min(moments) - now).total_seconds()))


async def get_public(
    db: AsyncSession,
    project_id: uuid.UUID,
    now: datetime | None = None,
    *,
    signed_in: bool = False,
) -> ProjectDetail:
    """One non-DRAFT project for its detail page: slots, description, the published plan's
    milestones and schedule, and — for signed-in callers only — who the client is. Never any
    bid data (sealed, §14.5)."""
    project = await db.get(Project, project_id)
    if project is None or project.status == ProjectStatus.DRAFT:
        raise NotFoundError
    rows = await db.execute(
        select(ProjectSlot, Skill.name)
        .join(Skill, Skill.id == ProjectSlot.skill_id)
        .where(ProjectSlot.project_id == project_id)
        .order_by(Skill.name)
    )
    at = now or get_clock().now()
    slots = [
        SlotCard(
            id=s.id,
            label=s.label,
            skill=name,
            skill_id=s.skill_id,
            count=s.count,
            reopened=s.reopened_until is not None and s.reopened_until > at,
        )
        for s, name in rows
    ]
    milestones: list[Milestone] = []
    deps: list[MilestoneDependency] = []
    if project.current_baseline_id is not None:  # published: the plan is fixed (§8)
        milestones = list(await projrepo.load_milestones(db, project_id))
        deps = list(await projrepo.load_dependencies(db, project_id))
    card = _card(project, [sc.skill for sc in slots], at,
                 (await _open_places(db, [project.id], at)).get(project.id, 0))  # fmt: skip
    return ProjectDetail(
        **card.model_dump(),
        description=project.description,
        requirements=project.requirements,
        start_date=project.start_date,
        client=await _client(project.client_id) if signed_in else None,
        slots=slots,
        milestones=[
            ProjectMilestone(
                id=m.id, name=m.name, duration_days=m.duration_days, status=m.status.value
            )
            for m in milestones
        ],
        schedule=_schedule(milestones, deps) if milestones else None,
    )
