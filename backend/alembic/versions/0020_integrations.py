"""Coding challenges, sessions and GitHub data (spec §7.2, §7.5; docs/plans/phase-13.md; D312–D318,
D331).

- `flag_rule` gains CODE_SIMILARITY, added in an autocommit block first (D38).
- `coding_challenges`: purpose and duration. Challenges activated in Phase 12 had no tests, so they
  go back to inactive: none is live without a verified reference solution (D327).
- New tables: `challenge_tests` and `challenge_solutions` (admins and SYSTEM only),
  `coding_attempts`, `coding_attempt_snapshots`, `github_stats`, `github_events`, `github_syncs`.
- `skill_evidence.coding_attempt_id`, one evidence row per judged session.
- Three definers are the only way a developer reads tests or an assessment problem (D313).
- "One open session of any kind" (D312) is a trigger on `test_attempts`: both start functions
  already hold the per-developer lock, so neither has to be rewritten (D351).

Revision ID: 0020_integrations
Revises: 0019_disputes_admin
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0020_integrations"
down_revision = "0019_disputes_admin"
branch_labels = None
depends_on = None

DML_ROLES = "devsync_app, devsync_worker"
NEW_TABLES = (
    "challenge_tests",
    "challenge_solutions",
    "coding_attempts",
    "coding_attempt_snapshots",
    "github_stats",
    "github_events",
    "github_syncs",
)
NEW_ENUMS = {
    "coding_attempt_status": (
        "IN_PROGRESS", "QUEUED", "RUNNING", "PASSED", "FAILED", "COMPILE_ERROR", "ERROR",
    ),
    "challenge_purpose": ("PRACTICE", "ASSESSMENT"),
    "github_event_kind": ("COMMIT", "PULL_REQUEST", "REVIEW"),
    "github_sync_status": (
        "NEVER", "RUNNING", "OK", "PARTIAL", "RATE_LIMITED", "UNAVAILABLE", "NOT_FOUND", "FAILED",
    ),
}  # fmt: skip
OLD_FLAG_RULES = (
    "R1", "R2", "R3", "R4", "CONSISTENCY", "OUTLIER", "B1", "B2", "B3", "SELF_DEALING",
)  # fmt: skip

STAMPS = """
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now()"""

TABLES = f"""
CREATE TABLE challenge_tests (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  challenge_id uuid NOT NULL,
  position smallint NOT NULL,
  stdin text NOT NULL DEFAULT '',
  expected_stdout text NOT NULL,
  hidden boolean NOT NULL DEFAULT true,{STAMPS},
  CONSTRAINT pk_challenge_tests PRIMARY KEY (id),
  CONSTRAINT fk_challenge_tests_challenge_id_coding_challenges FOREIGN KEY (challenge_id)
    REFERENCES coding_challenges (id) ON DELETE CASCADE,
  CONSTRAINT uq_challenge_tests_position UNIQUE (challenge_id, position),
  CONSTRAINT ck_challenge_tests_position_range CHECK (position BETWEEN 1 AND 10),
  CONSTRAINT ck_challenge_tests_stdin_size CHECK (octet_length(stdin) <= 16384),
  CONSTRAINT ck_challenge_tests_expected_size CHECK (octet_length(expected_stdout) <= 16384)
);

CREATE TABLE challenge_solutions (
  challenge_id uuid NOT NULL,
  source text NOT NULL,
  verified_tests_hash text,
  verified_at timestamptz,
  last_check jsonb,{STAMPS},
  CONSTRAINT pk_challenge_solutions PRIMARY KEY (challenge_id),
  CONSTRAINT fk_challenge_solutions_challenge_id_coding_challenges FOREIGN KEY (challenge_id)
    REFERENCES coding_challenges (id) ON DELETE CASCADE,
  CONSTRAINT ck_challenge_solutions_source_size CHECK (octet_length(source) BETWEEN 1 AND 65536),
  CONSTRAINT ck_challenge_solutions_verified_iff
    CHECK ((verified_tests_hash IS NULL) = (verified_at IS NULL)),
  CONSTRAINT ck_challenge_solutions_tests_hash_len CHECK (char_length(verified_tests_hash) = 64)
);

