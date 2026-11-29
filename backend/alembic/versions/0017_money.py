"""Money (Phase 10): spec §7.6–7.8, §9.12, §14.11, §14.15; D180–D207.

- Tables: accounts, ledger_transactions and ledger_entries (append-only), account_balances,
  escrows (G, F, A fixed at funding, D206), milestone_submissions, contribution_splits, payouts
  (append-only), disputes (the hold, D189), platform_alerts, ledger_verify_runs.
- `post_transaction()` (SECURITY DEFINER, pinned search_path) is the only writer of the ledger
  (D182): the app and worker roles have SELECT only. It identifies its caller by login role and
  `app.role` (web CLIENT for deposits; SYSTEM for the rest, D202), resolves accounts by owner
  (D203), checks each kind's accounts and signs, the deposit bounds and the wallet ceiling, returns
  the original transaction for a repeated key with the same entries (§9.12.1 row 6), locks the
  balances in account-id order (§14.11) and requires releases and refunds to settle the escrow.
- Guarantees in the database: Σ = 0 per transaction (deferred constraint trigger), no 0 entries,
  no negative balance except EXTERNAL's, append-only ledger and payouts, project_id matching the
  milestone (D166), funded escrow amounts fixed and §8's escrow moves only, decided submissions
  immutable, splits for exactly their members summing to 10000 and immutable once settled.
- RLS (ENABLE + FORCE): ledger rows for the account owner and the project's client (escrow and
  bonus), admins and SYSTEM; members never see escrow or bonus entries (D181). Project money rows
  for participants and admins; payouts also for former members' own rows. Alerts and verify runs
  for admins. Writes are SYSTEM's (or the definer's).
- Seeds the PLATFORM and EXTERNAL accounts; backfills UNFUNDED escrows for IN_PROGRESS projects.

Revision ID: 0017_money
Revises: 0016_workspace
Create Date: 2026-11-29 06:27:27.660481+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0017_money"
down_revision: str | None = "0016_workspace"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


DML_ROLES = "devsync_app, devsync_worker"

TABLES = (
    "accounts",
    "ledger_transactions",
    "ledger_entries",
    "account_balances",
    "escrows",
    "milestone_submissions",
    "contribution_splits",
    "payouts",
    "disputes",
    "platform_alerts",
    "ledger_verify_runs",
)

ENUMS = (
    "account_owner_type",
    "ledger_kind",
    "escrow_status",
    "submission_decision",
    "changes_reason",
    "split_status",
    "payout_case",
    "dispute_category",
    "dispute_status",
    "alert_severity",
    "alert_status",
)

# Who may read a ledger account (§14.15 money row, D181): its owner, and the project's client for
# that project's ESCROW and BONUS accounts. Admins and SYSTEM are added in the policies, outside
# any definer (inside a definer `current_user` is the owner, so `is_system()` would be false).
# Members never read escrow or bonus entries: a release's entries would show teammates' amounts.
HELPERS = r"""
CREATE FUNCTION is_account_reader(p_account uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT app_uid() IS NOT NULL
     AND EXISTS (SELECT 1 FROM accounts a
                 WHERE a.id = p_account
                   AND ((a.owner_type = 'USER' AND a.owner_id = app_uid())
                        OR (a.owner_type IN ('ESCROW', 'BONUS')
                            AND is_project_client(a.project_id))))
$$;

CREATE FUNCTION ledger_txn_visible(p_txn uuid) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
  SELECT app_uid() IS NOT NULL
     AND EXISTS (SELECT 1 FROM ledger_entries e
                 WHERE e.transaction_id = p_txn AND is_account_reader(e.account_id))
$$;
"""
HELPER_NAMES = ("is_account_reader(uuid)", "ledger_txn_visible(uuid)")

# The only writer of the ledger (§14.15, D182, D202, D203). The caller is identified by its login
# role (`session_user`) and the transaction's `app.role`: SYSTEM is the worker role with
# app.role = SYSTEM; the web branch is the app role with a CLIENT context. Everything that breaks a
# rule raises `insufficient_privilege`; an overdraft fails the balance CHECK (`check_violation`);
# a repeated key with other entries is `unique_violation`; a full wallet is DS001.
POST_TRANSACTION = r"""
CREATE FUNCTION post_transaction(p_kind text, p_reference_type text, p_reference_id uuid,
                                 p_key text, p_entries jsonb, p_note text, p_acting_for uuid,
                                 p_at timestamptz)
RETURNS uuid
LANGUAGE plpgsql VOLATILE SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_system boolean := session_user = 'devsync_worker' AND app_role() = 'SYSTEM';
  v_web boolean := session_user = 'devsync_app' AND app_role() = 'CLIENT' AND app_uid() IS NOT NULL;
  v_kind ledger_kind;
  v_e jsonb;
  v_acc jsonb;
  v_type text;
  v_raw text;
  v_amount bigint;
  v_account uuid;
  v_user uuid;
  v_project uuid;
  v_milestone uuid;
  v_ids uuid[] := '{}';
  v_amounts bigint[] := '{}';
  v_types text[] := '{}';
  v_users uuid[] := '{}';
  v_projects uuid[] := '{}';
  v_milestones uuid[] := '{}';
  v_sum numeric := 0;
  v_n int;
  v_ref_project uuid;
  v_ref_milestone uuid;
  v_client uuid;
  v_ok boolean;
  v_existing uuid;
  v_txn uuid;
  i int;
BEGIN
  IF NOT (v_system OR v_web) THEN
    RAISE EXCEPTION 'only the money services post to the ledger' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_kind IS NULL OR p_kind NOT IN ('DEPOSIT', 'ESCROW_FUND', 'FEE', 'RELEASE', 'REWARD',
       'PENALTY_REFUND', 'REFUND', 'DISPUTE_PARTIAL', 'BONUS_FUND', 'BONUS_RETURN') THEN
    RAISE EXCEPTION 'unknown ledger kind' USING ERRCODE = 'insufficient_privilege';
  END IF;
  v_kind := p_kind::ledger_kind;
  IF v_kind IN ('FEE', 'PENALTY_REFUND') THEN
    RAISE EXCEPTION '% is never posted on its own', p_kind USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF v_web AND v_kind NOT IN ('DEPOSIT', 'ESCROW_FUND', 'BONUS_FUND') THEN
    RAISE EXCEPTION 'a web session may not post %', p_kind USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_key IS NULL OR char_length(p_key) NOT BETWEEN 1 AND 200
     OR p_reference_type IS NULL OR char_length(p_reference_type) NOT BETWEEN 1 AND 40
     OR char_length(coalesce(p_note, '')) > 500 THEN
    RAISE EXCEPTION 'bad transaction header' USING ERRCODE = 'insufficient_privilege';
  END IF;
  IF p_entries IS NULL OR jsonb_typeof(p_entries) <> 'array' THEN
    RAISE EXCEPTION 'entries must be an array' USING ERRCODE = 'insufficient_privilege';
  END IF;
  v_n := jsonb_array_length(p_entries);
  IF v_n < 2 OR v_n > 60 THEN
    RAISE EXCEPTION 'a transaction has 2 to 60 entries' USING ERRCODE = 'insufficient_privilege';
  END IF;

  -- Resolve every entry's account by its owner (D203), creating USER, ESCROW and BONUS accounts
  -- (and their balance rows) on first use.
  FOR v_e IN SELECT value FROM jsonb_array_elements(p_entries) LOOP
    v_acc := v_e -> 'account';
    v_type := v_acc ->> 'type';
    v_raw := v_e ->> 'amount_paisa';
    IF jsonb_typeof(v_e -> 'amount_paisa') IS DISTINCT FROM 'number'
       OR v_raw !~ '^-?[0-9]{1,15}$' THEN
      RAISE EXCEPTION 'amounts are whole paisa' USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_amount := v_raw::bigint;
    IF v_amount = 0 THEN
      RAISE EXCEPTION 'an entry of 0 is never written' USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_user := NULL; v_project := NULL; v_milestone := NULL; v_account := NULL;
    IF v_type = 'USER' THEN
      v_user := (v_acc ->> 'user_id')::uuid;
      IF v_user IS NULL OR NOT EXISTS (SELECT 1 FROM users WHERE id = v_user) THEN
        RAISE EXCEPTION 'unknown user account' USING ERRCODE = 'insufficient_privilege';
      END IF;
      INSERT INTO accounts (owner_type, owner_id) VALUES ('USER', v_user)
        ON CONFLICT (owner_id) WHERE owner_type = 'USER' DO NOTHING;
      SELECT id INTO v_account FROM accounts WHERE owner_type = 'USER' AND owner_id = v_user;
    ELSIF v_type = 'ESCROW' THEN
      v_milestone := (v_acc ->> 'milestone_id')::uuid;
      SELECT project_id INTO v_project FROM milestones WHERE id = v_milestone;
      IF v_project IS NULL THEN
        RAISE EXCEPTION 'unknown escrow account' USING ERRCODE = 'insufficient_privilege';
      END IF;
      INSERT INTO accounts (owner_type, project_id, milestone_id)
        VALUES ('ESCROW', v_project, v_milestone)
        ON CONFLICT (milestone_id) WHERE owner_type = 'ESCROW' DO NOTHING;
      SELECT id INTO v_account FROM accounts WHERE owner_type = 'ESCROW' AND milestone_id = v_milestone;
    ELSIF v_type = 'BONUS' THEN
      v_project := (v_acc ->> 'project_id')::uuid;
      IF v_project IS NULL OR NOT EXISTS (SELECT 1 FROM projects WHERE id = v_project) THEN
        RAISE EXCEPTION 'unknown bonus account' USING ERRCODE = 'insufficient_privilege';
      END IF;
      INSERT INTO accounts (owner_type, project_id) VALUES ('BONUS', v_project)
        ON CONFLICT (project_id) WHERE owner_type = 'BONUS' DO NOTHING;
      SELECT id INTO v_account FROM accounts WHERE owner_type = 'BONUS' AND project_id = v_project;
    ELSIF v_type IN ('PLATFORM', 'EXTERNAL') THEN
      SELECT id INTO v_account FROM accounts WHERE owner_type = v_type::account_owner_type;
    END IF;
    IF v_account IS NULL THEN
      RAISE EXCEPTION 'unknown account' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF v_account = ANY (v_ids) THEN
      RAISE EXCEPTION 'an account appears once per transaction' USING ERRCODE = 'insufficient_privilege';
    END IF;
    INSERT INTO account_balances (account_id, may_go_negative)
      VALUES (v_account, v_type = 'EXTERNAL') ON CONFLICT (account_id) DO NOTHING;
    v_ids := v_ids || v_account;
    v_amounts := v_amounts || v_amount;
    v_types := v_types || v_type;
    v_users := v_users || v_user;
    v_projects := v_projects || v_project;
    v_milestones := v_milestones || v_milestone;
    v_sum := v_sum + v_amount;
  END LOOP;
  IF v_sum <> 0 THEN
    RAISE EXCEPTION 'entries must sum to 0' USING ERRCODE = 'insufficient_privilege';
  END IF;

  -- What the transaction is about, and whose project it is.
  IF v_kind IN ('ESCROW_FUND', 'RELEASE', 'REWARD', 'REFUND') THEN
    IF p_reference_type <> 'milestone' THEN
      RAISE EXCEPTION '% refers to a milestone', p_kind USING ERRCODE = 'insufficient_privilege';
    END IF;
    v_ref_milestone := p_reference_id;
    SELECT project_id INTO v_ref_project FROM milestones WHERE id = p_reference_id;
  ELSIF v_kind IN ('BONUS_FUND', 'BONUS_RETURN') THEN
    IF p_reference_type <> 'project' THEN
      RAISE EXCEPTION '% refers to a project', p_kind USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT id INTO v_ref_project FROM projects WHERE id = p_reference_id;
  ELSIF v_kind = 'DISPUTE_PARTIAL' THEN
    IF p_reference_type <> 'dispute' THEN
      RAISE EXCEPTION 'DISPUTE_PARTIAL refers to a dispute' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT project_id, milestone_id INTO v_ref_project, v_ref_milestone
      FROM disputes WHERE id = p_reference_id;
    IF v_ref_milestone IS NULL THEN
      RAISE EXCEPTION 'the dispute has no milestone' USING ERRCODE = 'insufficient_privilege';
    END IF;
  ELSE  -- DEPOSIT
    IF p_reference_type <> 'user' THEN
      RAISE EXCEPTION 'DEPOSIT refers to the user' USING ERRCODE = 'insufficient_privilege';
    END IF;
  END IF;
  IF v_kind <> 'DEPOSIT' THEN
    SELECT client_id INTO v_client FROM projects WHERE id = v_ref_project;
    IF v_client IS NULL THEN
      RAISE EXCEPTION 'unknown project' USING ERRCODE = 'insufficient_privilege';
    END IF;
  END IF;

  -- The accounts and signs each kind allows (the posting table in docs/plans/phase-10.md).
  IF (v_kind IN ('DEPOSIT', 'BONUS_FUND', 'REWARD', 'BONUS_RETURN', 'REFUND') AND v_n <> 2)
     OR (v_kind = 'ESCROW_FUND' AND v_n NOT IN (2, 3)) THEN  -- a fee or A of 0 has no entry
    RAISE EXCEPTION 'wrong number of entries for %', p_kind USING ERRCODE = 'insufficient_privilege';
  END IF;
  FOR i IN 1 .. v_n LOOP
    v_ok := CASE v_kind
      WHEN 'DEPOSIT' THEN
        (v_types[i] = 'EXTERNAL' AND v_amounts[i] < 0)
        OR (v_types[i] = 'USER' AND v_amounts[i] > 0 AND v_users[i] = p_reference_id
            AND v_amounts[i] BETWEEN 10000 AND 100000000
            AND (NOT v_web OR v_users[i] = app_uid()))
      WHEN 'ESCROW_FUND' THEN
        (v_types[i] = 'USER' AND v_amounts[i] < 0 AND v_users[i] = v_client)
        OR (v_types[i] = 'PLATFORM' AND v_amounts[i] > 0)
        OR (v_types[i] = 'ESCROW' AND v_amounts[i] > 0 AND v_milestones[i] = v_ref_milestone)
      WHEN 'BONUS_FUND' THEN
        (v_types[i] = 'USER' AND v_amounts[i] < 0 AND v_users[i] = v_client)
        OR (v_types[i] = 'BONUS' AND v_amounts[i] > 0 AND v_projects[i] = v_ref_project)
      WHEN 'RELEASE' THEN
        (v_types[i] = 'ESCROW' AND v_amounts[i] < 0 AND v_milestones[i] = v_ref_milestone)
        OR (v_types[i] = 'USER' AND v_amounts[i] > 0)
      WHEN 'DISPUTE_PARTIAL' THEN
        (v_types[i] = 'ESCROW' AND v_amounts[i] < 0 AND v_milestones[i] = v_ref_milestone)
        OR (v_types[i] = 'USER' AND v_amounts[i] > 0)
      WHEN 'REWARD' THEN
        (v_types[i] = 'BONUS' AND v_amounts[i] < 0 AND v_projects[i] = v_ref_project)
        OR (v_types[i] = 'USER' AND v_amounts[i] > 0)
      WHEN 'BONUS_RETURN' THEN
        (v_types[i] = 'BONUS' AND v_amounts[i] < 0 AND v_projects[i] = v_ref_project)
        OR (v_types[i] = 'USER' AND v_amounts[i] > 0 AND v_users[i] = v_client)
      WHEN 'REFUND' THEN
        (v_types[i] = 'ESCROW' AND v_amounts[i] < 0 AND v_milestones[i] = v_ref_milestone)
        OR (v_types[i] = 'USER' AND v_amounts[i] > 0 AND v_users[i] = v_client)
      ELSE false
    END;
    IF NOT coalesce(v_ok, false) THEN
      RAISE EXCEPTION 'entry % breaks the rules for %', i, p_kind USING ERRCODE = 'insufficient_privilege';
    END IF;
  END LOOP;
  IF v_web AND v_kind IN ('ESCROW_FUND', 'BONUS_FUND') AND v_client <> app_uid() THEN
    RAISE EXCEPTION 'only the project''s client funds it' USING ERRCODE = 'insufficient_privilege';
  END IF;

  -- A repeated key returns the original transaction when the entries are the same (§9.12.1
  -- row 6); with other entries it is refused.
  SELECT id INTO v_existing FROM ledger_transactions WHERE idempotency_key = p_key;
  IF v_existing IS NOT NULL THEN
    IF (SELECT kind FROM ledger_transactions WHERE id = v_existing) = v_kind
       AND (SELECT array_agg(account_id::text || ':' || amount_paisa::text ORDER BY account_id)
              FROM ledger_entries WHERE transaction_id = v_existing)
           = (SELECT array_agg(t.a::text || ':' || t.b::text ORDER BY t.a)
                FROM unnest(v_ids, v_amounts) AS t(a, b)) THEN
      RETURN v_existing;
    END IF;
    RAISE EXCEPTION 'this idempotency key was used for another transaction'
      USING ERRCODE = 'unique_violation';
  END IF;

  -- Lock the balances in account-id order (§14.11), then write everything at once.
  PERFORM 1 FROM account_balances WHERE account_id = ANY (v_ids) ORDER BY account_id FOR UPDATE;
  INSERT INTO ledger_transactions (kind, reference_type, reference_id, idempotency_key,
                                   created_by, note, at)
  VALUES (v_kind, p_reference_type, p_reference_id, p_key,
          CASE WHEN v_system THEN p_acting_for ELSE app_uid() END,
          coalesce(p_note, ''), coalesce(p_at, now()))
  RETURNING id INTO v_txn;
  INSERT INTO ledger_entries (transaction_id, account_id, amount_paisa)
  SELECT v_txn, t.a, t.b FROM unnest(v_ids, v_amounts) AS t(a, b);
  UPDATE account_balances b
     SET balance_paisa = b.balance_paisa + t.amt, version = b.version + 1, updated_at = now()
    FROM unnest(v_ids, v_amounts) AS t(acc, amt)
   WHERE b.account_id = t.acc;

  IF v_kind = 'DEPOSIT' AND EXISTS (
       SELECT 1 FROM account_balances b JOIN accounts a ON a.id = b.account_id
        WHERE b.account_id = ANY (v_ids) AND a.owner_type = 'USER'
          AND b.balance_paisa > 20000000000) THEN
    RAISE EXCEPTION 'the wallet is full' USING ERRCODE = 'DS001';
  END IF;
  -- A release, a dispute decision and a refund settle the whole escrow.
  IF v_kind IN ('RELEASE', 'DISPUTE_PARTIAL', 'REFUND') AND EXISTS (
       SELECT 1 FROM account_balances b JOIN accounts a ON a.id = b.account_id
        WHERE a.owner_type = 'ESCROW' AND a.milestone_id = v_ref_milestone
          AND b.balance_paisa <> 0) THEN
    RAISE EXCEPTION 'the escrow must be settled in full' USING ERRCODE = 'insufficient_privilege';
  END IF;
  RETURN v_txn;
END;
$$;
"""
POST_TRANSACTION_SIG = "post_transaction(text, text, uuid, text, jsonb, text, uuid, timestamptz)"

TRIGGERS = r"""
-- §9.12.1 invariant 1: every transaction's entries sum to 0 (checked at commit).
CREATE FUNCTION ledger_txn_balanced() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_sum numeric;
  v_n int;
BEGIN
  SELECT coalesce(sum(amount_paisa), 0), count(*) INTO v_sum, v_n
    FROM ledger_entries WHERE transaction_id = NEW.transaction_id;
  IF v_sum <> 0 OR v_n < 2 THEN
    RAISE EXCEPTION 'ledger transaction % is unbalanced', NEW.transaction_id
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NULL;
END;
$$;
CREATE CONSTRAINT TRIGGER ledger_entries_balanced AFTER INSERT ON ledger_entries
  DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_txn_balanced();

-- Append-only (§7.6 AO, §14.11).
CREATE TRIGGER ledger_transactions_append_only BEFORE UPDATE OR DELETE ON ledger_transactions
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER ledger_transactions_no_truncate BEFORE TRUNCATE ON ledger_transactions
  FOR EACH STATEMENT EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER ledger_entries_append_only BEFORE UPDATE OR DELETE ON ledger_entries
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER ledger_entries_no_truncate BEFORE TRUNCATE ON ledger_entries
  FOR EACH STATEMENT EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER accounts_immutable BEFORE UPDATE ON accounts
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER payouts_append_only BEFORE UPDATE OR DELETE ON payouts
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();
CREATE TRIGGER ledger_verify_runs_append_only BEFORE UPDATE OR DELETE ON ledger_verify_runs
  FOR EACH ROW EXECUTE FUNCTION reject_mutation();

-- D166: a money row's project is its milestone's, and neither ever changes.
CREATE FUNCTION money_project_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  expected uuid;
BEGIN
  IF TG_OP = 'UPDATE' AND (NEW.project_id IS DISTINCT FROM OLD.project_id
                           OR NEW.milestone_id IS DISTINCT FROM OLD.milestone_id) THEN
    RAISE EXCEPTION 'a money row never changes project or milestone'
      USING ERRCODE = 'check_violation';
  END IF;
  IF TG_TABLE_NAME = 'disputes' AND NEW.milestone_id IS NULL THEN
    SELECT id INTO expected FROM projects WHERE id = NEW.project_id;
  ELSE
    SELECT project_id INTO expected FROM milestones WHERE id = NEW.milestone_id;
  END IF;
  -- Nested: PL/pgSQL resolves NEW's fields when it runs an expression, and only payouts have
  -- member_id.
  IF TG_TABLE_NAME = 'payouts' THEN
    IF NOT EXISTS (
         SELECT 1 FROM team_members m JOIN teams t ON t.id = m.team_id
          WHERE m.id = NEW.member_id AND t.project_id = NEW.project_id
            AND m.developer_id = NEW.developer_id) THEN
      RAISE EXCEPTION 'a payout goes to a member of the project'
        USING ERRCODE = 'check_violation';
    END IF;
  END IF;
  IF expected IS NULL OR expected <> NEW.project_id THEN
    RAISE EXCEPTION 'project_id does not match its milestone' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER escrows_project_guard BEFORE INSERT OR UPDATE ON escrows
  FOR EACH ROW EXECUTE FUNCTION money_project_guard();
CREATE TRIGGER milestone_submissions_project_guard BEFORE INSERT OR UPDATE ON milestone_submissions
  FOR EACH ROW EXECUTE FUNCTION money_project_guard();
CREATE TRIGGER contribution_splits_project_guard BEFORE INSERT OR UPDATE ON contribution_splits
  FOR EACH ROW EXECUTE FUNCTION money_project_guard();
CREATE TRIGGER payouts_project_guard BEFORE INSERT ON payouts
  FOR EACH ROW EXECUTE FUNCTION money_project_guard();
CREATE TRIGGER disputes_project_guard BEFORE INSERT OR UPDATE ON disputes
  FOR EACH ROW EXECUTE FUNCTION money_project_guard();

-- §8 Escrow and D206: amounts are fixed once funded; only §8's moves; nothing leaves FROZEN except
-- back to FUNDED (Phase 12 unfreezes before it releases or refunds).
CREATE FUNCTION escrow_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
  IF OLD.status <> 'UNFUNDED' AND (NEW.gross_paisa, NEW.fee_paisa, NEW.amount_paisa)
       IS DISTINCT FROM (OLD.gross_paisa, OLD.fee_paisa, OLD.amount_paisa) THEN
    RAISE EXCEPTION 'a funded escrow keeps its amounts' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.status <> OLD.status AND (OLD.status::text, NEW.status::text) NOT IN (
       ('UNFUNDED', 'FUNDED'), ('FUNDED', 'FROZEN'), ('FROZEN', 'FUNDED'),
       ('FUNDED', 'RELEASED'), ('FUNDED', 'PARTIALLY_RELEASED'), ('FUNDED', 'REFUNDED')) THEN
    RAISE EXCEPTION 'escrow % → % is not allowed', OLD.status, NEW.status
      USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER escrows_guard BEFORE UPDATE ON escrows
  FOR EACH ROW EXECUTE FUNCTION escrow_guard();

-- A decided submission never changes; what was submitted never changes.
CREATE FUNCTION submission_guard() RETURNS trigger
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
CREATE TRIGGER milestone_submissions_guard BEFORE UPDATE ON milestone_submissions
  FOR EACH ROW EXECUTE FUNCTION submission_guard();

-- §7.6 "Σ bp = 10000", shares for exactly the split's members, and D187's immutability: once
-- agreed, applied or used, only `used` may turn true (the release marks it).
CREATE FUNCTION split_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  v_total bigint;
BEGIN
  IF TG_OP = 'UPDATE' AND (OLD.status IN ('AGREED', 'DEFAULT_APPLIED', 'OVERRIDDEN') OR OLD.used) THEN
    IF (NEW.members, NEW.shares, NEW.agreements, NEW.status, NEW.deadline_at, NEW.proposals,
        NEW.proposed_by, NEW.version)
         IS DISTINCT FROM (OLD.members, OLD.shares, OLD.agreements, OLD.status, OLD.deadline_at,
                           OLD.proposals, OLD.proposed_by, OLD.version)
       OR (OLD.used AND NOT NEW.used) THEN
      RAISE EXCEPTION 'a settled split never changes' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
  END IF;
  IF (SELECT count(DISTINCT m) FROM unnest(NEW.members) AS m) <> cardinality(NEW.members)
     OR (SELECT count(*) FROM jsonb_object_keys(NEW.shares)) <> cardinality(NEW.members)
     OR EXISTS (SELECT 1 FROM unnest(NEW.members) AS m WHERE NOT (NEW.shares ? m::text)) THEN
    RAISE EXCEPTION 'shares are for exactly the split''s members' USING ERRCODE = 'check_violation';
  END IF;
  IF EXISTS (SELECT 1 FROM jsonb_each(NEW.shares) AS e
              WHERE jsonb_typeof(e.value) <> 'number' OR e.value::text !~ '^[0-9]{1,5}$'
                 OR e.value::text::int > 10000) THEN
    RAISE EXCEPTION 'each share is 0 to 10000 basis points' USING ERRCODE = 'check_violation';
  END IF;
  SELECT sum(e.value::text::bigint) INTO v_total FROM jsonb_each(NEW.shares) AS e;
  IF v_total <> 10000 THEN
    RAISE EXCEPTION 'shares sum to 10000 basis points' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
END;
$$;
CREATE TRIGGER contribution_splits_guard BEFORE INSERT OR UPDATE ON contribution_splits
  FOR EACH ROW EXECUTE FUNCTION split_guard();
"""
TRIGGER_FUNCTIONS = (
    "ledger_txn_balanced()",
    "money_project_guard()",
    "escrow_guard()",
    "submission_guard()",
    "split_guard()",
)

READ = "is_participant(project_id) OR is_admin() OR is_system()"
POLICIES = f"""
CREATE POLICY ledger_read ON accounts FOR SELECT TO {DML_ROLES}
  USING (is_system() OR is_admin() OR is_account_reader(id));
CREATE POLICY ledger_read ON account_balances FOR SELECT TO {DML_ROLES}
  USING (is_system() OR is_admin() OR is_account_reader(account_id));
CREATE POLICY ledger_read ON ledger_transactions FOR SELECT TO {DML_ROLES}
  USING (is_system() OR is_admin() OR ledger_txn_visible(id));
CREATE POLICY ledger_read ON ledger_entries FOR SELECT TO {DML_ROLES}
  USING (is_system() OR is_admin() OR is_account_reader(account_id));

CREATE POLICY money_select ON escrows FOR SELECT TO {DML_ROLES} USING ({READ});
CREATE POLICY system_insert ON escrows FOR INSERT TO {DML_ROLES} WITH CHECK (is_system());
CREATE POLICY system_update ON escrows FOR UPDATE TO {DML_ROLES}
  USING (is_system()) WITH CHECK (is_system());

CREATE POLICY money_select ON milestone_submissions FOR SELECT TO {DML_ROLES} USING ({READ});
CREATE POLICY system_insert ON milestone_submissions FOR INSERT TO {DML_ROLES}
  WITH CHECK (is_system());
CREATE POLICY system_update ON milestone_submissions FOR UPDATE TO {DML_ROLES}
  USING (is_system()) WITH CHECK (is_system());

CREATE POLICY money_select ON contribution_splits FOR SELECT TO {DML_ROLES} USING ({READ});
CREATE POLICY system_insert ON contribution_splits FOR INSERT TO {DML_ROLES}
  WITH CHECK (is_system());
CREATE POLICY system_update ON contribution_splits FOR UPDATE TO {DML_ROLES}
  USING (is_system()) WITH CHECK (is_system());

-- Former members keep reading their own payouts (D181).
CREATE POLICY money_select ON payouts FOR SELECT TO {DML_ROLES}
  USING ({READ} OR developer_id = app_uid());
CREATE POLICY system_insert ON payouts FOR INSERT TO {DML_ROLES} WITH CHECK (is_system());

CREATE POLICY money_select ON disputes FOR SELECT TO {DML_ROLES}
  USING ({READ} OR opened_by = app_uid());
CREATE POLICY system_insert ON disputes FOR INSERT TO {DML_ROLES} WITH CHECK (is_system());
CREATE POLICY system_update ON disputes FOR UPDATE TO {DML_ROLES}
  USING (is_system()) WITH CHECK (is_system());

CREATE POLICY admin_select ON platform_alerts FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR is_system());
CREATE POLICY system_insert ON platform_alerts FOR INSERT TO {DML_ROLES} WITH CHECK (is_system());
CREATE POLICY system_update ON platform_alerts FOR UPDATE TO {DML_ROLES}
  USING (is_system()) WITH CHECK (is_system());

