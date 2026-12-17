"""Reviews, review integrity and client reputation (Phase 11): spec §7.7, §8, §9.14–9.15,
§14.11, §14.15; D223–D253.

- Tables: review_expectations (D250), reviews, review_contests, milestone_ratings (append-only),
  reviewer_trust, client_reputation, integrity_flags (D251); review-window columns on projects;
  bids.network_hash (D252); one PLATFORM reputation_history row per developer and project (D228).
- `reviews` content is immutable for every role, the migrator included (§14.11, D225): a trigger
  refuses UPDATE of scores, overall, comment, reviewer, reviewee, kind and project, and any DELETE
  or TRUNCATE. Only SYSTEM changes visibility (HIDDEN → VISIBLE only), weight, flags and status.
  A new review is HIDDEN and ACTIVE and its kind is the expected pair's.
- RLS (ENABLE + FORCE): a review is read by its reviewer, by the project's participants once
  VISIBLE, by admins and SYSTEM (§14.15); writes are SYSTEM's after the service's checks (D254).
  Expectations and milestone ratings (never blind, D227) for participants; contests for the
  reviewee, the reviewer and admins; trust and flags for admins; client reputation for any
  signed-in user. SYSTEM writes everything.
- Backfills: window dates for REVIEW_WINDOW projects (opened now, D224) with their expected pairs;
  milestone ratings from decided submissions (D227).

Revision ID: 0018_reviews
Revises: 0017_money
Create Date: 2026-12-01 05:08:07.938341+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0018_reviews"
down_revision: str | None = "0017_money"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DML_ROLES = "devsync_app, devsync_worker"

TABLES = (
    "review_expectations",
    "reviews",
    "review_contests",
    "milestone_ratings",
    "reviewer_trust",
    "client_reputation",
    "integrity_flags",
)

ENUMS = (
    "review_kind",
    "review_visibility",
    "review_status",
    "contest_status",
    "flag_rule",
    "flag_status",
)

TRIGGERS = r"""
-- §14.11: a review's content never changes after submission, for any role (D225).
CREATE FUNCTION review_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    IF NEW.visibility <> 'HIDDEN' OR NEW.status <> 'ACTIVE' THEN
      RAISE EXCEPTION 'a new review is hidden and active' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM review_expectations e
                    WHERE e.project_id = NEW.project_id AND e.reviewer_id = NEW.reviewer_id
                      AND e.reviewee_id = NEW.reviewee_id AND e.kind = NEW.kind) THEN
      RAISE EXCEPTION 'review kind does not match the expected pair'
        USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF NEW.scores IS DISTINCT FROM OLD.scores OR NEW.overall IS DISTINCT FROM OLD.overall
     OR NEW.comment IS DISTINCT FROM OLD.comment OR NEW.reviewer_id IS DISTINCT FROM OLD.reviewer_id
     OR NEW.reviewee_id IS DISTINCT FROM OLD.reviewee_id OR NEW.kind IS DISTINCT FROM OLD.kind
     OR NEW.project_id IS DISTINCT FROM OLD.project_id OR NEW.created_at IS DISTINCT FROM OLD.created_at
     OR NEW.id IS DISTINCT FROM OLD.id THEN
    RAISE EXCEPTION 'reviews are immutable after submission' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF NOT is_system() THEN
    RAISE EXCEPTION 'only the system changes a review''s state' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.visibility = 'VISIBLE' AND NEW.visibility = 'HIDDEN' THEN
    RAISE EXCEPTION 'a revealed review stays revealed' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER reviews_guard BEFORE INSERT OR UPDATE ON reviews
  FOR EACH ROW EXECUTE FUNCTION review_guard();
CREATE TRIGGER reviews_no_delete BEFORE DELETE ON reviews
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER reviews_no_truncate BEFORE TRUNCATE ON reviews
  FOR EACH STATEMENT EXECUTE FUNCTION reject_mutation();

