# Phase 12 — Disputes and the admin console (plan)

Approved 2026-12-04.


## Context
Phase 12 is the last phase before Demo 2 (Mon 7 Dec 2026). It finishes what Phases 10 and 11 left:
the dispute workflow on top of Phase 10's hold (D189), the admin routes and screens for Phase 11's
contest and flag functions (D235), and the whole admin console (screens 43–55), plus client
Disputes (27), the workspace Disputes tab (42), data export and account deletion. Branch
`phase-12` from `origin/phase-11` (`608f187`); DB at `0018_reviews`; next migration
`0019_disputes_admin`. Binding decisions D265–D288 are recorded; own decisions D289–D291 recorded,
D292–D295 below are recorded at approval.

**Skills loaded for frontend work:** `devsync-ui` and `frontend-design` (loaded before item 3 and
before every later screen; `devsync-ui` wins where they differ). No `threejs-*` (no 3D here).

## Decisions
- D265 scope · D266 dispute states, parties, openers, withdraw, `ON_HOLD` · D267 evidence snapshot ·
  D268 outcomes · D269 `UNFAIR_REVIEW` = contest · D270 admin authz and step-up · D271 hidden
  reviews · D272 flags and contests · D273 self-dealing exclusion · D274 alerts · D275 users ·
  D276 projects and cancellation · D277 settings · D278 audit · D279 reputation, payments,
  formation runs · D280 dashboard and fairness · D281 content · D282 export and deletion ·
  D283 notifications · D284 vocabulary · D285 seed · D286 demo spec · D287 order · D288 gate laptop.
- **Own:** D289 no new dispute while `ON_HOLD` · D290 ≤ 20 statements per party per dispute ·
  D291 preview hash = SHA-256 of canonical JSON.
- **To record at approval:**
  - **D292 · Party lists.** §10.2 has no list route: `GET /me/disputes` (client Disputes 27, any
    party's own cases) and `GET /projects/{id}/disputes` (workspace tab; participants see the
    observer view, parties the party view). *Rejected:* filtering `GET /admin/disputes` for
    non-admins (mixes the hidden admin area with party routes).
  - **D293 · Evidence by kind.** `GET /disputes/{id}/evidence` lists kinds with counts/truncation;
    `GET /disputes/{id}/evidence/{kind}` (party view) and `GET /admin/disputes/{id}/evidence/{kind}`
    (admin view) return one snapshot, so a 10 × 256 KB case is never one response.
  - **D294 · Admin verification queue.** `GET /admin/verifications?kind=CERTIFICATE|EXTERNAL_REVIEW`
    (pending first) feeds the Users screen's "Verifications" tab; §10.2 names only the decide routes.
  - **D295 · Withdraw takes an `Idempotency-Key`.** It can unfreeze and (D266) release money, so it
    follows D182's money-route rule like resolve and the admin cancel.

## Outcome table (final; D268)
Worked example (§9.12.1): ৳24,000 milestone, G = 2,400,000, F = 120,000, A = 2,280,000; members
m1 (lead) and m2 with an agreed 60/40 split. Every money outcome is **one** `DISPUTE_PARTIAL`
transaction, key `dispute:{dispute_id}`, reference `dispute`; no `payouts` row; fee never refunded.

