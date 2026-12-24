"""What a suspended person can still do, and which writes a restriction stops (§25.7; D386, D403).

**Restricted mode.** `RestrictedModeMiddleware` checks `ALLOWED` before any route runs and refuses
the rest with 403 `ACCOUNT_SUSPENDED`, so a new route is closed until somebody lists it here. A
suspension never stands between a person and their case, their appeal, their data or the way out.
After a ban is final, `ALLOWED_FINAL` is what remains.

**Restrictions.** `SCOPE_OF` names the scope each write belongs to; `deps.acting` refuses it with
403 `RESTRICTED` while a restriction with that scope is active. Approving work, paying, submitting
and taking part in an open case have no scope: a restriction never holds up someone else's money.
"""

from __future__ import annotations

import re

from app.core.fair_work_types import SanctionScope

P = "/api/v1"
Route = tuple[str, str]

# Signing in and out, the policies, the person's data and leaving; a case that is still open.
ALLOWED_FINAL: frozenset[Route] = frozenset({
    ("GET", f"{P}/health"),
    ("GET", f"{P}/health/ready"),
    ("POST", f"{P}/client-errors"),
    ("GET", f"{P}/auth/csrf"),
    ("POST", f"{P}/auth/login"),
    ("POST", f"{P}/auth/login/totp"),
    ("POST", f"{P}/auth/logout"),
    ("POST", f"{P}/auth/logout-all"),
    ("POST", f"{P}/auth/step-up"),
    ("GET", f"{P}/me"),
    ("GET", f"{P}/me/sanctions"),
    ("GET", f"{P}/policies"),
    ("GET", f"{P}/policies/{{kind}}"),
    ("GET", f"{P}/policies/{{kind}}/versions/{{version}}"),
    ("GET", f"{P}/policies/{{kind}}/versions/{{version}}/download"),
    ("GET", f"{P}/me/policy-status"),
    ("GET", f"{P}/me/export"),
    ("POST", f"{P}/me/export"),
    ("GET", f"{P}/jobs/{{job_id}}"),
    ("GET", f"{P}/jobs/{{job_id}}/events"),
    ("GET", f"{P}/wallet"),
    ("POST", f"{P}/me/delete"),
    ("GET", f"{P}/me/disputes"),
    ("GET", f"{P}/disputes/{{dispute_id}}"),
    ("GET", f"{P}/disputes/{{dispute_id}}/evidence/{{kind}}"),
    ("POST", f"{P}/disputes/{{dispute_id}}/statements"),
    ("POST", f"{P}/disputes/{{dispute_id}}/withdraw"),
    ("POST", f"{P}/disputes/{{dispute_id}}/escalate"),
    ("GET", f"{P}/disputes/{{dispute_id}}/offers"),
    ("POST", f"{P}/disputes/{{dispute_id}}/offers/preview"),
    ("POST", f"{P}/disputes/{{dispute_id}}/offers"),
    ("POST", f"{P}/offers/{{offer_id}}/accept"),
    ("POST", f"{P}/offers/{{offer_id}}/decline"),
    ("POST", f"{P}/offers/{{offer_id}}/withdraw"),
    ("POST", f"{P}/disputes/{{dispute_id}}/accept-decision"),
    ("GET", f"{P}/disputes/{{dispute_id}}/appeals"),
    ("POST", f"{P}/disputes/{{dispute_id}}/appeals"),
    ("POST", f"{P}/appeals/{{appeal_id}}/withdraw"),
    # Files of the case; `project_files.upload` takes one from a suspended person only for a
    # project where they are a party to an open case.
    ("POST", f"{P}/projects/{{project_id}}/files"),
    ("GET", f"{P}/files/{{file_id}}/download"),
    ("GET", f"{P}/files/blob/{{storage_key}}"),
})  # fmt: skip

# While the suspension can still end: also the notices about it, its appeal, and the policies.
ALLOWED: frozenset[Route] = ALLOWED_FINAL | frozenset({
    ("POST", f"{P}/me/sanctions/{{sanction_id}}/appeal"),
    ("POST", f"{P}/me/sanctions/{{sanction_id}}/appeal/withdraw"),
    ("POST", f"{P}/me/policy-acceptances"),
    ("GET", f"{P}/notifications"),
    ("GET", f"{P}/notifications/unread-count"),
    ("GET", f"{P}/notifications/stream"),
    ("POST", f"{P}/notifications/{{notification_id}}/read"),
    ("POST", f"{P}/notifications/read-all"),
})  # fmt: skip

SCOPE_OF: dict[Route, SanctionScope] = {
    ("POST", f"{P}/projects/{{project_id}}/bids"): SanctionScope.BIDDING,
    ("PATCH", f"{P}/bids/{{bid_id}}"): SanctionScope.BIDDING,
    ("POST", f"{P}/projects/{{project_id}}/publish"): SanctionScope.PUBLISHING,
    ("POST", f"{P}/projects/{{project_id}}/extend-bidding"): SanctionScope.PUBLISHING,
    ("POST", f"{P}/comments"): SanctionScope.MESSAGING,
    ("PATCH", f"{P}/comments/{{comment_id}}"): SanctionScope.MESSAGING,
    ("POST", f"{P}/projects/{{project_id}}/threads"): SanctionScope.MESSAGING,
    ("POST", f"{P}/threads/{{thread_id}}/posts"): SanctionScope.MESSAGING,
    ("PATCH", f"{P}/posts/{{post_id}}"): SanctionScope.MESSAGING,
    ("POST", f"{P}/projects/{{project_id}}/reviews"): SanctionScope.REVIEWING,
    ("POST", f"{P}/reviews/{{review_id}}/response"): SanctionScope.REVIEWING,
    ("POST", f"{P}/disputes"): SanctionScope.OPENING_CASES,
}


def _pattern(template: str) -> re.Pattern[str]:
    parts = re.split(r"\{[a-z_]+\}", template)
    return re.compile("[^/]+".join(re.escape(p) for p in parts))


def _compiled(routes: frozenset[Route]) -> tuple[tuple[str, re.Pattern[str]], ...]:
    return tuple((method, _pattern(template)) for method, template in sorted(routes))


_ALLOWED, _ALLOWED_FINAL = _compiled(ALLOWED), _compiled(ALLOWED_FINAL)


def is_allowed(method: str, path: str, *, final: bool) -> bool:
    """Whether a suspended person may call this path; HEAD counts as GET."""
    verb = "GET" if method.upper() == "HEAD" else method.upper()
    return any(m == verb and p.fullmatch(path) for m, p in (_ALLOWED_FINAL if final else _ALLOWED))


def scope_of(method: str, template: str) -> SanctionScope | None:
    """`template` is the route's full path template (`metrics.route_template`)."""
    return SCOPE_OF.get((method.upper(), template))
