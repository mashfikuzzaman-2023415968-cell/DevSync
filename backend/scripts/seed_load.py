"""Load data for the k6 runs (spec §16.8; D459, D475), on the load stack only.

    python scripts/seed_load.py seed [--profile full|smoke] --out /runs/load/manifest.json
    python scripts/seed_load.py sessions --scenario mixed --manifest … --out …/sessions-mixed.json
    python scripts/seed_load.py counts --since 2026-12-24T10:00:00Z

`seed` fills the load database with a fixed seed: developers and clients (policies accepted,
profiles, skills, reputations that make them experienced), projects open for bids with the
background bids, projects ready to form, and running projects whose teams went through the real
formation → confirm → accept → lead → start path, with funded first milestones and tasks. The
manifest lists who is who for each scenario; it holds ids only, never a secret.

`sessions` writes real server-side sessions for one scenario's accounts just before it starts,
because 400 sign-ins would measure Argon2 and the CAPTCHA instead of the app. The file has mode
0600, is deleted by the run after the scenario and is never printed.

`counts` reads what the run wrote (bids, comments, task moves) so the run can compare it with
k6's success counters.

`chaos <action>` is for `scripts/chaos.py` (D461, D496): start a formation run as a seeded
client and read its state; make milestones due for automatic approval and count their releases;
queue a burst of emails and count them in the outbox and in Mailpit. Each prints one JSON line.

It refuses any database but `devsync_load` and any environment without LOAD_STACK=1 (set only
by docker-compose.load.yml), so it cannot write to the development, demo or test data.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import random
import secrets
import sys
import time
import urllib.parse
import urllib.request
import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select, text, update

from app.core.audit import verify_chain
from app.core.authz import Principal
from app.core.clock import get_clock
from app.core.config import get_settings
from app.core.csrf import issue_token
from app.core.fair_work_types import AgreementRole
from app.core.redis import get_redis
from app.core.security import hash_password
from app.core.sessions import SessionPolicy, SessionStore
from app.core.settings_cache import active_settings
from app.db.context import DbContext
from app.db.session import open_session
from app.jobs import bidding_jobs
from app.models.agreements import ProjectAgreement
from app.models.bidding import Bid, BidStatus
from app.models.formation import FormationRun, Invitation, Team, TeamMember
from app.models.foundation import AuditLog, Job
from app.models.identity import EmailOutbox, OutboxStatus, User, UserRole, UserStatus
from app.models.money import LedgerTransaction, MilestoneSubmission
from app.models.profiles import ClientProfile, DeveloperProfile, DeveloperSkill, Skill
from app.models.projects import (
    Milestone,
    MilestoneDependency,
    Project,
    ProjectSlot,
    ProjectStatus,
)
from app.models.reputation import ReputationSnapshot
from app.models.workspace import Comment
from app.schemas.formation import FormationRunCreate
from app.schemas.money import StartIn, SubmitIn
from app.schemas.tasks import TaskCreate
from app.schemas.team import AcceptIn, ChooseLeadIn
from app.services import agreements as agreements_svc
from app.services import escrow as escrow_svc
from app.services import formation as formation_svc
from app.services import formation_runner, platform_settings, policies
from app.services import submissions as submissions_svc
from app.services import tasks as tasks_svc
from app.services import team as team_svc
from app.services import wallet as wallet_svc
from app.services.context import Ctx
from scripts import ledger_check

LOAD_DB = "devsync_load"
SEED = 15_2026
SLOT_SKILLS = 4  # every project has one slot per skill; every developer lists all four
BUDGET_PAISA = 12_000_000
BID_PRICE = 2_500_000
TASKS_PER_MEMBER = 2
BATCH = 250
PLAN = (("Requirements and design", 5, 3000), ("Build", 15, 5000), ("Hand-over", 5, 2000))
REQUIREMENTS = (
    "A web application with a React front end, a FastAPI back end and PostgreSQL. Includes "
    "sign-in, a dashboard, reports and a tested hand-over with documentation for the client."
)


@dataclass(frozen=True)
class Profile:
    """How much to seed. `full` is D459's data; `smoke` is a few of each, for laptops."""

    mixed_teams: int
    soak_teams: int
    formation_clients: int
    formation_per_client: int
    open_projects: int
    open_owners: int
    background_bidders: int
    bids_each: int
    soak_bidders: int
    spike_devs: int
    spike_clients: int
    limits_users: int


PROFILES = {
    "full": Profile(40, 20, 10, 3, 80, 20, 300, 23, 300, 320, 80, 20),
    "smoke": Profile(4, 2, 2, 1, 12, 3, 20, 5, 10, 16, 4, 4),
}


