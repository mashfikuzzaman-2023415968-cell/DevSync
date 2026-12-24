"""FastAPI application factory and middleware chain (spec §14.10).

Middleware order (outermost first) — Starlette runs the *last added* middleware
first, so they are added in reverse below:

1. Request id (+ one access-log line per request)  2. Trusted host  3. Body size limit
4. Security headers (then the admin network allowlist and the trailing-slash 308, which
   answer before any session or database work, and the dependency guard, D470)
5. Session load  6. CSRF  7. Rate limit
7b. JSON body rules  8. Timeout guard  9. Router  10. Exception handlers
The test-only router is mounted only when DEVSYNC_ENV=test (spec §16.2, §14.18); startup
re-checks the finished route table and refuses to run if it is present anywhere else.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.openapi.utils import get_openapi
from fastapi.routing import iter_route_contexts
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.routing import Route

from app.api.v1 import (
    admin,
    admin_alerts,
    admin_analytics,
    admin_assessments,
    admin_audit,
    admin_challenges,
    admin_coding,
    admin_content,
    admin_dashboard,
    admin_dispute_cases,
    admin_disputes,
    admin_evidence,
    admin_flags,
    admin_money,
    admin_policies,
    admin_projects,
    admin_reports,
    admin_sanctions,
    admin_settings,
    admin_users,
    agreements,
    auth,
    bids,
    captcha,
    checkins,
    clients,
    coding,
    comments,
    discussion,
    dispute_process,
    disputes,
    earnings,
    escrow,
    files,
    formation,
    github,
    health,
    jobs,
    marketplace,
    me,
    monitoring,
    notifications,
    policies,
    profiles,
    project_files,
    projects,
    public,
    reports,
    reputation,
    reviews,
    role_assessments,
    sanctions,
    skill_tests,
    splits,
    submissions,
    tasks,
    team,
    wallet,
)
from app.core.auth_middleware import (
    CsrfMiddleware,
    GlobalRateLimitMiddleware,
    RestrictedModeMiddleware,
    SessionMiddleware,
)
from app.core.config import (
    Environment,
    InsecureConfigurationError,
    Settings,
    get_settings,
    validate_production,
)
from app.core.errors import install_exception_handlers
from app.core.json_body import JsonBodyMiddleware
from app.core.logging import configure_logging
from app.core.metrics import MetricsMiddleware, metrics_endpoint
from app.core.middleware import (
    MULTIPART_OVERHEAD_BYTES,
    AccessLogMiddleware,
    AdminNetworkMiddleware,
    BodySizeLimitMiddleware,
    DependencyGuardMiddleware,
    RequestIdMiddleware,
    SecurityHeadersMiddleware,
    TimeoutMiddleware,
    TrailingSlashRedirectMiddleware,
    UnhandledExceptionMiddleware,
)
from app.core.redis import close_redis
from app.core.warmup import warm_up
from app.db.session import dispose_engines, pool_this_loop

API_PREFIX = "/api/v1"
TEST_ROUTER_MARKER = "/__test__"
TEST_ROUTER_MODULE = "app.api.v1.test_seed"
SANDBOX_ROUTER_MODULE = "app.api.v1.sms_sandbox"


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Warm the pools before traffic (D490); graceful shutdown: close DB pools and the Redis
    client (spec §15.6)."""
    pool_this_loop()
    await warm_up()
    yield
    await dispose_engines()
    await close_redis()


# Responses the middleware chain can produce on any matching operation (§14.10), declared
# centrally so the contract (and schemathesis) knows every status a route may return.
_GLOBAL_RESPONSES = {
    "429": ("RATE_LIMITED", "Too many requests. Please wait and try again."),
    "413": ("PAYLOAD_TOO_LARGE", "The request is too large."),
}
_UNSAFE_RESPONSES = {
    "403": ("CSRF_FAILED", "Your session form expired. Refresh and try again."),
    "415": ("UNSUPPORTED_MEDIA_TYPE", "Send the request body as JSON."),
}
# A body that can't be decoded is refused before validation: invalid UTF-8 or JSON syntax, or a
# malformed multipart upload (a part without headers, a stray CR). Found by the authenticated
# contract fuzzing, once CSRF no longer stopped those requests first.
_BODY_DECODE_RESPONSES = {"400": ("BAD_REQUEST", "The request could not be understood.")}
_DECODED_BODIES = ("application/json", "multipart/form-data")
_NO_GLOBAL_LIMIT = ("/api/v1/health",)


