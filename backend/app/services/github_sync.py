"""A project's GitHub repository (spec §10.2, §11 `github.sync`, §13.5 #38; D316–D320, D332).

- The client or the team lead links one public repository. Changing it deletes the old one's data
  in the same transaction and is audited.
- A sync claims the project's `github_syncs` row, asks GitHub with no transaction open, and writes
  everything in one transaction at the end, so a failed sync changes no evidence. If the link
  changed meanwhile, what came back is dropped.
- Only a member's own GitHub username connects work to a member.
"""

from __future__ import annotations

import uuid
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import write_audit
from app.core.authz import authorize
from app.core.clock import dhaka_day_start, get_clock
from app.core.coding_types import GithubEventKind, GithubSyncStatus
from app.core.config import get_settings
from app.core.errors import DomainError, ErrorCode, ForbiddenError, InvalidStateTransition
from app.core.github_rules import (
    BAD_REPO_URL,
    Event,
    owners_of,
    parse_repo_url,
    stats_by_member,
)
from app.core.logging import get_logger
from app.core.ratelimit import RateLimited, RateLimiter, Rule, hash_key
from app.core.redis import get_redis
from app.core.settings_cache import active_settings
from app.db.context import DbContext
from app.db.session import open_session
from app.integrations.github import (
    Activity,
    GithubInvalid,
    GithubNotFound,
    GithubRateLimited,
    GithubUnavailable,
    get_github,
)
from app.models.formation import MemberStatus, TeamMember
from app.models.github import GithubEvent, GithubStats, GithubSync
from app.models.identity import User
from app.models.profiles import DeveloperProfile
from app.models.projects import Project, ProjectStatus
from app.schemas.github import (
    GithubMember,
    GithubOut,
    GithubStatsOut,
    RepoIn,
    SyncOut,
    SyncQueued,
    UnlinkedLogin,
)
from app.schemas.tasks import PersonRef
from app.services import job_records
from app.services import workspace as wsp
from app.services.context import Ctx

log = get_logger(__name__)

SYNC_JOB = "github.sync"
LINKABLE = (ProjectStatus.IN_PROGRESS, ProjectStatus.ON_HOLD)
SCHEDULED = (ProjectStatus.IN_PROGRESS, ProjectStatus.REVIEW_WINDOW)
SYNCABLE = (*LINKABLE, ProjectStatus.REVIEW_WINDOW)
# Anyone who worked here: what a member did before leaving stays theirs.
WORKED = (MemberStatus.ACTIVE, MemberStatus.COMPLETED, MemberStatus.LEFT, MemberStatus.REMOVED)
CLAIM_LEASE = timedelta(minutes=3)  # longer than the job may run (120 s): its worker is gone
UNAVAILABLE_PAUSE = timedelta(minutes=5)
CHUNK = 500


# ------------------------------------------------------------------------------------ reading


async def view(ctx: Ctx, project_id: uuid.UUID) -> GithubOut:
    """`GET /projects/{id}/github`, for participants and admins."""
    ws = await wsp.load(ctx, project_id)
    async with open_session(DbContext.system(), job=True) as db:
        return await _out(db, ws)


async def _out(db: AsyncSession, ws: wsp.Workspace) -> GithubOut:
    project = await db.get(Project, ws.project.id)
    if project is None:  # pragma: no cover - `load` just found it, and projects aren't deleted
        raise LookupError("project")
    sync = await db.get(GithubSync, project.id)
    people = await _people(db, ws.team.id)
    logins = owners_of((uid, username) for uid, _name, username in people)
    stats = {
        s.developer_id: s
        for s in await db.scalars(select(GithubStats).where(GithubStats.project_id == project.id))
    }
    members = [
        GithubMember(
            member=PersonRef(id=uid, name=name),
            github_username=username,
            username_shared=bool(username) and username.lower() not in logins
            if username
            else False,
            stats=GithubStatsOut.model_validate(stats[uid], from_attributes=True)
            if uid in stats
            else None,
        )
        for uid, name, username in people
    ]
    linked = project.repo_url is not None
    return GithubOut(
        repo_url=project.repo_url,
        can_link=(ws.is_client or ws.is_lead) and project.status in LINKABLE,
        can_sync=linked and project.status in SYNCABLE,
        sync=SyncOut(
            status=(sync.status if sync else GithubSyncStatus.NEVER).value,
            last_synced_at=sync.last_synced_at if sync else None,
            next_try_at=sync.next_try_at if sync else None,
            manual_allowed_at=sync.manual_allowed_at if sync else None,
        ),
        members=members,
        unlinked=await _unlinked(db, project.id),
    )


