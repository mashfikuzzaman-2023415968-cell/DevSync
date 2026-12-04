"""Disputes and the admin console (Phase 12): spec §7.2, §7.7–7.8, §8, §14.12, §14.15; D265–D295.

- `dispute_status`: DECIDED renamed RESOLVED; EVIDENCE and UNDER_REVIEW added (D266). `file_kind`
  gains DATA_EXPORT (D282). Values added with ADD VALUE can't be used in the transaction that adds
  them, so both are added in an autocommit block first (D38), as 0011 and 0016 do.
- `disputes`: origin, respondent, subject, contest, blocking, resolved/withdrawn times, a foreign key
  for `review_id`; one open case per milestone and per review (partial unique indexes); a reason of
  20–2000 (D269). Open Phase 10 rows are backfilled to EVIDENCE with a snapshot "as of the
  migration" and a deadline 72 h later; two open rows on one milestone stop the migration.
- New tables: `dispute_statements` and `dispute_evidence` (append-only for every role, the migrator
  included), `coding_challenges` (§7.2 metadata, D281), `simulation_runs` (§19 E3, D280).
- New columns: `projects.on_hold_since`, `member_removal_requests.dispute_id`, the resolution of
  `platform_alerts` (D274).
- Functions replaced: `submission_guard` (DISPUTED → PENDING | CHANGES only), `file_access` (an
  admin opens a file a dispute references, even deleted; a party of that dispute a live one;
  DATA_EXPORT only by its owner), `slot_is_reopened` (+ ON_HOLD: team repair continues), the
  activity catalogue (CHECK and `record_activity`). New definers let an admin manage skills (the
  table stays without app-role write grants).
- RLS ENABLE + FORCE on every new table; SYSTEM writes disputes' rows, parties read through
  role-shaped services (D267).
- Settings v7: `alerts.auto_approval_spike` (D274).

Revision ID: 0019_disputes_admin
Revises: 0018_reviews
Create Date: 2026-12-04 10:00:00+00:00
"""

import json
from collections.abc import Sequence
from pathlib import Path

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0019_disputes_admin"
down_revision: str | None = "0018_reviews"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

DML_ROLES = "devsync_app, devsync_worker"
SEED_DIR = Path(__file__).resolve().parents[1] / "seed"
SETTINGS_V7 = SEED_DIR / "platform_settings_v7.json"

NEW_TABLES = ("dispute_statements", "dispute_evidence", "coding_challenges", "simulation_runs")
APPEND_ONLY = ("dispute_statements", "dispute_evidence")
OPEN_STATES = "'OPEN', 'EVIDENCE', 'UNDER_REVIEW'"

ACTIVITY_TYPES_0016 = (
    "'checkin.posted', 'checkin.missed', 'comment.posted', 'comment.replied', 'task.moved', "
    "'task.done', 'task.reopened', 'task.evidence_added', 'milestone.submitted', "
    "'milestone.approved', 'milestone.changes_requested', 'milestone.auto_approved', "
    "'work.started', 'blocker.reported', 'blocker.answered', 'github.pr_merged', "
    "'github.review_given', 'split.proposed', 'split.agreed', 'split.objected', 'member.left', "
    "'member.replaced'"
)
ACTIVITY_TYPES = (
    ACTIVITY_TYPES_0016
    + ", 'dispute.opened', 'dispute.statement', 'dispute.under_review', 'dispute.withdrawn', "
    "'dispute.resolved', 'project.on_hold', 'project.resumed', 'project.cancelled'"
)

RECORD_ACTIVITY_TEMPLATE = r"""
CREATE OR REPLACE FUNCTION record_activity(p_project uuid, p_type text, p_entity_type text,
                                           p_entity_id uuid, p_subject uuid, p_data jsonb,
                                           p_at timestamptz)
RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_id uuid;
BEGIN
  IF app_uid() IS NULL OR NOT is_participant(p_project) THEN
    RAISE EXCEPTION 'only a participant of the project records its activity'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_type IS NULL OR p_type NOT IN (__ACTIVITY_TYPES__) THEN
    RAISE EXCEPTION 'unknown activity type' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_subject IS NOT NULL AND NOT EXISTS (
       SELECT 1 FROM projects p WHERE p.id = p_project AND p.client_id = p_subject
       UNION ALL
       SELECT 1 FROM team_members m JOIN teams t ON t.id = m.team_id
       WHERE t.project_id = p_project AND m.developer_id = p_subject) THEN
    RAISE EXCEPTION 'the subject is not part of the project'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  INSERT INTO activity_events (project_id, actor_id, subject_id, type, entity_type, entity_id,
                               data, at)
  VALUES (p_project, app_uid(), p_subject, p_type, p_entity_type, p_entity_id,
          coalesce(p_data, '{}'::jsonb), coalesce(p_at, now()))
  RETURNING id INTO v_id;
  RETURN v_id;
END;
$$;
"""

# --------------------------------------------------------------------------- functions (new)

