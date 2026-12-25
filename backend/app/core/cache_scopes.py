"""Every shared cache scope and the tables its value is built from (D454, D482, D493).

One table to review for leaks and staleness. `app.core.cache_tracking` records the tables each
transaction writes and, after the commit, bumps every scope listed here that depends on one of
them, so no write path (service, job, admin action, SQL function) can forget an invalidation.
`tests/unit/test_cache_scopes.py` checks that each cached loader reads only tables listed for its
scope, and that `FUNCTION_WRITES` matches the SQL functions defined in the migrations.

Never cached (D454): bids, money, disputes, reports, sanctions, notes, anything only an admin
sees, any error, and any part of a response that depends on who is asking.
"""

from __future__ import annotations

from collections.abc import Iterable

_PROJECT = frozenset({"projects", "project_slots", "skills"})
_PROFILE = frozenset({
    "users", "developer_profiles", "developer_skills", "skills", "skill_evidence",
    "portfolio_items", "portfolio_images", "certificates",
})  # fmt: skip
_REPUTATION = frozenset({"reputation_snapshots", "reputation_skill", "skills", "platform_settings"})

# scope -> tables its cached values read
SCOPES: dict[str, frozenset[str]] = {
    # `/public/projects`, plain first page (anonymous shape: no client trust).
    "public-projects": _PROJECT,
    # `/public/projects/{id}` without the caller's part (the client's name for signed-in callers).
    "public-project": _PROJECT | {"milestones", "milestone_dependencies"},
    "skills": frozenset({"skills"}),
    # `/public/developers/{id}` (PUBLIC profiles only) and its reputation summary.
    "developer-public": _PROFILE | _REPUTATION,
    # `/developers/{id}/reputation` as another user sees it (never the developer's own view).
    "developer-reputation": _REPUTATION,
    # `/clients/{id}/profile` without `is_you`.
    "client-public": frozenset(
        {
            "users",
            "client_profiles",
            "client_reputation",
            "platform_settings",
        }
    ),
    # `/projects/recommended`, per developer: the projects, the developer's skills, hours and work.
    "recommended": _PROJECT
    | {
        "developer_skills",
        "developer_profiles",
        "team_members",
        "teams",
        "milestones",
        "availability_reservations",
    },
}

# Tables whose changed rows bump one key's scope rather than a whole cache (ORM writes, seen at
# flush): a developer's bids feed only their own recommendations ("already bid", typical days).
# A bid anywhere must not empty everyone's recommendations. The application writes these tables
# only through the ORM (a unit test checks there is no SQL text writing them).
ROW_SCOPES: dict[str, tuple[str, str]] = {"bids": ("developer_id", "recommended:{}")}

# Tables a loader reads whose values are replaced by a fresh read on every request, so a cached
# copy is never shown: client stars on recommendations (`marketplace._fresh_trust`, D408).
READ_LIVE: dict[str, frozenset[str]] = {"recommended": frozenset({"client_reputation"})}

# SQL functions (migrations) that write tables, and which: their writes happen inside the
# database where statement parsing can't see them. Kept equal to the migrations by a unit test.
FUNCTION_WRITES: dict[str, frozenset[str]] = {
    "admin_skill_create": frozenset({"skills"}),
    "admin_skill_rename": frozenset({"skills"}),
    "admin_skill_set_active": frozenset({"skills"}),
    "auth_consume_email_token": frozenset({"email_tokens"}),
    "auth_create_user": frozenset({"users"}),
    "auth_record_login_failure": frozenset({"users"}),
    "comment_revision_capture": frozenset({"comment_revisions", "discussion_post_revisions"}),
    "create_slot_assessment": frozenset({"assessment_blueprints", "slot_assessments"}),
    "mark_role_attempt_reviewed": frozenset({"test_attempts"}),
    "post_transaction": frozenset(
        {
            "account_balances",
            "accounts",
            "ledger_entries",
            "ledger_transactions",
        }
    ),
    "record_activity": frozenset({"activity_events"}),
    "record_focus_event": frozenset({"test_attempts"}),
    "record_role_answer": frozenset({"test_attempts"}),
    "record_test_answer": frozenset({"test_attempts"}),
    "role_score_core": frozenset({"skill_evidence", "test_attempts"}),
    "role_touch": frozenset({"test_attempts"}),
    "rotate_attempt_token": frozenset({"test_attempts"}),
    "score_test_attempt": frozenset({"skill_evidence", "test_attempts"}),
    "start_role_attempt": frozenset({"question_bank", "test_attempts"}),
    "start_test_attempt": frozenset({"test_attempts"}),
    "thread_last_post": frozenset({"discussion_threads"}),
    "void_coding_attempt": frozenset({"coding_attempts", "skill_evidence"}),
    "void_role_attempt": frozenset({"skill_evidence"}),
}

# `users` columns whose changes show up in no cached value (sign-in bookkeeping, and `updated_at`,
# which the ORM sets on every update of the row): an UPDATE that sets only these doesn't count as
# a write to `users`.
USERS_BOOKKEEPING = frozenset({
    "last_login_at",
    "updated_at", "failed_login_count", "first_failed_login_at", "locked_until",
    "password_hash",
})  # fmt: skip

_BY_TABLE: dict[str, frozenset[str]] = {}
for _scope, _tables in SCOPES.items():
    for _table in _tables:
        _BY_TABLE[_table] = _BY_TABLE.get(_table, frozenset()) | {_scope}


def scopes_for(tables: Iterable[str]) -> set[str]:
    """The scopes to bump after a commit that wrote `tables`."""
    out: set[str] = set()
    for table in tables:
        out |= _BY_TABLE.get(table, frozenset())
    return out
