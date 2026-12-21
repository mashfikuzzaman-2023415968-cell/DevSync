"""Test-only helpers (spec §16.2): mounted **only** when DEVSYNC_ENV=test.

`create_app` refuses to include this router in any other environment, and the
production configuration check runs before routers are added. It lets E2E tests
create users in a given state and read codes/links that real users would get by
SMS or email.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

import pyotp
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, EmailStr, Field, StrictInt
from redis.asyncio import Redis

from app.api.deps import acting, app_settings, loop_redis, redis_client
from app.core.clock import get_clock, utc_bound
from app.core.config import Settings
from app.core.errors import DomainError, ErrorCode
from app.core.review_types import FlagRule
from app.db.context import DbContext
from app.db.session import open_session
from app.schemas.common import StrictRequest
from app.schemas.money import DisputeOut
from app.services import (
    checkins,
    client_trust,
    dispute_decisions,
    dispute_stages,
    github_sync,
    integrity,
    monitoring,
    platform_settings,
    reputation_update,
    sanctions,
)
from app.services.context import Ctx
from app.services.testing import coding_jobs, old_disputes, role_attempts, seed

router = APIRouter(prefix="/__test__", tags=["test-only"], include_in_schema=False)


class SeedUserRequest(StrictRequest):
    """User to create."""

    role: Literal["CLIENT", "DEVELOPER", "ADMIN"]
    email: EmailStr
    phone: str | None = Field(default=None, max_length=16)
    password: str = Field(min_length=10, max_length=128)
    display_name: str = Field(default="Test User", max_length=80)
    verified: bool = True
    with_totp: bool = True
    accept_policies: bool = True
    senior: bool = False


class SeedUserResponse(BaseModel):
    """Created user and, for admins, the TOTP secret and recovery codes."""

    user_id: str
    phone: str | None = None
    totp_secret: str | None = None
    recovery_codes: list[str] = []


@router.post("/seed/user", response_model=SeedUserResponse)
async def seed_user(
    body: SeedUserRequest, settings: Annotated[Settings, Depends(app_settings)]
) -> SeedUserResponse:
    """Create a user in the requested state."""
    result = await seed.create_user(
        settings,
        role=body.role,
        email=str(body.email),
        phone=body.phone,
        password=body.password,
        display_name=body.display_name,
        verified=body.verified,
        with_totp=body.with_totp,
        swap_taken_phone=True,
        accept_policies=body.accept_policies,
        senior=body.senior,
    )
    return SeedUserResponse(**result)


@router.get("/sms")
async def last_sms(phone: Annotated[str, Query(max_length=16)]) -> dict[str, str | None]:
    """Last text message sent to a phone (the `noop` SMS provider keeps it for tests)."""
    raw = await redis_client().get(f"test:sms:{phone}")
    return {"message": raw.decode() if isinstance(raw, bytes) else raw}


@router.get("/email-link")
async def last_email_link(
    to: Annotated[str, Query(max_length=254)],
    template: Annotated[str, Query(max_length=40)],
) -> dict[str, str | None]:
    """Latest link emailed to `to` with `template` (read from the outbox)."""
    return {"link": await seed.latest_email_link(to, template)}


@router.get("/totp")
async def totp_now(
    secret: Annotated[str, Query(max_length=64)],
    offset: Annotated[int, Query(ge=-1, le=1)] = 0,
) -> dict[str, str]:
    """A TOTP code for a seeded admin secret: now, or the step before or after (`offset`).
    A code is single use (§14.4), so after a sign-in at step s one step-up takes step s+1's code
    (D288); the server accepts the steps before, at and after now."""
    totp = pyotp.TOTP(secret)
    return {"code": totp.at(get_clock().now(), counter_offset=offset)}


class StepUpExpireIn(StrictRequest):
    user_id: uuid.UUID


@router.post("/step-up/expire", status_code=204)
async def expire_step_up(
    body: StepUpExpireIn,
    redis: Annotated[Redis, Depends(redis_client)],
    settings: Annotated[Settings, Depends(app_settings)],
) -> Response:
    """End a user's step-up window now (E2E: the step-up dialog appears again, D288), without
    waiting 10 minutes."""
    from app.core.sessions import SessionPolicy, SessionStore  # noqa: PLC0415
    from app.db.context import DbContext  # noqa: PLC0415
    from app.db.session import open_session  # noqa: PLC0415

    async with open_session(DbContext.system(), job=True) as db:
        await SessionStore(redis, SessionPolicy(settings)).end_step_up(db, body.user_id)
        await db.commit()
    return Response(status_code=204)


@router.get("/ratelimits/reset", status_code=204)
async def reset_rate_limits(redis: Annotated[Redis, Depends(loop_redis)]) -> Response:
    """Clear rate-limit and failed-sign-in counters so independent E2E tests from one IP don't
    throttle each other (every browser shares the test runner's address).

    A GET so it works even while CSRF cookies are rate limited; test environment only."""
    for pattern in ("rl:*", "auth:delay:*", "auth:fail:*"):
        async for key in redis.scan_iter(pattern):
            await redis.delete(key)
    return Response(status_code=204)


class EvidenceRequest(StrictRequest):
    skill: str = Field(max_length=60)
    score: Decimal = Field(ge=0, le=1, decimal_places=3)


class ReputationRequest(StrictRequest):
    p: Decimal = Field(ge=0, le=1, decimal_places=3)
    c: Decimal = Field(ge=0, le=1, decimal_places=3)


class ReputationHistoryRequest(StrictRequest):
    projects: int = Field(ge=1, le=12)
    seed: int = Field(default=7, ge=0, le=1_000_000)


@router.post("/developers/{user_id}/reputation-history", status_code=204)
async def reputation_history(user_id: uuid.UUID, body: ReputationHistoryRequest) -> Response:
    """Give a developer simulated completed projects and compute their reputation (Phase 6
    E2E and API tests). Like every route here, it exists only when DEVSYNC_ENV=test."""
    await seed.seed_reputation_history(user_id, body.projects, body.seed)
    return Response(status_code=204)


@router.post("/projects/{project_id}/close-bidding", status_code=204)
async def close_bidding(project_id: uuid.UUID) -> Response:
    """Put a project's bidding deadline in the past (E2E: closed bidding)."""
    if not await seed.close_bidding(project_id):
        raise HTTPException(status_code=404)
    return Response(status_code=204)


@router.post("/projects/{project_id}/start-forming", status_code=204)
async def start_forming(project_id: uuid.UUID) -> Response:
    """Close bidding now and move the project to FORMING, as the deadline job would (E2E)."""
    if not await seed.start_forming(project_id):
        raise HTTPException(status_code=409)
    return Response(status_code=204)


class ExpiryRequest(StrictRequest):
    expires_at: datetime


@router.post("/repair-proposals/{proposal_id}/execute")
async def execute_repair(proposal_id: uuid.UUID) -> dict[str, str]:
    """Rank a queued team repair now (E2E: the test stack runs no worker, D133)."""
    return {"status": await seed.execute_repair(proposal_id)}


class AsOfRequest(StrictRequest):
    """Run a job as if it were this instant (D155); omitted means now. No stored time moves."""

    as_of: datetime | None = None


@router.post("/ledger/verify")
async def ledger_verify_now() -> dict[str, object]:
    """Run `ledger.verify` now and return its result (D195; the gate reads it after the E2E)."""
    from app.services import ledger_verify  # noqa: PLC0415

    result = await ledger_verify.verify(get_clock().now())
    return {"ok": result.ok, "counts": result.counts, "mismatches": result.mismatches}


@router.post("/lifecycle/expire")
async def lifecycle_expire(body: AsOfRequest | None = None) -> dict[str, int]:
    """Send unsent and expire overdue invitations, close reopened places, auto-approve due
    submissions, agree silent splits and close review windows, now or on `as_of` (D133, D186,
    D195, D224)."""
    return await seed.run_lifecycle_expire(body.as_of if body else None)


@router.post("/invitations/{invitation_id}/expiry", status_code=204)
async def invitation_expiry(invitation_id: uuid.UUID, body: ExpiryRequest) -> Response:
    """Move a sent invitation's expiry (E2E countdown and expiry states, D133)."""
    if not await seed.set_invitation_expiry(invitation_id, body.expires_at):
        raise HTTPException(status_code=404)
    return Response(status_code=204)


class JoinedRequest(StrictRequest):
    joined_at: datetime


@router.post("/projects/{project_id}/team-joined", status_code=204)
async def team_joined(project_id: uuid.UUID, body: JoinedRequest) -> Response:
    """Move when the active members joined (E2E: a weekday-independent check-ins screen, D222)."""
    if not await seed.set_team_joined(project_id, body.joined_at):
        raise HTTPException(status_code=404)
    return Response(status_code=204)


@router.post("/projects/{project_id}/agreement/accept-all", status_code=204)
async def agreement_accept_all(project_id: uuid.UUID) -> Response:
    """The client and every member accept the current agreement (E2E, §25.5.2)."""
    if not await seed.accept_agreement_for_all(project_id):
        raise HTTPException(status_code=404)
    return Response(status_code=204)


@router.post("/formation-runs/{run_id}/execute")
async def execute_formation_run(run_id: uuid.UUID) -> dict[str, str]:
    """Execute a queued team formation run now (E2E: the test stack runs no worker)."""
    return {"status": await seed.execute_formation_run(run_id)}


@router.post("/formation-runs/{run_id}/explanations")
async def formation_explanations(run_id: uuid.UUID) -> dict[str, int]:
    """Write a confirmed run's "why not selected" explanations now (E2E)."""
    return {"explanations": await seed.write_formation_explanations(run_id)}


@router.post("/developers/{user_id}/skill-evidence", status_code=204)
async def skill_evidence(user_id: uuid.UUID, body: EvidenceRequest) -> Response:
    """List a skill for a developer with a TEST evidence score (E2E: newcomer rule)."""
    if not await seed.add_skill_evidence(user_id, body.skill, body.score):
        raise HTTPException(status_code=404)
    return Response(status_code=204)


@router.post("/developers/{user_id}/reputation", status_code=204)
async def reputation(user_id: uuid.UUID, body: ReputationRequest) -> Response:
    """Give a developer an experienced reputation snapshot (E2E: relaxation, eligibility)."""
    await seed.set_reputation(user_id, body.p, body.c)
    return Response(status_code=204)


@router.get("/attempts/{attempt_id}/answer-key")
async def attempt_answer_key(attempt_id: uuid.UUID) -> dict[str, list[int]]:
    """Correct option per question, in attempt order (E2E: the Demo 1 newcomer passes a test).
    Like every route here it exists only when DEVSYNC_ENV=test (spec §16.2)."""
    key = await seed.answer_key(attempt_id)
    if key is None:
        raise HTTPException(status_code=404)
    return {"answers": key}


class RoleEvidenceRequest(StrictRequest):
    project_id: uuid.UUID
    slot_id: uuid.UUID
    outcome: Literal["pass", "fail", "ended"] = "pass"


class RoleEvidenceResponse(BaseModel):
    attempt_id: uuid.UUID
    evidence_id: uuid.UUID | None
    passed: bool | None


@router.post("/developers/{user_id}/role-evidence")
async def role_evidence(user_id: uuid.UUID, body: RoleEvidenceRequest) -> RoleEvidenceResponse:
    """A real role assessment attempt for the slot, passed, failed or ended by the two-leave rule
    (E2E: newcomers who bid without taking the assessment through the UI)."""
    plans: dict[str, dict[str, object]] = {
        "pass": {"plan": role_attempts.all_correct},
        "fail": {"plan": role_attempts.every_other},
        "ended": {"stop_after": 2, "leaves": 2},
    }
    try:
        taken = await role_attempts.take(
            user_id,
            body.project_id,
            body.slot_id,
            **plans[body.outcome],  # type: ignore[arg-type]
        )
    except LookupError as exc:
        raise HTTPException(status_code=404) from exc
    return RoleEvidenceResponse(
        attempt_id=taken.attempt_id, evidence_id=taken.evidence_id, passed=taken.passed
    )


@router.get("/assessment-attempts/{attempt_id}/answer-key")
async def role_answer_key(attempt_id: uuid.UUID) -> dict[str, list[dict[str, object]]]:
    """Each question's competency and correct option of a role attempt, in order (E2E: the
    walkthrough answers through the real UI). The demo stack has no such route; its presenter
    uses the operator-only `make demo-answer-key` instead (role assessment spec §14.1)."""
    key = await role_attempts.answer_key(attempt_id)
    if key is None:
        raise HTTPException(status_code=404)
    return {"answers": key}


@router.post("/projects/{project_id}/monitoring/evaluate")
async def monitoring_evaluate(project_id: uuid.UUID, body: AsOfRequest) -> dict[str, object]:
    """Evaluate one project's risks and forecast now (or on `as_of`), as the job would (D155)."""
    return await monitoring.evaluate_project(project_id, body.as_of or get_clock().now())


@router.post("/checkin-reminders")
async def checkin_reminders(body: AsOfRequest) -> dict[str, int]:
    """Run the Monday check-in reminders now (or on `as_of`), as the job would (D155)."""
    return await checkins.send_reminders(body.as_of or get_clock().now())


@router.post("/projects/{project_id}/reputation-update")
async def run_reputation_update(project_id: uuid.UUID, body: AsOfRequest) -> dict[str, object]:
    """Run `reputation.update_project` for one project now, as the job would (D239); 404 unless
    the project is COMPLETED. It writes only what the job writes."""
    result = await reputation_update.update_project(project_id, body.as_of or get_clock().now())
    if result is None:
        raise HTTPException(status_code=404)
    return {"developers": result.developers, "log_rows_added": result.log_rows_added,
            "changed": [str(d) for d in result.changed]}  # fmt: skip


@router.post("/integrity/scan")
async def run_integrity_scan(body: AsOfRequest) -> dict[str, int]:
    """Run `integrity.scan` now (or on `as_of`), as the job would (D239)."""
    return await integrity.scan(body.as_of or get_clock().now())


R1_USERS = 2


class FlagIn(StrictRequest):
    rule: Literal["R1", "R3"]
    user_ids: list[uuid.UUID] = Field(min_length=2, max_length=5)


@router.post("/integrity/flags", status_code=201)
async def raise_flag(body: FlagIn) -> dict[str, object]:
    """Raise an open flag on these users as the scan would (Phase 12's E2E, D272): R1 on a
    client and a developer, or R3 on a circle (each rates the next). Admins aren't told here (the
    scan's notice is tested with the scan); a second call returns the same open flag."""
    ids = list(dict.fromkeys(body.user_ids))
    if len(ids) != len(body.user_ids) or (body.rule == "R1" and len(ids) != R1_USERS):
        raise DomainError(
            "R1 names two different users; R3 two to five.",
            code=ErrorCode.VALIDATION_ERROR,
            fields={"user_ids": "Invalid"},
        )
    if body.rule == "R1":
        details: dict[str, object] = {"projects": [], "window_days": 365,
                                      "lowest_rating": "5", "other_clients": 0}  # fmt: skip
    else:
        edges = [[str(a), str(b)] for a, b in zip(ids, ids[1:] + ids[:1], strict=True)]
        details = {"size": len(ids), "edges": edges, "mean_rating": "4.9",
                   "lowest_inside_share": "0.9"}  # fmt: skip
    async with open_session(DbContext.system(), job=True) as db:
        fid, created = await integrity.upsert_flag(
            db, FlagRule(body.rule), "USER", ids, details, now=get_clock().now(),
            tell_admins=False,
        )  # fmt: skip
        await db.commit()
    return {"id": str(fid), "created": created}


class FinishIn(StrictRequest):
    rating: int = Field(5, ge=1, le=5)
    # At most this many milestones per call (Phase 12): each takes a few real service calls, so
    # a long project is finished over several requests within the route timeout.
    milestones: StrictInt | None = Field(None, ge=1, le=20)


@router.post("/projects/{project_id}/review-window")
async def finish_project(project_id: uuid.UUID, body: FinishIn) -> dict[str, str]:
    """Fund, submit and approve every milestone through the real services, so the project moves
    to REVIEW_WINDOW as Phase 10 does it (D239); 404 without a started project. With
    `milestones`, stops after that many and answers the status so far (call again to go on)."""
    status = await seed.finish_milestones(project_id, body.rating, limit=body.milestones)
    if status is None:
        raise HTTPException(status_code=404)
    return {"status": status}


@router.post("/client-trust/{user_id:uuid}/refresh", status_code=204)
async def refresh_client_trust(user_id: uuid.UUID, body: AsOfRequest) -> Response:
    """Recompute one client's record now, as `client_trust.refresh` does (no worker here)."""
    async with open_session(DbContext.system(), job=True) as db:
        _version, settings = await platform_settings.get_active(db)
        await client_trust.refresh(db, user_id, settings, body.as_of or get_clock().now())
        await db.commit()
    return Response(status_code=204)


@router.post("/disputes/old", status_code=201)
async def open_old_dispute(
    body: old_disputes.DisputeIn, ctx: Annotated[Ctx, Depends(acting("dispute.open"))]
) -> DisputeOut:
    """A case that keeps the process of before Phase 14 (D409), opened by the signed-in person."""
    return await old_disputes.open_dispute(ctx, body)


@router.post("/disputes/advance")
async def advance_disputes(body: AsOfRequest) -> dict[str, int]:
    """`disputes.advance` at a given time."""
    now = utc_bound(body.as_of) if body.as_of is not None else get_clock().now()
    return {**await dispute_stages.advance_due(now), **await dispute_decisions.finish_due(now)}


@router.post("/sanctions/expire")
async def expire_sanctions(body: AsOfRequest) -> dict[str, int]:
    """`sanctions.expire` at a given time."""
    now = utc_bound(body.as_of) if body.as_of is not None else get_clock().now()
    return await sanctions.expire_due(now)


class StageDeadlineIn(StrictRequest):
    deadline: datetime


@router.post("/disputes/{dispute_id:uuid}/stage-deadline", status_code=204)
async def set_stage_deadline(dispute_id: uuid.UUID, body: StageDeadlineIn) -> Response:
    """Move the end of one case's current stage, so a test needn't move every case's clock."""
    async with open_session(DbContext.system(), job=True) as db:
        d = await dispute_stages.load(db, dispute_id, lock=True)
        d.stage_deadline = utc_bound(body.deadline)
        if d.held_until is not None:
            d.held_until = d.stage_deadline
        await db.commit()
    return Response(status_code=204)


@router.post("/coding/judge-pending")
async def judge_pending() -> dict[str, list[str]]:
    """Run the waiting coding jobs (the test stack has no worker, D346)."""
    return await coding_jobs.run_pending()


@router.post("/github/sync/{project_id:uuid}")
async def run_github_sync(project_id: uuid.UUID) -> dict[str, str]:
    """Sync this project now, from the recorded answers (the test stack has no worker, D315)."""
    return {"status": await github_sync.sync_project(project_id, get_clock().now())}
