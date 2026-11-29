# Phase 10 — Deliverables, escrow, payments (plan)

> Approved 2026-11-29; committed as `docs/plans/phase-10.md` on branch `phase-10` (created
> from `main` = `0c5bb16`; decisions committed in `1cc994c`). Owner: Sara Binte Shafayet, with
> Claude Code.
>
> - **Spec:** §1.6, §2.2, §6.2, §7.6–7.9, §8, §9.0 A11, §9.11–9.13, §9.17, §10.1–10.4, §11, §12,
>   §13.2–13.10, §13.13–13.14, §14.5–14.8, §14.11, §14.13 row 10, §14.15, §14.20, §15.1, §16,
>   §17 Phase 10, §17.0, §18.2, §18.4.
> - **Binding input:** `phase-10-start-prompt.md` Step 5, decisions 1–20 → **D180–D199**. My own
>   decisions are D200–D207; the next free number is **D208**.

**Skills loaded for the frontend work:** `devsync-ui` (with `references/components.md`, which
already names EscrowTimeline and SplitEditor) and `frontend-design`. Where they differ,
`devsync-ui` wins: the money screens reuse the app's tokens and parts.

## Context

Phase 9 left a working workspace with a read-only Milestones tab and a Payments tab that says
"arrives in Phase 10". The risk engine's `BUDGET` and `AUTO_APPROVAL_SOON` rules are fed zeros,
and the Inventory seed has no money. Phase 10 makes the money real:
- an append-only double-entry ledger that only one `SECURITY DEFINER` function can write;
- a simulated wallet;
- escrow funded at the start and per milestone;
- submission, review and auto-approval;
- contribution splits;
- payouts by the [PCS] payment policy (Eq. 20–23), reproducing §9.12.1 to the paisa;
- the dispute hold;
- nightly verification of the six invariants;
- the four money screens.

It is on the Demo 2 walkthrough (Mon 7 Dec): "submitted → changes requested → resubmitted →
approved with 5 stars → payout with reward → a member objects to a split". **Money is the one
area where a bug is unacceptable: every paisa reconciles.**

**Estimate:** 4–5 working days, in D198's order. All eight §9.12.1 numbers were recomputed
independently with `Decimal` before planning, and they match.

## Decisions

**D180–D199 = start prompt decisions 1–20** (recorded in full in `DECISIONS.md`):

| No. | Topic |
|---|---|
| D180 | Scope |
| D181 | Who sees and changes money; RLS |
| D182 | The ledger |
| D183 | Wallet |
| D184 | Funding and the start |
| D185 | Submission and review |
| D186 | Auto-approval |
| D187 | Splits |
| D188 | Payment policy and release |
| D189 | Dispute hold |
| D190 | `ledger.verify`, alerts, report |
| D191 | Earnings, overview, CSV |
| D192 | Notifications and events |
| D193 | Monitoring |
| D194 | Seed |
| D195 | Test routes |
| D196 | Extra endpoints |
| D197 | Screens and baselines |
| D198 | Order |
| D199 | Vocabulary and one source of truth |

**Mine (D200 onward):**

- **D200** (recorded): `PENALTY_REFUND` stays in the enum but is never posted alone. The penalty
  refund is a `client +…` entry inside the `RELEASE`, as §9.12.1 row 4 shows.
- **D201** (recorded): the dispute hold doesn't move the project to `ON_HOLD`. It freezes the
  money, not the work, and Phase 12 decides blocking disputes.
- **D202 · Which session posts.**
  - **Deposits** run in the client's own web session (`devsync_app`), so the definer's web branch
    really enforces "DEPOSIT, own account, role CLIENT".
  - **Every other money action** (start, fund, approve, request changes, auto-approve, release,
    splits, the hold) runs in one SYSTEM transaction (`open_session(DbContext.system(),
    job=True)`, the D149 pattern). It changes milestone, escrow and submission rows that only
    SYSTEM writes. The `idempotency_keys` row (its policy allows SYSTEM) is reserved and
    completed in that same transaction, so a crash leaves neither the key nor the posting.
  - The definer takes `p_acting_for` (→ `created_by`) only from SYSTEM. On the web branch,
    `created_by` is always `app_uid()`.
  - *Rejected:* everything through the web session, which can't write the state tables.
    Deposits as SYSTEM: the web branch decision 3 describes would then be unused code.
- **D203 · Entries name accounts by owner, and the definer resolves them.**
  - `post_transaction(kind, ref_type, ref_id, key, entries jsonb, note, acting_for)` takes
    `[{"account": {"type": "USER", "user_id": …} | {"type": "ESCROW", "milestone_id": …} |
    {"type": "BONUS", "project_id": …} | {"type": "PLATFORM"} | {"type": "EXTERNAL"},
    "amount_paisa": n}]`.
  - It resolves, or creates on first use, the USER, ESCROW and BONUS accounts. PLATFORM and
    EXTERNAL are inserted once by the migration.
  - This makes the per-kind sign rules checkable on owner types, and nobody can point an entry at
    a raw account id they found.
  - *Rejected:* callers passing account ids, which would need a second definer to create
    accounts, and the rules couldn't see the owners.
- **D204 · The seed's reward and its two split kinds** (D194 needs one agreed split, one
  `DEFAULT_APPLIED` and one reward; Requirements' only skill is React and only Arif finished its
  tasks).
  - Requirements' second task ("Screens to build") is finished by Nusrat on day 2. That is before
    her day-3 last activity, so `INACTIVE_MEMBER` stays at 8 days and the forecast is unchanged.
    Requirements then has a two-person split that nobody proposes → `DEFAULT_APPLIED`.
  - UI design: Arif (lead) proposes and Nusrat agrees → `AGREED`.
  - **Reward:** Arif's React bid becomes ৳20,000. Two extra eligible React bids (from existing
    seed developers) at ৳26,000 and ৳28,000 put the slot median at ৳26,000. Requirements is on
    time with 5 stars and no revisions → u > 0.
  - The seed asserts that formation still picks the D154 team; the D116 ordering project is
    untouched.
  - *Rejected:* changing D154's milestone skills or dates, which would change the risk set.