@dataclass
class Manifest:
    """Who is who, for the k6 scenarios (ids only)."""

    profile: str
    created_at: str
    skills: list[str] = field(default_factory=list)
    open_projects: list[dict[str, Any]] = field(default_factory=list)  # id, slots
    accounts: dict[str, list[dict[str, Any]]] = field(default_factory=dict)  # scenario → accounts
    seed_seconds: float = 0.0


# --------------------------------------------------------------------------- guard


async def refuse_unless_load_database() -> None:
    """Exit unless this is the load stack's own database (D459)."""
    if os.environ.get("LOAD_STACK") != "1":
        raise SystemExit("seed_load: refused: LOAD_STACK=1 is set only on the load stack")
    async with open_session(DbContext.system(), job=True) as db:
        name = await db.scalar(text("select current_database()"))
    if name != LOAD_DB:
        raise SystemExit(f"seed_load: refused: database {name!r} is not {LOAD_DB!r}")


# --------------------------------------------------------------------------- helpers


def _principal(user_id: uuid.UUID, role: str) -> Principal:
    return Principal(
        user_id=user_id,
        role=role,
        status="ACTIVE",
        session_id=uuid.uuid4(),
        totp_verified=False,
        step_up_until=None,
    )


async def _as(user_id: uuid.UUID, role: str, fn: Callable[[Ctx], Awaitable[Any]]) -> Any:
    """Act as a person through the services."""
    async with open_session(DbContext(user_id=user_id, role=role)) as db:
        ctx = Ctx(
            db=db,
            settings=get_settings(),
            principal=_principal(user_id, role),
            now=get_clock().now(),
        )
        return await fn(ctx)


async def _skills() -> list[tuple[uuid.UUID, str]]:
    async with open_session(DbContext.system(), job=True) as db:
        rows = (await db.execute(select(Skill.id, Skill.name).order_by(Skill.name))).all()
    if len(rows) < SLOT_SKILLS:
        raise SystemExit("seed_load: the skills catalogue has fewer than four skills")
    return [(r[0], r[1]) for r in rows[:SLOT_SKILLS]]


async def _make_users(
    role: str, prefix: str, count: int, password_hash: str, skills: Sequence[uuid.UUID]
) -> list[uuid.UUID]:
    """`count` ACTIVE users with the current policies accepted; developers get a profile, all
    four skills and an experienced reputation (so no role assessment is needed to bid)."""
    ids: list[uuid.UUID] = []
    now = get_clock().now()
    for start in range(0, count, BATCH):
        async with open_session(DbContext.system(), job=True) as db:
            rep = (await active_settings(db)).rep
            f, (g1, g2, g3) = rep.f_default, rep.g
            batch = []
            for n in range(start, min(count, start + BATCH)):
                user = User(
                    email=f"{prefix}-{n:04d}@load.devsync.local",
                    phone_e164=None,
                    password_hash=password_hash,
                    role=UserRole(role),
                    status=UserStatus.ACTIVE,
                    display_name=f"{prefix.title()} {n:04d}",
                    email_verified_at=now,
                    payment_verified_at=now if role == "CLIENT" else None,
                )
                db.add(user)
                batch.append(user)
            await db.flush()
            for user in batch:
                await policies.record_current(db, user_id=user.id, role=role)
                if role == "DEVELOPER":
                    db.add(
                        DeveloperProfile(
                            user_id=user.id, headline="Load developer", bio="", hours_per_week=40
                        )
                    )
                    for sid in skills:
                        db.add(DeveloperSkill(user_id=user.id, skill_id=sid, self_level=4))
                    omega, x, beta, mu, t = (
                        Decimal(v) for v in ("0.8", "0.8", "0.8", "0.8", "0.8")
                    )
                    db.add(
                        ReputationSnapshot(
                            developer_id=user.id,
                            omega=omega,
                            x=x,
                            xm=Decimal("0.8"),
                            beta=beta,
                            mu=mu,
                            t=t,
                            c=(f * omega + (1 - f) * x).quantize(Decimal("0.001")),
                            p=(g1 * beta + g2 * mu + g3 * t).quantize(Decimal("0.001")),
                            completed_projects=3,
                            distinct_clients=2,
                        )
                    )
                else:
                    db.add(
                        ClientProfile(
                            user_id=user.id, organization=f"{user.display_name} Ltd", description=""
                        )
                    )
            ids.extend(u.id for u in batch)
            await db.commit()
    return ids