def _with_global_responses(app: FastAPI) -> Callable[[], dict[str, Any]]:
    def openapi() -> dict[str, Any]:
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
        error_ref = {"$ref": "#/components/schemas/ErrorResponse"}
        for path, item in schema.get("paths", {}).items():
            for method, op in item.items():
                extra = {} if path.startswith(_NO_GLOBAL_LIMIT) else dict(_GLOBAL_RESPONSES)
                if method in {"post", "put", "patch", "delete"}:
                    extra.update(_UNSAFE_RESPONSES)
                content = op.get("requestBody", {}).get("content", {})
                if any(kind in content for kind in _DECODED_BODIES):
                    extra.update(_BODY_DECODE_RESPONSES)
                for status, (code, message) in extra.items():
                    op.setdefault("responses", {}).setdefault(
                        status,
                        {
                            "description": message,
                            "content": {
                                "application/json": {
                                    "schema": error_ref,
                                    "example": {
                                        "error": {
                                            "code": code,
                                            "message": message,
                                            "request_id": "req_123",
                                        }
                                    },
                                }
                            },
                        },
                    )
        app.openapi_schema = schema
        return schema

    return openapi


def assert_no_test_routes(app: FastAPI, settings: Settings) -> None:
    """Fail closed if any `/__test__` route exists outside DEVSYNC_ENV=test (spec §14.18)."""
    if settings.DEVSYNC_ENV is Environment.TEST:
        return
    leaked = [
        str(ctx.path)
        for ctx in iter_route_contexts(app.router.routes)
        if TEST_ROUTER_MARKER in str(ctx.path)
        or str(getattr(ctx.endpoint, "__module__", "")).startswith(TEST_ROUTER_MODULE)
    ]
    if leaked:
        raise InsecureConfigurationError(
            f"Refusing to start: test-only routes mounted in {settings.DEVSYNC_ENV}: {leaked}"
        )