SUBMISSION_GUARD = r"""
-- 0017's rule, plus D266/D268: a DISPUTED submission goes back to PENDING (a withdrawal or a
-- rejected claim; decided_at/decided_by cleared, the auto-approval clock moved later) or becomes
-- CHANGES (an admin's request for a revision). Nothing else changes a decided submission.
CREATE OR REPLACE FUNCTION submission_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF (NEW.round, NEW.submitted_by, NEW.description, NEW.evidence_ids, NEW.submitted_at)
       IS DISTINCT FROM (OLD.round, OLD.submitted_by, OLD.description, OLD.evidence_ids,
                         OLD.submitted_at) THEN
    RAISE EXCEPTION 'what was submitted never changes' USING ERRCODE = 'check_violation';
  END IF;
  IF OLD.decision = 'PENDING' THEN
    RETURN NEW;
  END IF;
  IF OLD.decision = 'DISPUTED' AND NEW.decision = 'PENDING'
     AND NEW.decided_at IS NULL AND NEW.decided_by IS NULL
     AND NEW.rating IS NULL AND NEW.reason IS NULL AND NEW.comment IS NULL
     AND NEW.auto IS NOT DISTINCT FROM OLD.auto
     AND (NEW.auto_approve_at IS NULL OR OLD.auto_approve_at IS NULL
          OR NEW.auto_approve_at >= OLD.auto_approve_at) THEN
    RETURN NEW;
  END IF;
  IF OLD.decision = 'DISPUTED' AND NEW.decision = 'CHANGES'
     AND NEW.rating IS NULL AND NEW.auto = OLD.auto
     AND NEW.auto_approve_at IS NOT DISTINCT FROM OLD.auto_approve_at THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'a decided submission never changes' USING ERRCODE = 'check_violation';
END;
$$;
"""

SUBMISSION_GUARD_0017 = r"""
CREATE OR REPLACE FUNCTION submission_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF OLD.decision <> 'PENDING' THEN
    RAISE EXCEPTION 'a decided submission never changes' USING ERRCODE = 'check_violation';
  END IF;
  IF (NEW.round, NEW.submitted_by, NEW.description, NEW.evidence_ids, NEW.submitted_at)
       IS DISTINCT FROM (OLD.round, OLD.submitted_by, OLD.description, OLD.evidence_ids,
                         OLD.submitted_at) THEN
    RAISE EXCEPTION 'what was submitted never changes' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
"""

# D267: who may open a file because a dispute references it. Parties are computed from the
# dispute row (opener, respondent, subject), never from current membership, so a member who left
# opens the files of the case about them.
DISPUTE_FILE_FUNCTIONS = r"""
CREATE FUNCTION dispute_references_file(p_file uuid, p_any_party boolean) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT EXISTS (
    SELECT 1 FROM disputes d
     WHERE (EXISTS (SELECT 1 FROM dispute_evidence e
                     WHERE e.dispute_id = d.id AND p_file = ANY (e.file_ids))
            OR EXISTS (SELECT 1 FROM dispute_statements s
                        WHERE s.dispute_id = d.id AND p_file = ANY (s.file_ids)))
       AND (p_any_party
            OR app_uid() = d.opened_by OR app_uid() = d.respondent_id
            OR app_uid() = d.subject_user_id)
  )
$$;
"""

FILE_ACCESS = r"""
CREATE OR REPLACE FUNCTION file_access(p_file uuid)
RETURNS TABLE (storage_key uuid, mime_type text, original_name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT f.storage_key, f.mime_type, f.original_name
  FROM files f
  WHERE f.id = p_file
    AND CASE
          WHEN f.kind::text = 'PROJECT_FILE'
          THEN (f.deleted_at IS NULL
                AND (caller_is_system() OR is_participant(f.project_id)
                     OR dispute_references_file(f.id, false)))
               -- D147/D267: an admin opens a file a dispute references, kept even if deleted.
               OR (is_admin() AND dispute_references_file(f.id, true))
          -- D282: a data export is its owner's only; an admin can't open it.
          WHEN f.kind::text = 'DATA_EXPORT'
          THEN f.deleted_at IS NULL AND f.owner_id = app_uid()
          ELSE f.deleted_at IS NULL
               AND (f.owner_id = app_uid() OR is_admin() OR caller_is_system()
                    OR (f.kind::text = 'PORTFOLIO_IMAGE'
                        AND EXISTS (SELECT 1 FROM portfolio_images pi WHERE pi.file_id = f.id)
                        AND profile_visible(f.owner_id)))
        END
$$;
"""

FILE_ACCESS_0016 = r"""
CREATE OR REPLACE FUNCTION file_access(p_file uuid)
RETURNS TABLE (storage_key uuid, mime_type text, original_name text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT f.storage_key, f.mime_type, f.original_name
  FROM files f
  WHERE f.id = p_file AND f.deleted_at IS NULL
    AND CASE WHEN f.kind::text = 'PROJECT_FILE'
          THEN caller_is_system() OR is_participant(f.project_id)
          ELSE f.owner_id = app_uid() OR is_admin() OR caller_is_system()
               OR (f.kind::text = 'PORTFOLIO_IMAGE'
                   AND EXISTS (SELECT 1 FROM portfolio_images pi WHERE pi.file_id = f.id)
                   AND profile_visible(f.owner_id))
        END
$$;
"""

SLOT_IS_REOPENED = r"""
-- D266: team repair continues while a project is ON_HOLD, so a replacement may bid on its slot.
CREATE OR REPLACE FUNCTION slot_is_reopened(p_slot uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT EXISTS (
    SELECT 1 FROM project_slots s JOIN projects p ON p.id = s.project_id
    WHERE s.id = p_slot AND s.reopened_until > now()
      AND p.status IN ('TEAM_PENDING', 'IN_PROGRESS', 'ON_HOLD')
  )
$$;
"""