| Outcome | Postings (paisa) | Escrow | Milestone | Submission | Split |
|---|---|---|---|---|---|
| Release full (10 000 bp) | escrow −2,280,000 · m1 +1,368,000 · m2 +912,000 · client 0 | RELEASED | PAID | stays DISPUTED | used |
| Partial % (6 000 bp) | escrow −2,280,000 · m1 +820,800 · m2 +547,200 · client +912,000 | PARTIALLY_RELEASED | PAID | stays DISPUTED | used |
| Refund (0 bp) | escrow −2,280,000 · client +2,280,000 | REFUNDED | REFUNDED | stays DISPUTED | — |
| Request revision | none | FUNDED | ACTIVE, revisions +1 | CHANGES (OTHER, admin's reason) | — |
| New split, not approved | none | FUNDED | unchanged | unchanged | OVERRIDDEN (admin shares) |
| New split, already approved (50/50) | `RELEASE`, `release:{m}:r{round}` via policy with approval rating, e.g. normal case escrow −2,280,000 · m1 +1,140,000 · m2 +1,140,000 | RELEASED/PARTIALLY_RELEASED | PAID | unchanged | OVERRIDDEN, used |
| Claim rejected (ACTIVE, no submission) | none | FUNDED | ACTIVE | — | — |
| Claim rejected (SUBMITTED) | none | FUNDED | SUBMITTED | PENDING, clock resumed | — |
| Remove / keep review | none | — | — | — | — (review INVALIDATED / ACTIVE; contest UPHELD / REJECTED) |
| No action | none | — | — | — | — |

Shares: the agreed/overridden split, else D187's default split (`split_amount`, remainder to the
lead). After every decision: `activate_ready`, then `finish_if_all_paid` (all PAID/REFUNDED with ≥ 1
PAID → REVIEW_WINDOW; all REFUNDED → CANCELLED + team release + `bonus_return`); `ON_HOLD` returns
to `IN_PROGRESS` first; reputation re-run only if COMPLETED.

**Outcomes offered, per category and state** (anything else → 422 with the allowed list):

| Category / state at decision | Allowed |
|---|---|
| MILESTONE_QUALITY (milestone DISPUTED, submission DISPUTED) | release full, partial %, refund, request revision |
| PAYMENT_SPLIT, milestone not approved | new split |
| PAYMENT_SPLIT, milestone APPROVED/AUTO_APPROVED (escrow FROZEN) | new split (releases now) |
| UNFAIR_REVIEW | remove review, keep review |
| MEMBER_LEFT / OTHER, froze an ACTIVE milestone | release full, partial %, refund, claim rejected (+ new split add-on to a release, MEMBER_LEFT) |
| MEMBER_LEFT / OTHER, froze a SUBMITTED milestone | release full, partial %, refund, request revision, claim rejected (+ new split add-on, MEMBER_LEFT) |
| MEMBER_LEFT naming a never-funded milestone | new split (split not settled), no action |
| MEMBER_LEFT / OTHER, no milestone | no action |
| OTHER, origin CANCELLATION | release full, partial %, refund |

## State tables (every transition audited; step-up = S)
- **Dispute:** (create) → OPEN → EVIDENCE [same txn; system; notice to parties + admins job] ·
  EVIDENCE → UNDER_REVIEW [deadline passed in `lifecycle.expire`, or last party's statement; system;
  `dispute.under_review` activity] · OPEN|EVIDENCE → WITHDRAWN [opener; not CANCELLATION; undo hold;
  notice] · UNDER_REVIEW → RESOLVED [admin not a party, S, reason 20–2000, preview hash; notice].
- **Milestone:** ACTIVE|SUBMITTED → DISPUTED [open_hold; MQ/MEMBER_LEFT/OTHER] · DISPUTED → ACTIVE
  [request revision, claim rejected] · → SUBMITTED [withdraw, claim rejected] · → PAID [release full,
  partial] · → REFUNDED [refund]. APPROVED stays APPROVED under a split dispute; → PAID on new split.
- **Submission:** PENDING → DISPUTED [open] · DISPUTED → PENDING [withdraw/claim rejected; DB guard]
  · DISPUTED → CHANGES [request revision; DB guard]; nothing else (trigger).
- **Escrow:** FUNDED → FROZEN [open] · FROZEN → FUNDED [every decision/withdraw first] · FUNDED →
  RELEASED (10 000) | PARTIALLY_RELEASED | REFUNDED (0) [decision] · FUNDED → REFUNDED [cancellation,
  un-started].
- **Split:** PROPOSED → DISPUTED [object] · DISPUTED → PROPOSED (fresh window) | WITHDRAWN (team
  changed) | DEFAULT_APPLIED (approved; release) [withdraw] · DISPUTED|PROPOSED|WITHDRAWN →
  OVERRIDDEN [new split]; insert OVERRIDDEN if none.