async def _new_project(
    client: uuid.UUID, title: str, skills: Sequence[uuid.UUID], *, deadline: datetime
) -> tuple[uuid.UUID, list[uuid.UUID], list[uuid.UUID]]:
    """A BIDDING project with one slot per skill, a three-milestone plan and the client's
    accepted agreement (as publishing writes it). Returns (project, slots, milestones)."""
    now = get_clock().now()
    async with open_session(DbContext(user_id=client, role="CLIENT")) as db:
        project = Project(
            client_id=client,
            title=title,
            summary="A load-test project.",
            requirements=REQUIREMENTS,
            budget_paisa=BUDGET_PAISA,
            deadline_days=30,
            team_size=SLOT_SKILLS,
            status=ProjectStatus.BIDDING,
            start_date=now.date(),
            bidding_deadline=deadline,
        )
        db.add(project)
        await db.flush()
        slots = []
        for sid in skills:
            slot = ProjectSlot(project_id=project.id, skill_id=sid, label="Developer", count=1)
            db.add(slot)
            await db.flush()
            slots.append(slot.id)
        milestones = []
        prev: Milestone | None = None
        for pos, (name, days, share) in enumerate(PLAN):
            m = Milestone(
                project_id=project.id,
                name=name,
                duration_days=days,
                share_bp=share,
                position=pos,
                deliverables=[{"id": "d1", "text": f"{name}: finished work, ready to review"}],
                acceptance_criteria=[{"id": "c1", "text": "It works in the review environment."}],
            )
            db.add(m)
            await db.flush()
            if prev is not None:
                db.add(
                    MilestoneDependency(
                        project_id=project.id, predecessor_id=prev.id, successor_id=m.id
                    )
                )
            prev = m
            milestones.append(m.id)
        pid = project.id
        await db.commit()
    async with open_session(DbContext.system(), job=True) as db:
        row = await db.get(Project, pid)
        if row is None:
            raise SystemExit("seed_load: a project vanished before its agreement")
        row.platform_fee_bp = (await active_settings(db)).pay.platform_fee_bp
        await db.flush()
        agreement = await agreements_svc.write_version(db, row, actor=client, now=now)
        if agreement is not None:
            await agreements_svc.record_acceptance(db, agreement, client, AgreementRole.CLIENT, now)
        await db.commit()
    return pid, slots, milestones


async def _add_bids(rows: Sequence[tuple[uuid.UUID, uuid.UUID, uuid.UUID]]) -> None:
    """Sealed ACTIVE bids (project, developer, slot), in batches, as the seed writes them."""
    for start in range(0, len(rows), BATCH * 4):
        async with open_session(DbContext.system(), job=True) as db:
            for pid, dev, slot in rows[start : start + BATCH * 4]:
                db.add(
                    Bid(
                        project_id=pid,
                        developer_id=dev,
                        slot_id=slot,
                        price_paisa=BID_PRICE,
                        days_needed=20,
                        hours_per_week_committed=20,
                        status=BidStatus.ACTIVE,
                        proposal="I have built this kind of system before.",
                        expected_contribution="My part of the work, tested.",
                    )
                )
            await db.commit()


async def _close_bidding(project_ids: Sequence[uuid.UUID]) -> None:
    """Move the projects' deadlines into the past and run the deadline job (→ FORMING)."""
    async with open_session(DbContext.system(), job=True) as db:
        for pid in project_ids:
            row = await db.get(Project, pid)
            if row is not None:
                row.bidding_deadline = datetime.now(UTC) - timedelta(minutes=5)
        await db.commit()
    await bidding_jobs.close_due_bidding()
    async with open_session(DbContext.system(), job=True) as db:
        forming = await db.scalar(
            select(func.count()).where(
                Project.id.in_(project_ids), Project.status == ProjectStatus.FORMING
            )
        )
    if forming != len(project_ids):
        raise SystemExit(f"seed_load: {forming} of {len(project_ids)} projects started forming")


def _accepting(invitation: uuid.UUID, version: int | None) -> Callable[[Ctx], Awaitable[Any]]:
    async def run(ctx: Ctx) -> Any:
        return await team_svc.accept(ctx, invitation, AcceptIn(agreement_version=version))

    return run


def _creating_task(
    milestone: uuid.UUID, k: int, assignee: uuid.UUID
) -> Callable[[Ctx], Awaitable[Any]]:
    async def run(ctx: Ctx) -> Any:
        body = TaskCreate(
            title=f"Task {k + 1}",
            estimate_hours=Decimal(6),
            difficulty="MEDIUM",
            assignee_id=assignee,
        )
        return await tasks_svc.create_task(ctx, milestone, body)

    return run