def assert_no_sandbox_routes(app: FastAPI, settings: Settings) -> None:
    """Fail closed if the developer SMS inbox exists where `sms_sandbox_enabled` is false."""
    if settings.sms_sandbox_enabled:
        return
    leaked = [
        str(ctx.path)
        for ctx in iter_route_contexts(app.router.routes)
        if str(getattr(ctx.endpoint, "__module__", "")).startswith(SANDBOX_ROUTER_MODULE)
    ]
    if leaked:
        raise InsecureConfigurationError(
            f"Refusing to start: developer SMS inbox mounted where it is off: {leaked}"
        )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the ASGI app. Fails closed on insecure production settings."""
    settings = settings or get_settings()
    validate_production(settings)
    configure_logging(settings.LOG_LEVEL)

    docs = settings.docs_enabled
    app = FastAPI(
        title="DevSync API",
        version="0.0.0",
        debug=False,
        docs_url=f"{API_PREFIX}/docs" if docs else None,
        redoc_url=None,
        openapi_url=f"{API_PREFIX}/openapi.json" if docs else None,
        lifespan=lifespan,
        # Starlette's own slash redirect is a 307 to an absolute URL built from the request;
        # API paths get a relative 308 from TrailingSlashRedirectMiddleware instead.
        redirect_slashes=False,
    )

    app.state.settings = settings
    for module in (
        github,
        health,
        captcha,
        checkins,
        coding,
        comments,
        discussion,
        public,
        auth,
        me,
        monitoring,
        admin,
        admin_assessments,
        profiles,
        files,
        project_files,
        skill_tests,
        role_assessments,
        # marketplace before projects so /projects/search and /projects/recommended match their
        # own handlers, not /projects/{project_id}.
        marketplace,
        projects,
        bids,
        reputation,
        formation,
        team,
        tasks,
        notifications,
        jobs,
        wallet,
        earnings,
        escrow,
        submissions,
        splits,
        disputes,
        dispute_process,
        admin_dispute_cases,
        admin_evidence,
        admin_disputes,
        admin_dashboard,
        admin_alerts,
        admin_analytics,
        admin_audit,
        admin_challenges,
        admin_coding,
        admin_content,
        admin_flags,
        admin_money,
        admin_users,
        admin_projects,
        admin_sanctions,
        sanctions,
        admin_reports,
        reports,
        admin_settings,
        admin_policies,
        agreements,
        policies,
        reviews,
        clients,
    ):
        app.include_router(module.router, prefix=API_PREFIX)
    if settings.DEVSYNC_ENV is Environment.TEST:
        from app.api.v1 import test_seed  # noqa: PLC0415 - imported only in the test environment

        app.include_router(test_seed.router, prefix=API_PREFIX)
    if settings.sms_sandbox_enabled:
        from app.api.v1 import sms_sandbox  # noqa: PLC0415 - imported only where it is enabled

        app.include_router(sms_sandbox.router, prefix=API_PREFIX)
    # Internal only: Nginx denies /metrics from outside (spec §15.7).
    app.router.routes.append(Route("/metrics", metrics_endpoint, include_in_schema=False))
    assert_no_test_routes(app, settings)
    assert_no_sandbox_routes(app, settings)

    install_exception_handlers(app)
    app.openapi = _with_global_responses(app)  # type: ignore[method-assign]

    # Added innermost → outermost.
    app.add_middleware(UnhandledExceptionMiddleware)  # 10 (safety net for unknown errors)
    app.add_middleware(TimeoutMiddleware)  # 8
    # JSON-only bodies, depth ≤ 20, no NaN/Infinity (§10.1, §14.7); inside the body-size limit.
    app.add_middleware(JsonBodyMiddleware)  # 7b
    # The test-only router (DEVSYNC_ENV=test) is outside the per-IP limit so E2E helpers keep
    # working; it does not exist in any other environment.
    test_prefix = (f"{API_PREFIX}/__test__",) if settings.DEVSYNC_ENV is Environment.TEST else ()
    # The developer SMS inbox is polled by its page every few seconds; like the test router it
    # exists only where `sms_sandbox_enabled`.
    sandbox_prefix = (f"{API_PREFIX}/dev-sandbox",) if settings.sms_sandbox_enabled else ()
    app.add_middleware(RestrictedModeMiddleware, extra_allowed=test_prefix)  # 7a
    app.add_middleware(GlobalRateLimitMiddleware, extra_exempt=test_prefix + sandbox_prefix)  # 7
    app.add_middleware(CsrfMiddleware, settings=settings)  # 6
    app.add_middleware(SessionMiddleware, settings=settings)  # 5
    # Outages raised by steps 5-7a answer like a route's (503 with the request id, D470).
    app.add_middleware(DependencyGuardMiddleware)  # 4c
    app.add_middleware(TrailingSlashRedirectMiddleware)  # 4b
    app.add_middleware(
        AdminNetworkMiddleware,
        allowed=settings.admin_allowed_networks,
        trusted_proxies=settings.trusted_proxy_networks,
    )  # 4a
    app.add_middleware(SecurityHeadersMiddleware)  # 4
    app.add_middleware(
        BodySizeLimitMiddleware,
        upload_max_bytes=settings.MAX_UPLOAD_MB * 1024 * 1024 + MULTIPART_OVERHEAD_BYTES,
    )  # 3
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts)  # 2
    app.add_middleware(AccessLogMiddleware, secret_key=settings.SECRET_KEY)  # 1 (access log)
    app.add_middleware(RequestIdMiddleware)  # 1
    app.add_middleware(MetricsMiddleware)  # observes the whole chain
    return app


def app_factory() -> FastAPI:
    """Entry point for Gunicorn/Uvicorn (`app.main:app_factory` with `--factory`)."""
    return create_app()