CREATE TABLE coding_attempts (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  challenge_id uuid NOT NULL,
  skill_id uuid NOT NULL,
  user_id uuid NOT NULL,
  session_id uuid,
  scored boolean NOT NULL DEFAULT false,
  status coding_attempt_status NOT NULL,
  source text NOT NULL DEFAULT '',
  stdin text,
  sample_results jsonb NOT NULL DEFAULT '[]',
  hidden_results jsonb NOT NULL DEFAULT '[]',
  compile_output text,
  error_code text,
  passed smallint,
  total smallint,
  score numeric(4,3),
  started_at timestamptz NOT NULL,
  submitted_at timestamptz,
  claimed_at timestamptz,
  judged_at timestamptz,
  voided_at timestamptz,
  void_reason text,
  deadline_at timestamptz,
  extra_time_seconds integer NOT NULL DEFAULT 0,
  attempt_token_hash bytea,
  retired_token_hashes bytea[] NOT NULL DEFAULT '{{}}',
  consent_at timestamptz,
  rules_version smallint,
  focus_leaves smallint NOT NULL DEFAULT 0,
  focus_events jsonb NOT NULL DEFAULT '[]',
  last_focus_seq integer NOT NULL DEFAULT 0,
  last_heartbeat_at timestamptz,
  connection_gaps smallint NOT NULL DEFAULT 0,
  offline_seconds integer NOT NULL DEFAULT 0,
  paste_blocked integer NOT NULL DEFAULT 0,
  large_inserts integer NOT NULL DEFAULT 0,
  terminated_reason terminated_reason,
  flagged boolean NOT NULL DEFAULT false,
  admin_reviewed_at timestamptz,
  admin_reviewed_by uuid,{STAMPS},
  CONSTRAINT pk_coding_attempts PRIMARY KEY (id),
  CONSTRAINT fk_coding_attempts_challenge_id_coding_challenges FOREIGN KEY (challenge_id)
    REFERENCES coding_challenges (id),
  CONSTRAINT fk_coding_attempts_skill_id_skills FOREIGN KEY (skill_id) REFERENCES skills (id),
  CONSTRAINT fk_coding_attempts_user_id_users FOREIGN KEY (user_id)
    REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT fk_coding_attempts_session_id_coding_attempts FOREIGN KEY (session_id)
    REFERENCES coding_attempts (id) ON DELETE CASCADE,
  CONSTRAINT fk_coding_attempts_admin_reviewed_by_users FOREIGN KEY (admin_reviewed_by)
    REFERENCES users (id) ON DELETE SET NULL,
  CONSTRAINT ck_coding_attempts_source_size CHECK (octet_length(source) <= 65536),
  CONSTRAINT ck_coding_attempts_stdin_size CHECK (octet_length(stdin) <= 16384),
  CONSTRAINT ck_coding_attempts_only_sessions_open CHECK (scored OR status <> 'IN_PROGRESS'),
  CONSTRAINT ck_coding_attempts_session_complete
    CHECK (NOT scored OR (session_id IS NULL AND stdin IS NULL AND deadline_at IS NOT NULL
           AND consent_at IS NOT NULL AND rules_version IS NOT NULL
           AND attempt_token_hash IS NOT NULL)),
  CONSTRAINT ck_coding_attempts_submitted_iff_closed
    CHECK ((status = 'IN_PROGRESS') = (submitted_at IS NULL)),
  CONSTRAINT ck_coding_attempts_judged_iff_final
    CHECK ((status IN ('PASSED', 'FAILED', 'COMPILE_ERROR', 'ERROR')) = (judged_at IS NOT NULL)),
  CONSTRAINT ck_coding_attempts_scored_iff_judged
    CHECK ((score IS NOT NULL) = (scored AND status IN ('PASSED', 'FAILED', 'COMPILE_ERROR'))),
  CONSTRAINT ck_coding_attempts_score_range CHECK (score BETWEEN 0 AND 1),
  CONSTRAINT ck_coding_attempts_counts_range CHECK (passed BETWEEN 0 AND total AND total <= 10),
  CONSTRAINT ck_coding_attempts_void_after_judging
    CHECK (voided_at IS NULL OR (scored AND judged_at IS NOT NULL)),
  CONSTRAINT ck_coding_attempts_void_reason_len CHECK (char_length(void_reason) BETWEEN 20 AND 500),
  CONSTRAINT ck_coding_attempts_compile_output_size CHECK (octet_length(compile_output) <= 65536),
  CONSTRAINT ck_coding_attempts_error_code_len CHECK (char_length(error_code) <= 60),
  CONSTRAINT ck_coding_attempts_counters_positive
    CHECK (paste_blocked >= 0 AND large_inserts >= 0 AND offline_seconds >= 0
           AND focus_leaves >= 0)
);
CREATE UNIQUE INDEX uq_coding_attempts_open_session ON coding_attempts (user_id)
  WHERE status = 'IN_PROGRESS';