async def _form_and_start(
    pid: uuid.UUID, client: uuid.UUID, members: Sequence[uuid.UUID], milestones: list[uuid.UUID]
) -> dict[str, Any]:
    """Formation run → confirm → accept → lead → fund and start; then the lead creates tasks.
    Returns the team's data for the manifest."""
    async with open_session(DbContext.system(), job=True) as db:
        project = await db.get(Project, pid)
        if project is None:
            raise SystemExit("seed_load: a running project vanished")
        version, settings = await platform_settings.get_active(db)
        snapshot, params = await formation_svc.build_snapshot(
            db,
            get_clock().now().date(),
            project,
            settings,
            FormationRunCreate(preset="balanced", min_newcomers=0),
        )
        run = FormationRun(
            project_id=pid,
            requested_by=client,
            settings_version=version,
            seed=SEED,
            params=params,
            candidate_snapshot=snapshot,
        )
        db.add(run)
        await db.flush()
        run_id = run.id
        await db.commit()
    await formation_runner.execute_run(run_id)
    await _as(client, "CLIENT", lambda ctx: formation_svc.confirm(ctx, run_id))
    async with open_session(DbContext.system(), job=True) as db:
        invitations = (
            await db.execute(
                select(Invitation.id, TeamMember.developer_id, TeamMember.id)
                .join(TeamMember, TeamMember.id == Invitation.team_member_id)
                .join(Team, Team.id == TeamMember.team_id)
                .where(Team.project_id == pid)
            )
        ).all()
        agreement = await db.scalar(
            select(ProjectAgreement.version).where(
                ProjectAgreement.project_id == pid, agreements_svc.CURRENT
            )
        )
    if {d for _i, d, _m in invitations} != set(members):
        raise SystemExit("seed_load: formation didn't pick the seeded team")
    for inv_id, dev_id, _m in invitations:
        await _as(dev_id, "DEVELOPER", _accepting(inv_id, agreement))
    lead_dev = members[0]
    lead_member = next(m for _i, d, m in invitations if d == lead_dev)
    async with open_session(DbContext.system(), job=True) as db:
        version_now = await db.scalar(select(Project.version).where(Project.id == pid))
    await _as(
        client,
        "CLIENT",
        lambda ctx: team_svc.choose_lead(
            ctx, pid, ChooseLeadIn(member_id=lead_member), version_now
        ),
    )
    async with open_session(DbContext.system(), job=True) as db:
        version_now = await db.scalar(select(Project.version).where(Project.id == pid))
        row = await db.get(Project, pid)
        if row is None:
            raise SystemExit("seed_load: a running project vanished")
        quote = await escrow_svc.start_quote(db, row)
    total = quote.total_with_pool
    await _as(client, "CLIENT", lambda ctx: wallet_svc.deposit(ctx, total, str(uuid.uuid4())))
    await _as(
        client,
        "CLIENT",
        lambda ctx: team_svc.start_project(
            ctx,
            pid,
            version_now,
            StartIn(expected_total_paisa=total, bonus_pool=True),
            str(uuid.uuid4()),
        ),
    )
    tasks: dict[str, list[str]] = {str(d): [] for d in members}
    for dev in members:
        for k in range(TASKS_PER_MEMBER):
            detail = await _as(lead_dev, "DEVELOPER", _creating_task(milestones[0], k, dev))
            tasks[str(dev)].append(str(detail.id))
    return {
        "project_id": str(pid),
        "client": str(client),
        "members": [str(m) for m in members],
        "tasks": tasks,
    }


# --------------------------------------------------------------------------- seed