CREATE POLICY admin_select ON ledger_verify_runs FOR SELECT TO {DML_ROLES}
  USING (is_admin() OR is_system());
CREATE POLICY system_insert ON ledger_verify_runs FOR INSERT TO {DML_ROLES}
  WITH CHECK (is_system());
"""

# The singleton accounts (D182) and an UNFUNDED escrow for every milestone of a project that was
# already IN_PROGRESS (D184); their milestones may be funded while ACTIVE.
SEED_AND_BACKFILL = r"""
INSERT INTO accounts (owner_type) VALUES ('PLATFORM'), ('EXTERNAL');
INSERT INTO account_balances (account_id, may_go_negative)
  SELECT id, owner_type = 'EXTERNAL' FROM accounts WHERE owner_type IN ('PLATFORM', 'EXTERNAL');
INSERT INTO escrows (project_id, milestone_id)
  SELECT m.project_id, m.id FROM milestones m JOIN projects p ON p.id = m.project_id
   WHERE p.status = 'IN_PROGRESS';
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
    op.execute(HELPERS)
    for fn in HELPER_NAMES:
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC, devsync_readonly")
        op.execute(f"GRANT EXECUTE ON FUNCTION {fn} TO {DML_ROLES}")
    op.execute(POST_TRANSACTION)
    op.execute(f"REVOKE ALL ON FUNCTION {POST_TRANSACTION_SIG} FROM PUBLIC, devsync_readonly")
    op.execute(f"GRANT EXECUTE ON FUNCTION {POST_TRANSACTION_SIG} TO {DML_ROLES}")
    op.execute(TRIGGERS)
    for fn in TRIGGER_FUNCTIONS:
        op.execute(f"REVOKE ALL ON FUNCTION {fn} FROM PUBLIC, {DML_ROLES}, devsync_readonly")
    op.execute(_rls())
    op.execute(POLICIES)
    # The ledger is written only through post_transaction() (§14.15): SELECT only.
    op.execute(
        "REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON accounts, account_balances, "
        f"ledger_transactions, ledger_entries FROM {DML_ROLES}"
    )
    op.execute(f"REVOKE UPDATE, DELETE, TRUNCATE ON payouts, ledger_verify_runs FROM {DML_ROLES}")
    op.execute(
        "REVOKE DELETE, TRUNCATE ON escrows, milestone_submissions, contribution_splits, "
        f"disputes, platform_alerts FROM {DML_ROLES}"
    )
    op.execute(SEED_AND_BACKFILL)


def upgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.create_table(
        "ledger_verify_runs",
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ok", sa.Boolean(), nullable=False),
        sa.Column("counts", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "mismatches",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="[]",
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_verify_runs")),
    )
    op.create_index("ix_ledger_verify_runs_at", "ledger_verify_runs", ["at"], unique=False)
    op.create_table(
        "platform_alerts",
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column(
            "severity",
            sa.Enum("CRITICAL", "HIGH", "MEDIUM", "LOW", name="alert_severity"),
            nullable=False,
        ),
        sa.Column("entity_type", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.UUID(), nullable=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column(
            "details", postgresql.JSONB(astext_type=sa.Text()), server_default="{}", nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum("OPEN", "RESOLVED", name="alert_status"),
            server_default="OPEN",
            nullable=False,
        ),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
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
        sa.CheckConstraint("type ~ '^[a-z_.]{1,60}$'", name=op.f("ck_platform_alerts_type_format")),
        sa.CheckConstraint(
            "char_length(entity_type) BETWEEN 1 AND 40",
            name=op.f("ck_platform_alerts_entity_type_len"),
        ),
        sa.CheckConstraint(
            "char_length(message) BETWEEN 1 AND 1000", name=op.f("ck_platform_alerts_message_len")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_platform_alerts")),
    )
    op.create_index(
        "uq_platform_alerts_open",
        "platform_alerts",
        [
            "type",
            "entity_type",
            sa.literal_column("coalesce(entity_id, '00000000-0000-0000-0000-000000000000'::uuid)"),
        ],
        unique=True,
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.create_table(
        "ledger_transactions",
        sa.Column(
            "kind",
            sa.Enum(
                "DEPOSIT",
                "ESCROW_FUND",
                "FEE",
                "RELEASE",
                "REWARD",
                "PENALTY_REFUND",
                "REFUND",
                "DISPUTE_PARTIAL",
                "BONUS_FUND",
                "BONUS_RETURN",
                name="ledger_kind",
            ),
            nullable=False,
        ),
        sa.Column("reference_type", sa.Text(), nullable=False),
        sa.Column("reference_id", sa.UUID(), nullable=True),
        sa.Column("idempotency_key", sa.Text(), nullable=False),
        sa.Column("created_by", sa.UUID(), nullable=True),
        sa.Column("note", sa.Text(), server_default="", nullable=False),
        sa.Column(
            "at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "char_length(idempotency_key) BETWEEN 1 AND 200",
            name=op.f("ck_ledger_transactions_key_len"),
        ),
        sa.CheckConstraint(
            "char_length(note) <= 500", name=op.f("ck_ledger_transactions_note_len")
        ),
        sa.CheckConstraint(
            "char_length(reference_type) BETWEEN 1 AND 40",
            name=op.f("ck_ledger_transactions_reference_type_len"),
        ),
        sa.ForeignKeyConstraint(
            ["created_by"], ["users.id"], name=op.f("fk_ledger_transactions_created_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_transactions")),
        sa.UniqueConstraint("idempotency_key", name=op.f("uq_ledger_transactions_idempotency_key")),
    )
    op.create_index("ix_ledger_transactions_at", "ledger_transactions", ["at", "id"], unique=False)
    op.create_index(
        "ix_ledger_transactions_reference",
        "ledger_transactions",
        ["reference_type", "reference_id"],
        unique=False,
    )
    op.create_table(
        "accounts",
        sa.Column(
            "owner_type",
            sa.Enum("USER", "PLATFORM", "ESCROW", "BONUS", "EXTERNAL", name="account_owner_type"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.UUID(), nullable=True),
        sa.Column("project_id", sa.UUID(), nullable=True),
        sa.Column("milestone_id", sa.UUID(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "(owner_type = 'USER' AND owner_id IS NOT NULL AND project_id IS NULL AND milestone_id IS NULL) OR (owner_type = 'ESCROW' AND owner_id IS NULL AND project_id IS NOT NULL AND milestone_id IS NOT NULL) OR (owner_type = 'BONUS' AND owner_id IS NULL AND project_id IS NOT NULL AND milestone_id IS NULL) OR (owner_type IN ('PLATFORM', 'EXTERNAL') AND owner_id IS NULL AND project_id IS NULL AND milestone_id IS NULL)",
            name=op.f("ck_accounts_owner_matches_type"),
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_accounts_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["owner_id"], ["users.id"], name=op.f("fk_accounts_owner_id_users"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_accounts_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
    )
    op.create_index(
        "uq_accounts_bonus",
        "accounts",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("owner_type = 'BONUS'"),
    )
    op.create_index(
        "uq_accounts_escrow",
        "accounts",
        ["milestone_id"],
        unique=True,
        postgresql_where=sa.text("owner_type = 'ESCROW'"),
    )
    op.create_index(
        "uq_accounts_singleton",
        "accounts",
        ["owner_type"],
        unique=True,
        postgresql_where=sa.text("owner_type IN ('PLATFORM', 'EXTERNAL')"),
    )
    op.create_index(
        "uq_accounts_user",
        "accounts",
        ["owner_id"],
        unique=True,
        postgresql_where=sa.text("owner_type = 'USER'"),
    )
    op.create_table(
        "contribution_splits",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("milestone_id", sa.UUID(), nullable=False),
        sa.Column("proposed_by", sa.UUID(), nullable=True),
        sa.Column("members", postgresql.ARRAY(sa.UUID()), nullable=False),
        sa.Column("shares", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "agreements",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default="{}",
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "PROPOSED",
                "AGREED",
                "DISPUTED",
                "DEFAULT_APPLIED",
                "WITHDRAWN",
                "OVERRIDDEN",
                name="split_status",
            ),
            nullable=False,
        ),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("proposals", sa.SmallInteger(), server_default="0", nullable=False),
        sa.Column("used", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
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
            "jsonb_typeof(agreements) = 'object'",
            name=op.f("ck_contribution_splits_agreements_object"),
        ),
        sa.CheckConstraint(
            "jsonb_typeof(shares) = 'object'", name=op.f("ck_contribution_splits_shares_object")
        ),
        sa.CheckConstraint(
            "status <> 'PROPOSED' OR deadline_at IS NOT NULL",
            name=op.f("ck_contribution_splits_proposed_has_deadline"),
        ),
        sa.CheckConstraint(
            "cardinality(members) BETWEEN 1 AND 50",
            name=op.f("ck_contribution_splits_members_count"),
        ),
        sa.CheckConstraint(
            "proposals BETWEEN 0 AND 5", name=op.f("ck_contribution_splits_proposals_max")
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_contribution_splits_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_contribution_splits_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["proposed_by"], ["users.id"], name=op.f("fk_contribution_splits_proposed_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_contribution_splits")),
        sa.UniqueConstraint("milestone_id", name=op.f("uq_contribution_splits_milestone_id")),
    )
    op.create_table(
        "disputes",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("milestone_id", sa.UUID(), nullable=True),
        sa.Column("review_id", sa.UUID(), nullable=True),
        sa.Column("opened_by", sa.UUID(), nullable=False),
        sa.Column(
            "category",
            sa.Enum(
                "MILESTONE_QUALITY",
                "PAYMENT_SPLIT",
                "UNFAIR_REVIEW",
                "MEMBER_LEFT",
                "OTHER",
                name="dispute_category",
            ),
            nullable=False,
        ),
        sa.Column("claim", sa.Text(), nullable=False),
        sa.Column("requested_outcome", sa.Text(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("OPEN", "DECIDED", "WITHDRAWN", name="dispute_status"),
            server_default="OPEN",
            nullable=False,
        ),
        sa.Column("evidence_deadline", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("decision_reason", sa.Text(), nullable=True),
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
            "char_length(claim) BETWEEN 1 AND 4000", name=op.f("ck_disputes_claim_len")
        ),
        sa.CheckConstraint(
            "char_length(requested_outcome) BETWEEN 1 AND 1000",
            name=op.f("ck_disputes_requested_outcome_len"),
        ),
        sa.CheckConstraint(
            "decision_reason IS NULL OR char_length(decision_reason) BETWEEN 20 AND 4000",
            name=op.f("ck_disputes_decision_reason_len"),
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_disputes_decided_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_disputes_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["opened_by"], ["users.id"], name=op.f("fk_disputes_opened_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_disputes_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_disputes")),
    )
    op.create_index("ix_disputes_milestone", "disputes", ["milestone_id"], unique=False)
    op.create_index(
        "ix_disputes_project_status", "disputes", ["project_id", "status"], unique=False
    )
    op.create_table(
        "escrows",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("milestone_id", sa.UUID(), nullable=False),
        sa.Column("gross_paisa", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("fee_paisa", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("amount_paisa", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "UNFUNDED",
                "FUNDED",
                "FROZEN",
                "RELEASED",
                "PARTIALLY_RELEASED",
                "REFUNDED",
                name="escrow_status",
            ),
            server_default="UNFUNDED",
            nullable=False,
        ),
        sa.Column("funded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("frozen_reason", sa.Text(), nullable=True),
        sa.Column("transaction_id", sa.UUID(), nullable=True),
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
            "(status = 'FROZEN') = (frozen_reason IS NOT NULL)",
            name=op.f("ck_escrows_frozen_iff_reason"),
        ),
        sa.CheckConstraint(
            "(status = 'UNFUNDED') = (funded_at IS NULL)",
            name=op.f("ck_escrows_funded_iff_funded_at"),
        ),
        sa.CheckConstraint(
            "char_length(frozen_reason) <= 500", name=op.f("ck_escrows_frozen_reason_len")
        ),
        sa.CheckConstraint(
            "gross_paisa >= 0 AND fee_paisa >= 0 AND amount_paisa >= 0 AND gross_paisa = fee_paisa + amount_paisa",
            name=op.f("ck_escrows_gross_is_fee_plus_amount"),
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_escrows_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_escrows_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["ledger_transactions.id"],
            name=op.f("fk_escrows_transaction_id_ledger_transactions"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_escrows")),
        sa.UniqueConstraint("milestone_id", name=op.f("uq_escrows_milestone_id")),
    )
    op.create_index("ix_escrows_project_status", "escrows", ["project_id", "status"], unique=False)
    op.create_table(
        "milestone_submissions",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("milestone_id", sa.UUID(), nullable=False),
        sa.Column("round", sa.SmallInteger(), nullable=False),
        sa.Column("submitted_by", sa.UUID(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.UUID()), server_default="{}", nullable=False),
        sa.Column(
            "decision",
            sa.Enum(
                "PENDING",
                "APPROVED",
                "CHANGES",
                "DISPUTED",
                "AUTO_APPROVED",
                name="submission_decision",
            ),
            server_default="PENDING",
            nullable=False,
        ),
        sa.Column("rating", sa.SmallInteger(), nullable=True),
        sa.Column(
            "reason",
            sa.Enum(
                "MISUNDERSTOOD_REQUIREMENTS",
                "BUGS",
                "INCOMPLETE",
                "DESIGN_QUALITY",
                "OTHER",
                name="changes_reason",
            ),
            nullable=True,
        ),
        sa.Column("comment", sa.Text(), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("auto_approve_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decided_by", sa.UUID(), nullable=True),
        sa.Column("auto", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("warned_at", sa.DateTime(timezone=True), nullable=True),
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
            "(decision = 'AUTO_APPROVED') = auto", name=op.f("ck_milestone_submissions_auto_iff")
        ),
        sa.CheckConstraint(
            "(decision = 'PENDING') = (decided_at IS NULL)",
            name=op.f("ck_milestone_submissions_decided_iff"),
        ),
        sa.CheckConstraint(
            "decision <> 'CHANGES' OR (reason IS NOT NULL AND comment IS NOT NULL)",
            name=op.f("ck_milestone_submissions_changes_have_reason"),
        ),
        sa.CheckConstraint(
            "decision NOT IN ('APPROVED', 'AUTO_APPROVED') OR rating IS NOT NULL",
            name=op.f("ck_milestone_submissions_approval_has_rating"),
        ),
        sa.CheckConstraint(
            "cardinality(evidence_ids) <= 50", name=op.f("ck_milestone_submissions_evidence_max")
        ),
        sa.CheckConstraint(
            "char_length(comment) <= 2000", name=op.f("ck_milestone_submissions_comment_len")
        ),
        sa.CheckConstraint(
            "char_length(description) BETWEEN 1 AND 4000",
            name=op.f("ck_milestone_submissions_description_len"),
        ),
        sa.CheckConstraint(
            "rating IS NULL OR rating BETWEEN 1 AND 5",
            name=op.f("ck_milestone_submissions_rating_range"),
        ),
        sa.CheckConstraint(
            "round BETWEEN 1 AND 100", name=op.f("ck_milestone_submissions_round_range")
        ),
        sa.ForeignKeyConstraint(
            ["decided_by"], ["users.id"], name=op.f("fk_milestone_submissions_decided_by_users")
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_milestone_submissions_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_milestone_submissions_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["submitted_by"], ["users.id"], name=op.f("fk_milestone_submissions_submitted_by_users")
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_milestone_submissions")),
        sa.UniqueConstraint("milestone_id", "round", name="uq_milestone_submissions_round"),
    )
    op.create_index(
        "ix_milestone_submissions_due",
        "milestone_submissions",
        ["auto_approve_at"],
        unique=False,
        postgresql_where=sa.text("decision = 'PENDING'"),
    )
    op.create_index(
        "ix_milestone_submissions_project",
        "milestone_submissions",
        ["project_id", "submitted_at", "id"],
        unique=False,
    )
    op.create_index(
        "uq_milestone_submissions_one_pending",
        "milestone_submissions",
        ["milestone_id"],
        unique=True,
        postgresql_where=sa.text("decision = 'PENDING'"),
    )
    op.create_table(
        "account_balances",
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("balance_paisa", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("may_go_negative", sa.Boolean(), server_default="false", nullable=False),
        sa.Column("version", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint(
            "may_go_negative OR balance_paisa >= 0", name=op.f("ck_account_balances_balance_nonneg")
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_account_balances_account_id_accounts"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_account_balances")),
        sa.UniqueConstraint("account_id", name=op.f("uq_account_balances_account_id")),
    )
    op.create_table(
        "ledger_entries",
        sa.Column("transaction_id", sa.UUID(), nullable=False),
        sa.Column("account_id", sa.UUID(), nullable=False),
        sa.Column("amount_paisa", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.UUID(), server_default=sa.text("gen_random_uuid()"), nullable=False),
        sa.CheckConstraint("amount_paisa <> 0", name=op.f("ck_ledger_entries_amount_nonzero")),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["accounts.id"],
            name=op.f("fk_ledger_entries_account_id_accounts"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["ledger_transactions.id"],
            name=op.f("fk_ledger_entries_transaction_id_ledger_transactions"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ledger_entries")),
    )
    op.create_index(
        "ix_ledger_entries_account_transaction",
        "ledger_entries",
        ["account_id", "transaction_id"],
        unique=False,
    )
    op.create_index(
        "ix_ledger_entries_transaction", "ledger_entries", ["transaction_id"], unique=False
    )
    op.create_table(
        "payouts",
        sa.Column("project_id", sa.UUID(), nullable=False),
        sa.Column("milestone_id", sa.UUID(), nullable=False),
        sa.Column("member_id", sa.UUID(), nullable=False),
        sa.Column("developer_id", sa.UUID(), nullable=False),
        sa.Column("share_bp", sa.Integer(), nullable=False),
        sa.Column("base_paisa", sa.BigInteger(), nullable=False),
        sa.Column("paid_paisa", sa.BigInteger(), nullable=False),
        sa.Column("adjustment_paisa", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column(
            "payout_case", sa.Enum("REWARD", "BASE", "PENALTY", name="payout_case"), nullable=False
        ),
        sa.Column("policy", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("settings_version", sa.Integer(), nullable=False),
        sa.Column("transaction_id", sa.UUID(), nullable=True),
        sa.Column("reward_transaction_id", sa.UUID(), nullable=True),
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
            "(payout_case = 'REWARD') = (adjustment_paisa > 0)",
            name=op.f("ck_payouts_reward_iff_positive"),
        ),
        sa.CheckConstraint(
            "payout_case <> 'PENALTY' OR adjustment_paisa = paid_paisa - base_paisa",
            name=op.f("ck_payouts_penalty_adjustment"),
        ),
        sa.CheckConstraint(
            "payout_case = 'PENALTY' OR paid_paisa = base_paisa",
            name=op.f("ck_payouts_paid_in_full_unless_penalty"),
        ),
        sa.CheckConstraint(
            "base_paisa >= 0 AND paid_paisa >= 0", name=op.f("ck_payouts_amounts_nonneg")
        ),
        sa.CheckConstraint("paid_paisa <= base_paisa", name=op.f("ck_payouts_paid_within_base")),
        sa.CheckConstraint("share_bp BETWEEN 0 AND 10000", name=op.f("ck_payouts_share_range")),
        sa.ForeignKeyConstraint(
            ["developer_id"],
            ["users.id"],
            name=op.f("fk_payouts_developer_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["member_id"],
            ["team_members.id"],
            name=op.f("fk_payouts_member_id_team_members"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["milestone_id"],
            ["milestones.id"],
            name=op.f("fk_payouts_milestone_id_milestones"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["project_id"],
            ["projects.id"],
            name=op.f("fk_payouts_project_id_projects"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["reward_transaction_id"],
            ["ledger_transactions.id"],
            name=op.f("fk_payouts_reward_transaction_id_ledger_transactions"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["transaction_id"],
            ["ledger_transactions.id"],
            name=op.f("fk_payouts_transaction_id_ledger_transactions"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_payouts")),
        sa.UniqueConstraint("milestone_id", "member_id", name="uq_payouts_milestone_member"),
    )
    op.create_index(
        "ix_payouts_developer", "payouts", ["developer_id", "created_at", "id"], unique=False
    )
    op.create_index("ix_payouts_project", "payouts", ["project_id", "milestone_id"], unique=False)
    # ### end Alembic commands ###
    _apply()


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    op.drop_index("ix_payouts_project", table_name="payouts")
    op.drop_index("ix_payouts_developer", table_name="payouts")
    op.drop_table("payouts")
    op.drop_index("ix_ledger_entries_transaction", table_name="ledger_entries")
    op.drop_index("ix_ledger_entries_account_transaction", table_name="ledger_entries")
    op.drop_table("ledger_entries")
    op.drop_table("account_balances")
    op.drop_index(
        "uq_milestone_submissions_one_pending",
        table_name="milestone_submissions",
        postgresql_where=sa.text("decision = 'PENDING'"),
    )
    op.drop_index("ix_milestone_submissions_project", table_name="milestone_submissions")
    op.drop_index(
        "ix_milestone_submissions_due",
        table_name="milestone_submissions",
        postgresql_where=sa.text("decision = 'PENDING'"),
    )
    op.drop_table("milestone_submissions")
    op.drop_index("ix_escrows_project_status", table_name="escrows")
    op.drop_table("escrows")
    op.drop_index("ix_disputes_project_status", table_name="disputes")
    op.drop_index("ix_disputes_milestone", table_name="disputes")
    op.drop_table("disputes")
    op.drop_table("contribution_splits")
    op.drop_index(
        "uq_accounts_user", table_name="accounts", postgresql_where=sa.text("owner_type = 'USER'")
    )
    op.drop_index(
        "uq_accounts_singleton",
        table_name="accounts",
        postgresql_where=sa.text("owner_type IN ('PLATFORM', 'EXTERNAL')"),
    )
    op.drop_index(
        "uq_accounts_escrow",
        table_name="accounts",
        postgresql_where=sa.text("owner_type = 'ESCROW'"),
    )
    op.drop_index(
        "uq_accounts_bonus", table_name="accounts", postgresql_where=sa.text("owner_type = 'BONUS'")
    )
    op.drop_table("accounts")
    op.drop_index("ix_ledger_transactions_reference", table_name="ledger_transactions")
    op.drop_index("ix_ledger_transactions_at", table_name="ledger_transactions")
    op.drop_table("ledger_transactions")
    op.drop_index(
        "uq_platform_alerts_open",
        table_name="platform_alerts",
        postgresql_where=sa.text("status = 'OPEN'"),
    )
    op.drop_table("platform_alerts")
    op.drop_index("ix_ledger_verify_runs_at", table_name="ledger_verify_runs")
    op.drop_table("ledger_verify_runs")
    # ### end Alembic commands ###
    # Policies and triggers went with their tables; the functions and types after them.
    for fn in (POST_TRANSACTION_SIG, *TRIGGER_FUNCTIONS, *HELPER_NAMES):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}")
    for enum_name in ENUMS:
        op.execute(f"DROP TYPE IF EXISTS {enum_name}")
