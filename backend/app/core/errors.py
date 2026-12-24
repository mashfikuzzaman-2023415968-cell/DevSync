"""Domain error codes, their HTTP mapping and the safe exception handlers (spec §10.1).

Responses never contain stack traces, SQL, other users' ids, or whether an
account exists. Unknown exceptions become a generic 500 with only a request id;
the full trace is logged server-side.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.routing import Match

from app.core.logging import get_logger, request_id_var

log = get_logger(__name__)


class ErrorCode(StrEnum):
    """Every domain error code the API can return (extended by later phases)."""

    BAD_REQUEST = "BAD_REQUEST"
    UNAUTHENTICATED = "UNAUTHENTICATED"
    SESSION_EXPIRED = "SESSION_EXPIRED"
    ACCOUNT_SUSPENDED = "ACCOUNT_SUSPENDED"
    ROLE_NOT_ALLOWED = "ROLE_NOT_ALLOWED"
    NOT_FOUND = "NOT_FOUND"
    METHOD_NOT_ALLOWED = "METHOD_NOT_ALLOWED"
    INVALID_STATE = "INVALID_STATE"
    VERSION_CONFLICT = "VERSION_CONFLICT"
    LIMIT_REACHED = "LIMIT_REACHED"
    IDEMPOTENCY_CONFLICT = "IDEMPOTENCY_CONFLICT"
    PAYLOAD_TOO_LARGE = "PAYLOAD_TOO_LARGE"
    UNSUPPORTED_MEDIA_TYPE = "UNSUPPORTED_MEDIA_TYPE"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    RATE_LIMITED = "RATE_LIMITED"
    DEPENDENCY_UNAVAILABLE = "DEPENDENCY_UNAVAILABLE"
    TIMEOUT = "TIMEOUT"
    INTERNAL_ERROR = "INTERNAL_ERROR"
    INVALID_SETTINGS = "INVALID_SETTINGS"
    POLICY_VERSION_OUTDATED = "POLICY_VERSION_OUTDATED"  # §25.4.2
    POLICY_ACCEPTANCE_REQUIRED = "POLICY_ACCEPTANCE_REQUIRED"  # §25.4.5
    AGREEMENT_NOT_ACCEPTED = "AGREEMENT_NOT_ACCEPTED"  # §25.5.2
    REVISION_LIMIT_REACHED = "REVISION_LIMIT_REACHED"  # §25.5.3
    CONTENT_REJECTED = "CONTENT_REJECTED"  # §25.3.5: private information or a credential
    NOT_INACTIVE = "NOT_INACTIVE"  # §25.6.2: the person an abandonment case names was active
    RESTRICTED = "RESTRICTED"  # §25.7.2: an active restriction covers this action
    CONFLICT_OF_INTEREST = "CONFLICT_OF_INTEREST"  # §25.6.3: this admin has a stake in the case
    NO_ELIGIBLE_REVIEWER = "NO_ELIGIBLE_REVIEWER"  # §25.7: nobody without a stake may take it
    APPEAL_WINDOW_CLOSED = "APPEAL_WINDOW_CLOSED"  # §25.6.3 stage 5
    CSRF_FAILED = "CSRF_FAILED"
    CAPTCHA_FAILED = "CAPTCHA_FAILED"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    VERIFICATION_REQUIRED = "VERIFICATION_REQUIRED"
    TOTP_REQUIRED = "TOTP_REQUIRED"
    STEP_UP_REQUIRED = "STEP_UP_REQUIRED"
    LAST_ADMIN = "LAST_ADMIN"  # the last active admin can't be suspended or deleted (§2.2)
    PREVIEW_STALE = "PREVIEW_STALE"  # a dispute decision's preview changed (D291)
    PRECONDITION_REQUIRED = "PRECONDITION_REQUIRED"  # a versioned write without If-Match (D277)
    TOKEN_INVALID = "TOKEN_INVALID"
    ALREADY_VERIFIED = "ALREADY_VERIFIED"
    PASSWORD_REJECTED = "PASSWORD_REJECTED"
    # Role assessment (role assessment spec §9).
    NOT_REQUIRED = "NOT_REQUIRED"
    ALREADY_PASSED = "ALREADY_PASSED"
    ATTEMPT_OPEN = "ATTEMPT_OPEN"
    RETAKE_LOCKED = "RETAKE_LOCKED"
    CONSENT_REQUIRED = "CONSENT_REQUIRED"
    BLUEPRINT_UNAVAILABLE = "BLUEPRINT_UNAVAILABLE"
    SKILL_NOT_ON_PROFILE = "SKILL_NOT_ON_PROFILE"
    ACCOUNT_NOT_VERIFIED = "ACCOUNT_NOT_VERIFIED"
    BIDDING_CLOSED = "BIDDING_CLOSED"
    NOT_CURRENT_QUESTION = "NOT_CURRENT_QUESTION"
    ATTEMPT_CLOSED = "ATTEMPT_CLOSED"
    ATTEMPT_MOVED = "ATTEMPT_MOVED"
    ATTEMPT_TOKEN_REQUIRED = "ATTEMPT_TOKEN_REQUIRED"
    ATTEMPT_TOKEN_INVALID = "ATTEMPT_TOKEN_INVALID"
    DEADLINE_PASSED = "DEADLINE_PASSED"
    ROLE_ASSESSMENT_REQUIRED = "ROLE_ASSESSMENT_REQUIRED"
    # Team lifecycle (Phase 8).
    UNAVAILABLE = "UNAVAILABLE"
    # Workspace (Phase 9, D143–D146).
    ONE_STEP_ONLY = "ONE_STEP_ONLY"
    MILESTONE_NOT_ACTIVE = "MILESTONE_NOT_ACTIVE"
    MILESTONE_FINISHED = "MILESTONE_FINISHED"
    DEPENDENCIES_NOT_DONE = "DEPENDENCIES_NOT_DONE"
    DEPENDENTS_DONE = "DEPENDENTS_DONE"
    DEPENDENCY_CYCLE = "DEPENDENCY_CYCLE"
    DEPENDENCIES_BLOCK_MOVE = "DEPENDENCIES_BLOCK_MOVE"
    CHECKIN_EXISTS = "CHECKIN_EXISTS"
    EDIT_WINDOW_CLOSED = "EDIT_WINDOW_CLOSED"
    # Money (Phase 10, D182). A reused Idempotency-Key with another body stays
    # IDEMPOTENCY_CONFLICT; refused transitions are INVALID_STATE with allowed_actions.
    INSUFFICIENT_FUNDS = "INSUFFICIENT_FUNDS"
    AMOUNT_CHANGED = "AMOUNT_CHANGED"
    ESCROW_NOT_FUNDED = "ESCROW_NOT_FUNDED"
    ESCROW_FROZEN = "ESCROW_FROZEN"
    SPLIT_INVALID = "SPLIT_INVALID"
    DEPOSIT_LIMIT = "DEPOSIT_LIMIT"
    # Phase 11 (D224, D226)
    REVIEW_EXISTS = "REVIEW_EXISTS"
    CONTEST_EXISTS = "CONTEST_EXISTS"


STATUS_BY_CODE: dict[ErrorCode, int] = {
    ErrorCode.BAD_REQUEST: 400,
    ErrorCode.UNAUTHENTICATED: 401,
    ErrorCode.SESSION_EXPIRED: 401,
    ErrorCode.ACCOUNT_SUSPENDED: 403,
    ErrorCode.ROLE_NOT_ALLOWED: 403,
    ErrorCode.NOT_FOUND: 404,
    ErrorCode.METHOD_NOT_ALLOWED: 405,
    ErrorCode.INVALID_STATE: 409,
    ErrorCode.VERSION_CONFLICT: 409,
    ErrorCode.LIMIT_REACHED: 409,  # an abuse-control cap (§14.8), e.g. 30 open bids
    ErrorCode.IDEMPOTENCY_CONFLICT: 409,
    ErrorCode.PAYLOAD_TOO_LARGE: 413,
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: 415,
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.INVALID_SETTINGS: 422,
    ErrorCode.CSRF_FAILED: 403,
    ErrorCode.CAPTCHA_FAILED: 403,
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.VERIFICATION_REQUIRED: 403,
    ErrorCode.TOTP_REQUIRED: 401,
    ErrorCode.STEP_UP_REQUIRED: 403,
    ErrorCode.PREVIEW_STALE: 409,
    ErrorCode.PRECONDITION_REQUIRED: 428,
    ErrorCode.LAST_ADMIN: 403,
    ErrorCode.POLICY_VERSION_OUTDATED: 409,
    ErrorCode.POLICY_ACCEPTANCE_REQUIRED: 403,
    ErrorCode.AGREEMENT_NOT_ACCEPTED: 409,
    ErrorCode.REVISION_LIMIT_REACHED: 409,
    ErrorCode.CONTENT_REJECTED: 422,
    ErrorCode.NOT_INACTIVE: 409,
    ErrorCode.RESTRICTED: 403,
    ErrorCode.CONFLICT_OF_INTEREST: 403,
    ErrorCode.NO_ELIGIBLE_REVIEWER: 409,
    ErrorCode.APPEAL_WINDOW_CLOSED: 409,
    ErrorCode.TOKEN_INVALID: 400,
    ErrorCode.ALREADY_VERIFIED: 409,
    ErrorCode.PASSWORD_REJECTED: 422,
    ErrorCode.ACCOUNT_LOCKED: 423,
    ErrorCode.NOT_REQUIRED: 409,
    ErrorCode.ALREADY_PASSED: 409,
    ErrorCode.ATTEMPT_OPEN: 409,
    ErrorCode.RETAKE_LOCKED: 409,
    ErrorCode.CONSENT_REQUIRED: 422,
    ErrorCode.BLUEPRINT_UNAVAILABLE: 409,
    ErrorCode.SKILL_NOT_ON_PROFILE: 409,
    ErrorCode.ACCOUNT_NOT_VERIFIED: 403,
    ErrorCode.BIDDING_CLOSED: 409,
    ErrorCode.NOT_CURRENT_QUESTION: 409,
    ErrorCode.ATTEMPT_CLOSED: 409,
    ErrorCode.ATTEMPT_MOVED: 409,
    ErrorCode.ATTEMPT_TOKEN_REQUIRED: 400,
    ErrorCode.ATTEMPT_TOKEN_INVALID: 403,
    ErrorCode.DEADLINE_PASSED: 409,
    ErrorCode.ROLE_ASSESSMENT_REQUIRED: 409,
    ErrorCode.UNAVAILABLE: 409,
    ErrorCode.ONE_STEP_ONLY: 409,
    ErrorCode.MILESTONE_NOT_ACTIVE: 409,
    ErrorCode.MILESTONE_FINISHED: 409,
    ErrorCode.DEPENDENCIES_NOT_DONE: 409,
    ErrorCode.DEPENDENTS_DONE: 409,
    ErrorCode.DEPENDENCY_CYCLE: 409,
    ErrorCode.DEPENDENCIES_BLOCK_MOVE: 409,
    ErrorCode.CHECKIN_EXISTS: 409,
    ErrorCode.EDIT_WINDOW_CLOSED: 409,
    ErrorCode.INSUFFICIENT_FUNDS: 409,
    ErrorCode.AMOUNT_CHANGED: 409,
    ErrorCode.ESCROW_NOT_FUNDED: 409,
    ErrorCode.ESCROW_FROZEN: 409,
    ErrorCode.SPLIT_INVALID: 422,
    ErrorCode.DEPOSIT_LIMIT: 429,
    ErrorCode.REVIEW_EXISTS: 409,
    ErrorCode.CONTEST_EXISTS: 409,
    ErrorCode.RATE_LIMITED: 429,
    ErrorCode.INTERNAL_ERROR: 500,
    ErrorCode.DEPENDENCY_UNAVAILABLE: 503,
    ErrorCode.TIMEOUT: 504,
}

SAFE_MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.BAD_REQUEST: "The request could not be understood.",
    ErrorCode.UNAUTHENTICATED: "Please sign in to continue.",
    ErrorCode.SESSION_EXPIRED: "Your session ended. Sign in again to continue.",
    ErrorCode.ACCOUNT_SUSPENDED: "Your account is suspended, so this isn't available. You can "
    "still read why, appeal, answer an open case and get your data.",
    ErrorCode.ROLE_NOT_ALLOWED: "Your account can't do this.",
    ErrorCode.NOT_FOUND: "We couldn't find that.",
    ErrorCode.METHOD_NOT_ALLOWED: "This action isn't supported here.",
    ErrorCode.PAYLOAD_TOO_LARGE: "The request is too large.",
    ErrorCode.UNSUPPORTED_MEDIA_TYPE: "Send the request body as JSON.",
    ErrorCode.VALIDATION_ERROR: "Some fields need attention.",
    ErrorCode.RATE_LIMITED: "Too many requests. Please wait and try again.",
    ErrorCode.INTERNAL_ERROR: "Something went wrong on our side. Please try again.",
    ErrorCode.DEPENDENCY_UNAVAILABLE: "A service we depend on is unavailable. Please try again.",
    ErrorCode.TIMEOUT: "The request took too long. Please try again.",
    ErrorCode.CSRF_FAILED: "Your session form expired. Refresh the page and try again.",
    ErrorCode.CAPTCHA_FAILED: "Please complete the verification check again.",
    ErrorCode.INVALID_CREDENTIALS: "Email or password is incorrect.",
    ErrorCode.VERIFICATION_REQUIRED: "Verify your phone and email to continue.",
    ErrorCode.TOTP_REQUIRED: "Enter the code from your authenticator app.",
    ErrorCode.STEP_UP_REQUIRED: "Confirm with your authenticator code to continue.",
    ErrorCode.PREVIEW_STALE: "The case changed since the preview. Check the new preview.",
    ErrorCode.PRECONDITION_REQUIRED: "Send the version you edited (If-Match) so no change is lost.",
    ErrorCode.LAST_ADMIN: "The last active admin can't be suspended or deleted.",
    ErrorCode.POLICY_VERSION_OUTDATED: "A policy changed while this page was open. Read the "
    "current version and accept it.",
    ErrorCode.POLICY_ACCEPTANCE_REQUIRED: "Read and accept the current policies to do this.",
    ErrorCode.AGREEMENT_NOT_ACCEPTED: "Everyone in the team must accept the agreement first.",
    ErrorCode.REVISION_LIMIT_REACHED: "All the revisions this milestone includes are used. Approve "
    "the work, open a dispute if it doesn't meet the agreed criteria, or propose a plan change.",
    ErrorCode.CONTENT_REJECTED: "Remove the private information or credentials from this text.",
    ErrorCode.NOT_INACTIVE: "This person has been active in the project recently.",
    ErrorCode.RESTRICTED: "A restriction on your account stops this for now.",
    ErrorCode.CONFLICT_OF_INTEREST: "You have a link to this case, so another admin handles it.",
    ErrorCode.NO_ELIGIBLE_REVIEWER: "No admin without a link to this case can take it.",
    ErrorCode.APPEAL_WINDOW_CLOSED: "The time to appeal this decision has ended.",
    ErrorCode.TOKEN_INVALID: "This link or code is invalid or has expired.",
    ErrorCode.ALREADY_VERIFIED: "This is already verified.",
    ErrorCode.NOT_REQUIRED: "You don't need a role assessment for this role.",
    ErrorCode.ALREADY_PASSED: "You've already passed the assessment for this role.",
    ErrorCode.ATTEMPT_OPEN: "Finish or let your other assessment expire first.",
    ErrorCode.RETAKE_LOCKED: "You can retake this assessment later.",
    ErrorCode.CONSENT_REQUIRED: "Read and accept the assessment rules to start.",
    ErrorCode.BLUEPRINT_UNAVAILABLE: "A role assessment isn't available for this role yet.",
    ErrorCode.SKILL_NOT_ON_PROFILE: "Add this role's skill to your profile first.",
    ErrorCode.ACCOUNT_NOT_VERIFIED: "Verify your phone and email first.",
    ErrorCode.BIDDING_CLOSED: "Bidding has closed for this project.",
    ErrorCode.NOT_CURRENT_QUESTION: "That isn't the current question.",
    ErrorCode.ATTEMPT_CLOSED: "This assessment has ended.",
    ErrorCode.ATTEMPT_MOVED: "This assessment continued in another window.",
    ErrorCode.ATTEMPT_TOKEN_REQUIRED: "Open the assessment again to continue.",
    ErrorCode.ATTEMPT_TOKEN_INVALID: "Open the assessment again to continue.",
    ErrorCode.DEADLINE_PASSED: "Time is up for this assessment.",
    ErrorCode.ROLE_ASSESSMENT_REQUIRED: "Newcomers need a passing role assessment for this role.",
    ErrorCode.UNAVAILABLE: "You don't have enough free hours a week for this project.",
    ErrorCode.ONE_STEP_ONLY: "Tasks move one column at a time.",
    ErrorCode.MILESTONE_NOT_ACTIVE: "Work on this milestone can start once it's active.",
    ErrorCode.MILESTONE_FINISHED: "This milestone is finished, so its tasks can't change.",
    ErrorCode.DEPENDENCIES_NOT_DONE: "Finish the tasks this one depends on first.",
    ErrorCode.DEPENDENTS_DONE: "A finished task depends on this one.",
    ErrorCode.DEPENDENCY_CYCLE: "That dependency would make the tasks wait for each other.",
    ErrorCode.DEPENDENCIES_BLOCK_MOVE: "Remove this task's dependencies before moving it.",
    ErrorCode.CHECKIN_EXISTS: "You've already checked in this week.",
    ErrorCode.EDIT_WINDOW_CLOSED: "Comments can be edited for 15 minutes after posting.",
    ErrorCode.REVIEW_EXISTS: "You've already reviewed this person for this project.",
    ErrorCode.CONTEST_EXISTS: "This review has already been contested.",
}


class DomainError(Exception):
    """Base class for errors that services raise and the API maps to safe responses."""

    code: ErrorCode = ErrorCode.BAD_REQUEST

    def __init__(
        self,
        message: str | None = None,
        *,
        code: ErrorCode | None = None,
        fields: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        if code is not None:
            self.code = code
        self.message = message or SAFE_MESSAGES.get(self.code, "Request failed.")
        self.fields = fields
        self.extra = extra or {}
        super().__init__(self.message)

    @property
    def status_code(self) -> int:
        """HTTP status for this error's code."""
        return STATUS_BY_CODE[self.code]