CREATE UNIQUE INDEX uq_coding_attempts_one_run ON coding_attempts (user_id)
  WHERE NOT scored AND status IN ('QUEUED', 'RUNNING');
CREATE INDEX ix_coding_attempts_user_skill ON coding_attempts (user_id, skill_id, started_at);
CREATE INDEX ix_coding_attempts_challenge ON coding_attempts (challenge_id, judged_at);
CREATE INDEX ix_coding_attempts_status ON coding_attempts (status, submitted_at);
CREATE INDEX ix_coding_attempts_session ON coding_attempts (session_id);

CREATE TABLE coding_attempt_snapshots (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  attempt_id uuid NOT NULL,
  seq integer NOT NULL,
  at timestamptz NOT NULL,
  source text NOT NULL,
  CONSTRAINT pk_coding_attempt_snapshots PRIMARY KEY (id),
  CONSTRAINT fk_coding_attempt_snapshots_attempt_id_coding_attempts FOREIGN KEY (attempt_id)
    REFERENCES coding_attempts (id) ON DELETE CASCADE,
  CONSTRAINT uq_coding_attempt_snapshots_seq UNIQUE (attempt_id, seq),
  CONSTRAINT ck_coding_attempt_snapshots_seq_positive CHECK (seq >= 1),
  CONSTRAINT ck_coding_attempt_snapshots_source_size CHECK (octet_length(source) <= 65536)
);

CREATE TABLE github_stats (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL,
  developer_id uuid NOT NULL,
  merged_prs integer NOT NULL DEFAULT 0,
  opened_prs integer NOT NULL DEFAULT 0,
  reviews_given integer NOT NULL DEFAULT 0,
  active_days integer NOT NULL DEFAULT 0,
  commits integer NOT NULL DEFAULT 0,
  synced_at timestamptz NOT NULL,
  CONSTRAINT pk_github_stats PRIMARY KEY (id),
  CONSTRAINT fk_github_stats_project_id_projects FOREIGN KEY (project_id)
    REFERENCES projects (id) ON DELETE CASCADE,
  CONSTRAINT fk_github_stats_developer_id_users FOREIGN KEY (developer_id)
    REFERENCES users (id) ON DELETE CASCADE,
  CONSTRAINT uq_github_stats_member UNIQUE (project_id, developer_id),
  CONSTRAINT ck_github_stats_counts_positive
    CHECK (merged_prs >= 0 AND opened_prs >= 0 AND reviews_given >= 0 AND active_days >= 0
           AND commits >= 0)
);