- **Project:** IN_PROGRESS → ON_HOLD [MEMBER_LEFT opened; lead + client told] · ON_HOLD →
  IN_PROGRESS [last blocking dispute resolved/withdrawn; clocks moved] · IN_PROGRESS → CANCELLED
  [admin S / client, reason; refused while SUBMITTED/CHANGES_REQUESTED/DISPUTED milestone or open
  dispute] · IN_PROGRESS → CANCELLED [all milestones REFUNDED] · IN_PROGRESS → REVIEW_WINDOW.
- **User:** ACTIVE → SUSPENDED [admin S, reason 20–500, not self, not last admin; sessions revoked;
  email] · SUSPENDED → ACTIVE [admin S; email] · ACTIVE → DELETED [self, password + phrase, S for
  admins, not last admin, refusal rules].
- **Integrity flag:** OPEN → CONFIRMED [admin S, not a subject, reason; optional sanction] · OPEN →
  DISMISSED [admin, not a subject, reason].
- **Contest:** OPEN → UPHELD | REJECTED [admin S, not reviewer/reviewee; not while its dispute is in
  EVIDENCE; resolves the dispute too] · OPEN → REJECTED [reviewee withdraws the dispute that filed it].
- **Platform alert:** OPEN → RESOLVED [admin, reason 20–2000].

## `IN_PROGRESS` checks sorted (D266)
- **Work (stay IN_PROGRESS only):** `submissions.py` 89/99/109 (`can_*`), 235, 317, 410, 614, 653;
  `splits.py` 252, 315, 409, plus `agree_by_silence` gains the project check; `escrow.py` 370, 476;
  `payments.py` 46; `tasks.py` 485; `project_files.py` 130; `workspace.py` 95 (writes);
  `checkins.py` 259; `monitoring.py` 440 (evaluation job); `disputes.open_hold`; `payouts.py` 269.
- **Team repair / staffing (+ ON_HOLD):** `team.LIVE_PROJECT`, `repair.LIVE`, `bids.py` 426,
  `marketplace.py` 196, SQL `slot_is_reopened()` (0015, replaced in 0019); `team.request_removal`
  for the DISPUTE basis; "started" treatment: `team.py` 443, 879, 909, 1017, `repair.py` 282, 442.
- **Reads (+ ON_HOLD):** `earnings.py` 162, 256; `monitoring.py` 322, 546 (Overview);
  `my_projects.py` 89 (label); `client_analytics.STARTED`; `reputation_update.py` 441.
- `team.py` 1423 is the setter; `team.py` 1666 is checked at build (leave = work).
- SQL 0017:571 is a one-off backfill (no change).

## Data — migration `0019_disputes_admin` (`down_revision = "0018_reviews"`, full downgrade)
- **Enums (autocommit `ADD VALUE IF NOT EXISTS`):** `dispute_status` + EVIDENCE, UNDER_REVIEW,
  `RENAME VALUE 'DECIDED' TO 'RESOLVED'`; `file_kind` + DATA_EXPORT. Downgrade maps values back,
  drops default/partial indexes/policies naming the column, rebuilds both types, restores.
- **Guard first:** refuse (naming rows) if two open disputes share a milestone or review.
- **`disputes` columns:** `origin` (PARTY|CANCELLATION, default PARTY), `respondent_id` FK users,
  `subject_user_id` FK users NULL, `contest_id` FK review_contests NULL, `blocking bool`,
  `resolved_at`, `withdrawn_at`, `review_id` gains its FK; CHECKs: MEMBER_LEFT ⇒ subject; decision
  reason 20–2000 for new rows (existing 20–4000 CHECK replaced; Phase 10 wrote none).
  Indexes: partial unique `(milestone_id) WHERE status IN (OPEN,EVIDENCE,UNDER_REVIEW)`, same on
  `review_id`; `(status, evidence_deadline)` for the queue and the expiry job.
- **New tables:** `dispute_statements` (id, dispute_id, author_id, body 1–4000, file_ids uuid[] ≤ 10,
  created_at; index `(dispute_id, created_at)`); `dispute_evidence` (dispute_id, kind CHECK in the
  10 kinds, snapshot jsonb ≤ 256 KB, truncated bool, UNIQUE(dispute_id, kind)); `coding_challenges`
  (§7.2 metadata, `active` default false); `simulation_runs` (id, job_id, requested_by, params,
  result, created_at). Append-only triggers on statements and evidence.