SLOT_IS_REOPENED_0015 = r"""
CREATE OR REPLACE FUNCTION slot_is_reopened(p_slot uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT EXISTS (
    SELECT 1 FROM project_slots s JOIN projects p ON p.id = s.project_id
    WHERE s.id = p_slot AND s.reopened_until > now()
      AND p.status IN ('TEAM_PENDING', 'IN_PROGRESS')
  )
$$;
"""

# D281: `skills` is RLS-exempt and 0004 revoked writes from the app roles; these definers check
# `is_admin()` inside, so only an admin's session can change the taxonomy (never delete a skill).
SKILL_FUNCTIONS = r"""
CREATE FUNCTION admin_skill_create(p_name text, p_domain skill_domain) RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_id uuid;
BEGIN
  IF NOT is_admin() THEN
    RAISE EXCEPTION 'only an admin manages skills' USING ERRCODE = 'insufficient_privilege';
  END IF;
  INSERT INTO skills (name, domain) VALUES (btrim(p_name), p_domain) RETURNING id INTO v_id;
  RETURN v_id;
END;
$$;

CREATE FUNCTION admin_skill_rename(p_id uuid, p_name text) RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF NOT is_admin() THEN
    RAISE EXCEPTION 'only an admin manages skills' USING ERRCODE = 'insufficient_privilege';
  END IF;
  UPDATE skills SET name = btrim(p_name) WHERE id = p_id;
  RETURN FOUND;
END;
$$;

CREATE FUNCTION admin_skill_set_active(p_id uuid, p_active boolean) RETURNS boolean
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF NOT is_admin() THEN
    RAISE EXCEPTION 'only an admin manages skills' USING ERRCODE = 'insufficient_privilege';
  END IF;
  UPDATE skills SET active = p_active WHERE id = p_id;
  RETURN FOUND;
END;
$$;
"""
NEW_FUNCTIONS = (
    "dispute_references_file(uuid, boolean)",
    "admin_skill_create(text, skill_domain)",
    "admin_skill_rename(uuid, text)",
    "admin_skill_set_active(uuid, boolean)",
)

TRIGGERS = "\n".join(
    f"""CREATE TRIGGER {t}_append_only BEFORE UPDATE OR DELETE ON {t}
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER {t}_no_truncate BEFORE TRUNCATE ON {t}
  FOR EACH STATEMENT EXECUTE FUNCTION reject_mutation();"""
    for t in APPEND_ONLY
)

SYSTEM = "is_system()"
POLICIES = f"""
CREATE POLICY admin_select ON dispute_statements FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR {SYSTEM});
CREATE POLICY system_insert ON dispute_statements FOR INSERT TO {DML_ROLES} WITH CHECK ({SYSTEM});

CREATE POLICY admin_select ON dispute_evidence FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR {SYSTEM});
CREATE POLICY system_insert ON dispute_evidence FOR INSERT TO {DML_ROLES} WITH CHECK ({SYSTEM});

CREATE POLICY admin_select ON coding_challenges FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR {SYSTEM});
CREATE POLICY admin_insert ON coding_challenges FOR INSERT TO {DML_ROLES}
  WITH CHECK (is_admin() OR {SYSTEM});
CREATE POLICY admin_update ON coding_challenges FOR UPDATE TO {DML_ROLES}
  USING (is_admin() OR {SYSTEM}) WITH CHECK (is_admin() OR {SYSTEM});

CREATE POLICY admin_select ON simulation_runs FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR {SYSTEM});
CREATE POLICY system_insert ON simulation_runs FOR INSERT TO {DML_ROLES} WITH CHECK ({SYSTEM});
CREATE POLICY system_update ON simulation_runs FOR UPDATE TO {DML_ROLES}
  USING ({SYSTEM}) WITH CHECK ({SYSTEM});
"""

# Two open Phase 10 disputes can share a milestone (a split objection leaves it SUBMITTED, and the
# client could then open MILESTONE_QUALITY); the unique index can't be built over them.
DUPLICATES = f"""
SELECT string_agg(id::text, ', ' ORDER BY id) FROM disputes
 WHERE status::text IN ({OPEN_STATES}) AND milestone_id IN (
   SELECT milestone_id FROM disputes
    WHERE status::text IN ({OPEN_STATES}) AND milestone_id IS NOT NULL
    GROUP BY milestone_id HAVING count(*) > 1)
"""  # noqa: S608 - constant DDL

# Phase 10 disputes (MILESTONE_QUALITY by the client, PAYMENT_SPLIT by a member): the other side
# is the team lead, else the client.
BACKFILL_DISPUTES = r"""
UPDATE disputes d
   SET respondent_id = coalesce(
         (SELECT tm.developer_id FROM team_members tm JOIN teams t ON t.id = tm.team_id
           WHERE t.project_id = d.project_id AND tm.is_lead AND tm.status = 'ACTIVE'
             AND tm.developer_id <> d.opened_by
           ORDER BY tm.id LIMIT 1),
         (SELECT p.client_id FROM projects p WHERE p.id = d.project_id))
 WHERE d.respondent_id IS NULL;

UPDATE disputes SET resolved_at = updated_at WHERE status = 'RESOLVED' AND resolved_at IS NULL;
UPDATE disputes SET withdrawn_at = updated_at WHERE status = 'WITHDRAWN' AND withdrawn_at IS NULL;
"""