async def seed(profile_name: str) -> Manifest:
    started = time.monotonic()
    prof = PROFILES[profile_name]
    rng = random.Random(SEED)  # noqa: S311 - a fixed seed for repeatable load data, not a secret
    await refuse_unless_load_database()
    async with open_session(DbContext.system(), job=True) as db:
        if await db.scalar(
            select(func.count()).select_from(User).where(User.email.like("%@load.devsync.local"))
        ):
            raise SystemExit("seed_load: refused: the load data exists already (fresh stack?)")
    skills = await _skills()
    skill_ids = [s for s, _n in skills]
    pw_hash = hash_password(secrets.token_urlsafe(32))  # nobody signs in with it (D459)
    manifest = Manifest(
        profile=profile_name,
        created_at=datetime.now(UTC).isoformat(),
        skills=[n for _s, n in skills],
    )

    teams = prof.mixed_teams + prof.soak_teams
    team_devs = await _make_users("DEVELOPER", "team", teams * SLOT_SKILLS, pw_hash, skill_ids)
    team_clients = await _make_users("CLIENT", "owner", teams, pw_hash, skill_ids)
    form_clients = await _make_users("CLIENT", "former", prof.formation_clients, pw_hash, skill_ids)
    open_owners = await _make_users("CLIENT", "lister", prof.open_owners, pw_hash, skill_ids)
    background = await _make_users(
        "DEVELOPER", "bidder", prof.background_bidders, pw_hash, skill_ids
    )
    soak_bidders = await _make_users("DEVELOPER", "soakbid", prof.soak_bidders, pw_hash, skill_ids)
    spike_devs = await _make_users("DEVELOPER", "spike", prof.spike_devs, pw_hash, skill_ids)
    spike_clients = await _make_users("CLIENT", "spikec", prof.spike_clients, pw_hash, skill_ids)
    limit_users = await _make_users("DEVELOPER", "limits", prof.limits_users, pw_hash, skill_ids)
    limit_client = await _make_users("CLIENT", "limitc", 1, pw_hash, skill_ids)
    print(f"seed_load: users done ({time.monotonic() - started:.0f} s)", flush=True)

    far = datetime.now(UTC) + timedelta(days=14)
    # Projects open for bids (D460: enough of them that 15 distinct bids per developer fit).
    open_rows: list[tuple[uuid.UUID, list[uuid.UUID]]] = []
    for n in range(prof.open_projects):
        pid, slots, _m = await _new_project(
            open_owners[n % len(open_owners)], f"Open project {n:03d}", skill_ids, deadline=far
        )
        open_rows.append((pid, slots))
    manifest.open_projects = [{"id": str(p), "slots": [str(s) for s in sl]} for p, sl in open_rows]
    bids: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []
    for dev in background:
        for pid, slots in rng.sample(open_rows, min(prof.bids_each, len(open_rows))):
            bids.append((pid, dev, rng.choice(slots)))
    await _add_bids(bids)
    print(
        f"seed_load: {len(open_rows)} open projects, {len(bids)} bids "
        f"({time.monotonic() - started:.0f} s)",
        flush=True,
    )

    # Projects ready to form: 3 eligible bids per slot from the background bidders.
    ready: list[dict[str, Any]] = []
    ready_ids: list[uuid.UUID] = []
    ready_bids: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []
    for c, client in enumerate(form_clients):
        for k in range(prof.formation_per_client):
            pid, slots, _m = await _new_project(
                client, f"Ready to form {c:02d}-{k}", skill_ids, deadline=far
            )
            picked = rng.sample(background, min(len(background), 3 * SLOT_SKILLS))
            for i, dev in enumerate(picked):
                ready_bids.append((pid, dev, slots[i % SLOT_SKILLS]))
            ready.append({"client": str(client), "project_id": str(pid)})
            ready_ids.append(pid)
    await _add_bids(ready_bids)

    # Running projects: the team bids, bidding closes, the real formation path forms and starts it.
    running: list[tuple[uuid.UUID, uuid.UUID, list[uuid.UUID], list[uuid.UUID]]] = []
    team_bids: list[tuple[uuid.UUID, uuid.UUID, uuid.UUID]] = []
    for t in range(teams):
        members = team_devs[t * SLOT_SKILLS : (t + 1) * SLOT_SKILLS]
        pid, slots, milestones = await _new_project(
            team_clients[t], f"Running project {t:03d}", skill_ids, deadline=far
        )
        team_bids.extend((pid, dev, slots[i]) for i, dev in enumerate(members))
        running.append((pid, team_clients[t], members, milestones))
    await _add_bids(team_bids)
    await _close_bidding([r[0] for r in running] + ready_ids)
    print(f"seed_load: bidding closed ({time.monotonic() - started:.0f} s)", flush=True)
    team_data = []
    for n, (pid, client, members, milestones) in enumerate(running):
        team_data.append(await _form_and_start(pid, client, members, milestones))
        if (n + 1) % 10 == 0:
            print(
                f"seed_load: {n + 1} teams started ({time.monotonic() - started:.0f} s)", flush=True
            )

    def devs(ids: Sequence[uuid.UUID], **extra: Any) -> list[dict[str, Any]]:
        return [{"user_id": str(u), "role": "DEVELOPER", **extra} for u in ids]

    def clients(ids: Sequence[uuid.UUID], **extra: Any) -> list[dict[str, Any]]:
        return [{"user_id": str(u), "role": "CLIENT", **extra} for u in ids]

    def team_accounts(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in rows:
            out += clients([uuid.UUID(row["client"])], project_id=row["project_id"])
            for m in row["members"]:
                out += devs([uuid.UUID(m)], project_id=row["project_id"], tasks=row["tasks"][m])
        return out

    mixed_rows, soak_rows = team_data[: prof.mixed_teams], team_data[prof.mixed_teams :]
    manifest.accounts = {
        "mixed": team_accounts(mixed_rows),
        "formation": [
            {"user_id": r["client"], "role": "CLIENT", "project_id": r["project_id"]} for r in ready
        ],
        "soak": team_accounts(soak_rows),
        "soak_bidders": devs(soak_bidders),
        "spike": devs(spike_devs) + clients(spike_clients),
        "limits": devs(limit_users),
        "limits_client": clients(limit_client),
    }
    manifest.seed_seconds = round(time.monotonic() - started, 1)
    return manifest


# --------------------------------------------------------------------------- sessions

SCENARIO_GROUPS = {
    "mixed": ("mixed", "formation"),
    "spike": ("spike",),
    "soak": ("soak", "soak_bidders"),
    "limits": ("limits", "limits_client"),
    "chaos": ("mixed",),
}


async def sessions(manifest: dict[str, Any], scenario: str) -> dict[str, Any]:
    """New server-side sessions for the scenario's accounts (D475); token and CSRF token."""
    await refuse_unless_load_database()
    settings = get_settings()
    store = SessionStore(get_redis(), SessionPolicy(settings))
    out: dict[str, Any] = {"scenario": scenario, "created_at": datetime.now(UTC).isoformat()}
    for group in SCENARIO_GROUPS[scenario]:
        accounts = []
        for acc in manifest["accounts"][group]:
            uid = uuid.UUID(acc["user_id"])
            async with open_session(DbContext(user_id=uid, role=acc["role"])) as db:
                token, data = await store.create(
                    db,
                    user_id=uid,
                    role=acc["role"],
                    status="ACTIVE",
                    now=get_clock().now(),
                    ip=None,
                    user_agent=f"k6 load ({scenario})",
                )
                await db.commit()
            accounts.append({**acc, "session": token, "csrf": issue_token(data.csrf_secret)})
        out[group] = accounts
    out["open_projects"] = manifest["open_projects"]
    return out


# --------------------------------------------------------------------------- counts


async def counts(since: datetime) -> dict[str, int]:
    """Rows the run wrote, to compare with k6's success counters."""
    await refuse_unless_load_database()
    async with open_session(DbContext.system(), job=True) as db:
        bids = await db.scalar(select(func.count()).select_from(Bid).where(Bid.created_at >= since))
        comments = await db.scalar(
            select(func.count()).select_from(Comment).where(Comment.created_at >= since)
        )
        moves = await db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "task.move", AuditLog.at >= since)
        )
        runs = await db.scalar(
            select(func.count()).select_from(FormationRun).where(FormationRun.created_at >= since)
        )
    return {
        "bids": bids or 0,
        "comments": comments or 0,
        "task_moves": moves or 0,
        "formation_runs": runs or 0,
    }