- **Other columns:** `projects.on_hold_since`; `member_removal_requests.dispute_id`;
  `platform_alerts.resolved_by/resolved_at/resolution_reason` (+ index `(status, severity, created_at)`).
- **Functions replaced (downgrade restores previous bodies):** `submission_guard` (DISPUTED →
  PENDING|CHANGES only), `file_access()` (admin + dispute-party branches; DATA_EXPORT owner-only),
  `slot_is_reopened()` (+ON_HOLD), activity CHECK + `record_activity()` (new types); new definers
  `admin_skill_create/rename/deactivate` (`is_admin()` inside, pinned `search_path`, app role grant).
- **RLS ENABLE + FORCE:** statements/evidence SELECT `is_system() OR is_admin()` (parties read
  through SYSTEM services, role-shaped), INSERT SYSTEM only; `coding_challenges` admin read/write
  through definers or `is_admin()`; `simulation_runs` admin only. `check_rls.py` passes.
- **Seed:** `platform_settings_v7.json` (+ `alerts.auto_approval_spike` 10).
- **Backfill:** OPEN → EVIDENCE, respondent from category, snapshot "as of the migration",
  deadline +72 h. Model declarations match exactly (`alembic check`). Reset script gets the trigger
  disable/enable pair for the two append-only tables; `USER_SCOPED` gains the new user-referencing
  tables; `make erd`.

## Endpoint table (contract-first; `StrictRequest`; `ErrorResponse`; examples in each route)
| Method path | Who | S | Body → response | Errors |
|---|---|---|---|---|
| POST /disputes | client/member per D266 | – | DisputeIn (category, milestone_id?, review_id?, project_id?, subject_user_id?, claim, requested_outcome) → DisputeOut 201 | 401, 404, 409 (state, open one, ON_HOLD), 422, 429 |
| GET /disputes/{id} | party / participant observer / admin | – | DisputeForParty \| DisputeForObserver | 404 |
| GET /me/disputes · GET /projects/{id}/disputes | parties · participants | – | cursor list | 404 |
| GET /disputes/{id}/evidence[/{kind}] | parties | – | kinds · EvidenceForParty | 404 |
| POST /disputes/{id}/statements | parties, EVIDENCE | – | StatementIn (body ≤ 4000, file_ids ≤ 10) → 201 | 409, 422 |
| POST /disputes/{id}/withdraw | opener | – | Idempotency-Key → DisputeOut | 403, 409 |
| GET /admin/disputes · /{id} · /{id}/evidence/{kind} | admin | – | queue (status, category, age, amount) · DisputeForAdmin | 404 |
| POST /admin/disputes/{id}/preview | admin | – | ResolveIn → PreviewOut (postings, changes, preview_hash) | 409, 422 |
| POST /admin/disputes/{id}/resolve | admin, not party | ✓ | ResolveIn + preview_hash, Idempotency-Key → DisputeForAdmin | 403, 409 PREVIEW_STALE/INVALID_STATE, 422 |
| GET /admin/flags · /{id}; POST /{id}/confirm (S, sanction) · /{id}/dismiss | admin, not subject | confirm ✓ | reason 20–2000 | 403, 409, 422 |
| GET /admin/contests · /{id}; POST /{id}/decide | admin | ✓ | outcome, reason | 403, 409 |
| GET /admin/alerts · /{id}; POST /{id}/resolve | admin | – | reason | 409 |
| GET /admin/users · /{id}; POST /{id}/suspend · /{id}/restore | admin | ✓ | reason 20–500 | 403 (self, last admin), 409 |
| POST /admin/admins | admin | ✓ | email, name → 202 uniform | 422 |
| GET /admin/verifications; POST /admin/certificates/{id}/verify\|reject · /admin/external-reviews/{id}/verify\|reject | admin | – | reason | 409 |
| GET /admin/projects · /{id}; POST /{id}/cancel | admin | ✓ | reason, Idempotency-Key | 409 (what first) |
| GET /admin/dashboard · /admin/analytics/platform · /admin/analytics/fairness?from&to | admin | – | aggregates | 422 dates |
| POST /admin/analytics/simulate; GET /admin/analytics/simulations | admin | – | → job id | 429 |
| GET /admin/settings (ETag) · PUT (If-Match, reason) · /history · /diff?a&b | admin | PUT ✓ | per-field 422 | 409 stale, 428 |
| GET /admin/audit · /admin/audit.csv · /admin/audit/verify | admin | – | filters via `utc_bound` | 422 |
| GET /admin/reputation/{user_id}; POST /admin/reputation/recalculate | admin | ✓ | user_id? → job | 409 running |
| GET /admin/payments/summary · /admin/ledger/transactions[/{id}] · /admin/users/{id}/wallet · /admin/ledger/verify; POST /admin/ledger/verify | admin | – | filters | 422 |
| GET /admin/formation-runs (exists), GET /formation-runs/{id}, POST /formation-runs/{id}/verify (exists, S) | admin | ✓ verify | | |
| CRUD /admin/skills · /admin/question-bank (+ import/preview, import, .csv) · /admin/coding-challenges | admin | – | CSV ≤ 1 MB | 422 rows |
| POST /me/export · GET /me/export · POST /me/delete | self | delete ✓ for admins | password + phrase (+ amount) | 409, 429 |
| PATCH removal request body | client | – | + dispute_id | 409, 422 |
| **Test-only:** POST /__test__/disputes (open any category), POST /__test__/step-up/expire, POST /__test__/integrity/flags (R1 on own project), POST /__test__/jobs/{export\|recalculate\|simulate\|housekeeping}/run, GET /__test__/totp?offset=, review-window extended, lifecycle `as_of` gains dispute expiry | test settings only | | each with an API test | |