# D266: an open Phase 10 dispute enters the evidence window now, with what can be read from the
# database now ("as of the migration", not "as of opening"): requirements, submissions, the split
# and an empty GitHub tab. The service writes every kind for disputes opened from Phase 12 on.
BACKFILL_EVIDENCE = r"""
INSERT INTO dispute_evidence (dispute_id, kind, snapshot, file_ids)
SELECT d.id, 'REQUIREMENTS',
       jsonb_build_object(
         'as_of', now(), 'source', 'MIGRATION', 'total', 1,
         'items', jsonb_build_array(jsonb_build_object(
           'project_title', p.title, 'project_summary', p.summary,
           'project_description', p.description,
           'milestone_id', m.id, 'milestone_name', m.name,
           'milestone_description', m.description, 'share_bp', m.share_bp,
           'duration_days', m.duration_days))),
       '{}'::uuid[]
  FROM disputes d
  JOIN projects p ON p.id = d.project_id
  LEFT JOIN milestones m ON m.id = d.milestone_id
 WHERE d.status = 'OPEN';

INSERT INTO dispute_evidence (dispute_id, kind, snapshot, file_ids)
SELECT d.id, 'SUBMISSIONS',
       jsonb_build_object(
         'as_of', now(), 'source', 'MIGRATION',
         'total', (SELECT count(*) FROM milestone_submissions s WHERE s.milestone_id = d.milestone_id),
         'items', coalesce((SELECT jsonb_agg(jsonb_build_object(
             'id', s.id, 'round', s.round, 'description', s.description,
             'evidence_ids', to_jsonb(s.evidence_ids), 'decision', s.decision,
             'rating', s.rating, 'reason', s.reason, 'comment', s.comment,
             'submitted_at', s.submitted_at, 'decided_at', s.decided_at) ORDER BY s.round)
           FROM milestone_submissions s WHERE s.milestone_id = d.milestone_id), '[]'::jsonb)),
       coalesce((SELECT array_agg(DISTINCT f.id ORDER BY f.id)
                   FROM milestone_submissions s JOIN files f ON f.id = ANY (s.evidence_ids)
                  WHERE s.milestone_id = d.milestone_id), '{}'::uuid[])
  FROM disputes d WHERE d.status = 'OPEN';

INSERT INTO dispute_evidence (dispute_id, kind, snapshot, file_ids)
SELECT d.id, 'SPLIT',
       jsonb_build_object(
         'as_of', now(), 'source', 'MIGRATION',
         'total', (SELECT count(*) FROM contribution_splits c WHERE c.milestone_id = d.milestone_id),
         -- The same item shape as `dispute_evidence._Builder.split` (names, a list of shares).
         'items', coalesce((SELECT jsonb_agg(jsonb_build_object(
             'id', c.id, 'status', c.status, 'deadline_at', c.deadline_at,
             'proposed_by', CASE WHEN c.proposed_by IS NULL THEN NULL
                                 ELSE coalesce(pu.display_name, 'Deleted user') END,
             'shares', coalesce((SELECT jsonb_agg(jsonb_build_object(
                 'member', CASE WHEN tm.developer_id IS NULL THEN NULL
                                ELSE coalesce(mu.display_name, 'Deleted user') END,
                 'member_id', sh.key, 'share_bp', (sh.value)::int) ORDER BY sh.key)
               FROM jsonb_each(c.shares) sh
               LEFT JOIN team_members tm ON tm.id = sh.key::uuid
               LEFT JOIN users mu ON mu.id = tm.developer_id), '[]'::jsonb),
             'agreed', coalesce((SELECT jsonb_agg(a ORDER BY a)
               FROM jsonb_object_keys(c.agreements) a), '[]'::jsonb)))
           FROM contribution_splits c LEFT JOIN users pu ON pu.id = c.proposed_by
          WHERE c.milestone_id = d.milestone_id), '[]'::jsonb)),
       '{}'::uuid[]
  FROM disputes d WHERE d.status = 'OPEN';

INSERT INTO dispute_evidence (dispute_id, kind, snapshot, file_ids)
SELECT d.id, 'GITHUB',
       jsonb_build_object('as_of', now(), 'source', 'MIGRATION', 'total', 0,
                          'items', '[]'::jsonb, 'note', 'GitHub evidence arrives in Phase 13.'),
       '{}'::uuid[]
  FROM disputes d WHERE d.status = 'OPEN';

UPDATE disputes
   SET status = 'EVIDENCE', evidence_deadline = now() + interval '72 hours'
 WHERE status = 'OPEN';
"""


def _rls() -> str:
    stmts = []
    for table in NEW_TABLES:
        stmts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
            f"CREATE POLICY migrator_all ON {table} TO devsync_migrator "
            "USING (true) WITH CHECK (true)",
        ]
    return ";\n".join(stmts) + ";"