# --------------------------------------------------------------------------- check


def load_ledger_problems(totals: ledger_check.Totals) -> list[str]:
    """`ledger_check`'s problems for the load data (D489).

    The load data funds escrows and pays nothing, so Phase 10's "a milestone was paid" rule is
    replaced by "funded milestones exist" (the reconciliation then still checks every one); every
    other problem stays.
    """
    problems = [p for p in totals.problems if p != ledger_check.NOTHING_PAID]
    if totals.milestones == 0:
        problems.append("no funded milestone: the check would prove nothing")
    return problems


async def check() -> dict[str, Any]:
    """After a run: the ledger reconciles, the audit chain holds, one team per project."""
    await refuse_unless_load_database()
    totals = await ledger_check.check()
    problems = load_ledger_problems(totals)
    async with open_session(DbContext.system(), job=True) as db:
        broken = await verify_chain(db)
        if broken is not None:
            problems.append(f"the audit chain breaks at entry {broken}")
        per_project = (
            select(Team.project_id).group_by(Team.project_id).having(func.count() > 1).subquery()
        )
        doubled = await db.scalar(select(func.count()).select_from(per_project))
        if doubled:
            problems.append(f"{doubled} projects have more than one team")
        teams = await db.scalar(select(func.count()).select_from(Team))
    return {
        "funded_milestones": totals.milestones,
        "ledger_verify": totals.verify,
        "teams": teams or 0,
        "problems": problems,
        "ok": not problems,
    }


# --------------------------------------------------------------------------- chaos helpers

MAILPIT_API = "http://mailpit:8025/api/v1"


async def chaos_formation_start(manifest: dict[str, Any], index: int) -> dict[str, Any]:
    """Queue a formation run as the index-th ready project's client (a real RQ job)."""
    await refuse_unless_load_database()
    acc = manifest["accounts"]["formation"][index]
    accepted = await _as(
        uuid.UUID(acc["user_id"]),
        "CLIENT",
        lambda ctx: formation_svc.start_run(
            ctx, uuid.UUID(acc["project_id"]), FormationRunCreate(preset="balanced")
        ),
    )
    return {"run_id": str(accepted.run_id), "project_id": acc["project_id"]}


