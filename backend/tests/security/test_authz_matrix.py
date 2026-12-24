"""Authorization matrix: every API route × every role (spec §2.2, §14.5, §16.4).

Adding a route without an entry here fails `test_every_route_has_a_matrix_entry`.
For each role the test asserts the exact gate outcome:
- anonymous → 401 (admin area → 404, public routes → passes the gate),
- wrong role → 403 (admin/TOTP area → 404 so it isn't confirmed to exist),
- PENDING accounts → 403 VERIFICATION_REQUIRED where an active account is needed,
- allowed roles → anything except 401/403/404 (validation or state errors are fine;
  routes addressing a specific object may answer 404 for a random id — IDOR is
  tested separately with real objects).
"""

from __future__ import annotations

import re
import uuid
from typing import Any

import pytest

from app.core.config import Environment, Settings
from app.core.fair_work_types import SANCTION_FACTORS
from app.main import create_app
from app.schemas.dispute_process import CHECKS
from tests.agreements import UNMET
from tests.helpers import POLICY_VERSIONS, STRONG_PASSWORD, Api

pytestmark = [pytest.mark.security, pytest.mark.api]

ANON, PENDING, CLIENT, DEV, ADMIN = "anonymous", "pending", "client", "developer", "admin"
EVERYONE = {ANON, PENDING, CLIENT, DEV, ADMIN}
SIGNED_IN = {PENDING, CLIENT, DEV, ADMIN}
ACTIVE = {CLIENT, DEV, ADMIN}
HIDDEN = "hidden"  # non-allowed roles get 404 (admin area)
DEV_ANY = {DEV, PENDING}  # developers, verified or not (the service tells a PENDING one to verify)