async def _people(db: AsyncSession, team_id: uuid.UUID) -> list[tuple[uuid.UUID, str, str | None]]:
    """Everyone who works or worked in the team, the lead first, then by name (D140)."""
    rows = await db.execute(
        select(TeamMember.developer_id, User.display_name, DeveloperProfile.github_username,
               TeamMember.is_lead)
        .join(User, User.id == TeamMember.developer_id)
        .outerjoin(DeveloperProfile, DeveloperProfile.user_id == TeamMember.developer_id)
        .where(TeamMember.team_id == team_id, TeamMember.status.in_(WORKED))
    )  # fmt: skip
    ordered = sorted(rows, key=lambda r: (not r[3], r[1].casefold(), str(r[0])))
    # Someone who left and came back has two rows.
    return list(dict.fromkeys((uid, name, username) for uid, name, username, _lead in ordered))


async def _unlinked(db: AsyncSession, project_id: uuid.UUID) -> list[UnlinkedLogin]:
    rows = await db.execute(
        select(GithubEvent.author_login, GithubEvent.kind, func.count())
        .where(GithubEvent.project_id == project_id, GithubEvent.developer_id.is_(None))
        .group_by(GithubEvent.author_login, GithubEvent.kind)
    )
    counts: defaultdict[str | None, Counter[GithubEventKind]] = defaultdict(Counter)
    for login, kind, n in rows:
        counts[login][kind] = n
    return [
        UnlinkedLogin(
            login=login,
            commits=c[GithubEventKind.COMMIT],
            pull_requests=c[GithubEventKind.PULL_REQUEST],
            reviews=c[GithubEventKind.REVIEW],
        )
        for login, c in sorted(counts.items(), key=lambda i: (i[0] is None, (i[0] or "").lower()))
    ]


# ------------------------------------------------------------------------------------ linking


async def link(ctx: Ctx, project_id: uuid.UUID, body: RepoIn) -> GithubOut:
    """`PUT /projects/{id}/github`: the client or the lead sets, changes or removes the link."""
    ws = await wsp.load(ctx, project_id)
    if not (ws.is_client or ws.is_lead):
        raise ForbiddenError("Only the client and the team lead can link a repository.")
    url = None
    if body.repo_url is not None:
        repo = parse_repo_url(body.repo_url)
        if repo is None:
            raise DomainError(
                BAD_REPO_URL, code=ErrorCode.VALIDATION_ERROR, fields={"repo_url": BAD_REPO_URL}
            )
        url = repo.url
    async with open_session(DbContext.system(), job=True) as db:
        project = await db.get(Project, project_id, with_for_update=True, populate_existing=True)
        if project is None or project.status not in LINKABLE:
            raise InvalidStateTransition(
                project.status.value if project else "UNKNOWN",
                [],
                "A repository can be linked while the project is in progress.",
            )
        old = project.repo_url
        if old != url:
            project.repo_url = url
            await _forget(db, project_id)
            await write_audit(
                db, action="project.github.link", entity_type="project", entity_id=project_id,
                actor_id=ctx.uid, actor_role=ctx.principal.role,
                before={"repo_url": old}, after={"repo_url": url},
            )  # fmt: skip
        await db.commit()
        return await _out(db, ws)


async def _forget(db: AsyncSession, project_id: uuid.UUID) -> None:
    """The stored data described the old repository. When Sync may be pressed again stays: the
    limit is per project, whichever repository it has."""
    for model in (GithubEvent, GithubStats):
        await db.execute(delete(model).where(model.project_id == project_id))
    await db.execute(
        update(GithubSync)
        .where(GithubSync.project_id == project_id)
        .values(status=GithubSyncStatus.NEVER, message=None, started_at=None,
                last_synced_at=None, next_try_at=None, etags={})
    )  # fmt: skip


# ------------------------------------------------------------------------------------ syncing


async def request_sync(ctx: Ctx, project_id: uuid.UUID) -> SyncQueued:
    """`POST /projects/{id}/github/sync`: once per 10 minutes and project (§14.8), and never
    before GitHub's own limit ends."""
    authorize(ctx.principal, "github.sync")
    ws = await wsp.load(ctx, project_id)
    if ws.project.repo_url is None:
        raise InvalidStateTransition("NO_REPOSITORY", [], "Link a GitHub repository first.")
    if ws.project.status not in SYNCABLE:
        raise InvalidStateTransition(
            ws.project.status.value, [], "This project's work has ended, so nothing is synced."
        )
    async with open_session(DbContext.system(), job=True) as db:
        sync = await _row(db, project_id)
        if sync.next_try_at is not None and sync.next_try_at > ctx.now:
            raise RateLimited(int((sync.next_try_at - ctx.now).total_seconds()) + 1)
        rules = [Rule(r.limit, r.window_seconds)
                 for r in (await active_settings(db)).ratelimit.github_sync]  # fmt: skip
        await RateLimiter(get_redis()).hit("github_sync", hash_key(str(project_id)), rules)
        sync.manual_allowed_at = ctx.now + timedelta(seconds=max(r.window_seconds for r in rules))
        await db.commit()
    return SyncQueued(job_id=await job_records.queue(SYNC_JOB, ctx.uid, project_id))