def _check_duplicates() -> None:
    # A constant statement (no input reaches it); exec_driver_sql runs it as written.
    found = op.get_bind().exec_driver_sql(DUPLICATES).scalar_one_or_none()
    if found:
        raise RuntimeError(
            "Two open disputes share a milestone (only a Phase 10 test or development database "
            f"can hold them): {found}. Reseed this database (make demo-reset) and migrate again."
        )


def upgrade() -> None:
    # D38: enum values added in their own transaction before anything uses them.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE dispute_status ADD VALUE IF NOT EXISTS 'EVIDENCE'")
        op.execute("ALTER TYPE dispute_status ADD VALUE IF NOT EXISTS 'UNDER_REVIEW'")
        op.execute("ALTER TYPE file_kind ADD VALUE IF NOT EXISTS 'DATA_EXPORT'")
    op.execute("ALTER TYPE dispute_status RENAME VALUE 'DECIDED' TO 'RESOLVED'")
    _check_duplicates()
    _disputes()
    _new_tables()
    _evidence_backfill()
    _other_columns()
    _functions_rls_grants()
    _settings_v7()


def _disputes() -> None:
    op.add_column("disputes", sa.Column("contest_id", sa.UUID(), nullable=True))
    op.add_column("disputes", sa.Column("respondent_id", sa.UUID(), nullable=True))
    op.add_column("disputes", sa.Column("subject_user_id", sa.UUID(), nullable=True))
    op.add_column(
        "disputes", sa.Column("origin", sa.Text(), server_default="PARTY", nullable=False)
    )
    op.add_column(
        "disputes", sa.Column("blocking", sa.Boolean(), server_default="false", nullable=False)
    )
    op.add_column(
        "disputes",
        sa.Column("contest_filed", sa.Boolean(), server_default="false", nullable=False),
    )
    op.add_column("disputes", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("disputes", sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_disputes_review_id_reviews"), "disputes", "reviews", ["review_id"], ["id"]
    )
    op.create_foreign_key(
        op.f("fk_disputes_contest_id_review_contests"),
        "disputes", "review_contests", ["contest_id"], ["id"],
    )  # fmt: skip
    op.create_foreign_key(
        op.f("fk_disputes_respondent_id_users"), "disputes", "users", ["respondent_id"], ["id"]
    )
    op.create_foreign_key(
        op.f("fk_disputes_subject_user_id_users"), "disputes", "users", ["subject_user_id"], ["id"]
    )
    op.execute(BACKFILL_DISPUTES)
    op.alter_column("disputes", "respondent_id", nullable=False)
    op.drop_constraint(op.f("ck_disputes_decision_reason_len"), "disputes", type_="check")
    op.create_check_constraint(
        op.f("ck_disputes_decision_reason_len"),
        "disputes",
        "decision_reason IS NULL OR char_length(decision_reason) BETWEEN 20 AND 2000",
    )
    op.create_check_constraint(
        op.f("ck_disputes_origin_known"), "disputes", "origin IN ('PARTY', 'CANCELLATION')"
    )
    op.create_check_constraint(
        op.f("ck_disputes_member_left_subject"),
        "disputes",
        "category <> 'MEMBER_LEFT' OR subject_user_id IS NOT NULL",
    )
    op.create_index("ix_disputes_status_deadline", "disputes", ["status", "evidence_deadline"])
    op.create_index("ix_disputes_opened_by", "disputes", ["opened_by"])
    op.create_index("ix_disputes_respondent", "disputes", ["respondent_id"])
    op.create_index("ix_disputes_subject", "disputes", ["subject_user_id"])


def _new_tables() -> None:
    op.create_table(
        "dispute_statements",
        sa.Column("dispute_id", sa.UUID(), nullable=False),
        sa.Column("author_id", sa.UUID(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("file_ids", postgresql.ARRAY(sa.UUID()), server_default="{}", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "char_length(body) BETWEEN 1 AND 4000", name=op.f("ck_dispute_statements_body_len")
        ),
        sa.CheckConstraint(
            "cardinality(file_ids) <= 10", name=op.f("ck_dispute_statements_file_ids_max")
        ),
        sa.ForeignKeyConstraint(
            ["author_id"], ["users.id"], name=op.f("fk_dispute_statements_author_id_users")
        ),
        sa.ForeignKeyConstraint(
            ["dispute_id"],
            ["disputes.id"],
            ondelete="CASCADE",
            name=op.f("fk_dispute_statements_dispute_id_disputes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispute_statements")),
    )
    op.create_index(
        "ix_dispute_statements_dispute_created", "dispute_statements", ["dispute_id", "created_at"]
    )
    op.create_index(
        "ix_dispute_statements_file_ids", "dispute_statements", ["file_ids"],
        postgresql_using="gin",
    )  # fmt: skip
    op.create_table(
        "dispute_evidence",
        sa.Column("dispute_id", sa.UUID(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("snapshot", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("file_ids", postgresql.ARRAY(sa.UUID()), server_default="{}", nullable=False),
        sa.Column("truncated", sa.Boolean(), server_default="false", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "kind IN ('REQUIREMENTS', 'SUBMISSIONS', 'REVISIONS', 'DISCUSSION', 'APPROVALS', "
            "'TASK_BOARD', 'CHECKINS', 'SPLIT', 'REVIEW', 'GITHUB')",
            name=op.f("ck_dispute_evidence_kind_known"),
        ),
        sa.CheckConstraint(
            "octet_length(snapshot::text) <= 262144", name=op.f("ck_dispute_evidence_snapshot_size")
        ),
        sa.ForeignKeyConstraint(
            ["dispute_id"],
            ["disputes.id"],
            ondelete="CASCADE",
            name=op.f("fk_dispute_evidence_dispute_id_disputes"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_dispute_evidence")),
        sa.UniqueConstraint("dispute_id", "kind", name="uq_dispute_evidence_kind"),
    )
    op.create_index(
        "ix_dispute_evidence_file_ids", "dispute_evidence", ["file_ids"], postgresql_using="gin"
    )
    op.create_table(
        "coding_challenges",
        sa.Column("skill_id", sa.UUID(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("statement_md", sa.Text(), nullable=False),
        sa.Column("language_id", sa.Integer(), nullable=False),
        sa.Column("starter_code", sa.Text(), server_default="", nullable=False),
        sa.Column("time_limit_ms", sa.Integer(), server_default="2000", nullable=False),
        sa.Column("memory_limit_kb", sa.Integer(), server_default="128000", nullable=False),
        sa.Column("active", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "char_length(title) BETWEEN 3 AND 200", name=op.f("ck_coding_challenges_title_len")
        ),
        sa.CheckConstraint(
            "char_length(statement_md) BETWEEN 20 AND 20000",
            name=op.f("ck_coding_challenges_statement_len"),
        ),
        sa.CheckConstraint(
            "char_length(starter_code) <= 20000",
            name=op.f("ck_coding_challenges_starter_code_len"),
        ),
        sa.CheckConstraint(
            "language_id BETWEEN 1 AND 1000", name=op.f("ck_coding_challenges_language_range")
        ),
        sa.CheckConstraint(
            "time_limit_ms BETWEEN 100 AND 10000",
            name=op.f("ck_coding_challenges_time_limit_range"),
        ),
        sa.CheckConstraint(
            "memory_limit_kb BETWEEN 16000 AND 512000",
            name=op.f("ck_coding_challenges_memory_limit_range"),
        ),
        sa.ForeignKeyConstraint(
            ["skill_id"], ["skills.id"], name=op.f("fk_coding_challenges_skill_id_skills")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_coding_challenges")),
    )
    op.create_index("ix_coding_challenges_skill", "coding_challenges", ["skill_id"])
    op.create_table(
        "simulation_runs",
        sa.Column("job_id", sa.UUID(), nullable=True),
        sa.Column("requested_by", sa.UUID(), nullable=True),
        sa.Column("params", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.ForeignKeyConstraint(
            ["job_id"],
            ["jobs.id"],
            ondelete="SET NULL",
            name=op.f("fk_simulation_runs_job_id_jobs"),
        ),
        sa.ForeignKeyConstraint(
            ["requested_by"],
            ["users.id"],
            ondelete="SET NULL",
            name=op.f("fk_simulation_runs_requested_by_users"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_runs")),
    )
    op.create_index("ix_simulation_runs_created", "simulation_runs", ["created_at"])


def _evidence_backfill() -> None:
    op.execute(BACKFILL_EVIDENCE)
    op.create_check_constraint(
        op.f("ck_disputes_has_deadline"),
        "disputes",
        "status = 'OPEN' OR evidence_deadline IS NOT NULL",
    )
    op.create_check_constraint(
        op.f("ck_disputes_resolved_iff"),
        "disputes",
        "(status = 'RESOLVED') = (resolved_at IS NOT NULL AND decided_by IS NOT NULL "
        "AND decision_reason IS NOT NULL AND outcome IS NOT NULL)",
    )
    op.create_check_constraint(
        op.f("ck_disputes_withdrawn_iff"),
        "disputes",
        "(status = 'WITHDRAWN') = (withdrawn_at IS NOT NULL)",
    )
    op.create_index(
        "uq_disputes_open_milestone", "disputes", ["milestone_id"], unique=True,
        postgresql_where=sa.text(
            "milestone_id IS NOT NULL AND status IN ('OPEN', 'EVIDENCE', 'UNDER_REVIEW')"
        ),
    )  # fmt: skip
    op.create_index(
        "uq_disputes_open_review", "disputes", ["review_id"], unique=True,
        postgresql_where=sa.text(
            "review_id IS NOT NULL AND status IN ('OPEN', 'EVIDENCE', 'UNDER_REVIEW')"
        ),
    )  # fmt: skip


def _other_columns() -> None:
    op.add_column("projects", sa.Column("on_hold_since", sa.DateTime(timezone=True), nullable=True))
    op.add_column("member_removal_requests", sa.Column("dispute_id", sa.UUID(), nullable=True))
    op.create_foreign_key(
        op.f("fk_member_removal_requests_dispute_id_disputes"),
        "member_removal_requests", "disputes", ["dispute_id"], ["id"],
    )  # fmt: skip
    op.create_check_constraint(
        op.f("ck_member_removal_requests_dispute_basis"),
        "member_removal_requests",
        "(basis = 'DISPUTE') = (dispute_id IS NOT NULL)",
    )
    op.add_column("platform_alerts", sa.Column("resolved_by", sa.UUID(), nullable=True))
    op.add_column(
        "platform_alerts", sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("platform_alerts", sa.Column("resolution_reason", sa.Text(), nullable=True))
    op.create_foreign_key(
        op.f("fk_platform_alerts_resolved_by_users"),
        "platform_alerts", "users", ["resolved_by"], ["id"],
    )  # fmt: skip
    op.execute(
        "UPDATE platform_alerts SET resolved_at = updated_at "
        "WHERE status = 'RESOLVED' AND resolved_at IS NULL"
    )
    op.create_check_constraint(
        op.f("ck_platform_alerts_resolution_reason_len"),
        "platform_alerts",
        "resolution_reason IS NULL OR char_length(resolution_reason) BETWEEN 20 AND 2000",
    )
    op.create_check_constraint(
        op.f("ck_platform_alerts_resolved_has_time"),
        "platform_alerts",
        "status <> 'RESOLVED' OR resolved_at IS NOT NULL",
    )
    op.create_index(
        "ix_platform_alerts_status_severity",
        "platform_alerts",
        ["status", "severity", "created_at"],
    )


def _functions_rls_grants() -> None:
    op.execute(SUBMISSION_GUARD)
    op.execute(DISPUTE_FILE_FUNCTIONS)
    op.execute(FILE_ACCESS)
    op.execute(SLOT_IS_REOPENED)
    op.execute(SKILL_FUNCTIONS)
    op.drop_constraint(
        op.f("ck_activity_events_type_in_catalogue"), "activity_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_activity_events_type_in_catalogue"),
        "activity_events",
        f"type IN ({ACTIVITY_TYPES})",
    )
    op.execute(RECORD_ACTIVITY_TEMPLATE.replace("__ACTIVITY_TYPES__", ACTIVITY_TYPES))
    op.execute(TRIGGERS)
    for fn in NEW_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC, devsync_readonly")
    op.execute(f"GRANT EXECUTE ON FUNCTION dispute_references_file(uuid, boolean) TO {DML_ROLES}")
    op.execute(
        "GRANT EXECUTE ON FUNCTION admin_skill_create(text, skill_domain), "
        "admin_skill_rename(uuid, text), admin_skill_set_active(uuid, boolean) TO devsync_app"
    )
    op.execute("REVOKE ALL ON FUNCTION admin_skill_create(text, skill_domain), "
               "admin_skill_rename(uuid, text), admin_skill_set_active(uuid, boolean) "
               "FROM devsync_worker")  # fmt: skip
    op.execute(_rls())
    op.execute(POLICIES)
    op.execute(f"GRANT SELECT, INSERT ON {', '.join(APPEND_ONLY)} TO {DML_ROLES}")
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON coding_challenges, simulation_runs TO {DML_ROLES}")
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON {', '.join(APPEND_ONLY)} FROM {DML_ROLES}")
    op.execute(f"REVOKE DELETE, TRUNCATE ON coding_challenges, simulation_runs FROM {DML_ROLES}")


def _settings_v7() -> None:
    settings_table = sa.table(
        "platform_settings",
        sa.column("version", sa.Integer()),
        sa.column("values", postgresql.JSONB()),
        sa.column("reason", sa.Text()),
    )
    op.bulk_insert(
        settings_table,
        [{"version": 7, "values": json.loads(SETTINGS_V7.read_text(encoding="utf-8")),
          "reason": "Auto-approval spike alert threshold (D274)"}],
    )  # fmt: skip


def downgrade() -> None:
    _down_functions()
    _down_columns()
    _down_tables()
    _down_disputes()
    _down_file_kind()


def _down_functions() -> None:
    op.execute("ALTER TABLE platform_settings DISABLE TRIGGER platform_settings_immutable")
    op.execute("DELETE FROM platform_settings WHERE version = 7")
    op.execute("ALTER TABLE platform_settings ENABLE TRIGGER platform_settings_immutable")

    # Activity: the Phase 12 events go with the catalogue that names them.
    # The migrator owns the append-only table; its guard is switched off for this one delete.
    op.execute("ALTER TABLE activity_events DISABLE TRIGGER USER")
    op.execute("DELETE FROM activity_events WHERE type LIKE 'dispute.%' OR type LIKE 'project.%'")
    op.execute("ALTER TABLE activity_events ENABLE TRIGGER USER")
    op.drop_constraint(
        op.f("ck_activity_events_type_in_catalogue"), "activity_events", type_="check"
    )
    op.create_check_constraint(
        op.f("ck_activity_events_type_in_catalogue"),
        "activity_events",
        f"type IN ({ACTIVITY_TYPES_0016})",
    )
    op.execute(RECORD_ACTIVITY_TEMPLATE.replace("__ACTIVITY_TYPES__", ACTIVITY_TYPES_0016))
    op.execute(SLOT_IS_REOPENED_0015)
    op.execute(FILE_ACCESS_0016)
    op.execute(SUBMISSION_GUARD_0017)
    for fn in NEW_FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")


def _down_columns() -> None:
    op.drop_index("ix_platform_alerts_status_severity", table_name="platform_alerts")
    op.drop_constraint(
        op.f("ck_platform_alerts_resolved_has_time"), "platform_alerts", type_="check"
    )
    op.drop_constraint(
        op.f("ck_platform_alerts_resolution_reason_len"), "platform_alerts", type_="check"
    )
    op.drop_constraint(
        op.f("fk_platform_alerts_resolved_by_users"), "platform_alerts", type_="foreignkey"
    )
    op.drop_column("platform_alerts", "resolution_reason")
    op.drop_column("platform_alerts", "resolved_at")
    op.drop_column("platform_alerts", "resolved_by")
    op.execute("DELETE FROM member_removal_requests WHERE basis = 'DISPUTE'")
    op.drop_constraint(
        op.f("ck_member_removal_requests_dispute_basis"), "member_removal_requests", type_="check"
    )
    op.drop_constraint(
        op.f("fk_member_removal_requests_dispute_id_disputes"),
        "member_removal_requests", type_="foreignkey",
    )  # fmt: skip
    op.drop_column("member_removal_requests", "dispute_id")
    # A paused project returns to IN_PROGRESS: 0018 has no ON_HOLD meaning (D201).
    op.execute("UPDATE projects SET status = 'IN_PROGRESS' WHERE status = 'ON_HOLD'")
    op.drop_column("projects", "on_hold_since")


def _down_tables() -> None:
    for table in APPEND_ONLY:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_append_only ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
    op.drop_table("simulation_runs")
    op.drop_table("coding_challenges")
    op.drop_table("dispute_evidence")
    op.drop_table("dispute_statements")


def _down_disputes() -> None:
    # disputes: Phase 12's rows that 0018 can't express go (categories Phase 10 never opened, and
    # disputes without a milestone); the rest map back to OPEN / DECIDED / WITHDRAWN.
    op.execute(
        "DELETE FROM disputes WHERE milestone_id IS NULL "
        "OR category IN ('UNFAIR_REVIEW', 'MEMBER_LEFT', 'OTHER')"
    )
    op.drop_index("uq_disputes_open_review", table_name="disputes")
    op.drop_index("uq_disputes_open_milestone", table_name="disputes")
    op.drop_index("ix_disputes_subject", table_name="disputes")
    op.drop_index("ix_disputes_respondent", table_name="disputes")
    op.drop_index("ix_disputes_opened_by", table_name="disputes")
    op.drop_index("ix_disputes_status_deadline", table_name="disputes")
    for name in ("has_deadline", "resolved_iff", "withdrawn_iff", "member_left_subject",
                 "origin_known", "decision_reason_len"):  # fmt: skip
        op.drop_constraint(op.f(f"ck_disputes_{name}"), "disputes", type_="check")
    op.execute(
        "UPDATE disputes SET decision_reason = rpad(decision_reason, 20, '.') "
        "WHERE decision_reason IS NOT NULL AND char_length(decision_reason) < 20"
    )
    op.create_check_constraint(
        op.f("ck_disputes_decision_reason_len"),
        "disputes",
        "decision_reason IS NULL OR char_length(decision_reason) BETWEEN 20 AND 4000",
    )
    for fk in ("subject_user_id_users", "respondent_id_users", "contest_id_review_contests",
               "review_id_reviews"):  # fmt: skip
        op.drop_constraint(op.f(f"fk_disputes_{fk}"), "disputes", type_="foreignkey")
    for column in ("withdrawn_at", "resolved_at", "contest_filed", "blocking", "origin",
                   "subject_user_id",
                   "respondent_id", "contest_id"):  # fmt: skip
        op.drop_column("disputes", column)

    # Postgres can't drop an enum value: rebuild dispute_status (D266).
    op.drop_index("ix_disputes_project_status", table_name="disputes")
    op.execute("ALTER TABLE disputes ALTER COLUMN status DROP DEFAULT")
    op.execute("ALTER TYPE dispute_status RENAME TO dispute_status_0019")
    op.execute("CREATE TYPE dispute_status AS ENUM ('OPEN', 'DECIDED', 'WITHDRAWN')")
    op.execute(
        "ALTER TABLE disputes ALTER COLUMN status TYPE dispute_status USING (CASE status::text "
        "WHEN 'RESOLVED' THEN 'DECIDED' WHEN 'EVIDENCE' THEN 'OPEN' "
        "WHEN 'UNDER_REVIEW' THEN 'OPEN' ELSE status::text END)::dispute_status"
    )
    op.execute("DROP TYPE dispute_status_0019")
    op.execute("ALTER TABLE disputes ALTER COLUMN status SET DEFAULT 'OPEN'")
    op.create_index("ix_disputes_project_status", "disputes", ["project_id", "status"])


def _down_file_kind() -> None:
    # file_kind without DATA_EXPORT: exports are temporary copies of a user's own data.
    exports: int = (
        op.get_bind()
        .exec_driver_sql("SELECT count(*) FROM files WHERE kind::text = 'DATA_EXPORT'")
        .scalar_one()
    )
    if exports:
        op.execute("DELETE FROM files WHERE kind::text = 'DATA_EXPORT'")
    op.execute("ALTER TYPE file_kind RENAME TO file_kind_0019")
    op.execute(
        "CREATE TYPE file_kind AS ENUM "
        "('PORTFOLIO_IMAGE', 'CERTIFICATE', 'EXTERNAL_REVIEW', 'PROJECT_FILE')"
    )
    op.execute("ALTER TABLE files ALTER COLUMN kind TYPE file_kind USING kind::text::file_kind")
    op.execute("DROP TYPE file_kind_0019")