# (method, path) -> (allowed roles, how the others are refused, object-scoped?)
MATRIX: dict[tuple[str, str], tuple[set[str], str, bool]] = {
    ("GET", "/api/v1/health"): (EVERYONE, "", False),
    ("GET", "/api/v1/health/ready"): (EVERYONE, "", False),
    ("GET", "/api/v1/captcha/challenge"): (EVERYONE, "", False),
    ("GET", "/api/v1/public/stats"): (EVERYONE, "", False),
    ("POST", "/api/v1/client-errors"): (EVERYONE, "", False),
    ("GET", "/api/v1/auth/csrf"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/register"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/login"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/login/totp"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/email/verify"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/password/forgot"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/password/reset"): (EVERYONE, "", False),
    ("POST", "/api/v1/auth/logout"): (SIGNED_IN, "auth", False),
    ("POST", "/api/v1/auth/logout-all"): (SIGNED_IN, "auth", False),
    ("GET", "/api/v1/auth/sessions"): (SIGNED_IN, "auth", False),
    ("DELETE", "/api/v1/auth/sessions/{session_id}"): (SIGNED_IN, "auth", True),
    ("POST", "/api/v1/auth/otp/send"): (SIGNED_IN, "auth", False),
    ("POST", "/api/v1/auth/otp/verify"): (SIGNED_IN, "auth", False),
    ("POST", "/api/v1/auth/email/resend"): (SIGNED_IN, "auth", False),
    ("POST", "/api/v1/auth/password/change"): (ACTIVE, "auth", False),
    ("POST", "/api/v1/auth/totp/setup"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/auth/totp/confirm"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/auth/recovery-codes/regenerate"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/auth/step-up"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/me"): (SIGNED_IN, "auth", False),
    ("PATCH", "/api/v1/me"): (ACTIVE, "auth", False),
    # Your data (D282): export and deletion, for active accounts.
    ("POST", "/api/v1/me/export"): (ACTIVE, "auth", False),
    ("GET", "/api/v1/me/export"): (ACTIVE, "auth", False),
    ("POST", "/api/v1/me/delete"): (ACTIVE, "auth", False),
    ("GET", "/api/v1/admin/session"): ({ADMIN}, HIDDEN, False),
    # Phase 14 policies (§25.4): public documents, one's own acceptances, the admin screen.
    ("GET", "/api/v1/policies"): (EVERYONE, "", False),
    ("GET", "/api/v1/policies/{kind}"): (EVERYONE, "", True),
    ("GET", "/api/v1/policies/{kind}/versions/{version}"): (EVERYONE, "", True),
    ("GET", "/api/v1/policies/{kind}/versions/{version}/download"): (EVERYONE, "", True),
    ("GET", "/api/v1/me/policy-status"): (SIGNED_IN, "auth", False),
    ("GET", "/api/v1/me/sanctions"): (SIGNED_IN, "auth", False),
    ("POST", "/api/v1/me/sanctions/{sanction_id}/appeal"): (SIGNED_IN, "auth", True),
    ("POST", "/api/v1/me/sanctions/{sanction_id}/appeal/withdraw"): (SIGNED_IN, "auth", True),
    ("POST", "/api/v1/me/policy-acceptances"): (SIGNED_IN, "auth", False),
    ("GET", "/api/v1/admin/policies"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/policies"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/policies/{document_id}"): ({ADMIN}, HIDDEN, True),
    ("PATCH", "/api/v1/admin/policies/{document_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/policies/{document_id}/publish"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/policies/{document_id}/legal-review"): ({ADMIN}, HIDDEN, True),
    # Phase 3: profiles, evidence, files, skill tests
    ("GET", "/api/v1/skills"): (ACTIVE, "auth", False),
    ("PUT", "/api/v1/me/skills"): ({DEV}, "auth", False),
    ("GET", "/api/v1/me/developer-profile"): ({DEV}, "auth", False),
    ("PATCH", "/api/v1/me/developer-profile"): ({DEV}, "auth", False),
    ("GET", "/api/v1/me/client-profile"): ({CLIENT}, "auth", False),
    ("PATCH", "/api/v1/me/client-profile"): ({CLIENT}, "auth", False),
    ("GET", "/api/v1/me/portfolio"): ({DEV}, "auth", False),
    ("POST", "/api/v1/me/portfolio"): ({DEV}, "auth", False),
    ("PUT", "/api/v1/me/portfolio-order"): ({DEV}, "auth", False),
    ("PATCH", "/api/v1/me/portfolio/{item_id}"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/me/portfolio/{item_id}"): ({DEV}, "auth", True),
    ("POST", "/api/v1/me/portfolio/{item_id}/images"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/me/portfolio/{item_id}/images/{image_id}"): ({DEV}, "auth", True),
    ("GET", "/api/v1/me/certificates"): ({DEV}, "auth", False),
    ("POST", "/api/v1/me/certificates"): ({DEV}, "auth", False),
    ("PATCH", "/api/v1/me/certificates/{cert_id}"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/me/certificates/{cert_id}"): ({DEV}, "auth", True),
    ("GET", "/api/v1/me/external-reviews"): ({DEV}, "auth", False),
    ("POST", "/api/v1/me/external-reviews"): ({DEV}, "auth", False),
    ("PATCH", "/api/v1/me/external-reviews/{review_id}"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/me/external-reviews/{review_id}"): ({DEV}, "auth", True),
    ("GET", "/api/v1/developers/{developer_id}"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/public/developers/{developer_id}"): (EVERYONE, "", True),
    # Phase 6: reputation is a public value for active accounts; the history is the developer's.
    ("GET", "/api/v1/developers/{developer_id}/reputation"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/me/reputation/history"): ({DEV}, "auth", False),
    # Phase 7: generic job status and live events (D107); others' jobs are 404 in the service.
    ("GET", "/api/v1/jobs/{job_id}"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/jobs/{job_id}/events"): (ACTIVE, "auth", True),
    # Phase 7: team formation (D106–D110).
    ("POST", "/api/v1/projects/{project_id}/formation-runs"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/formation-runs"): ({CLIENT, ADMIN}, "auth", True),
    ("GET", "/api/v1/formation-runs/{run_id}"): ({CLIENT, ADMIN}, "auth", True),
    ("POST", "/api/v1/formation-runs/{run_id}/confirm"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/formation-runs/{run_id}/verify"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/formation-runs"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/bids/{bid_id}/explanation"): ({DEV, ADMIN}, "auth", True),
    # Phase 8: team lifecycle (D118–D138); object checks are 404 in the services.
    ("GET", "/api/v1/projects/{project_id}/team"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/invitations/{invitation_id}/accept"): ({DEV}, "auth", True),
    ("POST", "/api/v1/invitations/{invitation_id}/decline"): ({DEV}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/team/lead"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/team/lead/decline"): ({DEV}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/lead-change-requests"): ({DEV}, "auth", True),
    ("POST", "/api/v1/lead-change-requests/{request_id}/approve"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/lead-change-requests/{request_id}/reject"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/lead-change-requests/{request_id}/withdraw"): ({DEV}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/start"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/repair"): ({CLIENT, ADMIN}, "auth", True),
    ("POST", "/api/v1/repair-proposals/{proposal_id}/choose"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/slots/{slot_id}/reopen"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/budget"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/team-members/{member_id}/leave"): ({DEV}, "auth", True),
    ("POST", "/api/v1/team-members/{member_id}/removal-requests"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/me/invitations"): ({DEV}, "auth", False),
    ("GET", "/api/v1/me/teams"): ({CLIENT}, "auth", False),
    ("GET", "/api/v1/admin/removal-requests"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/removal-requests/{request_id}/approve"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/removal-requests/{request_id}/reject"): ({ADMIN}, HIDDEN, True),
    # Notifications (D122): any signed-in account, its own rows.
    ("GET", "/api/v1/notifications"): (SIGNED_IN, "auth", False),
    ("GET", "/api/v1/notifications/unread-count"): (SIGNED_IN, "auth", False),
    ("POST", "/api/v1/notifications/{notification_id}/read"): (SIGNED_IN, "auth", True),
    ("POST", "/api/v1/notifications/read-all"): (SIGNED_IN, "auth", False),
    ("GET", "/api/v1/notifications/stream"): (SIGNED_IN, "auth", False),
    ("GET", "/api/v1/notification-preferences"): (SIGNED_IN, "auth", False),
    ("PUT", "/api/v1/notification-preferences"): (SIGNED_IN, "auth", False),
    # Phase 9 workspace (D142): the account gate here, the project decides the rest (404 for
    # non-participants, 403 for the wrong role inside the project) in the services.
    ("GET", "/api/v1/milestones/{milestone_id}/tasks"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/milestones/{milestone_id}/tasks"): ({DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/tasks"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/tasks/{task_id}"): (ACTIVE, "auth", True),
    ("PATCH", "/api/v1/tasks/{task_id}"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/tasks/{task_id}"): ({DEV}, "auth", True),
    ("POST", "/api/v1/tasks/{task_id}/move"): ({DEV}, "auth", True),
    ("POST", "/api/v1/tasks/{task_id}/dependencies"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/tasks/{task_id}/dependencies/{depends_on_task_id}"): ({DEV}, "auth", True),
    ("POST", "/api/v1/tasks/{task_id}/evidence"): ({DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/checkins"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/checkins"): ({DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/dashboard"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/risks"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/activity"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/evidence"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/github"): (ACTIVE, "auth", True),
    ("PUT", "/api/v1/projects/{project_id}/github"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/github/sync"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/me/projects"): ({DEV}, "auth", False),
    ("GET", "/api/v1/comments"): (ACTIVE, "auth", False),
    ("POST", "/api/v1/comments"): ({CLIENT, DEV}, "auth", False),
    ("PATCH", "/api/v1/comments/{comment_id}"): ({CLIENT, DEV}, "auth", True),
    ("DELETE", "/api/v1/comments/{comment_id}"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/threads"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/questions"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/threads"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/threads/{thread_id}/posts"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/threads/{thread_id}/posts"): ({CLIENT, DEV}, "auth", True),
    ("PATCH", "/api/v1/posts/{post_id}"): ({CLIENT, DEV}, "auth", True),
    ("DELETE", "/api/v1/posts/{post_id}"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/files"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/files"): (ACTIVE, "auth", True),
    ("DELETE", "/api/v1/files/{file_id}"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/files/{file_id}/download"): (EVERYONE, "", True),
    ("GET", "/api/v1/files/blob/{storage_key}"): (EVERYONE, "", True),
    ("GET", "/api/v1/skill-tests"): ({DEV}, "auth", False),
    ("POST", "/api/v1/skill-tests/{test_id}/attempts"): ({DEV}, "auth", True),
    ("GET", "/api/v1/attempts/{attempt_id}"): ({DEV}, "auth", True),
    # Coding challenges (D312): developers; admins may also read a result.
    ("GET", "/api/v1/coding-challenges"): ({DEV}, "auth", False),
    ("GET", "/api/v1/coding-challenges/{challenge_id}"): ({DEV}, "auth", True),
    ("POST", "/api/v1/coding-challenges/{challenge_id}/runs"): ({DEV}, "auth", True),
    ("GET", "/api/v1/coding-attempts/{attempt_id}"): ({DEV, ADMIN}, "auth", True),
    ("POST", "/api/v1/coding-assessments"): ({DEV}, "auth", True),
    ("POST", "/api/v1/coding-challenges/{challenge_id}/submissions"): ({DEV}, "auth", True),
    ("POST", "/api/v1/coding-attempts/{attempt_id}/resume"): ({DEV}, "auth", True),
    ("PUT", "/api/v1/coding-attempts/{attempt_id}/autosave"): ({DEV}, "auth", True),
    ("POST", "/api/v1/coding-attempts/{attempt_id}/focus-events"): ({DEV}, "auth", True),
    ("POST", "/api/v1/coding-attempts/{attempt_id}/heartbeat"): ({DEV}, "auth", True),
    ("POST", "/api/v1/attempts/{attempt_id}/answer"): ({DEV}, "auth", True),
    ("POST", "/api/v1/attempts/{attempt_id}/submit"): ({DEV}, "auth", True),
    # Phase 4: projects and the CPM planner
    ("POST", "/api/v1/projects"): ({CLIENT}, "auth", False),
    ("GET", "/api/v1/projects"): ({CLIENT, ADMIN}, "auth", False),
    ("GET", "/api/v1/projects/{project_id}"): ({CLIENT, ADMIN}, "auth", True),
    ("PATCH", "/api/v1/projects/{project_id}"): ({CLIENT}, "auth", True),
    ("DELETE", "/api/v1/projects/{project_id}"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/draft"): ({CLIENT}, "auth", True),
    ("PUT", "/api/v1/projects/{project_id}/slots"): ({CLIENT}, "auth", True),
    ("PUT", "/api/v1/projects/{project_id}/milestones"): ({CLIENT}, "auth", True),
    ("PUT", "/api/v1/projects/{project_id}/dependencies"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/plan/preview"): ({CLIENT, ADMIN}, "auth", True),
    # Members read the plan too from Phase 9 (§10.2, D142); others get 404 from the service.
    ("GET", "/api/v1/projects/{project_id}/plan"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/publish"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/extend-bidding"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/cancel"): ({CLIENT, ADMIN}, "auth", True),
    ("POST", "/api/v1/me/payment-method/verify"): ({CLIENT}, "auth", False),
    # Phase 5: marketplace, sealed bids, public projects.
    ("GET", "/api/v1/projects/search"): ({DEV}, "auth", False),
    ("GET", "/api/v1/projects/recommended"): ({DEV}, "auth", False),
    ("GET", "/api/v1/public/projects"): (EVERYONE, "", False),
    ("GET", "/api/v1/public/projects/{project_id}"): (EVERYONE, "", True),
    ("POST", "/api/v1/projects/{project_id}/bids"): ({DEV}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/bids/eligibility"): ({DEV}, "auth", True),
    ("GET", "/api/v1/me/bids"): ({DEV}, "auth", False),
    ("GET", "/api/v1/bids/{bid_id}"): ({DEV}, "auth", True),
    ("PATCH", "/api/v1/bids/{bid_id}"): ({DEV}, "auth", True),
    ("DELETE", "/api/v1/bids/{bid_id}"): ({DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/bids"): ({CLIENT, ADMIN}, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/bidding-terms/preview"): ({CLIENT}, "auth", True),
    ("PATCH", "/api/v1/projects/{project_id}/bidding-terms"): ({CLIENT}, "auth", True),
    # Role assessments (role assessment spec §9): developers; a PENDING one is let through so the
    # status can say "verify first" (ACCOUNT_NOT_VERIFIED), clients and admins get 403.
    ("GET", "/api/v1/projects/{project_id}/slots/{slot_id}/assessment"): (DEV_ANY, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/slots/{slot_id}/assessment/attempts"): (
        DEV_ANY,
        "auth",
        True,
    ),
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/resume"): (DEV_ANY, "auth", True),
    ("GET", "/api/v1/assessment-attempts/{attempt_id}"): (DEV_ANY, "auth", True),
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/answer"): (DEV_ANY, "auth", True),
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/finish"): (DEV_ANY, "auth", True),
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/focus-events"): (DEV_ANY, "auth", True),
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/heartbeat"): (DEV_ANY, "auth", True),
    ("GET", "/api/v1/assessment-attempts/{attempt_id}/result"): (DEV_ANY, "auth", True),
    ("GET", "/api/v1/me/role-assessments"): (DEV_ANY, "auth", False),
    # Phase 10 money (D181, D183). Admins have no wallet: reading it is a 404 (allowed through
    # the gate, then "not found", hence object-scoped); depositing is a client's right only.
    ("GET", "/api/v1/wallet"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/wallet/transactions"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/wallet/deposit"): ({CLIENT}, "auth", False),
    ("POST", "/api/v1/milestones/{milestone_id}/escrow/fund"): ({CLIENT}, "auth", True),
    # The project decides: participants and admins read (404 for anyone else, D181).
    ("GET", "/api/v1/projects/{project_id}/payments"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/milestones/{milestone_id}/submissions"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/milestones/{milestone_id}/submissions"): ({DEV}, "auth", True),
    ("POST", "/api/v1/submissions/{submission_id}/approve"): ({CLIENT}, "auth", True),
    ("POST", "/api/v1/submissions/{submission_id}/request-changes"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/milestones/{milestone_id}/split"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/milestones/{milestone_id}/split"): ({DEV}, "auth", True),
    ("POST", "/api/v1/splits/{split_id}/agree"): ({DEV}, "auth", True),
    ("POST", "/api/v1/splits/{split_id}/object"): ({DEV}, "auth", True),
    ("POST", "/api/v1/disputes"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/disputes/{dispute_id}"): (ACTIVE, "auth", True),
    # Phase 12 (D266, D292–D295): parties and participants; admins read cases in /admin.
    ("GET", "/api/v1/me/disputes"): ({CLIENT, DEV}, "auth", False),
    ("GET", "/api/v1/projects/{project_id}/disputes"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/disputes/{dispute_id}/evidence/{kind}"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/statements"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/withdraw"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/escalate"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/disputes/{dispute_id}/offers"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/offers/preview"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/offers"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/offers/{offer_id}/accept"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/offers/{offer_id}/decline"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/offers/{offer_id}/withdraw"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/accept-decision"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/disputes/{dispute_id}/appeals"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/disputes/{dispute_id}/appeals"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/appeals/{appeal_id}/withdraw"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/admin/disputes/overview"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/decision-templates"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/appeals"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/claim"): ({ADMIN}, HIDDEN, True),
    # Evidence (§25.9): the manifest, verifying it, the lawful export, the retention dry run.
    ("GET", "/api/v1/admin/disputes/{dispute_id}/manifest"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/verify"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/export"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/disputes/{dispute_id}/export"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/retention/upcoming"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/assign"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/recuse"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/senior-review"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/info-requests"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/notes"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/decision/preview"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/decision"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/escalate-misconduct"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/close"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/disputes/{dispute_id}/notes"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/appeals/{appeal_id}/claim"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/appeals/{appeal_id}/decision/preview"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/appeals/{appeal_id}/decision"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/disputes"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/disputes/{dispute_id}"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/disputes/{dispute_id}/evidence/{kind}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/preview"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/disputes/{dispute_id}/resolve"): ({ADMIN}, HIDDEN, True),
    # Flags and contests (D270, D272): confirm and decide need a step-up.
    ("GET", "/api/v1/admin/flags"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/flags/{flag_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/flags/{flag_id}/confirm"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/flags/{flag_id}/dismiss"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/contests"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/contests/{contest_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/contests/{contest_id}/decide"): ({ADMIN}, HIDDEN, True),
    # Users (D275, D294): suspend, restore and inviting an admin need a step-up.
    ("GET", "/api/v1/admin/users"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/users/{user_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/users/{user_id}/suspend"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/users/{user_id}/restore"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/admins"): ({ADMIN}, HIDDEN, False),
    # Sanctions, their appeals and senior admins (D386): every write but taking an appeal needs a
    # step-up.
    ("GET", "/api/v1/admin/users/{user_id}/sanctions"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/users/{user_id}/sanctions"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/users/{user_id}/senior"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/sanctions/{sanction_id}/lift"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/sanction-appeals"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/sanction-appeals/{appeal_id}/claim"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/sanction-appeals/{appeal_id}/decision"): ({ADMIN}, HIDDEN, True),
    # Reports (D388): anyone active reports; the queue and its actions are admins'.
    ("POST", "/api/v1/reports"): (ACTIVE, "auth", True),  # a target you can't see is 404
    ("GET", "/api/v1/me/reports"): (ACTIVE, "auth", False),
    ("GET", "/api/v1/admin/reports"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/reports/{report_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/reports/{report_id}/action"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/reviews/{review_id}/hide-comment"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/review-responses/{response_id}/hide"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/verifications"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/certificates/{item_id}/verify"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/certificates/{item_id}/reject"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/external-reviews/{item_id}/verify"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/external-reviews/{item_id}/reject"): ({ADMIN}, HIDDEN, True),
    # Projects (D276): cancelling needs a step-up and an Idempotency-Key.
    ("GET", "/api/v1/admin/dashboard"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/alerts"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/settings"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/audit"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/reputation/{user_id}"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/analytics/fairness"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/skills"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/skills"): ({ADMIN}, HIDDEN, False),
    ("PATCH", "/api/v1/admin/skills/{skill_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/question-bank/import/preview"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/question-bank/import"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/question-bank.csv"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/coding-attempts"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/coding-attempts/{attempt_id}"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/coding-attempts/{attempt_id}/snapshots/{seq}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/coding-attempts/{attempt_id}/review"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/coding-attempts/{attempt_id}/void"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/coding-challenges"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/coding-challenges"): ({ADMIN}, HIDDEN, False),
    ("PATCH", "/api/v1/admin/coding-challenges/{challenge_id}"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/coding-challenges/{challenge_id}/tests"): ({ADMIN}, HIDDEN, True),
    ("PUT", "/api/v1/admin/coding-challenges/{challenge_id}/tests"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/coding-challenges/{challenge_id}/solution"): ({ADMIN}, HIDDEN, True),
    ("PUT", "/api/v1/admin/coding-challenges/{challenge_id}/solution"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/coding-challenges/{challenge_id}/verify"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/coding-challenges/{challenge_id}/activate"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/coding-challenges/{challenge_id}/deactivate"): (
        {ADMIN},
        HIDDEN,
        True,
    ),
    ("POST", "/api/v1/admin/analytics/simulate"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/analytics/simulations"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/reputation/recalculate"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/payments/summary"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/ledger/transactions"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/ledger/transactions/{transaction_id}"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/users/{user_id}/wallet"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/ledger/verify"): ({ADMIN}, HIDDEN, False),
    ("POST", "/api/v1/admin/ledger/verify"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/audit.csv"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/audit/verify"): ({ADMIN}, HIDDEN, False),
    ("PUT", "/api/v1/admin/settings"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/settings/history"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/settings/diff"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/alerts/{alert_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/alerts/{alert_id}/resolve"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/projects"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/projects/{project_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/projects/{project_id}/cancel"): ({ADMIN}, HIDDEN, True),
    # Your own earnings (developers) and your reviews waiting (clients), D191, D193.
    ("GET", "/api/v1/me/earnings"): ({DEV}, "auth", False),
    ("GET", "/api/v1/me/earnings.csv"): ({DEV}, "auth", False),
    ("GET", "/api/v1/me/awaiting-approval"): ({CLIENT}, "auth", False),
    # Phase 11 reviews (D224–D226): the project decides (404 for non-participants); admins read
    # counts and revealed reviews but never write one.
    ("GET", "/api/v1/projects/{project_id}/reviews/pending"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/reviews"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/reviews"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/reviews/{review_id}/contest"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/post-mortem"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/clients/{client_id}/reputation"): (ACTIVE, "auth", True),
    # Phase 14 (§25.3): a client's public record; only the reviewed client answers a review.
    ("GET", "/api/v1/clients/{client_id}/profile"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/clients/{client_id}/reviews"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/clients/{client_id}/payment-records"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/clients/{client_id}/reputation/history"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/reviews/{review_id}/response"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/me/search-preferences"): ({DEV}, "auth", False),
    ("PUT", "/api/v1/me/search-preferences"): ({DEV}, "auth", False),
    ("GET", "/api/v1/me/client-analytics"): ({CLIENT}, "auth", False),
    # Phase 14 (§25.5): agreements, plan changes and the payment timeline; the project decides.
    ("GET", "/api/v1/projects/{project_id}/agreement"): (ACTIVE, "auth", True),
    ("PATCH", "/api/v1/projects/{project_id}/agreement"): ({CLIENT}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/agreement/versions"): (ACTIVE, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/agreement/versions/{version}"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/agreement/accept"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/plan-changes"): (ACTIVE, "auth", True),
    ("POST", "/api/v1/projects/{project_id}/plan-changes"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/plan-changes/{change_id}/approve"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/plan-changes/{change_id}/reject"): ({CLIENT, DEV}, "auth", True),
    ("POST", "/api/v1/plan-changes/{change_id}/withdraw"): ({CLIENT, DEV}, "auth", True),
    ("GET", "/api/v1/projects/{project_id}/payments/timeline"): (ACTIVE, "auth", True),
    # Admin tools (§12): hidden from everyone else.
    ("GET", "/api/v1/admin/assessments"): ({ADMIN}, HIDDEN, False),
    ("GET", "/api/v1/admin/assessments/{attempt_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/assessments/{attempt_id}/void"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/assessments/{attempt_id}/review"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/users/{user_id}/accommodation"): ({ADMIN}, HIDDEN, True),
    ("GET", "/api/v1/admin/question-bank"): ({ADMIN}, HIDDEN, False),
    ("PATCH", "/api/v1/admin/question-bank/{question_id}"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/question-bank/{question_id}/approve"): ({ADMIN}, HIDDEN, True),
    ("POST", "/api/v1/admin/question-bank/{question_id}/retire"): ({ADMIN}, HIDDEN, True),
}

REASON_20 = "A reason of more than twenty characters."
DECISION_RECORD = {
    "summary": REASON_20,
    "evidence_considered": [{"kind": "SNAPSHOT", "ref": "SUBMISSIONS"}],
    "policy_sections": ["9.5"],
    "checklist": dict.fromkeys(CHECKS, True),
    "findings": REASON_20,
    "finding_against": "NONE",
    "explanation": "The records show what was agreed and what was delivered for this milestone.",
}
SUSPENSION: dict[str, Any] = {
    "days": 14,
    "policy_sections": ["10.4"],
    "reason": "A reason of more than fifty characters, as the policy asks for.",
    "factors": dict.fromkeys(SANCTION_FACTORS, "Weighed"),
}
BODIES: dict[tuple[str, str], dict[str, Any]] = {
    ("POST", "/api/v1/invitations/{invitation_id}/accept"): {"agreement_version": 1},
    ("PATCH", "/api/v1/projects/{project_id}/agreement"): {
        "reason": "A longer review time.",
        "review_days": 6,
    },
    ("POST", "/api/v1/projects/{project_id}/agreement/accept"): {"version": 1},
    ("POST", "/api/v1/projects/{project_id}/plan-changes"): {
        "kind": "EXTEND_MILESTONE",
        "milestone_id": str(uuid.uuid4()),
        "description": "The payment provider needs an extra review.",
        "extra_days": 2,
    },
    ("POST", "/api/v1/plan-changes/{change_id}/approve"): {},
    ("POST", "/api/v1/plan-changes/{change_id}/reject"): {},
    ("PUT", "/api/v1/projects/{project_id}/github"): {"repo_url": None},
    ("POST", "/api/v1/me/policy-acceptances"): {
        "versions": POLICY_VERSIONS,
        "accept_policy": True,
        "accept_role": True,
    },
    ("POST", "/api/v1/admin/policies"): {"kind": "NOPE"},  # no draft is left behind
    ("POST", "/api/v1/auth/otp/verify"): {"code": "123456"},
    ("POST", "/api/v1/auth/totp/confirm"): {"code": "123456"},
    ("POST", "/api/v1/auth/step-up"): {"code": "123456"},
    ("POST", "/api/v1/auth/password/change"): {
        "current_password": STRONG_PASSWORD,
        "new_password": "another strong phrase 31!",
    },
    ("PATCH", "/api/v1/me"): {"display_name": "Matrix"},
    ("PUT", "/api/v1/me/skills"): {"skills": []},
    ("PATCH", "/api/v1/me/developer-profile"): {"headline": "Matrix"},
    ("PATCH", "/api/v1/me/client-profile"): {"organization": "Matrix"},
    ("POST", "/api/v1/me/portfolio"): {"title": "Matrix"},
    ("PUT", "/api/v1/me/portfolio-order"): {"ids": [str(uuid.uuid4())]},
    ("PATCH", "/api/v1/me/portfolio/{item_id}"): {"title": "Matrix"},
    ("PATCH", "/api/v1/me/certificates/{cert_id}"): {"title": "Matrix"},
    ("POST", "/api/v1/attempts/{attempt_id}/answer"): {
        "question_id": str(uuid.uuid4()),
        "choice": 0,
    },
    ("POST", "/api/v1/projects/{project_id}/bids"): {
        "slot_id": str(uuid.uuid4()),
        "price_paisa": 1_800_000,
        "days_needed": 20,
    },
    ("POST", "/api/v1/projects/{project_id}/bids/eligibility"): {
        "slot_id": str(uuid.uuid4()),
        "price_paisa": 1_800_000,
        "days_needed": 20,
    },
    ("PATCH", "/api/v1/bids/{bid_id}"): {"price_paisa": 1_900_000},
    ("POST", "/api/v1/milestones/{milestone_id}/escrow/fund"): {"expected_gross_paisa": 100},
    ("POST", "/api/v1/projects/{project_id}/start"): {"expected_total_paisa": 0},
    ("POST", "/api/v1/wallet/deposit"): {"amount_paisa": 10_000},
    ("POST", "/api/v1/milestones/{milestone_id}/submissions"): {"description": "Done"},
    ("POST", "/api/v1/submissions/{submission_id}/approve"): {"rating": 5},
    ("POST", "/api/v1/milestones/{milestone_id}/split"): {
        "shares": [{"member_id": str(uuid.uuid4()), "share_bp": 10_000}]
    },
    ("POST", "/api/v1/splits/{split_id}/object"): {"reason": "Not fair at all, I did most."},
    ("POST", "/api/v1/disputes"): {
        "category": "SCOPE",
        "project_id": str(uuid.uuid4()),
        "description": "The client asks for work that isn't in the agreed deliverables.",
        "events": [{"date": "2026-01-05", "text": "The request in the discussion"}],
        "requested_outcome": "REVISED_SCOPE",
    },
    ("POST", "/api/v1/disputes/{dispute_id}/offers/preview"): {"outcome": {"kind": "REFUND"}},
    ("POST", "/api/v1/disputes/{dispute_id}/offers"): {
        "outcome": {"kind": "REFUND"},
        "preview_hash": "0" * 64,
    },
    ("POST", "/api/v1/disputes/{dispute_id}/appeals"): {
        "parts": ["OUTCOME"],
        "grounds": "The decision leaves out the change request that lists both screens.",
    },
    ("POST", "/api/v1/admin/disputes/{dispute_id}/claim"): {"no_conflict": True},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/export"): {"reason": "R" * 60},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/assign"): {"admin_id": str(uuid.uuid4())},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/recuse"): {"reason": REASON_20},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/senior-review"): {"reason": REASON_20},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/info-requests"): {
        "addressed_to": str(uuid.uuid4()),
        "question": REASON_20,
    },
    ("POST", "/api/v1/admin/disputes/{dispute_id}/notes"): {"body": "A note."},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/decision/preview"): {
        "outcome": {"kind": "REFUND"}
    },
    ("POST", "/api/v1/admin/disputes/{dispute_id}/decision"): {
        **DECISION_RECORD,
        "outcome": {"kind": "REFUND"},
        "preview_hash": "0" * 64,
    },
    ("POST", "/api/v1/admin/disputes/{dispute_id}/escalate-misconduct"): {
        "respondent_id": str(uuid.uuid4()),
        "item": {"kind": "SNAPSHOT", "ref": "SUBMISSIONS"},
        "description": "The file's dates don't fit the submission it is said to come from.",
    },
    ("POST", "/api/v1/admin/disputes/{dispute_id}/close"): {"note": "Done."},
    ("POST", "/api/v1/admin/appeals/{appeal_id}/claim"): {"no_conflict": True},
    ("POST", "/api/v1/admin/appeals/{appeal_id}/decision/preview"): {"outcome": {"kind": "REFUND"}},
    ("POST", "/api/v1/admin/appeals/{appeal_id}/decision"): {
        **DECISION_RECORD,
        "result": "CONFIRMED",
    },
    ("POST", "/api/v1/disputes/{dispute_id}/statements"): {"body": "My side of it."},
    ("POST", "/api/v1/admin/disputes/{dispute_id}/preview"): {
        "outcome": "NO_ACTION",
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/disputes/{dispute_id}/resolve"): {
        "outcome": "NO_ACTION",
        "reason": "A reason of more than twenty characters.",
        "preview_hash": "0" * 64,
    },
    ("POST", "/api/v1/admin/flags/{flag_id}/confirm"): {
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/flags/{flag_id}/dismiss"): {
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/contests/{contest_id}/decide"): {
        "outcome": "REJECTED",
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/users/{user_id}/suspend"): SUSPENSION,
    ("POST", "/api/v1/admin/users/{user_id}/sanctions"): {"kind": "SUSPENSION", **SUSPENSION},
    ("POST", "/api/v1/admin/users/{user_id}/senior"): {
        "senior": True,
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/sanctions/{sanction_id}/lift"): {
        "reason": "A reason of more than twenty characters."
    },
    ("POST", "/api/v1/admin/sanction-appeals/{appeal_id}/claim"): {"no_conflict": True},
    ("POST", "/api/v1/reports"): {
        "target_type": "USER",
        "target_id": "00000000-0000-4000-8000-000000000001",
        "category": "OTHER",
        "description": "A description of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/reports/{report_id}/action"): {
        "action": "NONE",
        "note": "A note of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/reviews/{review_id}/hide-comment"): {
        "report_id": "00000000-0000-4000-8000-000000000001",
        "reason_category": "ABUSE",
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/review-responses/{response_id}/hide"): {
        "report_id": "00000000-0000-4000-8000-000000000001",
        "reason_category": "ABUSE",
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/sanction-appeals/{appeal_id}/decision"): {
        "result": "REVERSED",
        "reason": "A reason of more than fifty characters, as the policy asks for.",
    },
    ("POST", "/api/v1/me/sanctions/{sanction_id}/appeal"): {
        "grounds": "A reason of more than fifty characters, as the policy asks for."
    },
    ("POST", "/api/v1/admin/users/{user_id}/restore"): {
        "reason": "A reason of more than twenty characters."
    },
    ("POST", "/api/v1/admin/admins"): {"email": "matrix@example.com", "display_name": "Matrix"},
    ("POST", "/api/v1/admin/certificates/{item_id}/verify"): {},
    ("POST", "/api/v1/admin/certificates/{item_id}/reject"): {
        "reason": "A reason of more than twenty characters."
    },
    ("POST", "/api/v1/admin/external-reviews/{item_id}/verify"): {},
    ("POST", "/api/v1/admin/external-reviews/{item_id}/reject"): {
        "reason": "A reason of more than twenty characters."
    },
    ("POST", "/api/v1/admin/projects/{project_id}/cancel"): {
        "reason": "A reason of more than twenty characters."
    },
    ("POST", "/api/v1/admin/alerts/{alert_id}/resolve"): {
        "reason": "A reason of more than twenty characters."
    },
    ("PUT", "/api/v1/admin/settings"): {
        "values": {},
        "reason": "A reason of more than twenty characters.",
    },
    ("POST", "/api/v1/admin/reputation/recalculate"): {"user_id": str(uuid.uuid4())},
    ("POST", "/api/v1/me/delete"): {"password": "wrong", "confirm": "NOPE"},
    ("POST", "/api/v1/admin/skills"): {"name": "x", "domain": "NOPE"},
    ("PATCH", "/api/v1/admin/skills/{skill_id}"): {"name": "Matrix renamed"},
    ("POST", "/api/v1/submissions/{submission_id}/request-changes"): {
        "reason": "BUGS",
        "comment": "Fix it",
        "unmet_criteria": UNMET,
    },
    ("POST", "/api/v1/reviews/{review_id}/response"): {
        "body": "Thank you. The late answer was our fault.",
    },
    ("PUT", "/api/v1/me/search-preferences"): {"client_min_rating": 4},
    ("POST", "/api/v1/reviews/{review_id}/contest"): {
        "reason": "The delay was caused by the client's late answers.",
    },
    ("POST", "/api/v1/projects/{project_id}/reviews"): {
        "kind": "DEV_TO_CLIENT",
        "reviewee_id": str(uuid.uuid4()),
        "scores": {
            "payment_reliability": 4,
            "communication": 4,
            "requirement_clarity": 4,
            "fairness": 4,
        },
        "would_work_again": True,
        "overall": 4,
    },
    ("POST", "/api/v1/projects/{project_id}/bidding-terms/preview"): {"budget_paisa": 13_000_000},
    ("PATCH", "/api/v1/projects/{project_id}/bidding-terms"): {"budget_paisa": 13_000_000},
    ("POST", "/api/v1/projects/{project_id}/slots/{slot_id}/assessment/attempts"): {
        "consent": True,
        "rules_version": 1,
    },
    ("POST", "/api/v1/coding-challenges/{challenge_id}/runs"): {"source": "print(1)"},
    ("POST", "/api/v1/coding-assessments"): {
        "skill_id": str(uuid.uuid4()),
        "accept_rules": True,
        "rules_version": 1,
    },
    ("POST", "/api/v1/coding-challenges/{challenge_id}/submissions"): {
        "attempt_id": str(uuid.uuid4()),
        "source": "print(1)",
    },
    ("PUT", "/api/v1/coding-attempts/{attempt_id}/autosave"): {"source": "print(1)"},
    ("POST", "/api/v1/coding-attempts/{attempt_id}/focus-events"): {
        "seq": 1,
        "type": "WINDOW_BLUR",
    },
    ("POST", "/api/v1/coding-attempts/{attempt_id}/heartbeat"): {
        "visible": True,
        "fullscreen": True,
    },
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/answer"): {
        "question_id": str(uuid.uuid4()),
        "choice": 0,
    },
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/focus-events"): {
        "seq": 1,
        "type": "WINDOW_BLUR",
    },
    ("POST", "/api/v1/assessment-attempts/{attempt_id}/heartbeat"): {
        "visible": True,
        "fullscreen": True,
    },
    ("POST", "/api/v1/admin/assessments/{attempt_id}/void"): {"reason": "Matrix void reason text."},
    ("POST", "/api/v1/admin/coding-attempts/{attempt_id}/void"): {
        "reason": "Matrix void reason text."
    },
    ("POST", "/api/v1/admin/users/{user_id}/accommodation"): {"extra_time_pct": 25},
    ("PATCH", "/api/v1/admin/question-bank/{question_id}"): {"text": "A matrix question?"},
}
PATH_PARAM = re.compile(r"\{[a-z_]+\}")


def _openapi_routes() -> set[tuple[str, str]]:
    app = create_app(
        Settings(
            DEVSYNC_ENV=Environment.DEVELOPMENT,
            ALLOWED_HOSTS="testserver",
            SECRET_KEY="k" * 64,
            CAPTCHA_HMAC_KEY="c" * 32,
        )
    )
    return {
        (method.upper(), path)
        for path, item in app.openapi()["paths"].items()
        for method in item
        if method in {"get", "post", "put", "patch", "delete"}
    }


def test_every_route_has_a_matrix_entry() -> None:
    routes = _openapi_routes()
    missing = routes - MATRIX.keys()
    stale = MATRIX.keys() - routes
    assert not missing, f"routes without an authorization-matrix entry: {sorted(missing)}"
    assert not stale, f"matrix entries for routes that no longer exist: {sorted(stale)}"


def _become(api: Api, role: str) -> None:
    if role == ANON:
        return
    if role == PENDING:
        api.sign_in_as("DEVELOPER", verified=False)
    else:
        api.sign_in_as({"client": "CLIENT", "developer": "DEVELOPER", "admin": "ADMIN"}[role])


# Signing out ends the session, so those two run last for each role.
_LAST = {("POST", "/api/v1/auth/logout"), ("POST", "/api/v1/auth/logout-all")}
PROTECTED = sorted(
    ((k, v) for k, v in MATRIX.items() if v[0] != EVERYONE), key=lambda kv: kv[0] in _LAST
)
# Error codes that mean "refused by the authorization gate" (anything else is business logic,
# e.g. a wrong TOTP code or a missing step-up, which proves the gate let the role through).
GATE_CODES = {
    "UNAUTHENTICATED",
    "SESSION_EXPIRED",
    "ACCOUNT_SUSPENDED",
    "ROLE_NOT_ALLOWED",
    "VERIFICATION_REQUIRED",
    "CSRF_FAILED",
}


def _code(r: Any) -> str | None:
    try:
        return str(r.json()["error"]["code"])
    except (ValueError, KeyError, TypeError):
        return None


@pytest.mark.parametrize("role", [ANON, PENDING, CLIENT, DEV, ADMIN])
def test_matrix(api: Api, role: str) -> None:
    _become(api, role)
    failures = []
    for i, ((method, path), (allowed, refusal, object_scoped)) in enumerate(PROTECTED):
        if i % 20 == 0:  # one address sends every request: keep under the per-IP limits
            api.get("/api/v1/__test__/ratelimits/reset")
        if (method, path) in _LAST:
            api.client.cookies.clear()
            _become(api, role)  # each sign-out route gets a fresh session
        url = PATH_PARAM.sub(lambda _m: str(uuid.uuid4()), path.replace("{seq}", "1"))
        body = BODIES.get((method, path))
        r = api.request(method, url, json=body) if body is not None else api.request(method, url)
        status = r.status_code
        if role in allowed:
            ok = _code(r) not in GATE_CODES and (status != 404 or object_scoped)
        elif refusal == HIDDEN:
            ok = status == 404
        elif role == ANON:
            ok = status == 401
        elif role == PENDING:
            ok = status == 403 and r.json()["error"]["code"] == "VERIFICATION_REQUIRED"
        else:
            ok = status == 403
        if not ok:
            failures.append(f"{role} {method} {path} -> {status}")
    assert not failures, failures