-- A contest's claim is fixed once sent; only its decision is written later (D226).
CREATE FUNCTION contest_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF NEW.review_id IS DISTINCT FROM OLD.review_id OR NEW.project_id IS DISTINCT FROM OLD.project_id
     OR NEW.opened_by IS DISTINCT FROM OLD.opened_by OR NEW.reason IS DISTINCT FROM OLD.reason
     OR NEW.evidence_ids IS DISTINCT FROM OLD.evidence_ids
     OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'a contest is immutable after it is sent' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status <> 'OPEN' THEN
    RAISE EXCEPTION 'a decided contest is final' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER review_contests_guard BEFORE UPDATE ON review_contests
  FOR EACH ROW EXECUTE FUNCTION contest_guard();
CREATE TRIGGER review_contests_no_delete BEFORE DELETE ON review_contests
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();

-- §7.7: milestone ratings are append-only (D227).
CREATE TRIGGER milestone_ratings_append_only BEFORE UPDATE OR DELETE ON milestone_ratings
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER milestone_ratings_no_truncate BEFORE TRUNCATE ON milestone_ratings
  FOR EACH STATEMENT EXECUTE FUNCTION reject_mutation();

-- A flag is decided once (§8 Integrity flag: OPEN → CONFIRMED | DISMISSED).
CREATE FUNCTION flag_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
BEGIN
  IF NEW.rule IS DISTINCT FROM OLD.rule OR NEW.subject_key IS DISTINCT FROM OLD.subject_key
     OR NEW.subject_ids IS DISTINCT FROM OLD.subject_ids
     OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
    RAISE EXCEPTION 'a flag''s rule and subjects are fixed' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF OLD.status <> 'OPEN' THEN
    RAISE EXCEPTION 'a decided flag is final' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER integrity_flags_guard BEFORE UPDATE ON integrity_flags
  FOR EACH ROW EXECUTE FUNCTION flag_guard();
CREATE TRIGGER integrity_flags_no_delete BEFORE DELETE ON integrity_flags
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
"""

TRIGGER_FUNCTIONS = ("review_guard()", "contest_guard()", "flag_guard()")

READ = "is_participant(project_id) OR is_admin() OR is_system()"
SYSTEM_WRITE = "is_system()"
POLICIES = f"""
CREATE POLICY review_select ON review_expectations FOR SELECT TO {DML_ROLES} USING ({READ});
CREATE POLICY system_insert ON review_expectations FOR INSERT TO {DML_ROLES}
  WITH CHECK ({SYSTEM_WRITE});

-- §14.15 reviews row: the reviewer always; participants only once VISIBLE; admins; SYSTEM.
CREATE POLICY review_select ON reviews FOR SELECT TO {DML_ROLES}
  USING (reviewer_id = app_uid()
         OR (visibility = 'VISIBLE' AND is_participant(project_id))
         OR is_admin() OR is_system());
CREATE POLICY system_insert ON reviews FOR INSERT TO {DML_ROLES} WITH CHECK ({SYSTEM_WRITE});
CREATE POLICY system_update ON reviews FOR UPDATE TO {DML_ROLES}
  USING ({SYSTEM_WRITE}) WITH CHECK ({SYSTEM_WRITE});

CREATE POLICY contest_select ON review_contests FOR SELECT TO {DML_ROLES}
  USING (opened_by = app_uid() OR is_admin() OR is_system()
         OR EXISTS (SELECT 1 FROM reviews r WHERE r.id = review_id AND r.reviewer_id = app_uid()));
CREATE POLICY system_insert ON review_contests FOR INSERT TO {DML_ROLES}
  WITH CHECK ({SYSTEM_WRITE});
CREATE POLICY system_update ON review_contests FOR UPDATE TO {DML_ROLES}
  USING ({SYSTEM_WRITE}) WITH CHECK ({SYSTEM_WRITE});

