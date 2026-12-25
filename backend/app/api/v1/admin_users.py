"""Users for admins (spec §10.2 Admin, §13.5 screen 44; D136, D270, D275, D294). Everyone but a
TOTP-verified admin gets 404 (§14.17). Suspend, restore and creating an admin need a step-up;
verifying a certificate or an external review doesn't. An admin can't suspend or restore
themselves, and the last active admin can't be suspended (403)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query

from app.api.deps import acting, only_query, rate_limit
from app.schemas.admin_users import (
    AccountActionIn,
    AccountActionOut,
    AdminUserDetail,
    AdminUserList,
    CreateAdminIn,
    CreateAdminOut,
    UserRoleName,
    UserStatusName,
    VerificationItem,
    VerificationList,
    VerifyIn,
)
from app.schemas.common import error_responses
from app.schemas.sanctions import SuspensionIn
from app.services import admin_users as svc
from app.services.context import Ctx

router = APIRouter(prefix="/admin", tags=["admin"])
Reader = Annotated[Ctx, Depends(acting("admin.user.read"))]
Suspender = Annotated[Ctx, Depends(acting("admin.user.suspend"))]
Restorer = Annotated[Ctx, Depends(acting("admin.user.restore"))]
Verifier = Annotated[Ctx, Depends(acting("admin.user.verify"))]
Creator = Annotated[Ctx, Depends(acting("admin.admin.create"))]

_U = "5a3d6c8e-1f7b-4c9d-8e0f-3a4b5c6d7e8f"
_V = "4b2d6f8a-0c1e-4a3b-9d5f-7e9a1b3c5d7f"
EX_USER = {
    "id": _U, "display_name": "Arif Hossain", "email": "arif@example.com",
    "phone": "+8801711000000", "role": "DEVELOPER", "status": "ACTIVE",
    "created_at": "2026-10-01T06:00:00Z", "last_seen_at": "2026-12-05T06:00:00Z",
}  # fmt: skip
EX_DETAIL = {
    "user": EX_USER,
    "reputation": {"performance": "0.82", "competency": "0.76", "teamwork": "0.88",
                   "is_newcomer": False},
    "projects": [{"id": "0f8e7d6c-5b4a-4392-8170-6f5e4d3c2b1a", "title": "Inventory dashboard",
                  "status": "IN_PROGRESS", "as_role": "MEMBER", "member_status": "ACTIVE"}],
    "sessions": [{"id": "1a2b3c4d-5e6f-4a7b-8c9d-0e1f2a3b4c5d", "device": "Chrome on Windows",
                  "ip": "203.0.113.7", "created_at": "2026-12-05T05:00:00Z",
                  "last_seen_at": "2026-12-05T06:00:00Z"}],
    "audit": [{"seq": 4211, "at": "2026-12-05T05:00:00Z", "action": "auth.login",
               "actor_role": "DEVELOPER", "by_this_user": True}],
    "can_suspend": True, "can_restore": False, "cannot_reason": None,
}  # fmt: skip
EX_ACTION = {"user_id": _U, "status": "SUSPENDED", "sessions_revoked": 2}
EX_REASON = {"reason": "Repeated abusive messages to teammates after two warnings."}
EX_SUSPENSION = {
    "days": 14, "policy_sections": ["10.4"],
    "reason": "Repeated abusive messages to teammates after two warnings from an admin.",
    "factors": {
        "severity": "Insults aimed at two people", "intent": "Deliberate, after two warnings",
        "harm": "One teammate stopped taking part", "repeat": "The third time in two months",
        "cooperation": "Did not answer the admin's questions", "remediation": "None so far",
    },
}  # fmt: skip
EX_VERIFICATION = {
    "id": _V, "kind": "CERTIFICATE", "developer_id": _U, "developer_name": "Arif Hossain",
    "title": "AWS Certified Developer", "detail": "Amazon Web Services",
    "file_id": "2c4e6a8b-0d1f-4a3c-8e5b-7d9f1a3c5e7b", "status": "PENDING", "reason": None,
    "created_at": "2026-12-03T06:00:00Z",
}  # fmt: skip


def _ok(example: object, *errors: int, code: int = 200) -> dict[int | str, dict[str, object]]:
    return {
        code: {"content": {"application/json": {"example": example}}},
        **error_responses(*errors),
    }


def _body(example: object) -> dict[str, object]:
    return {"requestBody": {"content": {"application/json": {"example": example}}}}


@router.get(
    "/users",
    summary="Search users",
    response_model=AdminUserList,
    responses=_ok(
        {"items": [EX_USER], "total": 1, "next_cursor": None}, 400, 401, 403, 404, 422, 429
    ),
    dependencies=[
        Depends(rate_limit("admin")),
        Depends(only_query("q", "role", "status", "cursor")),
    ],
)
async def list_users(
    ctx: Reader,
    q: Annotated[
        str | None,
        Query(max_length=100, description="Name, email or phone", pattern=r"^[^\x00-\x1f\x7f]*$"),
    ] = None,
    role: Annotated[UserRoleName | None, Query()] = None,
    status: Annotated[UserStatusName | None, Query()] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> AdminUserList:
    """Newest first, 25 a page."""
    return await svc.list_users(ctx, q=q, role=role, status=status, cursor=cursor)


@router.get(
    "/users/{user_id}",
    summary="A user",
    response_model=AdminUserDetail,
    responses=_ok(EX_DETAIL, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin"))],
)
async def get_user(user_id: uuid.UUID, ctx: Reader) -> AdminUserDetail:
    """Profile, reputation summary, projects, live sessions (device, address, last seen) and the
    audit trail of and about them."""
    return await svc.user_detail(ctx, user_id)


@router.post(
    "/users/{user_id}/suspend",
    summary="Suspend a user",
    response_model=AccountActionOut,
    responses=_ok(EX_ACTION, 401, 403, 404, 409, 422, 429),
    openapi_extra=_body(EX_SUSPENSION),
    dependencies=[Depends(rate_limit("admin"))],
)
async def suspend_user(user_id: uuid.UUID, body: SuspensionIn, ctx: Suspender) -> AccountActionOut:
    """Step-up required. A suspension of 1 to 90 days with its reason, policy sections and the six
    factors: every session ends at once, and the person is told why and how to appeal. Never
    yourself, the last active admin or the last senior admin (403)."""
    return await svc.suspend(ctx, user_id, body)


@router.post(
    "/users/{user_id}/restore",
    summary="Restore a suspended user",
    response_model=AccountActionOut,
    responses=_ok(
        {**EX_ACTION, "status": "ACTIVE", "sessions_revoked": 0}, 401, 403, 404, 409, 422, 429
    ),
    openapi_extra=_body(EX_REASON),
    dependencies=[Depends(rate_limit("admin"))],
)
async def restore_user(
    user_id: uuid.UUID, body: AccountActionIn, ctx: Restorer
) -> AccountActionOut:
    """Step-up required; reason 20–500. Lifts the suspension or the ban (a ban: senior admins only,
    and never a final one). The person is told; nothing else is undone automatically."""
    return await svc.restore(ctx, user_id, body.reason)


@router.post(
    "/admins",
    summary="Invite an admin",
    status_code=202,
    response_model=CreateAdminOut,
    responses=_ok({"message": svc.CREATE_ADMIN_ANSWER}, 401, 403, 404, 422, 429, code=202),
    openapi_extra=_body({"email": "tahmid@example.com", "display_name": "Tahmid Rahman"}),
    dependencies=[Depends(rate_limit("admin"))],
)
async def create_admin(body: CreateAdminIn, ctx: Creator) -> CreateAdminOut:
    """Step-up required. A set-password link goes to the address; two-step sign-in is set up at
    the first sign-in. An address already registered gets the same answer."""
    return await svc.create_admin(ctx, str(body.email), body.display_name)


@router.get(
    "/verifications",
    summary="Certificates and external reviews to verify",
    response_model=VerificationList,
    responses=_ok({"items": [EX_VERIFICATION], "pending": 1}, 400, 401, 403, 404, 422, 429),
    dependencies=[Depends(rate_limit("admin")), Depends(only_query("kind"))],
)
async def list_verifications(
    ctx: Reader,
    kind: Annotated[Literal["CERTIFICATE", "EXTERNAL_REVIEW"] | None, Query()] = None,
) -> VerificationList:
    """Pending first, then the latest decided ones."""
    return await svc.verifications(ctx, kind)


def _decide(kind: str, verify: bool, path: str, summary: str) -> None:
    @router.post(
        path,
        summary=summary,
        response_model=VerificationItem,
        responses=_ok(
            {**EX_VERIFICATION, "status": "VERIFIED" if verify else "REJECTED"},
            401,
            403,
            404,
            409,
            422,
            429,
        ),
        openapi_extra=_body(EX_REASON if not verify else {"reason": None}),
        dependencies=[Depends(rate_limit("admin"))],
        name=f"{kind.lower()}_{'verify' if verify else 'reject'}",
        description="The developer is told in-app; a reason is optional."
        if verify
        else "The developer is told in-app. A reason (20–500) is required to reject.",
    )
    async def decide(item_id: uuid.UUID, body: VerifyIn, ctx: Verifier) -> VerificationItem:
        return await svc.decide_verification(ctx, kind, item_id, verify=verify, reason=body.reason)


_decide("CERTIFICATE", True, "/certificates/{item_id}/verify", "Verify a certificate")
_decide("CERTIFICATE", False, "/certificates/{item_id}/reject", "Reject a certificate")
_decide("EXTERNAL_REVIEW", True, "/external-reviews/{item_id}/verify", "Verify an external review")
_decide("EXTERNAL_REVIEW", False, "/external-reviews/{item_id}/reject", "Reject an external review")