async def _row(db: AsyncSession, project_id: uuid.UUID) -> GithubSync:
    """The project's sync row, created when missing, locked until the transaction ends."""
    await db.execute(insert(GithubSync).values(project_id=project_id).on_conflict_do_nothing())
    return (await db.scalars(
        select(GithubSync).where(GithubSync.project_id == project_id).with_for_update()
        .execution_options(populate_existing=True)
    )).one()  # fmt: skip


async def due(now: datetime) -> list[uuid.UUID]:
    """The projects the 6-hourly run syncs."""
    async with open_session(DbContext.system(), job=True) as db:
        return list(await db.scalars(
            select(Project.id)
            .outerjoin(GithubSync, GithubSync.project_id == Project.id)
            .where(Project.repo_url.is_not(None), Project.status.in_(SCHEDULED),
                   GithubSync.next_try_at.is_(None) | (GithubSync.next_try_at <= now))
            .order_by(Project.id)
        ))  # fmt: skip


async def sync_project(project_id: uuid.UUID, now: datetime) -> str:
    """The `github.sync` job → the status it ended with, or why it did nothing."""
    claimed = await _claim(project_id, now)
    if isinstance(claimed, str):
        return claimed
    url, since, etags = claimed
    until: datetime | None = None
    try:
        repo = parse_repo_url(url)
        if repo is None:  # only `link` and the seed write it, both normalised
            raise GithubInvalid("the stored address")
        found = await get_github(get_settings()).fetch(repo, since, etags)
    except GithubRateLimited as exc:
        status, until = GithubSyncStatus.RATE_LIMITED, exc.until
    except GithubNotFound:
        status = GithubSyncStatus.NOT_FOUND
    except GithubUnavailable as exc:
        status = GithubSyncStatus.UNAVAILABLE
        until = get_clock().now() + max(UNAVAILABLE_PAUSE, timedelta(seconds=exc.retry_after))
    except GithubInvalid as exc:
        log.error("github_answer_invalid", project_id=str(project_id), error=str(exc))
        status = GithubSyncStatus.FAILED
    except Exception:
        await _end(project_id, url, now, GithubSyncStatus.FAILED)
        raise
    else:
        return await _store(project_id, url, now, since, found)
    return await _end(project_id, url, now, status, until)


async def _claim(
    project_id: uuid.UUID, now: datetime
) -> str | tuple[str, datetime, dict[str, Any]]:
    async with open_session(DbContext.system(), job=True) as db:
        project = await db.get(Project, project_id)
        if project is None or project.repo_url is None or project.start_date is None:
            return "SKIPPED"
        if project.status not in SYNCABLE:
            return "SKIPPED"
        sync = await _row(db, project_id)
        running = sync.status is GithubSyncStatus.RUNNING and sync.started_at is not None
        if running and sync.started_at is not None and sync.started_at > now - CLAIM_LEASE:
            return "ALREADY_RUNNING"
        if sync.next_try_at is not None and sync.next_try_at > now:
            return "TOO_EARLY"
        sync.status, sync.started_at = GithubSyncStatus.RUNNING, now
        claimed = (project.repo_url, dhaka_day_start(project.start_date), dict(sync.etags))
        await db.commit()
    return claimed


async def _mine(
    db: AsyncSession, project_id: uuid.UUID, url: str, started: datetime
) -> GithubSync | None:
    """This sync's row, locked; None when the link changed or another sync took over. The project
    is locked first, as `link` does."""
    current = await db.scalar(
        select(Project.repo_url).where(Project.id == project_id).with_for_update(key_share=True)
    )
    sync = await _row(db, project_id)
    if current != url or sync.status is not GithubSyncStatus.RUNNING or sync.started_at != started:
        return None
    return sync


async def _end(
    project_id: uuid.UUID, url: str, started: datetime, status: GithubSyncStatus,
    next_try_at: datetime | None = None,
) -> str:  # fmt: skip
    """A sync that brought nothing: the stored evidence and its ETags stay as they are."""
    async with open_session(DbContext.system(), job=True) as db:
        sync = await _mine(db, project_id, url, started)
        if sync is None:
            return "SUPERSEDED"
        sync.status, sync.next_try_at, sync.started_at = status, next_try_at, None
        await db.commit()
    log.info("github_synced", project_id=str(project_id), status=status.value)
    return status.value