CREATE TABLE github_events (
  id uuid NOT NULL DEFAULT gen_random_uuid(),
  project_id uuid NOT NULL,
  kind github_event_kind NOT NULL,
  external_id text NOT NULL,
  author_login text,
  developer_id uuid,
  occurred_at timestamptz NOT NULL,
  merged_at timestamptz,
  state text,
  pr_author_login text,
  pr_author_id uuid,
  CONSTRAINT pk_github_events PRIMARY KEY (id),
  CONSTRAINT fk_github_events_project_id_projects FOREIGN KEY (project_id)
    REFERENCES projects (id) ON DELETE CASCADE,
  CONSTRAINT fk_github_events_developer_id_users FOREIGN KEY (developer_id)
    REFERENCES users (id) ON DELETE SET NULL,
  CONSTRAINT fk_github_events_pr_author_id_users FOREIGN KEY (pr_author_id)
    REFERENCES users (id) ON DELETE SET NULL,
  CONSTRAINT uq_github_events_external UNIQUE (project_id, kind, external_id),
  CONSTRAINT ck_github_events_external_id_len CHECK (char_length(external_id) BETWEEN 1 AND 64),
  CONSTRAINT ck_github_events_login_len
    CHECK (char_length(author_login) <= 100 AND char_length(pr_author_login) <= 100),
  CONSTRAINT ck_github_events_state_known
    CHECK ((kind = 'PULL_REQUEST') = (state IS NOT NULL)
           AND (state IS NULL OR state IN ('OPEN', 'CLOSED', 'MERGED'))),
  CONSTRAINT ck_github_events_merged_iff
    CHECK ((merged_at IS NOT NULL) = (state IS NOT NULL AND state = 'MERGED'))
);
CREATE INDEX ix_github_events_project_merged ON github_events (project_id, merged_at);
CREATE INDEX ix_github_events_project_occurred ON github_events (project_id, occurred_at);
CREATE INDEX ix_github_events_developer ON github_events (developer_id);

CREATE TABLE github_syncs (
  project_id uuid NOT NULL,
  status github_sync_status NOT NULL DEFAULT 'NEVER',
  message text,
  started_at timestamptz,
  last_synced_at timestamptz,
  next_try_at timestamptz,
  manual_allowed_at timestamptz,
  etags jsonb NOT NULL DEFAULT '{{}}',{STAMPS},
  CONSTRAINT pk_github_syncs PRIMARY KEY (project_id),
  CONSTRAINT fk_github_syncs_project_id_projects FOREIGN KEY (project_id)
    REFERENCES projects (id) ON DELETE CASCADE,
  CONSTRAINT ck_github_syncs_message_len CHECK (char_length(message) <= 300),
  CONSTRAINT ck_github_syncs_etags_object CHECK (jsonb_typeof(etags) = 'object')
);
"""

FUNCTIONS = r"""
-- D312: a coding session and any other assessment can't be open together. The start functions of
-- 0011 take the per-developer lock before they insert, and starting a coding session takes the
-- same lock, so two starts can't pass each other. 5 s is the grace of every timed session.
CREATE FUNCTION test_attempt_needs_no_coding_session() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_open uuid;
BEGIN
  SELECT s.id INTO v_open FROM coding_attempts s
  WHERE s.user_id = NEW.user_id AND s.status = 'IN_PROGRESS'
    AND s.deadline_at + interval '5 seconds' > NEW.started_at;
  IF FOUND AND NEW.submitted_at IS NULL THEN
    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'ATTEMPT_OPEN',
      DETAIL = jsonb_build_object('attempt_id', v_open, 'kind', 'CODING')::text;
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER test_attempts_one_session BEFORE INSERT ON test_attempts
  FOR EACH ROW EXECUTE FUNCTION test_attempt_needs_no_coding_session();

-- When this developer may next start a scored session on this skill; NULL means now. One session
-- per `p_days`, counted from its start. Voided sessions don't count. An ERROR is ours, so it frees
-- the slot, but only the first `p_free_errors` in any `p_days`: a third counts (D314).
CREATE FUNCTION coding_next_allowed(p_user uuid, p_skill uuid, p_now timestamptz, p_days int,
                                    p_free_errors int)
RETURNS timestamptz
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT max(s.started_at) + make_interval(days => p_days)
  FROM coding_attempts s
  WHERE s.user_id = p_user AND s.skill_id = p_skill AND s.scored AND s.voided_at IS NULL
    AND s.started_at > p_now - make_interval(days => p_days)
    AND (s.status <> 'ERROR' OR p_free_errors <= (
      SELECT count(*) FROM coding_attempts e
      WHERE e.user_id = p_user AND e.skill_id = p_skill AND e.scored AND e.voided_at IS NULL
        AND e.status = 'ERROR' AND e.started_at < s.started_at
        AND e.started_at > s.started_at - make_interval(days => p_days)))