class NotFoundError(DomainError):
    """Resource missing or not visible to the caller (never reveals which, §14.5)."""

    code = ErrorCode.NOT_FOUND


class InvalidStateTransition(DomainError):  # noqa: N818 - name fixed by spec §8
    """A state machine transition that is not allowed (→ 409 INVALID_STATE)."""

    code = ErrorCode.INVALID_STATE

    def __init__(
        self, current_state: str, allowed_actions: list[str], message: str | None = None
    ) -> None:
        super().__init__(
            message or f"This can't be done while the item is {current_state.lower()}.",
            extra={"current_state": current_state, "allowed_actions": allowed_actions},
        )


class AuthError(DomainError):
    """Authentication failed (401) — message is uniform so accounts can't be enumerated."""

    code = ErrorCode.UNAUTHENTICATED


class ForbiddenError(DomainError):
    """Signed in but the role may not do this (403)."""

    code = ErrorCode.ROLE_NOT_ALLOWED


class WindowTokenError(DomainError):
    """A coding session's window token is missing, wrong or retired: always 403 (D331)."""

    @property
    def status_code(self) -> int:
        return 403


class SettingsValidationError(DomainError):
    """Platform settings failed validation (§6.2)."""

    code = ErrorCode.INVALID_SETTINGS


def error_body(
    code: ErrorCode,
    message: str,
    fields: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the uniform error envelope `{"error": {...}}`."""
    error: dict[str, Any] = {"code": code.value, "message": message}
    if fields:
        error["fields"] = fields
    if extra:
        error.update(extra)
    error["request_id"] = request_id_var.get()
    return {"error": error}


def error_response(
    code: ErrorCode,
    message: str | None = None,
    *,
    fields: dict[str, str] | None = None,
    extra: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    """JSONResponse with the uniform envelope and `Cache-Control: no-store`."""
    body = error_body(code, message or SAFE_MESSAGES.get(code, "Request failed."), fields, extra)
    all_headers = {"Cache-Control": "no-store", **(headers or {})}
    return JSONResponse(body, status_code=STATUS_BY_CODE[code], headers=all_headers)


_HTTP_STATUS_TO_CODE: dict[int, ErrorCode] = {
    400: ErrorCode.BAD_REQUEST,
    401: ErrorCode.UNAUTHENTICATED,
    403: ErrorCode.ROLE_NOT_ALLOWED,
    404: ErrorCode.NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
    415: ErrorCode.UNSUPPORTED_MEDIA_TYPE,
    429: ErrorCode.RATE_LIMITED,
    503: ErrorCode.DEPENDENCY_UNAVAILABLE,
}


def _validation_fields(exc: RequestValidationError) -> dict[str, str]:
    """Turn Pydantic errors into `{field_path: message}` without echoing input values."""
    fields: dict[str, str] = {}
    for err in exc.errors():
        loc = [str(p) for p in err.get("loc", ()) if p not in ("body", "query", "path")]
        message = str(err.get("msg", "Invalid value"))
        # Pydantic prefixes a custom validator's message with "Value error, " (or
        # "Assertion failed, "); people should read only the message itself.
        for prefix in ("Value error, ", "Assertion failed, "):
            message = message.removeprefix(prefix)
        fields[".".join(loc) or "body"] = message
    return fields


# Why a session cookie the request carried no longer signs anyone in (set by the session
# middleware): a plain "please sign in" then says what happened instead (spec §13.4).
SESSION_ENDED_STATE = "session_ended"
_SESSION_ENDED_CODES = {
    "EXPIRED": ErrorCode.SESSION_EXPIRED,
}


def _session_ended_code(request: Request) -> ErrorCode | None:
    ended = request.scope.get("state", {}).get(SESSION_ENDED_STATE)
    return _SESSION_ENDED_CODES.get(ended) if isinstance(ended, str) else None


async def _domain_handler(request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, DomainError):  # registered for this type only
        raise TypeError(type(exc).__name__)
    retry_after = getattr(exc, "retry_after", None)
    headers = {"Retry-After": str(retry_after)} if retry_after else None
    ended = _session_ended_code(request) if exc.code is ErrorCode.UNAUTHENTICATED else None
    if ended is not None:
        return error_response(ended, headers=headers)
    response = error_response(
        exc.code, exc.message, fields=exc.fields, extra=exc.extra, headers=headers
    )
    response.status_code = exc.status_code  # an error class may fix its own (WindowTokenError)
    return response


async def _validation_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, RequestValidationError):  # registered for this type only
        raise TypeError(type(exc).__name__)
    return error_response(ErrorCode.VALIDATION_ERROR, fields=_validation_fields(exc))


_HTTP_METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")


def _allowed_methods(request: Request) -> str | None:
    """Every method some route serves at this path (a path may be split across routes)."""
    router = getattr(request.app, "router", None)
    allowed = []
    for method in _HTTP_METHODS:
        probe = {**request.scope, "method": method}
        for route in getattr(router, "routes", []):
            match, _ = route.matches(probe)
            if match is Match.FULL:
                allowed.append(method)
                break
    return ", ".join(allowed) or None


async def _http_handler(_request: Request, exc: Exception) -> JSONResponse:
    if not isinstance(exc, StarletteHTTPException):  # registered for this type only
        raise TypeError(type(exc).__name__)
    code = _HTTP_STATUS_TO_CODE.get(exc.status_code, ErrorCode.BAD_REQUEST)
    headers = dict(exc.headers) if exc.headers else {}
    if exc.status_code == 405:  # noqa: PLR2004
        allow = _allowed_methods(_request)
        if allow:
            headers["Allow"] = allow
    return error_response(code, headers=headers or None)


async def _unhandled_handler(_request: Request, exc: Exception) -> JSONResponse:
    log.error("unhandled_exception", exc_info=exc)
    return error_response(ErrorCode.INTERNAL_ERROR)


def install_exception_handlers(app: FastAPI) -> None:
    """Register the safe handlers (middleware step 10, §14.10)."""
    app.add_exception_handler(DomainError, _domain_handler)
    app.add_exception_handler(RequestValidationError, _validation_handler)
    app.add_exception_handler(StarletteHTTPException, _http_handler)
    app.add_exception_handler(Exception, _unhandled_handler)