async def chaos_formation_state(run_id: uuid.UUID) -> dict[str, Any]:
    await refuse_unless_load_database()
    async with open_session(DbContext.system(), job=True) as db:
        run = await db.get(FormationRun, run_id)
        if run is None:
            return {"status": None}
        teams = await db.scalar(
            select(func.count()).select_from(Team).where(Team.project_id == run.project_id)
        )
        return {"status": run.status.value, "error": run.error_code, "teams": teams or 0}


async def _due_milestones(db: Any) -> list[uuid.UUID]:
    rows = await db.execute(
        select(MilestoneSubmission.milestone_id).where(
            MilestoneSubmission.auto_approve_at.is_not(None),
            MilestoneSubmission.auto_approve_at <= get_clock().now(),
        )
    )
    return [r[0] for r in rows.all()]


def _submitting(milestone_id: uuid.UUID) -> Callable[[Ctx], Awaitable[Any]]:
    async def run(ctx: Ctx) -> Any:
        body = SubmitIn(description="Chaos test delivery: the first milestone.")
        return await submissions_svc.submit(ctx, milestone_id, body)

    return run


async def chaos_money_prepare(manifest: dict[str, Any], n: int) -> dict[str, Any]:
    """The leads of n running projects submit their first milestone, then each submission is made
    due for automatic approval (the only change a client would otherwise wait days for)."""
    await refuse_unless_load_database()
    projects = [a["project_id"] for a in manifest["accounts"]["mixed"] if a["role"] == "CLIENT"]
    submitted: list[str] = []
    for pid in projects[:n]:
        async with open_session(DbContext.system(), job=True) as db:
            lead = await db.scalar(
                select(TeamMember.developer_id)
                .join(Team, Team.id == TeamMember.team_id)
                .where(Team.project_id == uuid.UUID(pid), TeamMember.is_lead.is_(True))
            )
            first = await db.scalar(
                select(Milestone.id)
                .where(Milestone.project_id == uuid.UUID(pid))
                .order_by(Milestone.position)
                .limit(1)
            )
        if lead is None or first is None:
            continue
        await _as(lead, "DEVELOPER", _submitting(first))
        submitted.append(str(first))
    async with open_session(DbContext.system(), job=True) as db:
        await db.execute(
            update(MilestoneSubmission)
            .where(MilestoneSubmission.milestone_id.in_([uuid.UUID(m) for m in submitted]))
            .where(MilestoneSubmission.auto_approve_at.is_not(None))
            .values(auto_approve_at=get_clock().now() - timedelta(minutes=1))
        )
        await db.commit()
    return {"milestones": submitted}


async def chaos_money_state(milestones: Sequence[str]) -> dict[str, Any]:
    """RELEASE transactions per milestone, the milestones' status and the last expiry runs (so a
    failure explains itself: which run failed, and why)."""
    await refuse_unless_load_database()
    ids = [uuid.UUID(m) for m in milestones]
    async with open_session(DbContext.system(), job=True) as db:
        rows = await db.execute(
            select(LedgerTransaction.reference_id, func.count())
            .where(LedgerTransaction.kind == "RELEASE", LedgerTransaction.reference_id.in_(ids))
            .group_by(LedgerTransaction.reference_id)
        )
        releases = {str(r[0]): int(r[1]) for r in rows.all()}
        statuses = await db.execute(
            select(Milestone.id, Milestone.status).where(Milestone.id.in_(ids))
        )
        status = {str(r[0]): r[1].value for r in statuses.all()}
        runs = await db.execute(
            select(Job.status, Job.error_code, Job.started_at, Job.finished_at)
            .where(Job.type == "lifecycle.expire")
            .order_by(Job.created_at.desc())
            .limit(5)
        )
        expiry_runs = [
            {
                "status": r[0].value,
                "error": r[1],
                "started": r[2].isoformat() if r[2] else None,
                "finished": r[3].isoformat() if r[3] else None,
            }
            for r in runs.all()
        ]
    return {"releases": releases, "status": status, "expiry_runs": expiry_runs}


async def chaos_email_burst(tag: str, n: int) -> dict[str, Any]:
    await refuse_unless_load_database()
    async with open_session(DbContext.system(), job=True) as db:
        await db.execute(
            insert(EmailOutbox).values(
                [
                    {
                        "to_email": f"chaos-{tag}-{i}@example.com",
                        "template": "verify_email",
                        "payload": {
                            "name": "Chaos",
                            "link": "https://localhost:8443/verify-email?token=x",
                        },
                    }
                    for i in range(n)
                ]
            )
        )
        await db.commit()
    return {"queued": n}