Authz: one policy per action named `admin.<area>.<verb>` / `dispute.<verb>`; `can_*` flags from
the same policies; a test enumerates admin write routes × step-up.

## Notification catalogue additions (D162, D283)
`dispute.opened` (parties, admins via job; in-app + email for parties) · `dispute.statement`
(other parties + admins) · `dispute.under_review` (parties) · `dispute.resolved` / `withdrawn`
(parties, observers in-app) · `project.on_hold` / `resumed` / `cancelled` (team, client) ·
`certificate.verified` / `rejected` (developer, in-app) · `alert.raised` (generalised
`tell_admins`, link `/admin/alerts`). Account emails: `account_suspended`, `account_restored`,
`admin_invite` (RESET token). Activity: dispute opened/statement/withdrawn/resolved, project
on_hold/resumed/cancelled (no amounts, no statement text). Links relative, validated.

## OpenAPI change note (§10.4)
Additive: every route above; `DisputeIn` widened (optional milestone_id, review_id, project_id,
subject_user_id); `DisputeOut.status` gains EVIDENCE/UNDER_REVIEW/RESOLVED (DECIDED removed);
`RemovalRequestIn.dispute_id`. Adjustments: `GET /me/export` (status) + `POST /me/export` (start);
`POST /admin/admins`; party lists (D292); evidence by kind (D293); verification queue (D294);
`If-Match` on `PUT /admin/settings`; Idempotency-Key on resolve, withdraw, admin cancel.

## Vocabulary (D284)
`app/core/dispute_labels.py` ↔ `features/disputes/labels.ts`; `app/core/admin_labels.py` ↔
`features/admin/labels.ts`: dispute states (Open, Collecting evidence, Under review, Resolved,
Withdrawn), categories, outcomes ("Revision requested by an admin"), evidence kinds, alert types +
severity, user statuses, flag statuses; a test compares both sides. Payments keep "Dispute decision".

## Security — §14.13 row 12 and how each is tested
RLS on disputes/statements/evidence/flags/alerts/settings (DB tests per role, `check_rls.py`);
step-up on §14.4's list + flag confirm + contest decide (403 then success; expiry ±1 s FrozenClock);
not-own-case (403 tests per area); last admin under lock (concurrent mutual suspension test);
decision audit (read back intact, D278); settings versioning (stale If-Match, concurrent saves);
audit viewer + chain verify; export/deletion (no secrets, owner-only file, anonymisation, ledger
and chain intact); hidden reviews never in admin schemas; 404 for non-admins on every admin route;
CSV neutralisation; mass assignment 422; IDOR on dispute/statement/evidence/flag/user/export.

