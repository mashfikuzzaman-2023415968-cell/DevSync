"""`make demo-reset` (scripts/demo_reset.py): user data goes, catalog data stays (D73, D75)."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, func, select, table, text

from scripts.demo_reset import LEDGER_TABLES, PRESERVED, reset

pytestmark = pytest.mark.integration

# Tables whose rows belong to users (or their projects): the reset is meant to empty them.
USER_SCOPED = {
    "audit_log", "availability_reservations", "bids", "certificates", "client_profiles",
    "developer_profiles", "developer_skills", "devices_seen", "email_tokens", "external_reviews",
    "files", "formation_runs", "idempotency_keys", "jobs", "notifications", "otp_codes",
    "plan_baselines", "team_members", "lead_change_requests", "member_removal_requests",
    "plan_change_requests", "portfolio_items", "projects", "recovery_codes",
    "reputation_history", "reputation_log", "reputation_skill", "reputation_snapshots", "sessions",
    "skill_evidence", "test_attempts", "totp_credentials",
    "user_accommodations",
    # Phase 9 workspace (D141): tasks, evidence, talk, events and preferences go with their users.
    "activity_events", "comments", "discussion_posts", "discussion_threads",
    "notification_preferences", "task_evidence", "tasks",
    # Phase 10 money (D194): wallets, the ledger, review and payouts go with their users; the
    # reset also empties the rest of the ledger by name (LEDGER_TABLES).
    "accounts", "contribution_splits", "disputes", "ledger_transactions",
    "milestone_submissions", "payouts",
    # Phase 11 reviews (D223): reviews, contests, ratings, trust, flags and client reputation.
    "client_reputation", "integrity_flags", "milestone_ratings", "review_contests",
    "review_expectations", "reviewer_trust", "reviews",
    # Phase 12 (D266, D274, D280): statements, evidence, alerts resolved by an admin, simulations.
    "dispute_statements", "platform_alerts", "simulation_runs",
    # Phase 13 (D318, D331): coding attempts and GitHub data; challenges are content and stay.
    "coding_attempts", "github_events", "github_stats",
    # Phase 14 (migration 0021): acceptances, agreements, cases, sanctions and reports.
    "agreement_acceptances", "appeals", "case_exports", "client_reputation_history",
    "decision_acceptances", "dispute_assignments", "dispute_decisions", "dispute_info_requests",
    "dispute_notes", "policy_acceptances", "project_agreements", "reports", "review_responses",
    "settlement_offers", "user_sanctions",
}  # fmt: skip

REFERENCING_USERS = text(
    "SELECT DISTINCT tc.table_name FROM information_schema.table_constraints tc "
    "JOIN information_schema.constraint_column_usage ccu "
    "ON ccu.constraint_name = tc.constraint_name "
    "WHERE tc.constraint_type = 'FOREIGN KEY' AND ccu.table_name = 'users'"
)
CATALOG_COUNTS = text(
    "SELECT (SELECT count(*) FROM question_bank), (SELECT count(*) FROM skills), "
    "(SELECT count(*) FROM competencies), (SELECT count(*) FROM platform_settings)"
)


def test_every_table_that_references_users_is_classified(migrated: str) -> None:
    """A new table with a foreign key to users would be emptied by the cascade: it must be
    either user data or a preserved catalog table, decided on purpose."""
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tables = {row[0] for row in conn.execute(REFERENCING_USERS)}
    engine.dispose()
    assert tables - USER_SCOPED == set(PRESERVED)


def test_reset_keeps_the_catalog_and_empties_user_data(migrated: str) -> None:
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            before = conn.execute(CATALOG_COUNTS).one()
            assert before[0] > 0
            reset(conn)
            assert conn.execute(CATALOG_COUNTS).one() == before
            assert conn.execute(text("SELECT count(*) FROM users")).scalar_one() == 0
            unlinked = "SELECT count(*) FROM question_bank WHERE reviewed_by_user IS NOT NULL"
            assert conn.execute(text(unlinked)).scalar_one() == 0
        finally:
            tx.rollback()  # the test database keeps its users
    engine.dispose()


def test_reset_empties_the_whole_ledger_and_keeps_the_two_singletons(migrated: str) -> None:
    """D194: nothing of the old ledger survives (not even the PLATFORM and EXTERNAL balances,
    which belong to no user), so the platform-wide sum is 0 again; the singletons come back."""
    engine = create_engine(migrated)
    with engine.connect() as conn:
        tx = conn.begin()
        try:
            reset(conn)
            for name in LEDGER_TABLES:
                expected = 2 if name in ("accounts", "account_balances") else 0
                count = conn.execute(select(func.count()).select_from(table(name))).scalar_one()
                assert count == expected, name
            singletons = conn.execute(
                text(
                    "SELECT a.owner_type::text, b.balance_paisa, b.may_go_negative "
                    "FROM accounts a JOIN account_balances b ON b.account_id = a.id "
                    "ORDER BY 1"
                )
            ).all()
            assert [tuple(r) for r in singletons] == [("EXTERNAL", 0, True), ("PLATFORM", 0, False)]
            # The append-only guards are back on after the reset.
            enabled = conn.execute(
                text(
                    "SELECT count(*) FROM pg_trigger WHERE NOT tgisinternal AND tgenabled = 'D' "
                    "AND tgrelid::regclass::text IN ('ledger_entries', 'ledger_transactions')"
                )
            ).scalar_one()
            assert enabled == 0
        finally:
            tx.rollback()
    engine.dispose()