def _mailpit_count(tag: str) -> int | None:
    query = urllib.parse.urlencode({"query": f"to:chaos-{tag}-", "limit": "1"})
    try:
        with urllib.request.urlopen(f"{MAILPIT_API}/search?{query}", timeout=5) as r:  # noqa: S310 - fixed internal URL
            return int(json.loads(r.read())["messages_count"])
    except (OSError, ValueError, KeyError):
        return None


async def chaos_email_state(tag: str) -> dict[str, Any]:
    await refuse_unless_load_database()
    async with open_session(DbContext.system(), job=True) as db:
        rows = await db.execute(
            select(EmailOutbox.status, func.count())
            .where(EmailOutbox.to_email.like(f"chaos-{tag}-%"))
            .group_by(EmailOutbox.status)
        )
        by_status = {OutboxStatus(r[0]).value: int(r[1]) for r in rows.all()}
        pending = await db.scalar(
            select(func.count())
            .select_from(EmailOutbox)
            .where(EmailOutbox.status == OutboxStatus.PENDING)
        )
    return {"outbox": by_status, "pending_all": pending or 0, "mailpit": _mailpit_count(tag)}


def chaos_enqueue(name: str) -> dict[str, Any]:
    """Run a scheduled job now instead of waiting for the scheduler (its own enqueue function)."""
    from app.jobs import scheduler  # noqa: PLC0415 - only this action needs the queue

    enqueue = {
        "email.send": scheduler.enqueue_email_send,
        "lifecycle.expire": scheduler.enqueue_lifecycle_expire,
    }.get(name)
    if enqueue is None:
        raise SystemExit(f"seed_load: no such scheduled job {name!r}")
    enqueue()
    return {"enqueued": name}


async def chaos(args: argparse.Namespace) -> dict[str, Any]:
    manifest = json.loads(args.manifest.read_text(encoding="utf-8")) if args.manifest else {}
    actions: dict[str, Callable[[], Awaitable[dict[str, Any]]]] = {
        "formation-start": lambda: chaos_formation_start(manifest, args.n),
        "formation-state": lambda: chaos_formation_state(uuid.UUID(args.ref)),
        "money-prepare": lambda: chaos_money_prepare(manifest, args.n),
        "money-state": lambda: chaos_money_state(args.ref.split(",")),
        "email-burst": lambda: chaos_email_burst(args.ref, args.n),
        "email-state": lambda: chaos_email_state(args.ref),
    }
    if args.action in actions:
        return await actions[args.action]()
    await refuse_unless_load_database()
    return chaos_enqueue(args.ref)


CHAOS_ACTIONS = (
    "formation-start", "formation-state", "money-prepare", "money-state",
    "email-burst", "email-state", "enqueue",
)  # fmt: skip


# --------------------------------------------------------------------------- main


def _write_private(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(payload, fh)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="DevSync load data (load stack only)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_seed = sub.add_parser("seed")
    p_seed.add_argument("--profile", choices=sorted(PROFILES), default="full")
    p_seed.add_argument("--out", type=Path, required=True)
    p_sess = sub.add_parser("sessions")
    p_sess.add_argument("--scenario", choices=sorted(SCENARIO_GROUPS), required=True)
    p_sess.add_argument("--manifest", type=Path, required=True)
    p_sess.add_argument("--out", type=Path, required=True)
    p_count = sub.add_parser("counts")
    p_count.add_argument("--since", type=datetime.fromisoformat, required=True)
    sub.add_parser("check")
    p_chaos = sub.add_parser("chaos")
    p_chaos.add_argument("action", choices=CHAOS_ACTIONS)
    p_chaos.add_argument("--manifest", type=Path)
    p_chaos.add_argument("--n", type=int, default=0)
    p_chaos.add_argument("--ref", default="")
    args = parser.parse_args(argv)

    if args.cmd == "seed":
        manifest = asyncio.run(seed(args.profile))
        _write_private(args.out, asdict(manifest))
        n = sum(len(v) for v in manifest.accounts.values())
        print(
            f"seed_load: done in {manifest.seed_seconds} s ({args.profile}, {n} scenario accounts)"
        )
    elif args.cmd == "sessions":
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        payload = asyncio.run(sessions(manifest, args.scenario))
        _write_private(args.out, payload)
        n = sum(len(v) for k, v in payload.items() if isinstance(v, list) and k != "open_projects")
        print(f"seed_load: {n} sessions for {args.scenario}")  # never the tokens
    elif args.cmd == "counts":
        print(json.dumps(asyncio.run(counts(args.since))))
    elif args.cmd == "chaos":
        print(json.dumps(asyncio.run(chaos(args))))
    else:
        result = asyncio.run(check())
        print(json.dumps(result))
        return 0 if result["ok"] else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