## Tests by layer (Step 7 of the prompt, all of it)
- **Unit/property:** partial_release over random shares/bp (Σ = A, none negative); Gini in [0,1],
  0 for equal counts; E3 comparison seeded; preview hash; labels parity; outcome matrix.
- **Integration:** every outcome with §9.12.1 paisa, `ledger.verify` + `ledger_check.py` clean;
  idempotent resolve; 409 second decision; withdraw exact undo (clock resumed, fresh window, team
  change, approved split → release); ON_HOLD in/out with clocks; project after decision; successor
  activation; cancellation; project_money fix; snapshot immutability as migrator; downgrade with
  disputes in every state.
- **API/security:** authz matrix × every role + "other admin"; boundaries (19/20/2000/2001, 501,
  4001, bp 0/1/9 999/10 000/10 001, floats, strings); schemathesis; stateful fuzz machine.
- **Jobs (`SimpleWorker`):** export, simulate, recalculate_all, notify_admins, lifecycle dispute part,
  housekeeping (export purge, dispute.unresolved, approvals.spike, < 120 s), `job.failed` callback
  (retry-then-succeed raises nothing), admin loop with hundreds of admins.
- **Perf (`perf`):** queues and audit page < 2 s with fixed query counts; preview < 1 s.
- **Frontend (Vitest):** each new component, hook, schema, formatter; MSW handlers.
- **E2E:** `phase12.spec.ts` (split objection → dispute → evidence tabs → partial decision with
  step-up → payouts; R1 confirm → reputation drop; withdraw; expired step-up dialog) and
  `demos/demo-2.spec.ts`; a11y and visual for every screen at the listed widths, light and dark.
- Time budget: no non-perf test > ~5 s; module-scoped fixtures; totals in PROGRESS.md.

## Frontend
Shared first (one commit with tests): `DataTable` (cards below `md`), `FilterBar` (URL state),
`Pagination` (cursor, 25), `useStepUp` + `StepUpField`, `ReasonDialog` (+`stepUp`, `confirmText`,
`max`), `ConfirmDialog` extended (field slot, inline error, stays open on failure). Screens:
27, 42 and `/disputes/:disputeId`, 43–55 (contests as a tab of 47), the danger zone. Each with
skeleton/empty/error/data, phone layout (cards; decision card below tabs), dark mode, 44 px
targets, `data-volatile` on dates. Admin detail pages routed. `statusLine()` words ON_HOLD,
CANCELLED. All `phase: 12` markers and the stale `phase: 3` removed. Admin chunk size watched.

## Seed and gate
Stage-2 seed: Inventory's next milestone becomes a two-member split (a second member credited for
an already-done task), lead proposes, member objects → EVIDENCE with snapshot; every other
assertion unchanged. `phase12_checks` runs first (audit chain after E2E with ≥ 1 decision,
`_ledger_check` reconciling DISPUTE_PARTIAL, `_reputation_check`), then earlier phases; seed's
dispute in EVIDENCE; named test files; docs exist.

## Files, in D287's build order (each item ≥ 1 commit `phase-12: …`)
0. Plan copy + security-review stub; `require_step_up` extraction (3 call sites);
   `project_money` dispute join fix; `dispute_partial` RELEASED/REFUNDED; `finish_if_all_paid`
   + team release; `REFUNDED` in done-sets; inner/wrapper split of `contest`, `decide_contest`,
   `invalidate_review` (each its own commit, tests unchanged).
1. `alembic/versions/0019_disputes_admin.py`, models (`money.py`, `projects.py`, `reviews.py`,
   new `content.py`), `tests/db/…`.
2. `services/disputes.py` (transition table), `dispute_evidence.py`, `dispute_outcomes.py`,
   `api/v1/disputes.py`, `api/v1/admin_disputes.py`, `schemas/disputes.py`, labels, notifications,
   lifecycle, test routes.