def _rows(project_id: uuid.UUID, found: Activity) -> list[dict[str, Any]]:
    """What is stored: who, when and which, never what it says."""
    empty = {"project_id": project_id, "merged_at": None, "state": None, "pr_author_login": None}
    rows = [
        {**empty, "kind": GithubEventKind.PULL_REQUEST, "external_id": str(p.number),
         "author_login": p.author, "occurred_at": p.created_at, "merged_at": p.merged_at,
         "state": "MERGED" if p.merged_at else "OPEN" if p.is_open else "CLOSED"}
        for p in found.pulls or ()
    ]  # fmt: skip
    rows += [
        {**empty, "kind": GithubEventKind.COMMIT, "external_id": c.sha, "author_login": c.author,
         "occurred_at": c.at}
        for c in {c.sha: c for c in found.commits or ()}.values()
    ]  # fmt: skip
    rows += [
        {**empty, "kind": GithubEventKind.REVIEW, "external_id": f"{r.pull}#{r.id}",
         "author_login": r.author, "occurred_at": r.at, "pr_author_login": r.pull_author}
        for r in {(r.pull, r.id): r for r in found.reviews}.values()
    ]  # fmt: skip
    return rows


async def _upsert(db: AsyncSession, rows: list[dict[str, Any]]) -> None:
    for i in range(0, len(rows), CHUNK):
        stmt = insert(GithubEvent).values(rows[i : i + CHUNK])
        changed = ("author_login", "occurred_at", "merged_at", "state", "pr_author_login")
        await db.execute(stmt.on_conflict_do_update(
            index_elements=["project_id", "kind", "external_id"],
            set_={name: stmt.excluded[name] for name in changed},
        ))  # fmt: skip


async def _store(
    project_id: uuid.UUID, url: str, started: datetime, since: datetime, found: Activity
) -> str:
    rows = _rows(project_id, found)
    async with open_session(DbContext.system(), job=True) as db:
        sync = await _mine(db, project_id, url, started)
        if sync is None:
            return "SUPERSEDED"
        await _upsert(db, rows)
        if found.commits is not None and found.commits_complete:
            # A rewritten history: commits that no longer exist stop counting.
            await db.execute(delete(GithubEvent).where(
                GithubEvent.project_id == project_id,
                GithubEvent.kind == GithubEventKind.COMMIT,
                GithubEvent.external_id.not_in([c.sha for c in found.commits]),
            ))  # fmt: skip
        team = await wsp.team_of(db, project_id)
        people = await _people(db, team.id) if team else []
        await _match(db, project_id, owners_of((uid, name) for uid, _n, name in people))
        done = get_clock().now()
        await _count(db, project_id, since, done)
        sync.status = GithubSyncStatus.PARTIAL if found.partial else GithubSyncStatus.OK
        sync.last_synced_at, sync.next_try_at, sync.started_at = done, None, None
        sync.etags = found.etags
        status = sync.status.value
        await db.commit()
    log.info("github_synced", project_id=str(project_id), status=status, events=len(rows))
    return status


async def _match(db: AsyncSession, project_id: uuid.UUID, owners: dict[str, uuid.UUID]) -> None:
    """Every stored event again, not only the new ones: usernames change between syncs."""
    for login, owner in (
        (GithubEvent.author_login, GithubEvent.developer_id),
        (GithubEvent.pr_author_login, GithubEvent.pr_author_id),
    ):
        await db.execute(
            update(GithubEvent)
            .where(GithubEvent.project_id == project_id, owner.is_not(None))
            .values({owner.key: None})
        )
        for name, uid in owners.items():
            await db.execute(
                update(GithubEvent)
                .where(GithubEvent.project_id == project_id, func.lower(login) == name)
                .values({owner.key: uid})
            )


def as_events(rows: Iterable[GithubEvent]) -> list[Event]:
    return [
        Event(
            kind=e.kind, external_id=e.external_id, developer_id=e.developer_id,
            occurred_at=e.occurred_at, merged_at=e.merged_at, author_login=e.author_login,
            pr_author_id=e.pr_author_id, pr_author_login=e.pr_author_login,
        )
        for e in rows
    ]  # fmt: skip


async def stored_events(db: AsyncSession, project_id: uuid.UUID) -> list[Event]:
    return as_events(await db.scalars(
        select(GithubEvent).where(GithubEvent.project_id == project_id)
        .execution_options(populate_existing=True)
    ))  # fmt: skip


async def _count(
    db: AsyncSession, project_id: uuid.UUID, since: datetime, synced_at: datetime
) -> None:
    await db.execute(delete(GithubStats).where(GithubStats.project_id == project_id))
    for uid, s in stats_by_member(await stored_events(db, project_id), since).items():
        db.add(GithubStats(
            project_id=project_id, developer_id=uid, merged_prs=s.merged_prs,
            opened_prs=s.opened_prs, reviews_given=s.reviews_given, active_days=s.active_days,
            commits=s.commits, synced_at=synced_at,
        ))  # fmt: skip
