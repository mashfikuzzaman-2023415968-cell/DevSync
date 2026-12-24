"""Wipe user-scoped demo data so `make demo-reset` can reload the seed from a clean slate.

Runs as the migrator role (it owns the tables, so TRUNCATE is allowed and is not subject to RLS)
inside the migrate container, which has `MIGRATION_DATABASE_URL`. Catalog data that the migrations
seed — skills, competencies and platform settings — has no foreign key to `users`, so it is
preserved; everything user-scoped cascades from `users`. The question bank is catalog data too,
but it names its human reviewer (`reviewed_by_user`), so a cascade would empty it: its rows are
kept across the truncate, without the reviewer link (the accounts are gone). The published policy
documents are kept the same way, without their author (D404).
"""

from __future__ import annotations

import os
import sys
import time

from psycopg.errors import DeadlockDetected
from sqlalchemy import Connection, Engine, MetaData, Table, create_engine, select, text
from sqlalchemy.exc import OperationalError

# Catalog tables with a foreign key to `users`: their rows survive the reset (statements below).
# tests/integration/test_demo_reset.py fails when another one appears, so it can't be emptied
# unnoticed.
PRESERVED = ("question_bank", "policy_documents")
# Tables with a statement-level TRUNCATE guard that the cascade reaches (their triggers are
# switched off by name in `reset`).
APPEND_ONLY = (
    "audit_log", "activity_events", "ledger_transactions", "ledger_entries", "reviews",
    "milestone_ratings", "dispute_statements", "dispute_evidence",
    # Phase 14 (migration 0021)
    "policy_documents", "policy_acceptances", "project_agreements", "agreement_acceptances",
    "client_reputation_history", "review_responses", "settlement_offers", "dispute_assignments",
    "dispute_info_requests", "dispute_notes", "dispute_decisions", "decision_acceptances",
    "appeals", "user_sanctions", "banned_identities", "reports", "case_exports",
)  # fmt: skip
# The whole ledger goes (D194). The PLATFORM and EXTERNAL accounts belong to no user, and the
# alerts and verify runs reference none, so they are named here: otherwise old balances would
# survive and the platform-wide sum (§9.12.1 invariant 5) would stop being 0.
LEDGER_TABLES = (
    "accounts", "account_balances", "ledger_transactions", "ledger_entries", "escrows",
    "payouts", "contribution_splits", "milestone_submissions", "disputes", "platform_alerts",
    "ledger_verify_runs",
)  # fmt: skip


def reset(conn: Connection) -> None:
    """Truncate every user and what cascades from them, and the whole ledger, keeping the
    preserved catalog rows; then re-create the ledger's two singleton accounts (migration 0017)."""
    # Held in memory (a few hundred rows): the migrator may not create temporary tables.
    bank = Table("question_bank", MetaData(), autoload_with=conn)
    rows = [{**row, "reviewed_by_user": None} for row in conn.execute(select(bank)).mappings()]
    # Policy versions are platform history (D404): published ones stay, without their author.
    policies = Table("policy_documents", MetaData(), autoload_with=conn)
    published = select(policies).where(policies.c.status == "PUBLISHED")
    documents = [{**row, "created_by": None} for row in conn.execute(published).mappings()]
    # The cascade reaches the append-only tables, whose triggers block TRUNCATE; disable their
    # user triggers for this transaction (the migrator owns the tables) and re-enable them.
    # Fixed statements, one per table (no SQL built from strings).
    conn.execute(text("ALTER TABLE audit_log DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE activity_events DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE ledger_transactions DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE ledger_entries DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE reviews DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE milestone_ratings DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_statements DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_evidence DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE policy_documents DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE policy_acceptances DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE project_agreements DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE agreement_acceptances DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE client_reputation_history DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE review_responses DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE settlement_offers DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_assignments DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_info_requests DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_notes DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_decisions DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE decision_acceptances DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE appeals DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE user_sanctions DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE banned_identities DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE reports DISABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE case_exports DISABLE TRIGGER USER"))
    conn.execute(text("TRUNCATE users RESTART IDENTITY CASCADE"))
    conn.execute(
        text(
            "TRUNCATE accounts, account_balances, ledger_transactions, ledger_entries, escrows, "
            "payouts, contribution_splits, milestone_submissions, disputes, platform_alerts, "
            "ledger_verify_runs CASCADE"
        )
    )
    conn.execute(text("ALTER TABLE audit_log ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE activity_events ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE ledger_transactions ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE ledger_entries ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE reviews ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE milestone_ratings ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_statements ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_evidence ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE policy_documents ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE policy_acceptances ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE project_agreements ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE agreement_acceptances ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE client_reputation_history ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE review_responses ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE settlement_offers ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_assignments ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_info_requests ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_notes ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE dispute_decisions ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE decision_acceptances ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE appeals ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE user_sanctions ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE banned_identities ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE reports ENABLE TRIGGER USER"))
    conn.execute(text("ALTER TABLE case_exports ENABLE TRIGGER USER"))
    conn.execute(text("INSERT INTO accounts (owner_type) VALUES ('PLATFORM'), ('EXTERNAL')"))
    conn.execute(
        text(
            "INSERT INTO account_balances (account_id, may_go_negative) "
            "SELECT id, owner_type = 'EXTERNAL' FROM accounts"
        )
    )
    if rows:
        conn.execute(bank.insert(), rows)
    if documents:
        conn.execute(policies.insert(), documents)


def reset_with_retries(engine: Engine, attempts: int = 5, pause: float = 1.0) -> None:
    """`reset` in one transaction. The worker's scheduled jobs may read a table while it is being
    emptied; PostgreSQL then cancels one side as a deadlock. Nothing was changed, so try again.
    Any other error, and the last deadlock, goes up (D365)."""
    for left in reversed(range(attempts)):
        try:
            with engine.begin() as conn:
                reset(conn)
            return
        except OperationalError as exc:
            if not isinstance(exc.orig, DeadlockDetected) or not left:
                raise
            print("demo-reset: a scheduled job was reading; trying again", file=sys.stderr)
            time.sleep(pause)


def main() -> int:
    url = os.environ.get("MIGRATION_DATABASE_URL")
    if not url:
        print("demo-reset: MIGRATION_DATABASE_URL is not set", file=sys.stderr)
        return 1
    engine = create_engine(url)
    reset_with_retries(engine)
    engine.dispose()
    print("demo-reset: wiped user-scoped data (skills, questions, policies and settings kept)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