3. Shared UI pieces; `features/disputes/*`; `features/admin/disputes/*`; workspace tab; router/nav.
4. Seed + `e2e/demos/demo-2.spec.ts` + `phase12.spec.ts` dispute part → **push**.
5. `admin_flags.py` (+contests), `bids.py` self-dealing; screens 47.
6. `admin_dashboard.py`, `admin_users.py`, `admin_projects.py`, `project_cancel.py`; 43–45.
7. `admin_alerts.py` (+ housekeeping, failure callback, login alert), `admin_settings.py`,
   `admin_audit.py`; 48, 54, 55.
8. `admin_reputation.py`, `admin_payments.py`, formation screens; 50, 51, 46.
9. `data_export.py`, `account_deletion.py`, `api/v1/me.py`; danger zone.
10. `algorithms/fairness.py` (Gini, E3), `admin_analytics.py`, `admin_content.py`,
    `core/question_rules.py`; 52, 53.
11. `phase12_checks` in `scripts/phase_gate.py`, docs, `/security-review` → **push**.

## Commands (here, before each push)
`phase_gate.py --phase 12 --only lint,types,static-security`, `--only forbidden`, `--only
migrations` (last; then restore the test stack); backend suite in the tests container; security
suite; `make fuzz`; `npx vitest run`; `npx npm@10 audit`; rebuild both images + `make openapi` +
`npm run api:types` after API changes; `make demo-reset STAGE=2` timing; `make ledger-report`.
E2E/visual/zap on Taeen's laptop if Chromium is too slow here (listed in PROGRESS.md).

## Risks and mitigations
- **Schedule (highest):** ~6–7 working days of scope against 2.5 days → demo path first, report
  items 7–10 at risk to Taeen tonight; never drop a screen silently.
- Enum swap downgrade failing on dependent objects → explicit drop/restore list + DB test.
- Deadlocks between resolve and approval/auto-approval → one lock order, a concurrency test.
- Backend suite time (3,600 s limit) → shared fixtures, `--durations=25`, perf marker.
- Seed change moving the forecast → assert all figures; pick another task if needed (record).
- TOTP replay in E2E → `offset` helper and polling.
- Visual diffs under 0.1 % → `--update-snapshots=all` for changed screens, eyes on each.

## Hand-over to Phase 13
Written at the end of the build (2026-12-06).

**The GitHub evidence tab.** `dispute_evidence.build` writes the `GITHUB` kind for every dispute
that has a milestone, as an empty list with `note` "GitHub evidence arrives in Phase 13"
(`GITHUB_NOTE`). To fill it, add a `github()` method to `_Builder` that returns the milestone's
commits and pull requests from the Phase 13 sync tables. Remove the special case in `build`
(the loop already calls `getattr(b, kind.lower())`). The 256 KB limit and truncation through
`bounded()` apply unchanged. Snapshots are append-only, so cases opened before Phase 13 keep
the note. The party and admin views both render any kind from `features/disputes/labels.ts`, so
the tab needs no new screen.

**Running coding challenges.** Migration 0019 created `coding_challenges` as metadata only:
title, statement, Judge0 `language_id`, starter code and limits, inactive by default. The admin
Content page creates and edits rows. There is no delete grant (D306); deactivate a challenge
instead. Phase 13 adds:
- hidden tests, in their own admin-only table;
- submission and runs through Judge0;
- scoring into skill evidence;
- turning `active` on.

Hidden test data must never reach a participant schema.

**Also left open:**
- **Data export.** It dumps whole rows minus secret columns. Move it to per-table column
  allow-lists, so a user's own integrity flags and proctoring fields aren't exported (security
  review, below the bar).
- **Admin page reloads.** A full page load of an admin page right after a decision can stay on
  "Loading" in headless Chromium on the WSL laptop. Check it on a native machine.
- **The 128 drafted questions** still need a human review (D34). The Content page can now
  approve or retire each one.

## Verification
`alembic upgrade → downgrade → upgrade` + `alembic check`; outcome integration tests with exact
paisa; `ledger.verify` and `ledger_check.py` after the E2E; `verify_chain`; manual walkthrough of
every admin nav item at 390 and 1440, light and dark; the Demo 2 walkthrough end to end on the
stage-2 seed; `make gate PHASE=12` on Taeen's laptop after `phase-11` is tagged and merged.
