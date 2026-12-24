"""Fair work and client trust (Phase 14): spec §25.1, §25.2, §25.11; D366–D420.

- Enum values for `dispute_category`, `dispute_status`, `plan_change_status` and `file_kind`, added
  in an autocommit block first (D38); four new enums; the other new kinds are text with a CHECK.
- 17 new tables and the new columns of 13 others: `alembic/sql/0021_fair_work.sql`.
- Append-only and change-once triggers. `dispute_statements`, `dispute_evidence` and
  `dispute_notes` allow one change: the retention purge of a closed case (§25.9).
- RLS ENABLE + FORCE on every new table; SYSTEM writes, except a person's own policy acceptance.
- Functions extended in place: `review_guard` (D398), `submission_guard`, `file_access`,
  `dispute_references_file`, `record_activity`, `thread_last_post`.
- Backfills: the three version 1 policies, agreements for published projects (a project already
  past TEAM_PENDING gets a `legacy` one without invented acceptances), acceptance criteria,
  `ready_at` (D401), `process_version = 1` for existing disputes, the first senior admin,
  settings version 8.
- The downgrade refuses while a table it would drop, or a row 0020 can't express, holds data.

Revision ID: 0021_fair_work
Revises: 0020_integrations
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import sqlalchemy as sa
from alembic import op

revision = "0021_fair_work"
down_revision = "0020_integrations"
branch_labels = None
depends_on = None

DML_ROLES = "devsync_app, devsync_worker"
ROOT = Path(__file__).resolve().parents[1]
SCHEMA_SQL = ROOT / "sql" / "0021_fair_work.sql"
SETTINGS_V8 = ROOT / "seed" / "platform_settings_v8.json"
POLICIES_DIR = ROOT / "seed" / "policies"
POLICY_FILES = ("rights-policy-v1.json", "terms-of-use-v1.json", "privacy-notice-v1.json")

ADDED_VALUES = {
    "dispute_category": (
        "PAYMENT", "SCOPE", "DEADLINE", "COMMUNICATION", "ABANDONMENT", "INTELLECTUAL_PROPERTY",
        "CONFIDENTIALITY", "MISCONDUCT",
    ),
    "dispute_status": ("NEGOTIATION", "SETTLED", "APPEAL_WINDOW", "APPEALED", "CLOSED"),
    "plan_change_status": ("WITHDRAWN", "EXPIRED"),
    "file_kind": ("REPORT_FILE", "CASE_EXPORT"),
}  # fmt: skip
OLD_VALUES = {
    "dispute_category": (
        "MILESTONE_QUALITY", "PAYMENT_SPLIT", "UNFAIR_REVIEW", "MEMBER_LEFT", "OTHER",
    ),
    "dispute_status": ("OPEN", "RESOLVED", "WITHDRAWN", "EVIDENCE", "UNDER_REVIEW"),
    "plan_change_status": ("PENDING", "APPROVED", "REJECTED"),
    "file_kind": (
        "PORTFOLIO_IMAGE", "CERTIFICATE", "EXTERNAL_REVIEW", "PROJECT_FILE", "DATA_EXPORT",
    ),
}  # fmt: skip
NEW_ENUMS = {
    "policy_kind": ("RIGHTS_POLICY", "TERMS_OF_USE", "PRIVACY_NOTICE"),
    "sanction_kind": ("INFORMAL_WARNING", "FORMAL_WARNING", "RESTRICTION", "SUSPENSION", "BAN"),
    "sanction_status": ("ACTIVE", "EXPIRED", "LIFTED", "OVERTURNED", "FINAL"),
    "report_status": ("RECEIVED", "UNDER_REVIEW", "ACTIONED", "NO_ACTION"),
}
# In the order they can be dropped.
NEW_TABLES = (
    "case_exports", "reports", "banned_identities", "appeals", "decision_acceptances",
    "dispute_decisions", "dispute_info_requests", "dispute_notes", "dispute_assignments",
    "settlement_offers", "user_sanctions", "review_responses", "client_reputation_history",
    "agreement_acceptances", "project_agreements", "policy_acceptances", "policy_documents",
)  # fmt: skip
NEW_COLUMNS = {
    "dispute_statements": "kind refs sha256 purged_at",
    "dispute_evidence": "sha256 purged_at",
    "disputes": "process_version stage_deadline assigned_to assigned_at senior_review events "
    "requested_text file_ids task_id linked_dispute_id held_outcome held_until closed_at closed_by "
    "closing_note sha256",
    "bids": "agreement_version",
    "reviews": "scores_version would_work_again comment_hidden comment_hidden_reason "
    "comment_hidden_by comment_hidden_at",
    "client_reputation": "category_avgs wwa_yes wwa_answers pay_on_time pay_late pay_pending "
    "pay_disputed pay_resolved open_payment_disputes display_stars last_computed_at",
    "plan_change_requests": "kind milestone_id description added_deliverables added_criteria "
    "extra_days extra_paisa respond_by responded_by responded_at response_note agreement_version",
    "milestone_submissions": "third_party_components unmet_criteria",
    "milestones": "deliverables acceptance_criteria revisions_included ready_at change_order "
    "fixed_gross_paisa",
    "discussion_threads": "kind due_at answered_at",
    "projects": "client_provides response_hours review_days funding_days notice_days ip_ownership "
    "source_code_included portfolio_use confidentiality return_or_delete_on_end "
    "confidentiality_notes extra_terms platform_fee_bp",
    "developer_profiles": "search_preferences",
    "users": "admin_senior",
}
APPEND_ONLY = (
    "policy_acceptances", "agreement_acceptances", "decision_acceptances",
    "client_reputation_history", "dispute_assignments", "dispute_decisions",
)  # fmt: skip
PURGEABLE = {"dispute_statements": "body", "dispute_evidence": "snapshot", "dispute_notes": "body"}
OLD_ACTIVITY_END = "'project.cancelled'"
LAST_POST = "last_post_at = greatest(last_post_at, NEW.created_at)"
ANSWER = (
    "answered_at = CASE WHEN kind = 'QUESTION' AND answered_at IS NULL AND EXISTS ("
    "SELECT 1 FROM projects p WHERE p.id = NEW.project_id "
    "AND (p.client_id = NEW.author_id) <> (p.client_id = created_by)) "
    "THEN NEW.created_at ELSE answered_at END"
)
NEW_ACTIVITY = (
    "'agreement.accepted', 'agreement.changed', 'plan_change.proposed', 'plan_change.decided', "
    "'question.asked', 'question.answered', 'dispute.formal', 'dispute.settled', "
    "'dispute.decided', 'dispute.appealed', 'dispute.closed'"
)

FUNCTIONS = r"""
-- §25.11: the people a case is between. An admin who opened a misconduct case isn't one (§25.6.6).
CREATE FUNCTION is_dispute_party(p_dispute uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT app_uid() IS NOT NULL AND EXISTS (
    SELECT 1 FROM disputes d
     WHERE d.id = p_dispute
       AND ((d.opened_by = app_uid() AND d.origin <> 'ADMIN')
            OR d.respondent_id = app_uid() OR d.subject_user_id = app_uid()))
$$;

-- §25.11: a developer reads the current agreement of a project they can bid on or are invited to.
CREATE FUNCTION agreement_open_to_me(p_project uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT app_uid() IS NOT NULL AND app_role() = 'DEVELOPER' AND (
    EXISTS (SELECT 1 FROM projects p WHERE p.id = p_project AND p.status = 'BIDDING')
    OR EXISTS (SELECT 1 FROM project_slots s
                WHERE s.project_id = p_project AND slot_is_reopened(s.id))
    OR EXISTS (SELECT 1 FROM team_members m
                 JOIN teams t ON t.id = m.team_id
                 JOIN invitations i ON i.team_member_id = m.id
                WHERE t.project_id = p_project AND m.developer_id = app_uid()
                  AND i.response IS NULL))
$$;

-- A published document is history: only its legal review is added, once (§25.1).
CREATE FUNCTION policy_document_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF OLD.status = 'DRAFT' THEN
    IF NEW.kind <> OLD.kind OR NEW.version <> OLD.version THEN
      RAISE EXCEPTION 'a policy keeps its kind and version' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF to_jsonb(NEW) - ARRAY['legal_review', 'legal_review_note', 'legal_reviewed_at', 'updated_at']
     IS DISTINCT FROM
     to_jsonb(OLD) - ARRAY['legal_review', 'legal_review_note', 'legal_reviewed_at', 'updated_at']
  THEN
    RAISE EXCEPTION 'a published policy never changes' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.legal_review <> 'PENDING' THEN
    RAISE EXCEPTION 'a legal review is recorded once' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER policy_documents_guard BEFORE UPDATE ON policy_documents
  FOR EACH ROW EXECUTE FUNCTION policy_document_guard();

-- The columns a row may still change are the trigger's arguments; everything else is fixed.
CREATE FUNCTION only_columns_change() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF to_jsonb(NEW) - TG_ARGV IS DISTINCT FROM to_jsonb(OLD) - TG_ARGV THEN
    RAISE EXCEPTION '% is fixed once written', TG_TABLE_NAME
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER appeals_guard BEFORE UPDATE ON appeals FOR EACH ROW
  EXECUTE FUNCTION only_columns_change('status', 'reviewer_id', 'decision_id_out', 'result',
                                       'result_reason', 'decided_at');
CREATE TRIGGER user_sanctions_guard BEFORE UPDATE ON user_sanctions FOR EACH ROW
  EXECUTE FUNCTION only_columns_change('status', 'final_at', 'lifted_reason');
CREATE TRIGGER settlement_offers_guard BEFORE UPDATE ON settlement_offers FOR EACH ROW
  EXECUTE FUNCTION only_columns_change('status', 'responded_at');
CREATE TRIGGER dispute_info_requests_guard BEFORE UPDATE ON dispute_info_requests FOR EACH ROW
  EXECUTE FUNCTION only_columns_change('status', 'answered_statement_id');
CREATE TRIGGER reports_guard BEFORE UPDATE ON reports FOR EACH ROW
  EXECUTE FUNCTION only_columns_change('status', 'handled_by', 'outcome_note', 'action',
                                       'action_ref', 'handled_at');

CREATE FUNCTION project_agreement_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF to_jsonb(NEW) - ARRAY['status', 'accepted_at']
     IS DISTINCT FROM to_jsonb(OLD) - ARRAY['status', 'accepted_at'] THEN
    RAISE EXCEPTION 'an agreement version never changes' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.accepted_at IS NOT NULL AND NEW.accepted_at IS DISTINCT FROM OLD.accepted_at THEN
    RAISE EXCEPTION 'an acceptance time is fixed' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT (NEW.status = OLD.status
          OR (OLD.status = 'PROPOSED' AND NEW.status IN ('ACCEPTED', 'SUPERSEDED'))
          OR (OLD.status = 'ACCEPTED' AND NEW.status = 'SUPERSEDED')) THEN
    RAISE EXCEPTION 'an agreement only moves forward' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER project_agreements_guard BEFORE UPDATE ON project_agreements
  FOR EACH ROW EXECUTE FUNCTION project_agreement_guard();

CREATE FUNCTION review_response_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF to_jsonb(NEW) - ARRAY['status', 'hidden_reason', 'hidden_by', 'hidden_at']
     IS DISTINCT FROM to_jsonb(OLD) - ARRAY['status', 'hidden_reason', 'hidden_by', 'hidden_at']
     OR OLD.status <> 'VISIBLE' THEN
    RAISE EXCEPTION 'a response never changes; it is hidden once'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER review_responses_guard BEFORE UPDATE ON review_responses
  FOR EACH ROW EXECUTE FUNCTION review_response_guard();

-- §25.9: evidence is append-only, except that SYSTEM may replace the text of a case that is closed
-- with one fixed sentence, once. The hash and everything else stay.
CREATE FUNCTION case_text_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, public AS $$
DECLARE
  v_removed constant text := 'Removed after the retention period';
BEGIN
  IF NOT is_system() OR OLD.purged_at IS NOT NULL OR NEW.purged_at IS NULL
     OR to_jsonb(NEW) - ARRAY[TG_ARGV[0], 'purged_at']
        IS DISTINCT FROM to_jsonb(OLD) - ARRAY[TG_ARGV[0], 'purged_at']
     OR to_jsonb(NEW) -> TG_ARGV[0] NOT IN (to_jsonb(v_removed),
                                            jsonb_build_object('removed', v_removed))
     OR NOT EXISTS (SELECT 1 FROM disputes d WHERE d.id = OLD.dispute_id AND d.status = 'CLOSED')
  THEN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END;
$$;

-- §25.7.1: only SYSTEM (the service, after its own checks) grants or revokes a senior admin.
CREATE FUNCTION senior_admin_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, public AS $$
BEGIN
  IF NEW.admin_senior IS DISTINCT FROM OLD.admin_senior
     AND NOT is_system() AND current_user <> 'devsync_migrator' THEN
    RAISE EXCEPTION 'only the system changes a senior admin'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER users_senior_admin_guard BEFORE UPDATE ON users
  FOR EACH ROW EXECUTE FUNCTION senior_admin_guard();
"""
HELPERS = ("is_dispute_party(uuid)", "agreement_open_to_me(uuid)")
TRIGGER_FUNCTIONS = (
    "policy_document_guard()", "only_columns_change()", "project_agreement_guard()",
    "review_response_guard()", "case_text_guard()", "senior_admin_guard()",
)  # fmt: skip

# Extensions of existing functions: (function, text in 0020, text in 0021).
SWAPS: tuple[tuple[str, str, str], ...] = (
    (
        "review_guard()",
        "     OR NEW.id IS DISTINCT FROM OLD.id THEN\n",
        "     OR NEW.id IS DISTINCT FROM OLD.id\n"
        "     OR NEW.scores_version IS DISTINCT FROM OLD.scores_version\n"
        "     OR NEW.would_work_again IS DISTINCT FROM OLD.would_work_again\n"
        "     OR (OLD.comment_hidden AND (NEW.comment_hidden, NEW.comment_hidden_reason,\n"
        "                                 NEW.comment_hidden_by, NEW.comment_hidden_at)\n"
        "          IS DISTINCT FROM (OLD.comment_hidden, OLD.comment_hidden_reason,\n"
        "                            OLD.comment_hidden_by, OLD.comment_hidden_at)) THEN\n",
    ),
    (
        "submission_guard()",
        "  IF (NEW.round, NEW.submitted_by, NEW.description, NEW.evidence_ids, NEW.submitted_at)\n"
        "       IS DISTINCT FROM (OLD.round, OLD.submitted_by, OLD.description, OLD.evidence_ids,\n"
        "                         OLD.submitted_at) THEN\n",
        "  IF (NEW.round, NEW.submitted_by, NEW.description, NEW.evidence_ids, NEW.submitted_at,\n"
        "      NEW.third_party_components)\n"
        "       IS DISTINCT FROM (OLD.round, OLD.submitted_by, OLD.description, OLD.evidence_ids,\n"
        "                         OLD.submitted_at, OLD.third_party_components) THEN\n",
    ),
    (
        "dispute_references_file(uuid, boolean)",
        "                        WHERE s.dispute_id = d.id AND p_file = ANY (s.file_ids)))\n",
        "                        WHERE s.dispute_id = d.id AND p_file = ANY (s.file_ids))\n"
        "            OR p_file = ANY (d.file_ids)\n"
        "            OR EXISTS (SELECT 1 FROM appeals a\n"
        "                        WHERE a.dispute_id = d.id AND p_file = ANY (a.file_ids)))\n",
    ),
    (
        "file_access(uuid)",
        "          WHEN f.kind::text = 'DATA_EXPORT'\n",
        "          WHEN f.kind::text IN ('DATA_EXPORT', 'CASE_EXPORT')\n",
    ),
    ("record_activity(uuid, text, text, uuid, uuid, jsonb, timestamptz)",
     OLD_ACTIVITY_END, f"{OLD_ACTIVITY_END}, {NEW_ACTIVITY}"),
    # §25.5.5: the first post from the other side answers a question, in the post's transaction.
    ("thread_last_post()", LAST_POST, f"{LAST_POST}, {ANSWER}"),
)  # fmt: skip

SYSTEM = "is_system()"
PLAN_INSERTS = ("milestones", "milestone_dependencies", "plan_baselines")
ADMIN = f"is_admin() OR {SYSTEM}"
READS = {
    "policy_documents": f"status = 'PUBLISHED' OR {ADMIN}",
    "policy_acceptances": f"user_id = app_uid() OR {ADMIN}",
    "project_agreements": f"is_participant(project_id) OR {ADMIN} "
    "OR (status <> 'SUPERSEDED' AND agreement_open_to_me(project_id))",
    "agreement_acceptances": f"user_id = app_uid() OR {ADMIN} OR EXISTS "  # noqa: S608 - constant DDL
    "(SELECT 1 FROM project_agreements a WHERE a.id = agreement_id "
    "AND is_participant(a.project_id))",
    "client_reputation_history": f"app_uid() IS NOT NULL OR {SYSTEM}",
    "review_responses": f"author_id = app_uid() OR {ADMIN} "  # noqa: S608 - constant DDL
    "OR EXISTS (SELECT 1 FROM reviews r WHERE r.id = review_id)",
    "settlement_offers": f"is_dispute_party(dispute_id) OR {ADMIN}",
    "dispute_assignments": ADMIN,
    "dispute_info_requests": f"addressed_to = app_uid() OR {ADMIN}",
    "dispute_notes": ADMIN,
    "dispute_decisions": f"is_dispute_party(dispute_id) OR {ADMIN}",
    "decision_acceptances": f"user_id = app_uid() OR {ADMIN} OR EXISTS "  # noqa: S608 - constant DDL
    "(SELECT 1 FROM dispute_decisions d WHERE d.id = decision_id "
    "AND is_dispute_party(d.dispute_id))",
    "appeals": f"appellant_id = app_uid() OR {ADMIN} "
    "OR (dispute_id IS NOT NULL AND is_dispute_party(dispute_id))",
    "user_sanctions": f"user_id = app_uid() OR {ADMIN}",
    "banned_identities": ADMIN,
    "reports": f"reporter_id = app_uid() OR {ADMIN}",
    "case_exports": ADMIN,
}
OWN_ACCEPTANCE = (
    "user_id = app_uid() AND role::text = app_role() AND EXISTS (SELECT 1 FROM policy_documents d "
    "WHERE d.id = document_id AND d.kind = policy_acceptances.kind "
    "AND d.version = policy_acceptances.version AND d.status = 'PUBLISHED')"
)


def _sql(statement: str) -> None:
    """Constant DDL, run as written: `op.execute` would read `:name` as a parameter, and the driver
    a single `%` as a placeholder."""
    op.get_bind().exec_driver_sql(statement.replace("%", "%%"))


def _values(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{v}'" for v in values)


def _swap(function: str, old: str, new: str) -> None:
    """Replace one passage of a function, or stop: its text must be what this migration expects."""
    ddl = (
        op.get_bind()
        .execute(sa.text("SELECT pg_get_functiondef(CAST(:f AS regprocedure))"), {"f": function})
        .scalar_one()
    )
    if ddl.count(old) != 1:
        raise RuntimeError(f"{function} is not the version this migration extends")
    _sql(ddl.replace(old, new))


# ------------------------------------------------------------------------------------- upgrade


def upgrade() -> None:
    # D38: enum values are added in their own transaction before anything uses them.
    with op.get_context().autocommit_block():
        for name, values in ADDED_VALUES.items():
            for value in values:
                op.execute(f"ALTER TYPE {name} ADD VALUE IF NOT EXISTS '{value}'")
    for name, values in NEW_ENUMS.items():
        _sql(f"CREATE TYPE {name} AS ENUM ({_values(values)})")
    _sql(SCHEMA_SQL.read_text(encoding="utf-8"))
    # Existing cases keep their path; every case opened from now on has the five stages (D380).
    _sql("ALTER TABLE disputes ALTER COLUMN process_version SET DEFAULT 2")
    _activity_types(f"{OLD_ACTIVITY_END}, {NEW_ACTIVITY}")
    _sql(FUNCTIONS)
    for function, old, new in SWAPS:
        _swap(function, old, new)
    _triggers()
    _policies_and_grants()
    _seed_policies()
    _backfill_milestones()
    _backfill_agreements()
    _seed_settings()
    _sql(
        "UPDATE users SET admin_senior = true WHERE id = (SELECT id FROM users "
        "WHERE role = 'ADMIN' AND status <> 'DELETED' ORDER BY created_at, id LIMIT 1)"
    )


def _activity_types(tail: str) -> None:
    """Widen or narrow the catalogue's CHECK, keeping the list 0019 wrote."""
    check: str = (
        op.get_bind()
        .exec_driver_sql(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conname = 'ck_activity_events_type_in_catalogue'"
        )
        .scalar_one()
    )
    names = [part.split("'")[1] for part in check.split(",")]
    kept = [n for n in names if f"'{n}'" not in NEW_ACTIVITY]
    listed = ", ".join(f"'{n}'" for n in kept)
    if not listed.endswith(OLD_ACTIVITY_END):
        raise RuntimeError("the activity catalogue is not the one this migration extends")
    listed = listed.removesuffix(OLD_ACTIVITY_END) + tail
    _sql(
        "ALTER TABLE activity_events DROP CONSTRAINT ck_activity_events_type_in_catalogue, "
        f"ADD CONSTRAINT ck_activity_events_type_in_catalogue CHECK (type IN ({listed}))"
    )


def _triggers() -> None:
    for table in APPEND_ONLY:
        _sql(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION reject_mutation()"
        )
    for table, column in PURGEABLE.items():
        if table != "dispute_notes":  # 0019 made it append-only for UPDATE too
            _sql(f"DROP TRIGGER {table}_append_only ON {table}")
        _sql(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION case_text_guard('{column}')"
        )
    # A digest never changes, but it goes when its ban is lifted or overturned (D410).
    _sql(
        "CREATE TRIGGER banned_identities_no_update BEFORE UPDATE ON banned_identities "
        "FOR EACH ROW EXECUTE FUNCTION reject_mutation()"
    )
    for table in (*NEW_TABLES, "dispute_statements", "dispute_evidence"):
        if table not in APPEND_ONLY and table != "banned_identities":
            _sql(
                f"CREATE TRIGGER {table}_no_delete BEFORE DELETE ON {table} "
                "FOR EACH ROW EXECUTE FUNCTION reject_mutation()"
            )
        if table in NEW_TABLES:
            _sql(
                f"CREATE TRIGGER {table}_no_truncate BEFORE TRUNCATE ON {table} "
                "FOR EACH STATEMENT EXECUTE FUNCTION reject_mutation()"
            )


def _policies_and_grants() -> None:
    for function in HELPERS:
        _sql(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC, devsync_readonly")
        _sql(f"GRANT EXECUTE ON FUNCTION {function} TO {DML_ROLES}")
    for function in TRIGGER_FUNCTIONS:
        _sql(f"REVOKE ALL ON FUNCTION {function} FROM PUBLIC, devsync_readonly, {DML_ROLES}")
    for table in NEW_TABLES:
        _sql(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        _sql(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        _sql(
            f"CREATE POLICY migrator_all ON {table} TO devsync_migrator "
            "USING (true) WITH CHECK (true)"
        )
        _sql(f"CREATE POLICY read_rows ON {table} FOR SELECT TO {DML_ROLES} USING ({READS[table]})")
        insert = f"({SYSTEM}) OR ({OWN_ACCEPTANCE})" if table == "policy_acceptances" else SYSTEM
        _sql(
            f"CREATE POLICY insert_rows ON {table} FOR INSERT TO {DML_ROLES} WITH CHECK ({insert})"
        )
        _sql(f"REVOKE ALL ON {table} FROM {DML_ROLES}")
        _sql(f"GRANT SELECT, INSERT ON {table} TO {DML_ROLES}")
        if table not in APPEND_ONLY:
            _sql(
                f"CREATE POLICY system_update ON {table} FOR UPDATE TO {DML_ROLES} "
                f"USING ({SYSTEM}) WITH CHECK ({SYSTEM})"
            )
            _sql(f"GRANT UPDATE ON {table} TO {DML_ROLES}")
    for table, column in PURGEABLE.items():
        if table == "dispute_notes":
            continue
        _sql(
            f"CREATE POLICY system_update ON {table} FOR UPDATE TO {DML_ROLES} "
            f"USING ({SYSTEM}) WITH CHECK ({SYSTEM})"
        )
        _sql(f"GRANT UPDATE ({column}, purged_at) ON {table} TO devsync_worker")
    # A ban that is lifted or overturned leaves no digest behind (D410).
    _sql(
        f"CREATE POLICY system_delete ON banned_identities FOR DELETE TO devsync_worker "
        f"USING ({SYSTEM})"
    )
    _sql("GRANT DELETE ON banned_identities TO devsync_worker")
    # Plan changes were the client's alone and never used (D141); both sides read them now.
    _sql("DROP POLICY client_select ON plan_change_requests")
    _sql("DROP POLICY client_write ON plan_change_requests")
    _sql(
        f"CREATE POLICY read_rows ON plan_change_requests FOR SELECT TO {DML_ROLES} "
        f"USING (is_participant(project_id) OR {ADMIN})"
    )
    _sql(
        f"CREATE POLICY system_insert ON plan_change_requests FOR INSERT TO {DML_ROLES} "
        f"WITH CHECK ({SYSTEM})"
    )
    _sql(
        f"CREATE POLICY system_update ON plan_change_requests FOR UPDATE TO {DML_ROLES} "
        f"USING ({SYSTEM}) WITH CHECK ({SYSTEM})"
    )
    # An approved plan change writes the change-order milestone, its dependency and the new
    # baseline for both sides (D423); until now only the client inserted these rows.
    for table in PLAN_INSERTS:
        _sql(
            f"CREATE POLICY system_insert ON {table} FOR INSERT TO {DML_ROLES} "
            f"WITH CHECK ({SYSTEM})"
        )


# ------------------------------------------------------------------------------------ backfills


def _sha256(value: Any) -> str:
    """The canonical hash of `app/core/canonical.py` (a test compares the two)."""

    def default(item: Any) -> str:
        if isinstance(item, datetime):
            return item.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        return item.isoformat() if isinstance(item, date) else str(item)

    text = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=default
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _seed_policies() -> None:
    insert = sa.text(
        "INSERT INTO policy_documents (kind, version, title, sections, sha256, material, status, "
        "published_at, effective_at) VALUES (CAST(:kind AS policy_kind), :version, :title, "
        "CAST(:sections AS jsonb), :sha, true, 'PUBLISHED', now(), now())"
    )
    for name in POLICY_FILES:
        doc = json.loads((POLICIES_DIR / name).read_text(encoding="utf-8"))
        op.get_bind().execute(
            insert,
            {
                "kind": doc["kind"],
                "version": doc["version"],
                "title": doc["title"],
                "sections": json.dumps(doc["sections"], ensure_ascii=False),
                "sha": _sha256({"title": doc["title"], "sections": doc["sections"]}),
            },
        )


def _seed_settings() -> None:
    op.get_bind().execute(
        sa.text(
            'INSERT INTO platform_settings (version, "values", reason) '
            "VALUES (8, CAST(:v AS jsonb), :reason)"
        ),
        {
            "v": SETTINGS_V8.read_text(encoding="utf-8"),
            "reason": "Agreement, client trust, dispute, sanction and policy defaults (D392)",
        },
    )


def _clip(text: str, low: int, high: int, fallback: str) -> str:
    text = " ".join(text.split())
    if len(text) < low:
        text = fallback
    return text if len(text) <= high else text[: high - 1].rstrip() + "…"


def _backfill_milestones() -> None:
    """One deliverable and one criterion from what the milestone already says; drafts are left for
    their owner to fill in. Then `ready_at` (§25.3.2, D401)."""
    bind = op.get_bind()
    rows = bind.exec_driver_sql(
        "SELECT m.id, m.name, m.description FROM milestones m JOIN projects p "
        "ON p.id = m.project_id WHERE p.status <> 'DRAFT'"
    ).all()
    update = sa.text(
        "UPDATE milestones SET deliverables = CAST(:d AS jsonb), "
        "acceptance_criteria = CAST(:c AS jsonb) WHERE id = :id"
    )
    for row in rows:
        what = _clip(row.name, 5, 200, f"Milestone: {row.name}")
        done = _clip(row.description, 10, 300, f"The work described as “{row.name}” is complete.")
        bind.execute(
            update,
            {
                "id": row.id,
                "d": json.dumps([{"id": "d1", "text": what}], ensure_ascii=False),
                "c": json.dumps([{"id": "c1", "text": _clip(done, 10, 300, done)}],
                                ensure_ascii=False),
            },
        )  # fmt: skip
    # Every predecessor settled while this milestone's escrow was unfunded.
    _sql(
        """
        WITH settled AS (
          SELECT d.successor_id AS id,
                 bool_and(p.status IN ('APPROVED', 'AUTO_APPROVED', 'PAID', 'REFUNDED')) AS done,
                 max(coalesce(p.approved_at, p.updated_at)) AS at
            FROM milestone_dependencies d JOIN milestones p ON p.id = d.predecessor_id
           GROUP BY d.successor_id
        )
        UPDATE milestones m SET ready_at = s.at
          FROM settled s, projects pr
         WHERE s.id = m.id AND pr.id = m.project_id AND s.done
           AND pr.status IN ('IN_PROGRESS', 'ON_HOLD', 'REVIEW_WINDOW', 'COMPLETED', 'CANCELLED')
           AND NOT EXISTS (SELECT 1 FROM escrows e
                            WHERE e.milestone_id = m.id AND e.funded_at IS NOT NULL
                              AND e.funded_at <= s.at)
        """
    )


def _backfill_agreements() -> None:
    """§25.5.2: version 1 for every published project. One that already started gets a `legacy`
    ACCEPTED version with nobody's acceptance; BIDDING, FORMING and TEAM_PENDING get PROPOSED."""
    bind = op.get_bind()
    settings = json.loads(SETTINGS_V8.read_text(encoding="utf-8"))
    active = bind.exec_driver_sql(
        'SELECT "values" FROM platform_settings ORDER BY version DESC LIMIT 1'
    ).scalar_one_or_none()
    pay = {**settings["pay"], **((active or {}).get("pay") or {})}
    fee, auto_days = int(pay["platform_fee_bp"]), int(pay["auto_approve_days"])
    _sql(f"UPDATE projects SET platform_fee_bp = {fee} WHERE status <> 'DRAFT'")  # noqa: S608 - constant DDL
    _sql(
        f"UPDATE projects SET review_days = {min(max(auto_days, 2), 7)}, "  # noqa: S608 - constant DDL
        f"funding_days = {int(settings['agreement']['legacy_funding_days'])} "
        "WHERE status IN ('IN_PROGRESS', 'ON_HOLD', 'REVIEW_WINDOW', 'COMPLETED', 'CANCELLED')"
    )
    policy_id = bind.exec_driver_sql(
        "SELECT id FROM policy_documents WHERE kind = 'RIGHTS_POLICY' AND version = 1"
    ).scalar_one()
    projects = (
        bind.exec_driver_sql(
            "SELECT p.*, b.cpm, EXISTS (SELECT 1 FROM teams t WHERE t.project_id = p.id) AS formed "
            "FROM projects p LEFT JOIN plan_baselines b ON b.id = p.current_baseline_id "
            "WHERE p.status <> 'DRAFT'"
        )
        .mappings()
        .all()
    )
    insert = sa.text(
        "INSERT INTO project_agreements (project_id, version, terms, sha256, status, legacy, "
        "policy_document_id, accepted_at) VALUES (:project, 1, CAST(:terms AS jsonb), :sha, "
        ":status, :legacy, :policy, CASE WHEN :legacy THEN now() END)"
    )
    for project in projects:
        milestones = (
            bind.execute(
                sa.text("SELECT * FROM milestones WHERE project_id = :p ORDER BY position, id"),
                {"p": project["id"]},
            )
            .mappings()
            .all()
        )
        terms = _terms(project, milestones, auto_days)
        legacy = project["status"] not in ("BIDDING", "FORMING", "TEAM_PENDING")
        bind.execute(
            insert,
            {
                "project": project["id"],
                "terms": json.dumps(terms, ensure_ascii=False),
                "sha": _sha256(terms),
                "status": "ACCEPTED" if legacy else "PROPOSED",
                "legacy": legacy,
                "policy": policy_id,
            },
        )


def _terms(project: Any, milestones: Any, auto_days: int) -> dict[str, Any]:
    """The shape of `app/schemas/agreements.AgreementTerms` (a test validates these rows)."""
    nodes = ((project["cpm"] or {}).get("nodes")) or {}
    return {
        "title": project["title"],
        "description": project["description"],
        "scope": project["requirements"],
        "client_provides": project["client_provides"],
        "budget_paisa": project["budget_paisa"],
        "platform_fee_bp": project["platform_fee_bp"],
        "start_date": project["start_date"].isoformat() if project["start_date"] else None,
        "deadline_days": project["deadline_days"],
        "review_days": project["review_days"],
        "funding_days": project["funding_days"],
        "auto_approve_days": auto_days,
        "response_hours": project["response_hours"],
        "notice_days": project["notice_days"],
        "ip_ownership": project["ip_ownership"],
        "source_code_included": project["source_code_included"],
        "portfolio_use": project["portfolio_use"],
        "confidentiality": project["confidentiality"],
        "return_or_delete_on_end": project["return_or_delete_on_end"],
        "confidentiality_notes": project["confidentiality_notes"],
        "extra_terms": project["extra_terms"],
        "policy_version": 1,
        "milestones": [
            {
                "id": str(m["id"]),
                "name": m["name"],
                "description": m["description"],
                "share_bp": m["share_bp"],
                "gross_paisa": project["budget_paisa"] * m["share_bp"] // 10_000,
                "change_order": False,
                "duration_days": m["duration_days"],
                "finish_day": (nodes.get(str(m["id"])) or {}).get("ef"),
                "deliverables": m["deliverables"],
                "acceptance_criteria": m["acceptance_criteria"],
                "revisions_included": m["revisions_included"],
            }
            for m in milestones
        ],
    }


# ----------------------------------------------------------------------------------- downgrade

# Rows that 0020 can't express, or that the downgrade would destroy.
BLOCKERS = {
    **{
        table: f"SELECT count(*) FROM {table}"  # noqa: S608 - constant DDL
        for table in NEW_TABLES
        if table not in ("policy_documents", "project_agreements")
    },
    "policy_documents": "SELECT count(*) FROM policy_documents "
    "WHERE version > 1 OR created_by IS NOT NULL OR legal_review = 'REVIEWED'",
    "project_agreements": "SELECT count(*) FROM project_agreements "
    "WHERE version > 1 OR created_by IS NOT NULL",
    "disputes": "SELECT count(*) FROM disputes WHERE process_version = 2 OR origin = 'ADMIN' "  # noqa: S608 - constant DDL
    f"OR status::text IN ({_values(ADDED_VALUES['dispute_status'])}) "
    f"OR category::text IN ({_values(ADDED_VALUES['dispute_category'])})",
    "dispute_evidence": "SELECT count(*) FROM dispute_evidence "
    "WHERE kind IN ('AGREEMENT', 'PAYMENTS') OR purged_at IS NOT NULL",
    "plan_change_requests": "SELECT count(*) FROM plan_change_requests WHERE kind IS NOT NULL",
    "milestones": "SELECT count(*) FROM milestones WHERE change_order",
    "reviews": "SELECT count(*) FROM reviews WHERE scores_version = 2 OR comment_hidden",
    "files": f"SELECT count(*) FROM files WHERE kind::text IN ({_values(ADDED_VALUES['file_kind'])})",  # noqa: S608 - constant DDL
}

OLD_CHECKS = (
    "ALTER TABLE disputes "
    "ADD CONSTRAINT ck_disputes_origin_known CHECK (origin IN ('PARTY', 'CANCELLATION')), "
    "ADD CONSTRAINT ck_disputes_member_left_subject "
    "CHECK (category <> 'MEMBER_LEFT' OR subject_user_id IS NOT NULL), "
    "ADD CONSTRAINT ck_disputes_has_deadline "
    "CHECK (status = 'OPEN' OR evidence_deadline IS NOT NULL), "
    "ADD CONSTRAINT ck_disputes_resolved_iff CHECK ((status = 'RESOLVED') = "
    "(resolved_at IS NOT NULL AND decided_by IS NOT NULL AND decision_reason IS NOT NULL "
    "AND outcome IS NOT NULL)), "
    "ADD CONSTRAINT ck_disputes_withdrawn_iff "
    "CHECK ((status = 'WITHDRAWN') = (withdrawn_at IS NOT NULL))"
)


def downgrade() -> None:
    bind = op.get_bind()
    held = {t: bind.exec_driver_sql(q).scalar_one() for t, q in BLOCKERS.items()}
    if found := {t: n for t, n in held.items() if n}:
        raise RuntimeError(
            f"0021 can't be undone while these tables hold Phase 14 records: {found}. "
            "Only a fresh or demo database may go back (make demo-reset)."
        )
    _down_functions()
    _down_disputes()
    for table, columns in NEW_COLUMNS.items():
        drops = ", ".join(f"DROP COLUMN {c}" for c in columns.split())
        _sql(f"ALTER TABLE {table} {drops}")
    _down_plan_changes()
    for table in NEW_TABLES:
        _sql(f"DROP TABLE {table}")
    for function in (*HELPERS, *TRIGGER_FUNCTIONS):
        _sql(f"DROP FUNCTION {function}")
    for name in NEW_ENUMS:
        _sql(f"DROP TYPE {name}")
    _rebuild_enum("file_kind", "files", "kind")
    _sql("ALTER TABLE platform_settings DISABLE TRIGGER platform_settings_immutable")
    _sql("DELETE FROM platform_settings WHERE version = 8")
    _sql("ALTER TABLE platform_settings ENABLE TRIGGER platform_settings_immutable")


def _down_functions() -> None:
    for function, old, new in reversed(SWAPS):
        _swap(function, new, old)
    # The migrator owns the append-only table; its guard is off for this one delete (as in 0019).
    _sql("ALTER TABLE activity_events DISABLE TRIGGER USER")
    _sql(f"DELETE FROM activity_events WHERE type IN ({NEW_ACTIVITY})")  # noqa: S608 - constant DDL
    _sql("ALTER TABLE activity_events ENABLE TRIGGER USER")
    _activity_types(OLD_ACTIVITY_END)
    _sql("DROP TRIGGER users_senior_admin_guard ON users")
    for table, column in PURGEABLE.items():
        if table == "dispute_notes":
            continue
        _sql(f"DROP TRIGGER {table}_append_only ON {table}")
        _sql(f"DROP TRIGGER {table}_no_delete ON {table}")
        _sql(
            f"CREATE TRIGGER {table}_append_only BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION reject_mutation()"
        )
        _sql(f"DROP POLICY system_update ON {table}")
        _sql(f"REVOKE UPDATE ({column}, purged_at) ON {table} FROM devsync_worker")


def _rebuild_enum(name: str, table: str, column: str, default: str | None = None) -> None:
    """PostgreSQL can't drop an enum value, so the type is made again without the new ones."""
    if default:
        _sql(f"ALTER TABLE {table} ALTER COLUMN {column} DROP DEFAULT")
    _sql(f"ALTER TYPE {name} RENAME TO {name}_0021")
    _sql(f"CREATE TYPE {name} AS ENUM ({_values(OLD_VALUES[name])})")
    _sql(f"ALTER TABLE {table} ALTER COLUMN {column} TYPE {name} USING {column}::text::{name}")
    _sql(f"DROP TYPE {name}_0021")
    if default:
        _sql(f"ALTER TABLE {table} ALTER COLUMN {column} SET DEFAULT '{default}'")


def _down_disputes() -> None:
    _sql("DROP INDEX uq_disputes_open_milestone")
    _sql("DROP INDEX uq_disputes_open_review")
    _sql("ALTER TABLE disputes " + ", ".join(
        f"DROP CONSTRAINT ck_disputes_{name}"
        for name in ("origin_known", "member_left_subject", "has_deadline", "resolved_iff",
                     "withdrawn_iff", "held_state", "closed_iff")
    ))  # fmt: skip
    _rebuild_enum("dispute_status", "disputes", "status", "OPEN")
    _rebuild_enum("dispute_category", "disputes", "category")
    _sql(OLD_CHECKS)
    for column, name in (("milestone_id", "milestone"), ("review_id", "review")):
        _sql(
            f"CREATE UNIQUE INDEX uq_disputes_open_{name} ON disputes ({column}) "
            f"WHERE {column} IS NOT NULL AND status IN ('OPEN', 'EVIDENCE', 'UNDER_REVIEW')"
        )
    _sql(
        "ALTER TABLE dispute_evidence DROP CONSTRAINT ck_dispute_evidence_kind_known, "
        "ADD CONSTRAINT ck_dispute_evidence_kind_known CHECK (kind IN ('REQUIREMENTS', "
        "'SUBMISSIONS', 'REVISIONS', 'DISCUSSION', 'APPROVALS', 'TASK_BOARD', 'CHECKINS', "
        "'SPLIT', 'REVIEW', 'GITHUB'))"
    )


def _down_plan_changes() -> None:
    _sql("DROP INDEX IF EXISTS uq_plan_change_requests_pending")
    _sql("DROP INDEX IF EXISTS ix_plan_change_requests_due")
    _rebuild_enum("plan_change_status", "plan_change_requests", "status", "PENDING")
    for table in PLAN_INSERTS:
        _sql(f"DROP POLICY system_insert ON {table}")
    for policy in ("read_rows", "system_insert", "system_update"):
        _sql(f"DROP POLICY {policy} ON plan_change_requests")
    _sql(
        f"CREATE POLICY client_select ON plan_change_requests FOR SELECT TO {DML_ROLES} "
        "USING (is_project_client(project_id) OR is_admin())"
    )
    _sql(
        f"CREATE POLICY client_write ON plan_change_requests FOR ALL TO {DML_ROLES} "
        "USING (is_project_client(project_id)) WITH CHECK (is_project_client(project_id))"
    )