-- Milestone ratings are never blind (D227).
CREATE POLICY rating_select ON milestone_ratings FOR SELECT TO {DML_ROLES} USING ({READ});
CREATE POLICY system_insert ON milestone_ratings FOR INSERT TO {DML_ROLES}
  WITH CHECK ({SYSTEM_WRITE});

CREATE POLICY admin_select ON reviewer_trust FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR is_system());
CREATE POLICY system_insert ON reviewer_trust FOR INSERT TO {DML_ROLES}
  WITH CHECK ({SYSTEM_WRITE});
CREATE POLICY system_update ON reviewer_trust FOR UPDATE TO {DML_ROLES}
  USING ({SYSTEM_WRITE}) WITH CHECK ({SYSTEM_WRITE});

CREATE POLICY signed_in_select ON client_reputation FOR SELECT TO {DML_ROLES}
  USING (app_uid() IS NOT NULL OR is_system());
CREATE POLICY system_insert ON client_reputation FOR INSERT TO {DML_ROLES}
  WITH CHECK ({SYSTEM_WRITE});
CREATE POLICY system_update ON client_reputation FOR UPDATE TO {DML_ROLES}
  USING ({SYSTEM_WRITE}) WITH CHECK ({SYSTEM_WRITE});

CREATE POLICY admin_select ON integrity_flags FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR is_system());
CREATE POLICY system_insert ON integrity_flags FOR INSERT TO {DML_ROLES}
  WITH CHECK ({SYSTEM_WRITE});
CREATE POLICY system_update ON integrity_flags FOR UPDATE TO {DML_ROLES}
  USING ({SYSTEM_WRITE}) WITH CHECK ({SYSTEM_WRITE});
"""  # noqa: S608 - DDL from constants

# REVIEW_WINDOW projects already in a database (D224): the window opens now, with the expected
# pairs from the members ACTIVE now. Decided submissions become milestone ratings (D227): the
# developers are the milestone's latest split's members, else the team's ACTIVE members.
BACKFILL = r"""
UPDATE projects p
   SET review_window_opens_at = now(),
       review_window_closes_at = now() + make_interval(days => coalesce(
         (SELECT (s."values" -> 'review' ->> 'window_days')::int FROM platform_settings s
           ORDER BY s.version DESC LIMIT 1), 7))
 WHERE p.status = 'REVIEW_WINDOW' AND p.review_window_opens_at IS NULL;

WITH members AS (
  SELECT t.project_id, m.developer_id
    FROM team_members m JOIN teams t ON t.id = m.team_id
    JOIN projects p ON p.id = t.project_id
   WHERE p.status = 'REVIEW_WINDOW' AND m.status = 'ACTIVE'
)
INSERT INTO review_expectations (project_id, reviewer_id, reviewee_id, kind)
SELECT p.id, p.client_id, m.developer_id, 'CLIENT_TO_DEV'::review_kind
  FROM projects p JOIN members m ON m.project_id = p.id
UNION ALL
SELECT p.id, m.developer_id, p.client_id, 'DEV_TO_CLIENT'::review_kind
  FROM projects p JOIN members m ON m.project_id = p.id
UNION ALL
SELECT a.project_id, a.developer_id, b.developer_id, 'DEV_TO_DEV'::review_kind
  FROM members a JOIN members b ON a.project_id = b.project_id AND a.developer_id <> b.developer_id
ON CONFLICT (project_id, reviewer_id, reviewee_id) DO NOTHING;

INSERT INTO milestone_ratings (submission_id, project_id, milestone_id, client_id, developer_ids,
                               rating, at)