$$;

-- The sample tests of an active practice challenge (D313). Hidden ones are never returned.
CREATE FUNCTION coding_practice_samples(p_challenge uuid)
RETURNS TABLE (ordinal int, stdin text, expected_stdout text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT t.position::int, t.stdin, t.expected_stdout
  FROM challenge_tests t JOIN coding_challenges c ON c.id = t.challenge_id
  WHERE c.id = p_challenge AND c.active AND c.purpose = 'PRACTICE' AND NOT t.hidden
    AND app_uid() IS NOT NULL AND app_role() = 'DEVELOPER'
  ORDER BY t.position
$$;

-- An assessment problem, for the owner of the session while it is open, and nobody else (D313).
CREATE FUNCTION coding_session_content(p_attempt uuid)
RETURNS TABLE (challenge_id uuid, title text, statement_md text, starter_code text, source text,
               language_id int, time_limit_ms int, memory_limit_kb int, tests_total int,
               samples jsonb)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT c.id, c.title, c.statement_md, c.starter_code, a.source, c.language_id, c.time_limit_ms,
         c.memory_limit_kb,
         (SELECT count(*)::int FROM challenge_tests t WHERE t.challenge_id = c.id),
         coalesce((SELECT jsonb_agg(jsonb_build_object(
                      'ordinal', t.position, 'stdin', t.stdin,
                      'expected_stdout', t.expected_stdout) ORDER BY t.position)
                    FROM challenge_tests t WHERE t.challenge_id = c.id AND NOT t.hidden),
                  '[]'::jsonb)
  FROM coding_attempts a JOIN coding_challenges c ON c.id = a.challenge_id
  WHERE a.id = p_attempt AND a.user_id = app_uid() AND a.scored AND a.status = 'IN_PROGRESS'
$$;

-- Per active skill: is a scored session offered, and when may the caller next start one. Titles
-- and statements of assessment challenges are never listed (D313).
CREATE FUNCTION coding_assessment_skills(p_now timestamptz, p_days int, p_free_errors int,
                                         p_pool_min int)
RETURNS TABLE (skill_id uuid, available boolean, next_allowed_at timestamptz)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT k.id,
         p_pool_min <= (SELECT count(*) FROM coding_challenges c
                        WHERE c.skill_id = k.id AND c.active AND c.purpose = 'ASSESSMENT'),
         coding_next_allowed(app_uid(), k.id, p_now, p_days, p_free_errors)
  FROM skills k
  WHERE k.active AND app_uid() IS NOT NULL AND app_role() = 'DEVELOPER'
$$;

-- An admin voids a finished session (D331): its evidence stops counting and its 30-day slot is
-- released. SYSTEM does the same when an admin confirms a CODE_SIMILARITY flag.
CREATE FUNCTION void_coding_attempt(p_attempt uuid, p_reason text, p_now timestamptz)
RETURNS TABLE (user_id uuid, skill_id uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
#variable_conflict use_column
DECLARE
  a coding_attempts%ROWTYPE;
BEGIN
  IF NOT (is_admin() OR caller_is_system()) THEN
    RAISE EXCEPTION 'admins only' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT * INTO a FROM coding_attempts WHERE id = p_attempt AND scored FOR UPDATE;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'attempt not found' USING ERRCODE = 'no_data_found';
  END IF;
  IF a.judged_at IS NULL OR a.voided_at IS NOT NULL THEN
    RAISE EXCEPTION USING ERRCODE = 'P0001', MESSAGE = 'INVALID_STATE';
  END IF;
  UPDATE coding_attempts SET voided_at = p_now, void_reason = p_reason, updated_at = p_now
  WHERE id = p_attempt;
  UPDATE skill_evidence SET voided_at = p_now, void_reason = p_reason, updated_at = p_now
  WHERE coding_attempt_id = p_attempt AND voided_at IS NULL;
  RETURN QUERY SELECT a.user_id, a.skill_id;
END;
$$;
"""
DEVELOPER_FUNCTIONS = (
    "coding_practice_samples(uuid)",
    "coding_session_content(uuid)",
    "coding_assessment_skills(timestamptz, int, int, int)",
    "void_coding_attempt(uuid, text, timestamptz)",
)
WORKER_FUNCTIONS = ("coding_next_allowed(uuid, uuid, timestamptz, int, int)",)
TRIGGER_FUNCTIONS = ("test_attempt_needs_no_coding_session()",)

# The public profile listed every result that isn't a role assessment; a voided one stops counting
# everywhere (D355). The rest of the function stays exactly as it is.
_PROFILE_OLD = "source <> 'ROLE_ASSESSMENT'\n"
_PROFILE_NEW = "source <> 'ROLE_ASSESSMENT' AND voided_at IS NULL\n"


def _swap_in_profile(old: str, new: str) -> None:
    ddl = (
        op.get_bind()
        .execute(
            sa.text("SELECT pg_get_functiondef('public_developer_profile(uuid)'::regprocedure)")
        )
        .scalar_one()
    )
    if ddl.count(old) != 1:
        raise RuntimeError("public_developer_profile changed: check its voided-evidence filter")
    op.get_bind().exec_driver_sql(ddl.replace(old, new).replace("%", "%%"))


SYSTEM = "is_system()"
ADMIN_OR_SYSTEM = f"is_admin() OR {SYSTEM}"


def _policies() -> str:
    stmts = []
    for table in ("challenge_tests", "challenge_solutions"):
        stmts.append(
            f"CREATE POLICY admin_all ON {table} TO {DML_ROLES} "
            f"USING ({ADMIN_OR_SYSTEM}) WITH CHECK ({ADMIN_OR_SYSTEM})"
        )
    reads = {
        "coding_attempts": f"user_id = app_uid() OR {ADMIN_OR_SYSTEM}",
        "coding_attempt_snapshots": ADMIN_OR_SYSTEM,
        "github_stats": f"is_participant(project_id) OR {ADMIN_OR_SYSTEM}",
        "github_events": f"is_participant(project_id) OR {ADMIN_OR_SYSTEM}",
        "github_syncs": f"is_participant(project_id) OR {ADMIN_OR_SYSTEM}",
    }
    for table, read in reads.items():
        stmts += [
            f"CREATE POLICY read_rows ON {table} FOR SELECT TO {DML_ROLES} USING ({read})",
            f"CREATE POLICY system_insert ON {table} FOR INSERT TO {DML_ROLES} "
            f"WITH CHECK ({SYSTEM})",
            f"CREATE POLICY system_update ON {table} FOR UPDATE TO {DML_ROLES} "
            f"USING ({SYSTEM}) WITH CHECK ({SYSTEM})",
            f"CREATE POLICY system_delete ON {table} FOR DELETE TO {DML_ROLES} USING ({SYSTEM})",
        ]
    stmts.append(
        f"CREATE POLICY practice_select ON coding_challenges FOR SELECT TO {DML_ROLES} "
        "USING (active AND purpose = 'PRACTICE' AND app_role() = 'DEVELOPER' "
        "AND app_uid() IS NOT NULL)"
    )
    return ";\n".join(stmts) + ";"


def upgrade() -> None:
    # D38: the enum value is added in its own transaction before anything uses it.
    with op.get_context().autocommit_block():
        op.execute("ALTER TYPE flag_rule ADD VALUE IF NOT EXISTS 'CODE_SIMILARITY'")
    for name, values in NEW_ENUMS.items():
        op.execute(f"CREATE TYPE {name} AS ENUM ({', '.join(repr(v) for v in values)})")
    op.execute(
        "ALTER TABLE coding_challenges "
        "ADD COLUMN purpose challenge_purpose NOT NULL DEFAULT 'PRACTICE', "
        "ADD COLUMN duration_minutes smallint NOT NULL DEFAULT 45, "
        "ADD CONSTRAINT ck_coding_challenges_duration_range "
        "CHECK (duration_minutes BETWEEN 15 AND 90)"
    )
    op.execute("UPDATE coding_challenges SET active = false WHERE active")
    op.execute(TABLES)
    op.execute(
        "ALTER TABLE skill_evidence ADD COLUMN coding_attempt_id uuid, "
        "ADD CONSTRAINT fk_skill_evidence_coding_attempt_id_coding_attempts "
        "FOREIGN KEY (coding_attempt_id) REFERENCES coding_attempts (id), "
        "ADD CONSTRAINT uq_skill_evidence_coding_attempt_id UNIQUE (coding_attempt_id)"
    )
    op.execute(FUNCTIONS)
    _swap_in_profile(_PROFILE_OLD, _PROFILE_NEW)
    for table in NEW_TABLES:
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {table} FORCE ROW LEVEL SECURITY")
        op.execute(
            f"CREATE POLICY migrator_all ON {table} TO devsync_migrator "
            "USING (true) WITH CHECK (true)"
        )
    op.execute(_policies())
    tables = ", ".join(NEW_TABLES)
    op.execute(f"GRANT SELECT, INSERT, UPDATE, DELETE ON {tables} TO {DML_ROLES}")
    op.execute(f"REVOKE TRUNCATE ON {tables} FROM {DML_ROLES}")
    for fn in DEVELOPER_FUNCTIONS + WORKER_FUNCTIONS + TRIGGER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC, devsync_readonly, {DML_ROLES}")
    for fn in DEVELOPER_FUNCTIONS:
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {DML_ROLES}")
    for fn in WORKER_FUNCTIONS:  # takes any user id, so the web role can't call it
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO devsync_worker")


def downgrade() -> None:
    _swap_in_profile(_PROFILE_NEW, _PROFILE_OLD)
    op.execute("DROP TRIGGER test_attempts_one_session ON test_attempts")
    op.execute("DROP POLICY practice_select ON coding_challenges")
    for fn in (*TRIGGER_FUNCTIONS, *DEVELOPER_FUNCTIONS, *WORKER_FUNCTIONS):
        op.execute(f"DROP FUNCTION {fn}")
    # Coding evidence exists only since this migration; 0019's code couldn't explain it.
    op.execute("DELETE FROM skill_evidence WHERE source = 'CODING'")
    op.execute("ALTER TABLE skill_evidence DROP COLUMN coding_attempt_id")
    for table in reversed(NEW_TABLES):
        op.execute(f"DROP TABLE {table}")
    op.execute("UPDATE coding_challenges SET active = false WHERE active")
    op.execute("ALTER TABLE coding_challenges DROP COLUMN purpose, DROP COLUMN duration_minutes")
    for name in NEW_ENUMS:
        op.execute(f"DROP TYPE {name}")
    _down_flag_rule()


def _down_flag_rule() -> None:
    """PostgreSQL can't drop an enum value: rebuild `flag_rule` without CODE_SIMILARITY."""
    op.execute("ALTER TABLE integrity_flags DISABLE TRIGGER USER")
    op.execute("DELETE FROM integrity_flags WHERE rule::text = 'CODE_SIMILARITY'")
    op.execute("ALTER TABLE integrity_flags ENABLE TRIGGER USER")
    op.drop_index("uq_integrity_flags_open", table_name="integrity_flags")
    op.drop_index("ix_integrity_flags_status_rule", table_name="integrity_flags")
    op.execute("ALTER TYPE flag_rule RENAME TO flag_rule_0020")
    op.execute(f"CREATE TYPE flag_rule AS ENUM ({', '.join(repr(v) for v in OLD_FLAG_RULES)})")
    op.execute(
        "ALTER TABLE integrity_flags ALTER COLUMN rule TYPE flag_rule USING rule::text::flag_rule"
    )
    op.execute("DROP TYPE flag_rule_0020")
    op.create_index(
        "ix_integrity_flags_status_rule", "integrity_flags", ["status", "rule", "created_at"]
    )
    op.create_index(
        "uq_integrity_flags_open", "integrity_flags", ["rule", "subject_key"], unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )  # fmt: skip