- **D205 · The risk engine's money inputs are in escrow amounts (A), not gross (G).**
  - released = Σ member base payouts after penalty (rewards come from the pool, not the budget);
  - committed = Σ escrow amounts while `FUNDED` or `FROZEN` (frozen money is still held, an
    addition to D193's "FUNDED");
  - next milestone = the G of the earliest unfunded milestone by baseline ES (the wallet must
    cover G);
  - budget = the project budget.

  On the Inventory seed at day 12 this gives (2 paid + 2 funded) × 0.95 = 66.5 % against progress
  ≈ 49 % + 20, so `BUDGET` stays quiet, as D194 requires. The seed asserts it.
  - *Rejected:* G for released and committed. 70 % would fire `BUDGET` on the seed, and the fee
    is the platform's money, not spending on the work.
- **D206 · Escrow rows keep G, F and A.** §7.6 gives `escrows` only `amount_paisa`. D184 ("a
  funded escrow keeps the amount it was funded with") and invariant 3 (G = fee + payouts +
  refunds + remaining) need all three. So `escrows` has `gross_paisa`, `fee_paisa` and
  `amount_paisa` (A) as written at funding, CHECK `gross = fee + amount`, and nothing after
  funding changes them.
  - *Rejected:* recomputing G from the current budget, which breaks after a D127 budget raise.
- **D207 · The daily deposit count and the wallet ceiling are checked under a per-user advisory
  lock.** The deposit service takes `pg_advisory_xact_lock(hashtextextended('deposit:'||uid, 0))`,
  then counts today's (Asia/Dhaka) DEPOSIT transactions and reads the balance. `devsync_app` has
  no UPDATE right on `account_balances`, so `FOR UPDATE` on the balance is impossible there.
  The definer also enforces the ceiling and `balance ≥ 0`, as a second gate.
  - *Rejected:* a Redis counter, which is not transactional with the posting.

## Posting table (one balanced transaction each; amounts in paisa)

| Kind | Caused by → posted as | Idempotency key | Entries (account: sign) | Locks (in this order) | Same-transaction state changes |
|---|---|---|---|---|---|
| `DEPOSIT` | client → web session | `deposit:{user}:{Idempotency-Key}` | EXTERNAL −x · USER(client) +x | advisory `deposit:{uid}`; balances by account id | — (audit `wallet.deposit`) |
| `BONUS_FUND` | client's start → SYSTEM | `bonus-fund:{project}` | USER(client) −P · BONUS(project) +P | project → team → members → milestones by id → balances by account id | project `IN_PROGRESS` (with the start) |
| `ESCROW_FUND` | client's start or fund → SYSTEM | `fund:{milestone}` | USER(client) −G · PLATFORM +F · ESCROW(m) +A | project → milestone → escrow → balances | escrow `UNFUNDED → FUNDED` (G, F, A, `funded_at`); milestone `PLANNED → FUNDED` (→ `ACTIVE` if ready) |
| `RELEASE` | approve, auto-approve → SYSTEM | `release:{milestone}:r{round}` | ESCROW(m) −A · USER(memberᵢ) +payᵢ … · USER(client) +refund (if penalty) | milestone → escrow → submission → split → balances | submission decided; milestone → `PAID`; escrow `RELEASED` or `PARTIALLY_RELEASED`; `payouts` rows |
| `REWARD` | the same release → SYSTEM | `reward:{milestone}:{member}` | BONUS(project) −u · USER(member) +u | (same transaction, after the release) | payout `adjustment_paisa = +u`, `policy.scaled` |
| `BONUS_RETURN` | the last milestone `PAID` → SYSTEM | `bonus-return:{project}` | BONUS(project) −rest · USER(client) +rest | project → bonus balance | project `IN_PROGRESS → REVIEW_WINDOW` |
| `DISPUTE_PARTIAL` | Phase 12's admin decision → SYSTEM (function only) | `dispute:{dispute_id}` | ESCROW(m) −A · members +floor(release × bp) … · client +rest | milestone → escrow → balances | escrow `PARTIALLY_RELEASED`; milestone per decision (Phase 12) |
| `REFUND` | Phase 12's cancellation → SYSTEM (function only) | `refund:{milestone}` | ESCROW(m) −A · USER(client) +A | milestone → escrow → balances | escrow `REFUNDED`; milestone `REFUNDED` |
| `FEE`, `PENALTY_REFUND` | never posted alone (D182, D200) | — | — | — | — |

**Definer rules:**
- **Web branch:**
  - `current_user = devsync_app`, `app_role() = 'CLIENT'`, kind = `DEPOSIT`;
  - entries exactly {EXTERNAL −x, USER(app_uid()) +x};
  - x within 10,000…100,000,000 (D183);
  - the resulting balance ≤ 20,000,000,000.
- **SYSTEM branch:** any kind except `FEE` and `PENALTY_REFUND`, with signs and owner types by
  kind:
  - `ESCROW_FUND`: exactly 3 entries, USER −, PLATFORM +, ESCROW +, and |USER| = PLATFORM +
    ESCROW;
  - `RELEASE` / `DISPUTE_PARTIAL`: one ESCROW −, the rest USER +;
  - `REWARD`: BONUS −, USER +;
  - `BONUS_FUND`: USER −, BONUS +; `BONUS_RETURN`: BONUS −, USER +;
  - `REFUND`: ESCROW −, USER +;
  - escrow, bonus and project accounts must belong to `ref_id`'s project.
- **Everything else** raises `insufficient_privilege`: unknown kind, zero or unbalanced entries,
  unknown owner, wrong signs, a repeated key with different entries.

## State tables

Every transition is an entry in a service transition table (`allowed[(from, to)] → guard`).
Anything else is 409 `INVALID_STATE` with `allowed_actions`. Every transition is audited.

**Milestone**

| From → to | Guard | Trigger | Audit | Activity | Notification |
|---|---|---|---|---|---|
| PLANNED → FUNDED | project `IN_PROGRESS` (or the start); client; G quoted = `expected_gross_paisa` | fund / start | `escrow.fund` | — | — |
| FUNDED → ACTIVE | every predecessor `PAID` or `APPROVED` | last of funding or the predecessor's approval | `milestone.activate` | — | — |
| PLANNED (ready, unfunded) | no change; "Waiting for funding" | the predecessor's approval | — | — | `MILESTONE_WAITING_FUNDING` (client, once) |
| ACTIVE (legacy unfunded) → ACTIVE + escrow FUNDED | started before Phase 10 | fund | `escrow.fund` | — | — |
| ACTIVE / CHANGES_REQUESTED → SUBMITTED | lead; escrow `FUNDED`; no `PENDING` submission | submit | `milestone.submit` | `milestone.submitted` | `MILESTONE_SUBMITTED` (client) |
| SUBMITTED → CHANGES_REQUESTED | client; submission `PENDING` | request changes | `milestone.request_changes` | `milestone.changes_requested` | `MILESTONE_CHANGES_REQUESTED` (team) |
| SUBMITTED → APPROVED → PAID | client; rating 1–5; escrow not `FROZEN` (else stays APPROVED, D187) | approve | `milestone.approve` + `payout.release` | `milestone.approved` | `MILESTONE_APPROVED` (team), `PAYMENT_*` (each member), `PAYMENTS_RELEASED_CLIENT` |
| SUBMITTED → AUTO_APPROVED → PAID | `auto_approve_at ≤ now`; still SUBMITTED | `lifecycle.expire` | `milestone.auto_approve` + `payout.release` | `milestone.auto_approved` | `MILESTONE_AUTO_APPROVED` (team and client), `PAYMENT_*` |
| ACTIVE / SUBMITTED → DISPUTED | `MILESTONE_QUALITY` dispute by the client (from SUBMITTED) | open dispute | `dispute.open` | — | `DISPUTE_OPENED` |
| APPROVED (split `DISPUTED`) | escrow `FROZEN`; no release | approve | `milestone.approve` | `milestone.approved` | `MILESTONE_APPROVED` |
| DISPUTED → … | Phase 12 | — | — | — | — |

**Escrow:**
- `UNFUNDED → FUNDED` (fund);
- `FUNDED → RELEASED` (release, no refund) and `FUNDED → PARTIALLY_RELEASED` (penalty refund, or
  `DISPUTE_PARTIAL`);
- `FUNDED → FROZEN` (dispute hold, `frozen_reason`);
- `FROZEN → FUNDED` and `FUNDED → REFUNDED` (Phase 12 functions, tested now).

Nothing releases from `FROZEN`. A share-0 escrow is `FUNDED` with G = F = A = 0 and no posting.

**Submission:**
- `PENDING → APPROVED | CHANGES | AUTO_APPROVED | DISPUTED`. `decided_at` and `auto` are stored.
- There is one `PENDING` per milestone (partial unique index).

**Split:**
- `PROPOSED → AGREED` (everyone agreed, or the deadline passes in silence);
- `PROPOSED → DISPUTED` (objection);
- `PROPOSED → WITHDRAWN` (team change); `WITHDRAWN → PROPOSED` (re-proposal, `version + 1`,
  proposals ≤ 5);
- none or `PROPOSED` → `DEFAULT_APPLIED` at approval;
- `OVERRIDDEN` is Phase 12's.
- An immutability trigger forbids any change after `AGREED`, `DEFAULT_APPLIED` or use.
- Activity events: `split.proposed`, `split.agreed` (SYSTEM for silence), `split.objected`.
  Notifications: `SPLIT_PROPOSED` (members), `SPLIT_OBJECTION` (lead and client).

**Project:** `IN_PROGRESS → REVIEW_WINDOW` when every milestone is `PAID`, in the same
transaction, with `BONUS_RETURN` (audit `project.review_window`). Members and reservations are
unchanged (Phase 11).

## Data — migration `0017_money` (`down_revision = "0016_workspace"`, full downgrade)

**Enums** (all created complete):
- `account_owner_type` (USER, PLATFORM, ESCROW, BONUS, EXTERNAL);
- `ledger_kind` (§7.6's ten kinds);
- `escrow_status` (UNFUNDED, FUNDED, FROZEN, RELEASED, PARTIALLY_RELEASED, REFUNDED);
- `submission_decision` (PENDING, APPROVED, CHANGES, DISPUTED, AUTO_APPROVED);
- `changes_reason` (5 values);
- `split_status` (PROPOSED, AGREED, DISPUTED, DEFAULT_APPLIED, WITHDRAWN, OVERRIDDEN);
- `payout_case` (REWARD, BASE, PENALTY);
- `dispute_category` (§7.8's five);
- `dispute_status` (OPEN, DECIDED, WITHDRAWN);
- `alert_severity` (CRITICAL, HIGH, MEDIUM, LOW);
- `alert_status` (OPEN, RESOLVED).

| Table | Columns (all `id uuid`, `created_at`) | Constraints / indexes |
|---|---|---|
| `accounts` | owner_type, owner_id NULL → users, project_id NULL, milestone_id NULL | partial UNIQUE: (owner_id) WHERE USER; (milestone_id) WHERE ESCROW; (project_id) WHERE BONUS; one row WHERE PLATFORM; one WHERE EXTERNAL; CHECK owner columns match the type |
| `ledger_transactions` **AO** | kind, reference_type, reference_id, idempotency_key UNIQUE, created_by NULL → users, note ≤ 500, at | INDEX (reference_type, reference_id); `reject_mutation` |
| `ledger_entries` **AO** | transaction_id, account_id, amount_paisa BIGINT CHECK ≠ 0 | INDEX (account_id, transaction_id) §7.9; deferred constraint trigger Σ = 0 per transaction; `reject_mutation` |
| `account_balances` | account_id UNIQUE, balance_paisa BIGINT, version | CHECK balance ≥ 0 unless EXTERNAL (a trigger reads the owner type); written only by the definer |
| `escrows` | milestone_id UNIQUE, project_id, gross_paisa, fee_paisa, amount_paisa, status, funded_at, released_at, frozen_reason ≤ 500 | CHECK gross = fee + amount ≥ 0; D166 project guard |
| `milestone_submissions` | project_id, milestone_id, round 1–100, submitted_by, description 1–4000, evidence_ids uuid[] ≤ 50, decision, rating 1–5 NULL, reason NULL, comment ≤ 2000, decided_at, decided_by NULL, auto bool, submitted_at, auto_approve_at | UNIQUE (milestone_id, round); partial UNIQUE (milestone_id) WHERE PENDING; INDEX (project_id, submitted_at, id) |
| `contribution_splits` | project_id, milestone_id UNIQUE, proposed_by, shares jsonb {member_id: bp}, members uuid[], agreements jsonb, status, deadline_at, proposals smallint ≤ 5, version | Σ bp = 10000 (trigger); immutable after AGREED, DEFAULT_APPLIED or used |
| `payouts` | project_id, milestone_id, member_id → team_members, developer_id → users, base_paisa ≥ 0, adjustment_paisa, case, policy jsonb, settings_version, transaction_id NULL, reward_transaction_id NULL | UNIQUE (milestone_id, member_id); INDEX (developer_id, created_at, id) |
| `disputes` | project_id, milestone_id NULL, review_id NULL, opened_by, category, claim 20–4000, requested_outcome 1–1000, status, evidence_deadline NULL, outcome jsonb NULL, decided_by NULL, decision_reason NULL (≥ 20 when set) | INDEX (project_id, status) |
| `platform_alerts` | type, severity, entity_type, entity_id NULL, message ≤ 1000, details jsonb, status, last_seen_at | partial UNIQUE (type, entity_type, coalesce(entity_id, nil)) WHERE OPEN |
| `ledger_verify_runs` | at, ok bool, counts jsonb, mismatches jsonb | SYSTEM-written, admin-read (the gate and the report read the latest) |

**Functions:**
- `post_transaction()` (D182, D202, D203), `SECURITY DEFINER`, `search_path = pg_catalog, public`.
  - It locks balance rows `FOR UPDATE ORDER BY account_id`.
  - It returns the existing transaction id when the key exists with identical entries.
  - `REVOKE ALL FROM PUBLIC`; `GRANT EXECUTE` to app and worker.
- Helpers (`STABLE`, definer, pinned path): `is_account_reader(account_id)` (the owner; the
  project's client for its ESCROW and BONUS; admin; SYSTEM) and `ledger_txn_visible(txn_id)`.
  `is_participant()`, `is_project_client()`, `is_admin()` and `is_system()` are reused.

**Grants:**
- `devsync_app` and `devsync_worker` get SELECT only on the four ledger tables.
- They get no INSERT, UPDATE or DELETE on transactions, entries or balances (and no TRUNCATE).
- The other new tables get the usual DML grants under RLS.

**Policies** (ENABLE + FORCE on every table, `migrator_all`):

| Table | SELECT | INSERT / UPDATE |
|---|---|---|
| accounts, account_balances | `is_account_reader(id)` | the definer only |
| ledger_transactions, ledger_entries | `ledger_txn_visible()` (any entry on a readable account; members never see ESCROW or BONUS entries) | the definer only |
| escrows, milestone_submissions, contribution_splits, payouts | `is_participant(project_id) OR is_admin() OR is_system()`; payouts also own `developer_id` (former members) | SYSTEM |
| disputes | the opener, `is_participant(project_id)`, admin, SYSTEM | SYSTEM |
| platform_alerts, ledger_verify_runs | `is_admin() OR is_system()` | SYSTEM |

**Seed rows:** the PLATFORM and EXTERNAL accounts with zero balances.

**Backfill:** an `UNFUNDED` escrow (G = F = A = 0 until funded) for every milestone of an
`IN_PROGRESS` project.

**Housekeeping:**
- Every new table referencing `users` goes into `USER_SCOPED` (`test_demo_reset.py`).
- `demo_reset.py`'s `APPEND_ONLY` and explicit truncate list cover all ledger tables (D194).
- `check_rls.py` must report 0 unprotected tables; run `make erd`.
- No settings version is needed: `pay.*` and `split.*` exist.

## Notification catalogue additions (D162, D192)

| Category (pref key, §12 row) | Types | Recipients | In-app / email default |
|---|---|---|---|
| `milestone_review` ("Milestone submitted / auto-approval in 2 days") | `MILESTONE_SUBMITTED`, `AUTO_APPROVAL_SOON` | client | on / on |
| `milestone_decision` ("Milestone approved / changes requested") | `MILESTONE_APPROVED`, `MILESTONE_CHANGES_REQUESTED`, `MILESTONE_AUTO_APPROVED` | team (auto-approved: team and client) | on / on |
| `payments` ("Payment released / reward / penalty") | `PAYMENT_RELEASED`, `PAYMENT_REWARD`, `PAYMENT_PENALTY` (member, own amount), `PAYMENTS_RELEASED_CLIENT` (§1.6) | member / client | on / on |
| `splits` ("Split proposed / objection") | `SPLIT_PROPOSED`, `SPLIT_OBJECTION` | members / lead and client | on / off |
| `disputes` ("Dispute opened") | `DISPUTE_OPENED` | parties (email); admins (in-app) | on / on |
| `funding` (§1.6 escrow state) | `MILESTONE_WAITING_FUNDING` | client | on / off |
| `platform_alerts` ("Integrity flag / platform alert") | `PLATFORM_ALERT` | admins | on / off |

Templates are added in `outbox.TEMPLATES` (autoescaped) with links per D192. Each email's
payload carries only the recipient's own amounts, which a test checks.

## Activity events (D149, D192)

`milestone.submitted`, `milestone.approved`, `milestone.changes_requested` and
`milestone.auto_approved` use `MilestoneEvent {milestone_id, round}`. `split.proposed`,
`split.agreed` and `split.objected` use `SplitEvent {milestone_id, split_id}`.
- The schemas are unchanged, and none can carry an amount, share, rating or reason (a unit test
  asserts the schemas' fields).
- They feed §9.1.4's milestone rows and Γₘ (Phase 11).
- The SYSTEM paths (auto-approval, silent agreement) insert as SYSTEM with `actor_id NULL`.
- `services/monitoring.py` gains one sentence per type, with no amounts, and a test checks that
  every catalogue type has a sentence.

## Endpoint table (contract-first; `StrictRequest`; errors `ErrorResponse`; amounts `int64 *_paisa`)

| Method and path | Who | Request | Response | Errors | Headers |
|---|---|---|---|---|---|
| GET `/wallet` | client, developer | — | `Wallet {balance_paisa, can_deposit}` | 401, 404 (admin) | — |
| GET `/wallet/transactions` | own | cursor, limit | `Page[WalletLine {id, kind, label_kind, amount_paisa, project?, milestone?, at}]` | 401, 404, 422 | — |
| POST `/wallet/deposit` | client | `{amount_paisa}` | `Wallet` 201 | 403 (developer), 404 (admin), 409 `IDEMPOTENCY_CONFLICT`, 422, 429 `DEPOSIT_LIMIT` | `Idempotency-Key` |
| POST `/projects/{id}/start` (changed) | client | `{expected_total_paisa, bonus_pool}` | `ActionOut` | 404, 409 `INVALID_STATE` / `AMOUNT_CHANGED` / `INSUFFICIENT_FUNDS` (`extra.shortfall_paisa`) / `UNAVAILABLE`, 412 | `If-Match`, `Idempotency-Key` |
| GET `/projects/{id}/payments` | participants, admin | — | `PaymentsForClient` or `PaymentsForMember` (TEAM_PENDING: the client's `start_quote`) | 404 | — |
| POST `/milestones/{id}/escrow/fund` | client | `{expected_gross_paisa}` | `EscrowOut` | 404, 409 `INVALID_STATE` / `AMOUNT_CHANGED` / `INSUFFICIENT_FUNDS`, 422 | `Idempotency-Key` |
| GET `/milestones/{id}/submissions` | participants, admin | — | `list[SubmissionOut]` (with `server_time`) | 404 | — |
| POST `/milestones/{id}/submissions` | lead | `{description, evidence_ids[]}` | `SubmissionOut` 201 | 403, 404, 409 `INVALID_STATE` / `ESCROW_NOT_FUNDED`, 422 | — |
| POST `/submissions/{id}/approve` | client | `{rating, comment?}` | `ApprovalOut {milestone_status, payouts (role-shaped)}` | 403, 404, 409 `INVALID_STATE` / `IDEMPOTENCY_CONFLICT`, 422 | `Idempotency-Key` |
| POST `/submissions/{id}/request-changes` | client | `{reason, comment}` | `SubmissionOut` | 403, 404, 409, 422 | — |
| GET `/milestones/{id}/split` | participants, admin | — | `SplitOut {status, shares[], suggestion[], members[], deadline_at, version, flags}` | 404 | — |
| POST `/milestones/{id}/split` | lead | `{shares: [{member_id, share_bp}]}` | `SplitOut` | 403, 404, 409 `INVALID_STATE` / stale, 412, 422 `SPLIT_INVALID` | `If-Match` on re-proposal |
| POST `/splits/{id}/agree` | split member | `{}` | `SplitOut` | 403, 404, 409, 412 | `If-Match` |
| POST `/splits/{id}/object` | split member | `{reason}` | `SplitOut` | 403, 404, 409, 412, 422, 429 | `If-Match` |
| POST `/disputes` | client, member, lead | `{category, milestone_id, claim, requested_outcome}` | `DisputeOut` 201 | 403, 404, 409, 422 (other categories: "arrives in Phase 12"), 429 | — |
| GET `/disputes/{id}` | parties, admin | — | `DisputeOut` | 404 | — |
| GET `/me/earnings` | developer | project?, from?, to?, cursor | `Earnings {available_paisa, pending_paisa, pending_is_estimate, month_paisa, history: Page}` | 403, 422 | — |
| GET `/me/earnings.csv` | developer | the same filters | `text/csv` (streamed, `no-store`) | 403, 422 | — |
| GET `/projects/{id}/plan` (extended) | as before | — | `ForecastNode` gains `money {payment_stage, escrow_status, gross/fee/amount_paisa, waiting_for_funding, submission?, auto_approve_at?, can_* flags}` and the plan gains `server_time` | as before | — |
| POST `/__test__/lifecycle/expire` | test env | `{as_of?}` | counts | — | — |
| POST `/__test__/ledger/verify` | test env | — | `VerifyResult` | — | — |
| POST `/__test__/wallet/deposit` | test env | `{user_id, amount_paisa}` | `Wallet` | — | — |

**Mass assignment:** any extra field (`balance_paisa`, `amount_paisa` outside the deposit,
`status`, `round`, `decision`, `transaction_id`, `policy`, `owner_id`, `base_paisa`,
`adjustment_paisa`) → 422 (`StrictRequest`).

**Flags (D199):** `can_fund`, `can_submit`, `can_review`, `can_open_dispute`,
`can_propose_split`, `can_agree`, `can_object`, `can_deposit`, `can_start` and
`start_blocked_reason`. Each is computed by the same guard function the write route calls.

**Rate limits:** `ratelimit.dispute` (5/day), objections through the same path, deposits by
D183's named cap.

## OpenAPI change note (§10.4)

- **Added:** the 17 public routes above and 3 test-only routes; the schemas `Wallet`,
  `WalletLine`, `EscrowOut`, `SubmissionOut`, `ApprovalOut`, `SplitOut`, `ShareIn`,
  `PayoutForClient`, `PayoutForMember`, `PaymentsForClient`, `PaymentsForMember`, `StartQuote`,
  `DisputeOut` and `Earnings`; the error codes `INSUFFICIENT_FUNDS`, `AMOUNT_CHANGED`,
  `ESCROW_NOT_FUNDED`, `ESCROW_FROZEN`, `SPLIT_INVALID` and `DEPOSIT_LIMIT`.
- **Changed:** `POST /projects/{id}/start` gains a body and a required `Idempotency-Key`. This is
  breaking for old callers, which all change in item 4. `ForecastNode` and `PlanOut` gain the
  money fields (additive).
- `Idempotency-Key` (uuid) and `If-Match` are declared as header parameters, so schemathesis tries
  missing and malformed values. `docs/api/openapi.json` is regenerated with `make openapi`, then
  `npm run api:types`.

## Vocabulary (D199) — `app/core/money_labels.py` and `features/payments/labels.ts`

| Thing | Value → label |
|---|---|
| Milestone | PLANNED Not started (or Waiting for funding) · FUNDED Funded · ACTIVE In progress · SUBMITTED In review · CHANGES_REQUESTED Changes requested · APPROVED Approved · AUTO_APPROVED Approved automatically · PAID Paid · DISPUTED In dispute · REFUNDED Refunded |
| Escrow | UNFUNDED Not funded · FUNDED Funded · FROZEN Frozen · RELEASED Paid out · PARTIALLY_RELEASED Paid out, part refunded · REFUNDED Refunded |
| Submission | PENDING Waiting for review · APPROVED Approved · CHANGES Changes requested · AUTO_APPROVED Approved automatically · DISPUTED In dispute |
| Split | PROPOSED Waiting for agreement · AGREED Agreed · DISPUTED Objected · DEFAULT_APPLIED Suggested split used · WITHDRAWN Withdrawn · OVERRIDDEN Decided by an admin |
| Payout case | REWARD Paid with a reward · BASE Paid in full · PENALTY Paid less (quality) |
| Payment stage (server) | NOT_FUNDED · FUNDED · IN_REVIEW · PAID · FROZEN · REFUNDED; precedence Frozen > Refunded > Paid > In review > Funded > Not funded |
| Wallet line | DEPOSIT Money added · ESCROW_FUND Escrow funded · BONUS_FUND Bonus pool reserved · RELEASE Payment for "<milestone>" / Refund after a reduced payment · REWARD Reward for "<milestone>" · BONUS_RETURN Bonus pool returned · REFUND Refund · DISPUTE_PARTIAL Dispute decision |

(The " · " separators are for this table only; on screen each label stands alone.)

| Button | Toast | Notification / email | Audit | Activity |
|---|---|---|---|---|
| Add money | Money added | — | `wallet.deposit` | — |
| Start project | Project started | Project started | `project.started` + `escrow.fund` | — |
| Fund escrow | Escrow funded | — | `escrow.fund` | — |
| Submit milestone | Milestone submitted | Milestone submitted: "<name>" | `milestone.submit` | `milestone.submitted` |
| Request changes | Changes requested | Changes requested: "<name>" | `milestone.request_changes` | `milestone.changes_requested` |
| Approve and release payment | Payment released | Milestone approved / Payment released | `milestone.approve` + `payout.release` | `milestone.approved` |
| (job) | — | Approved automatically: "<name>" | `milestone.auto_approve` | `milestone.auto_approved` |
| Propose split | Split proposed | Split proposed for "<name>" | `split.propose` | `split.proposed` |
| Agree to split | You agreed to the split | — | `split.agree` | `split.agreed` |
| Object to split | Objection sent; the payment is on hold | Split objection on "<name>" | `split.object` + `dispute.open` | `split.objected` |
| Open dispute | Dispute opened; the escrow is frozen | Dispute opened: "<name>" | `dispute.open` | — |

**One money format:** "৳12,500", or "৳758.54" when there are paisa; Bangladeshi grouping;
negatives with "−". Integer arithmetic on both sides, with the shared vectors 0, 1, 99, 100,
75,854, 1,147,787, 12,000,000, −50 and 2·10¹⁰.

## Security — §14.13 row 10 and §16.4 (Money, Append-only), and how each is tested

| Control | Test |
|---|---|
| Ledger writes only via `post_transaction()` | direct INSERT, UPDATE or DELETE on entries, transactions or balances as `devsync_app` and `devsync_worker` → denied |
| Append-only | UPDATE, DELETE and TRUNCATE fail, even as the migrator (triggers) |
| Σ = 0, ≠ 0, balance ≥ 0 | an unbalanced, zero or overdraft posting is refused; the deferred trigger is checked in a rolled-back transaction |
| Who may post which kind | a web session posting RELEASE, REWARD or another user's DEPOSIT, a client funding another project → refused |
| Locks in account-id order | parallel postings in opposite account orders → no deadlock |
| Idempotency at both layers | replay → the same response and no rows; another body → 409; a fresh key after success → 409 `INVALID_STATE` |
| Auto-approval correctness | FrozenClock boundaries, the race with request changes, two workers |
| RLS per money table | another user's context reads nothing and writes fail (repositories called directly) |
| Role-shaped privacy | a member's payments, approve and dashboard responses never contain a teammate's reward, `V_i` or `c` (scanning test, D130) |
| Mass assignment, malicious client | forged amounts, ±1 bounds, shares ≠ 10000, non-members, ratings 0 and 6, a float or string for an int (D179), bad keys |
| CSV injection | the corpus (`=HYPERLINK(…)`, `+`, `-`, `@`, tab, CR) |
| GET never mutates | DB checksum around every new GET, including the CSV |
| `Cache-Control: no-store` | asserted on the money responses and the CSV |
| DAST | the new pages in the ZAP start URLs; money POSTs kept out of the spider |

## Tests by layer (FR-DEL-2…4, FR-PAY-1…5 and FR-INV-5 in the names)

- **Algorithms (unit + property, pure, ≥ 95 %):**
  - `tests/algorithms/test_payment_policy.py`:
    - `test_payout_normal`, `test_payout_reward`, `test_payout_penalty`, `test_dispute_partial`,
      each on a fresh fixture of rows 0–1;
    - the setup rows `test_bonus_fund_row0` and `test_escrow_fund_row1`;
    - the branches: reward with V > c, V ≤ c, the penalty ε, the EF day as the on-time boundary
      (same day on time, a day later late), auto-approval at 4 stars, pool scaling, Π̂ for 0–5
      revisions;
    - a float input raises.
  - `tests/algorithms/test_splits.py`: the property that shares always sum to 10000 with none
    negative and ties stable; the remainder to the lead, else the largest share.
- **Integration (real PostgreSQL, production roles):**
  - `test_ledger_db.py`: definer rules and refusals, append-only, grants, the six invariants
    after every posting test;
  - `test_ledger_property.py` (Hypothesis, `property` marker): random sequences;
  - `test_rls_money.py`.
- **Service-level ledger tests:** `test_release_retry_is_idempotent` (after row 2) and
  `test_bonus_return_after_reward` (after row 3), using §9.12.1's exact paisa.
- **Concurrency** (`test_money_concurrency.py`):
  - double fund, double approve;
  - approve against auto-approve, and approve against request changes;
  - deposits at the daily cap;
  - key replay; opposite lock orders.
- **API and security:**
  - `test_wallet_api.py`, `test_funding_api.py` (with the start), `test_submissions_api.py`,
    `test_splits_api.py`, `test_disputes_api.py`, `test_earnings_api.py`,
    `test_money_privacy.py`, `test_money_flags.py` (each flag true exactly when the write
    succeeds), `test_money_consistency.py` (plan, payments, monitoring and dashboard agree);
  - authz matrix rows for every new route × the 9 actors;
  - IDOR on every id;
  - every Phase 8 start test kept, with a deposit added.
- **Jobs (`tests/jobs`, SimpleWorker, FrozenClock):**
  - `test_auto_approval.py`: −1 min, the instant, request changes −1 s, catch-up, the warning
    sent once, two workers;
  - split silence at the deadline ±1 min;
  - `test_ledger_verify.py`: a clean ledger; a corrupted ledger inside a rolled-back transaction
    raises one alert, updated rather than duplicated.
- **Unit:** `format_taka` vectors, `money_labels` exhaustive over the enums, CSV escaping, the
  notification catalogue, the activity sentences.
- **Perf** (`perf` marker): `ledger.verify` on 200 projects and 50,000 entries well inside 10 min;
  payments and earnings < 2 s; fixed query counts.
- **Fuzz:** a schemathesis money state machine (deposit → start → submit → changes → resubmit →
  approve), with `ledger.verify` clean at the end.
- **Frontend (Vitest):**
  - `formatMoney` with the shared vectors;
  - `parseTaka` ("1,500.50" → 150050; more than 2 decimals, negatives, exponents, empty →
    refused);
  - `parsePercentBp` ("33.33" → 3333);
  - `labels.ts`;
  - the components and states listed below;
  - `?milestone=` focus, including a foreign id;
  - flags hide buttons.
- **E2E** (`frontend/e2e/phase10.spec.ts`, `@e2e`), on a `startedProject()` with a deposit and
  the bonus pool:
  1. fund through the UI;
  2. submit; request changes; resubmit; approve with 5 stars;
  3. payouts with a reward (the rewarded member sees it, a teammate doesn't, the client sees
     all);
  4. a second milestone auto-approves through `as_of` + 7 days;
  5. a split objection → Frozen.

  Each money request's response is awaited before navigating (D178), with axe, layout and
  console checks. It also runs once on Firefox and WebKit before the push.
- **Visual (`@visual`):** the new screens and the nine workspace tabs, with `[data-volatile]`
  stand-ins (D197).

## Frontend (devsync-ui + frontend-design; four states; light and dark; 375–1440; reduced motion)

- **`features/payments/`:**
  - `api.ts` (hooks; no optimistic money updates; one `Idempotency-Key` per intent, reused on
    retry; refetch wallet, payments, plan and dashboard on success);
  - `labels.ts`, `parse.ts`;
  - `PaymentsTab.tsx` (37), `ClientPaymentsPage.tsx` (26), `EarningsPage.tsx` (17).
- **Components** (each with a Vitest file): `EscrowTimeline`, `SplitEditor`, `PayoutBreakdown`
  ("why" sentence, "Policy details" disclosure), `RatingStars` (radio group, keyboard-operable),
  `Countdown` (`server_time` + `performance.now()`; refetch at 0), `WalletCard`,
  `DepositDialog`.
- **`MilestonesTab.tsx` (32):** the stage, history and countdown; `SubmitMilestoneDialog`; the
  `ReviewPanel` (Approve and release payment, with a success animation from `motion.ts`; Request
  changes; Open dispute through `ConfirmDialog`). `?milestone=` scrolls and focuses.
- **Start dialog** (`features/team/ClientTeamPage.tsx`): the quote from `/payments`, the bonus
  switch, the shortfall with "Add money" prefilled.
- **Dashboards:**
  - ClientHome: "Awaiting your approval" with the soonest countdown, and the wallet stat;
  - DeveloperHome: "Earnings this month";
  - `BudgetDonut`: real numbers;
  - `RiskList` actions: Review payments, Add money, Review milestone.
- **Navigation:** `navigation.ts` drops `phase: 10`; the admin Payments marker becomes `phase:
  12`; `context.ts` drops `later: "Phase 10"`; `prefetch.ts` adds the new routes, which are
  lazy (≤ 150 KB gzip).
- **Phones:** the review panel and split editor open as bottom sheets with a sticky action bar,
  and tables become card lists. Small buttons get `min-h-11 lg:min-h-9`.
- **Also:** MSW handlers for every new endpoint; Settings shows the new §12 rows by itself; update
  `references/components.md`.

## Seed and gate

- **The seed (D194, D204):**
  - the Inventory money history runs through the real services under `FrozenClock` per day, and
    the `_system_milestone` helper is removed;
  - wallets are funded for Rahim and the Clinic client;
  - the seed ends with `ledger.verify` and asserts: forecast 25 (+2), the D154 risk set (no
    `BUDGET`), one `AGREED` split, one `DEFAULT_APPLIED` split, at least one REWARD payout;
  - `demo-reset STAGE=2` < 30 s, measured.
- **`phase10_checks`, in this order:**
  1. `ledger.verify` on the test DB as the E2E left it;
  2. `scripts/ledger_check.py` (per milestone and in total: client paid = payouts + fee + refunds
     + escrow remaining; it fails when no milestone was paid);
  3. `phase9_checks` (which chains 8, 7 and 6 and reloads stage 2);
  4. verify and `ledger_check` on stage 2;
  5. the named Phase 10 test files;
  6. the docs exist.
- **Also:** `services/ledger.py` joins `CRITICAL_MODULES`; `make ledger-report`;
  `docs/PAPER_ALIGNMENT.md` Eq. 20–23 marked exact with the documented resolution;
  `check_paper_alignment.py`; the ZAP start URLs.

## Files, in D198's build order (each item is at least one commit `phase-10: …`)

1. `alembic/versions/0017_money.py`; `models/money.py`; `core/errors.py` codes;
   `core/money.py` `format_taka`; `core/money_labels.py`; `lib/format.ts` `formatMoney` +
   `features/payments/labels.ts`; tests `test_ledger_db.py`, `test_rls_money.py`, unit vectors.
2. `algorithms/payment_policy.py`, `algorithms/splits.py` + tests.
3. `services/ledger.py`, `services/wallet.py`, `schemas/money.py`, `api/v1/wallet.py`.
4. `services/escrow.py`; `services/team.py` (`milestone_may_activate`, `start_project`); `api/v1/escrow.py`;
   every start caller (`workspace_world.py`, `test_team_*`, `test_checkins_api.py`,
   `test_notifications_live.py`, `test_authz_matrix.py`, `stateful-screens.ts`, phase 7/8 specs).
5. `services/submissions.py`, `services/payouts.py` (release, rewards, refund, DISPUTE_PARTIAL,
   REFUND, BONUS_RETURN), `api/v1/submissions.py`.
6. `services/splits.py`, `api/v1/splits.py`.
7. `jobs/email_jobs.py` `lifecycle.expire` (auto-approval, warning, split deadlines); `test_seed.py` `as_of`.
8. `services/disputes.py`, `api/v1/disputes.py`.
9. `services/ledger_verify.py`, `core/task_queue.py` + `jobs/scheduler.py`, `scripts/ledger_report.py`, Makefile.
10. `services/monitoring.py` money inputs + sentences; `services/earnings.py`, `api/v1/earnings.py`;
    `core/notification_types.py`, `integrations/email.py` templates.
11. Frontend per above (Milestones and Payments tabs first, then client Payments, Earnings, dashboards).
12. `scripts/seed_demo.py`, `scripts/demo_reset.py`, `scripts/ledger_check.py`, `phase_gate.py` `phase10_checks`.
13. `[data-volatile]` stand-ins, `stateful-screens.ts`, baselines; then docs (§ Step 8) and the
    security review.

## Commands

- **After API changes:**
  1. `docker compose -p devsync-test -f docker-compose.yml -f docker-compose.test.yml build -q tests`,
     then `build -q api`, one at a time;
  2. `make openapi`;
  3. `cd frontend && npm run api:types && npx prettier --write src/api/schema.d.ts`.
- **Before each push:**
  - `python3 backend/scripts/phase_gate.py --phase 10 --only lint,types,static-security,forbidden,migrations`
    (with nvm loaded);
  - the backend suite in the test stack (`-m "not perf and not chaos and not fuzz"`), the
    security suite, `make fuzz` and `npx vitest run`, each run alone;
  - the Phase 10 E2E (if this laptop's Chromium allows; otherwise on Taeen's machine), `make zap`,
    `make demo-reset STAGE=2` timed, `make ledger-report`.
- **Push:** `git -c http.extraHeader=… push origin refs/heads/phase-10`, with the token per
  command, never stored.

## Risks and mitigations

| Risk | Mitigation |
|---|---|
| `demo-reset STAGE=2` already takes 28 s | money is seeded with batched service calls and no extra evaluations; measured after item 12; profile before adding rows |
| `BUDGET` margin on the seed is about 2.5 points (D205) | the seed asserts the exact risk set; if it fires, D194's fallback keeps D154's list, recorded |
| Extra React bids change the Inventory formation (D204) | the seed asserts the team; fallback: put the extra bids on the UI/UX slot instead |
| This laptop's Chromium is too slow for the E2E and baselines | backend and Vitest here; E2E and baselines on Taeen's machine as in Phase 9; never raise timeouts |
| Deadlocks or races in money | one lock order (project → milestone → escrow → submission → split → balances by account id), re-check inside, concurrency tests |
| A test leaves a broken ledger in the gate DB | corruption tests only inside rolled-back transactions; `ledger.verify` is the first P10 check |
| The start route change breaks Phase 7–9 tests and E2E | change every caller in item 4, keep every assertion, the regression guard counts tests |
| Schemathesis negatives (D179) | `StrictRequest` everywhere; headers declared; run `make fuzz` before the push |

## Hand-over to Phases 11 and 12

Written in Step 8 (2026-11-30). Every money write runs in one SYSTEM transaction after the
caller's checks, with the locks in this order: project → milestones (by id) → escrows (by
milestone id) → submission → split → balances. `submissions.lock_project_money(db, project_id)`
takes the first three. Call `monitoring.mark_dirty(project_id, now)` after the commit.

**Functions to call (all in `app/services/payouts.py`, each idempotent by its ledger key):**
- `release(db, project=, team=, milestone=, escrow=, submission=, rating=, now=, actor=)`: the
  D188 payout. It goes through `submissions.decide_approval`, which also stamps the round and
  activates the successors. It releases nothing while the split is DISPUTED or the escrow FROZEN.
- `unfreeze(db, escrow)`: FROZEN → FUNDED. Phase 12 calls it before its decision.
- `dispute_partial(db, project=, milestone=, escrow=, dispute_id=, release_bp=, shares=,
  lead_member_id=, now=, actor=)`: the admin's partial release (§9.12.1 row 5). It returns the
  payments by member and the client's refund.
- `refund_unstarted(db, project=, milestone=, escrow=, now=, actor=)`: a cancellation refunds a
  funded, un-started escrow (the fee stays with the platform).
- `finish_if_all_paid(db, project, now=, actor=)` (it calls `bonus_return`): IN_PROGRESS →
  REVIEW_WINDOW when every milestone is PAID. Members and reservations are left for Phase 11's
  completion.
- `splits.withdraw_on_team_change`, `splits.agree_by_silence`,
  `submissions.auto_approve_due` and `submissions.warn_auto_approval_soon`. The last three run in
  `lifecycle.expire`.

**What Phase 11 reads:**
- `milestone_submissions`: `rating` (1–5; automatic approval is 4), `decided_at`, `auto` and the
  rounds.
- `milestones`: `revision_count`, `actual_start` and `actual_finish` (the date of the approved
  round's submission, D185).
- `payouts`: `policy` (q, branch, case, reason, u, ε, V, c; decimal strings).
- The activity events `milestone.*` and `split.*`, for Γₘ and §9.1.4's milestone rows.

**Left to them:**
- **Phase 11:** reviews and completion (the REVIEW_WINDOW end, members COMPLETED, reservations
  released), reputation updates from the ratings, and the post-mortem.
- **Phase 12** (D180, D189, D194):
  - the dispute workflow: statements, evidence, the 72-hour window, withdrawal, the admin's
    decision and `OVERRIDDEN` splits;
  - the admin Payments page and platform-alert resolution;
  - cancellation refunds during IN_PROGRESS;
  - `ON_HOLD`;
  - the per-user wallet support view.
- **Phase 12, the remaining dispute categories:** UNFAIR_REVIEW, MEMBER_LEFT and OTHER (422 until
  then).
- **Open on the gate laptop** (PROGRESS lists the commands):
  - the visual baselines for the workspace and money screens;
  - the Phase 10 E2E on three browsers;
  - `make demo-reset STAGE=2` against its 30 s target (D219).

## Verification (end to end)

1. `make migrate` upgrade, then downgrade −1, then upgrade; `alembic check`; `check_rls.py` → 0
   unprotected.
2. `pytest tests/algorithms/test_payment_policy.py -q` → every §9.12.1 number exact.
3. The test stack's backend suite, security suite and fuzz pass; `npx vitest run` passes.
4. `make demo-reset STAGE=2` < 30 s, printing the D116 team, the golden reputations, Inventory
   25 (+2) with the D154 risks and a clean `ledger.verify`.
5. Manual check: `make ledger-report PROJECT=<inventory>`, compared by hand with the payouts on
   screen 37.
6. The Demo 2 path in the browser: fund → submit → changes → resubmit → approve 5★ → payouts
   with reward → objection → Frozen.
7. Taeen runs `make gate PHASE=10` → `PHASE 10 GATE: PASS` on the head of `phase-10`.