SELECT s.id, s.project_id, s.milestone_id, p.client_id,
       coalesce(
         (SELECT array_agg(tm.developer_id ORDER BY tm.developer_id)
            FROM team_members tm
           WHERE tm.id = ANY ((SELECT cs.members FROM contribution_splits cs
                                WHERE cs.milestone_id = s.milestone_id
                                ORDER BY cs.created_at DESC, cs.id DESC LIMIT 1)::uuid[])),
         (SELECT array_agg(tm.developer_id ORDER BY tm.developer_id)
            FROM team_members tm JOIN teams t ON t.id = tm.team_id
           WHERE t.project_id = s.project_id AND tm.status = 'ACTIVE')),
       s.rating, s.decided_at
  FROM milestone_submissions s JOIN projects p ON p.id = s.project_id
 WHERE s.decision IN ('APPROVED', 'AUTO_APPROVED') AND s.rating IS NOT NULL
   AND s.decided_at IS NOT NULL
ON CONFLICT (submission_id) DO NOTHING;
"""


def _rls() -> str:
    stmts = []
    for table in TABLES:
        stmts += [
            f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY",
            f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY",
            f"CREATE POLICY migrator_all ON {table} TO devsync_migrator "
            "USING (true) WITH CHECK (true)",
        ]
    return ";\n".join(stmts) + ";"


def _apply() -> None:
    op.execute(TRIGGERS)
    for fn in TRIGGER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC, {DML_ROLES}, devsync_readonly")
    op.execute(_rls())
    op.execute(POLICIES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE ON {', '.join(TABLES)} TO {DML_ROLES}")
    op.execute(f"REVOKE DELETE, TRUNCATE ON {', '.join(TABLES)} FROM {DML_ROLES}")
    op.execute(f"REVOKE UPDATE ON review_expectations, milestone_ratings FROM {DML_ROLES}")
    op.execute(
        "ALTER TABLE reputation_history ADD CONSTRAINT ck_reputation_history_platform_has_project "
        "CHECK (source <> 'PLATFORM' OR project_id IS NOT NULL)"
    )
    op.execute(BACKFILL)


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "client_reputation",
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("avg_rating", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column(
            "rating_weight", sa.Numeric(precision=8, scale=4), server_default="0", nullable=False
        ),
        sa.Column("on_time_approval_rate", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("dispute_rate", sa.Numeric(precision=5, scale=4), nullable=True),
        sa.Column("completed_projects", sa.Integer(), server_default="0", nullable=False),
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
            "avg_rating BETWEEN 0 AND 1", name=op.f("ck_client_reputation_avg_rating_range")
        ),
        sa.CheckConstraint(
            "completed_projects >= 0", name=op.f("ck_client_reputation_completed_nonneg")
        ),
        sa.CheckConstraint(
            "dispute_rate BETWEEN 0 AND 1", name=op.f("ck_client_reputation_dispute_rate_range")
        ),
        sa.CheckConstraint(
            "on_time_approval_rate BETWEEN 0 AND 1", name=op.f("ck_client_reputation_on_time_range")
        ),
        sa.CheckConstraint(
            "rating_weight >= 0", name=op.f("ck_client_reputation_rating_weight_nonneg")
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["users.id"],
            name=op.f("fk_client_reputation_client_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_client_reputation")),
        sa.UniqueConstraint("client_id", name="uq_client_reputation_client"),
    )
    op.create_table(
        "integrity_flags",
        sa.Column(
            "rule",
            sa.Enum(
                "R1",
                "R2",
                "R3",
                "R4",
                "CONSISTENCY",
                "OUTLIER",
                "B1",
                "B2",
                "B3",
                "SELF_DEALING",
                name="flag_rule",
            ),
            nullable=False,
        ),
        sa.Column("subject_type", sa.Text(), nullable=False),
        sa.Column("subject_ids", postgresql.ARRAY(sa.UUID()), nullable=False),
        sa.Column("subject_key", sa.Text(), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "status",
            sa.Enum("OPEN", "CONFIRMED", "DISMISSED", name="flag_status"),
            server_default="OPEN",
            nullable=False,
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'OPEN') = (decided_at IS NULL)", name=op.f("ck_integrity_flags_decided_iff")
        ),
        sa.CheckConstraint(
            "jsonb_typeof(details) = 'object'", name=op.f("ck_integrity_flags_details_object")
        ),
        sa.CheckConstraint(
            "subject_type IN ('USER', 'REVIEW', 'PROJECT', 'BID')",
            name=op.f("ck_integrity_flags_subject_type_known"),
        ),
        sa.CheckConstraint(
            "cardinality(subject_ids) BETWEEN 1 AND 50",
            name=op.f("ck_integrity_flags_subjects_count"),
        ),
        sa.CheckConstraint(
            "char_length(reason) BETWEEN 20 AND 2000", name=op.f("ck_integrity_flags_reason_len")
        ),
        sa.CheckConstraint(
            "char_length(subject_key) BETWEEN 1 AND 2000",
            name=op.f("ck_integrity_flags_subject_key_len"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_integrity_flags_decided_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integrity_flags")),
    )
    op.create_index(
        "ix_integrity_flags_status_rule",
        "integrity_flags",
        ["status", "rule", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_integrity_flags_subjects",
        "integrity_flags",
        ["subject_ids"],
        unique=False,
        postgresql_using="gin",
    )
    op.create_index(
        "uq_integrity_flags_open",
        "integrity_flags",
        ["rule", "subject_key"],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_table(
        "reviewer_trust",
        sa.Column("user_id", sa.UUID(), nullable=False),
        sa.Column("value", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("components", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("computed_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.CheckConstraint("value BETWEEN 0 AND 1", name=op.f("ck_reviewer_trust_value_range")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_reviewer_trust_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviewer_trust")),
        sa.UniqueConstraint("user_id", name="uq_reviewer_trust_user"),
    )
    op.create_table(
        "review_expectations",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("reviewer_id", sa.UUID(), nullable=False),
        sa.Column("reviewee_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("CLIENT_TO_DEV", "DEV_TO_DEV", "DEV_TO_CLIENT", name="review_kind"),
            nullable=False,
        ),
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
            "reviewer_id <> reviewee_id", name=op.f("ck_review_expectations_not_self")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_review_expectations_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewee_id"],
            ["users.id"],
            name=op.f("fk_review_expectations_reviewee_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
            name=op.f("fk_review_expectations_reviewer_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_expectations")),
        sa.UniqueConstraint(
            "project_id", "reviewer_id", "reviewee_id", name="uq_review_expectations_pair"
        ),
    )
    op.create_index(
        "ix_review_expectations_reviewer",
        "review_expectations",
        ["reviewer_id", "project_id"],
        unique=False,
    )
    op.create_table(
        "reviews",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("reviewer_id", sa.UUID(), nullable=False),
        sa.Column("reviewee_id", sa.UUID(), nullable=False),
        sa.Column(
            "kind",
            postgresql.ENUM(
                "CLIENT_TO_DEV",
                "DEV_TO_DEV",
                "DEV_TO_CLIENT",
                name="review_kind",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("scores", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("overall", sa.SmallInteger(), nullable=False),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column(
            "visibility",
            sa.Enum("HIDDEN", "VISIBLE", name="review_visibility"),
            server_default="HIDDEN",
            nullable=False,
        ),
        sa.Column("weight", sa.Numeric(precision=5, scale=4), server_default="1", nullable=False),
        sa.Column(
            "flags", postgresql.JSONB(astext_type=sa.Text()), server_default="[]", nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum("ACTIVE", "CONTESTED", "INVALIDATED", name="review_status"),
            server_default="ACTIVE",
            nullable=False,
        ),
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
        sa.CheckConstraint("jsonb_typeof(flags) = 'array'", name=op.f("ck_reviews_flags_array")),
        sa.CheckConstraint(
            "jsonb_typeof(scores) = 'object'", name=op.f("ck_reviews_scores_object")
        ),
        sa.CheckConstraint("char_length(comment) <= 2000", name=op.f("ck_reviews_comment_len")),
        sa.CheckConstraint("overall BETWEEN 1 AND 5", name=op.f("ck_reviews_overall_range")),
        sa.CheckConstraint("weight BETWEEN 0 AND 1", name=op.f("ck_reviews_weight_range")),
        sa.ForeignKeyConstraint(
            ["project_id", "reviewer_id", "reviewee_id"],
            [
                "review_expectations.project_id",
                "review_expectations.reviewer_id",
                "review_expectations.reviewee_id",
            ],
            name="fk_reviews_expectation",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_reviews_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewee_id"],
            ["users.id"],
            name=op.f("fk_reviews_reviewee_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reviewer_id"],
            ["users.id"],
            name=op.f("fk_reviews_reviewer_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reviews")),
        sa.UniqueConstraint("project_id", "reviewer_id", "reviewee_id", name="uq_reviews_pair"),
    )
    op.create_index("ix_reviews_project", "reviews", ["project_id"], unique=False)
    op.create_index(
        "ix_reviews_reviewee_kind_status",
        "reviews",
        ["reviewee_id", "kind", "status"],
        unique=False,
    )
    op.create_index(
        "ix_reviews_reviewer_created", "reviews", ["reviewer_id", "created_at"], unique=False
    )
    op.create_table(
        "milestone_ratings",
        sa.Column("submission_id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("milestone_id", sa.UUID(), nullable=False),
        sa.Column("client_id", sa.UUID(), nullable=False),
        sa.Column("developer_ids", postgresql.ARRAY(sa.UUID()), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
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
            "cardinality(developer_ids) BETWEEN 1 AND 10",
            name=op.f("ck_milestone_ratings_developers_count"),
        ),
        sa.CheckConstraint(
            "rating BETWEEN 1 AND 5", name=op.f("ck_milestone_ratings_rating_range")
        ),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["users.id"],
            name=op.f("fk_milestone_ratings_client_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_milestone_ratings_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_milestone_ratings_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["submission_id"],
            ["milestone_submissions.id"],
            name=op.f("fk_milestone_ratings_submission_id_milestone_submissions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_milestone_ratings")),
        sa.UniqueConstraint("submission_id", name="uq_milestone_ratings_submission"),
    )
    op.create_index(
        "ix_milestone_ratings_project_at", "milestone_ratings", ["project_id", "at"], unique=False
    )
    op.create_table(
        "review_contests",
        sa.Column("review_id", sa.UUID(), nullable=False),
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("opened_by", sa.UUID(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.UUID()), server_default="{}", nullable=False),
        sa.Column(
            "status",
            sa.Enum("OPEN", "UPHELD", "REJECTED", name="contest_status"),
            server_default="OPEN",
            nullable=False,
        ),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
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
            "(status = 'OPEN') = (decided_at IS NULL)", name=op.f("ck_review_contests_decided_iff")
        ),
        sa.CheckConstraint(
            "cardinality(evidence_ids) <= 10", name=op.f("ck_review_contests_evidence_max")
        ),
        sa.CheckConstraint(
            "char_length(decision_reason) BETWEEN 20 AND 2000",
            name=op.f("ck_review_contests_decision_reason_len"),
        ),
        sa.CheckConstraint(
            "char_length(reason) BETWEEN 20 AND 2000", name=op.f("ck_review_contests_reason_len")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_review_contests_decided_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["opened_by"],
            ["users.id"],
            name=op.f("fk_review_contests_opened_by_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_review_contests_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["review_id"],
            ["reviews.id"],
            name=op.f("fk_review_contests_review_id_reviews"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_review_contests")),
        sa.UniqueConstraint("review_id", name="uq_review_contests_review"),
    )
    op.create_index(
        "ix_review_contests_status", "review_contests", ["status", "created_at"], unique=False
    )
    op.add_column("bids", sa.Column("network_hash", sa.LargeBinary(), nullable=True))
    op.add_column(
        "projects", sa.Column("review_window_opens_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "projects", sa.Column("review_window_closes_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "projects", sa.Column("reviews_revealed_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "uq_reputation_history_platform_project",
        "reputation_history",
        ["developer_id", "project_id"],
        unique=True,
        postgresql_where=sa.text("source = 'PLATFORM'"),
    )
    # ### end Alembic commands ###
    # D257: a PLATFORM row re-scored with changed inputs logs a new revision.
    op.add_column(
        "reputation_history",
        sa.Column("inputs_revision", sa.Integer(), server_default="1", nullable=False),
    )
    op.add_column(
        "reputation_log",
        sa.Column("inputs_revision", sa.Integer(), server_default="1", nullable=False),
    )
    op.drop_constraint("uq_reputation_log_entry", "reputation_log", type_="unique")
    op.create_unique_constraint(
        "uq_reputation_log_entry",
        "reputation_log",
        ["history_id", "parameter", "settings_version", "inputs_revision"],
    )
    _apply()


def downgrade() -> None:
    op.execute(
        "ALTER TABLE reputation_history DROP CONSTRAINT IF EXISTS "
        "ck_reputation_history_platform_has_project"
    )
    op.drop_constraint("uq_reputation_log_entry", "reputation_log", type_="unique")
    # The old key holds one entry per (history, parameter, version): keep the latest revision.
    # The log is append-only, so its guard is paused for this one cleanup.
    op.execute("ALTER TABLE reputation_log DISABLE TRIGGER reputation_log_append_only")
    op.execute(
        "DELETE FROM reputation_log l USING reputation_log n "
        "WHERE n.history_id = l.history_id AND n.parameter = l.parameter "
        "AND n.settings_version = l.settings_version AND n.inputs_revision > l.inputs_revision"
    )
    op.execute("ALTER TABLE reputation_log ENABLE TRIGGER reputation_log_append_only")
    op.create_unique_constraint(
        "uq_reputation_log_entry", "reputation_log", ["history_id", "parameter", "settings_version"]
    )
    op.drop_column("reputation_log", "inputs_revision")
    op.drop_column("reputation_history", "inputs_revision")
    # The append-only guards would block dropping rows with the tables; tables go whole.
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index(
        "uq_reputation_history_platform_project",
        table_name="reputation_history",
        postgresql_where=sa.text("source = 'PLATFORM'"),
    )
    op.drop_column("projects", "reviews_revealed_at")
    op.drop_column("projects", "review_window_closes_at")
    op.drop_column("projects", "review_window_opens_at")
    op.drop_column("bids", "network_hash")
    op.drop_index("ix_review_contests_status", table_name="review_contests")
    op.drop_table("review_contests")
    op.drop_index("ix_milestone_ratings_project_at", table_name="milestone_ratings")
    op.drop_table("milestone_ratings")
    op.drop_index("ix_reviews_reviewer_created", table_name="reviews")
    op.drop_index("ix_reviews_reviewee_kind_status", table_name="reviews")
    op.drop_index("ix_reviews_project", table_name="reviews")
    op.drop_table("reviews")
    op.drop_index("ix_review_expectations_reviewer", table_name="review_expectations")
    op.drop_table("review_expectations")
    op.drop_table("reviewer_trust")
    op.drop_index(
        "uq_integrity_flags_open",
        table_name="integrity_flags",
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.drop_index(
        "ix_integrity_flags_subjects", table_name="integrity_flags", postgresql_using="gin"
    )
    op.drop_index("ix_integrity_flags_status_rule", table_name="integrity_flags")
    op.drop_table("integrity_flags")
    op.drop_table("client_reputation")
    # ### end Alembic commands ###
    # Policies and triggers went with their tables; the functions and types after them.
    for fn in TRIGGER_FUNCTIONS:
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
    for enum_name in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
