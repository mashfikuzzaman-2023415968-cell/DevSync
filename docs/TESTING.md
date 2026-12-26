# Testing

| Layer | Command | Where |
|---|---|---|
| Backend unit + API (fast, no Docker) | `cd backend && DEVSYNC_ENV=test .venv/bin/pytest -m "unit or api"` (without `DEVSYNC_ENV=test` one settings test fails on the host, D473) | `backend/tests/unit`, `backend/tests/api` |
| Backend all (in the test stack) | `make test-backend` | all backend markers except perf/chaos |
| Edge (Nginx) | gate step 13 | `backend/tests/edge` |
| Frontend unit/component | `make test-frontend` | `frontend/src/**/*.test.tsx`, `frontend/tests` |
| E2E + a11y | `make e2e`, `make a11y` (or gate steps 13–14) | `frontend/e2e` |
| Responsive matrix (5 viewports × light/dark) | part of `@e2e` | `frontend/e2e/responsive.spec.ts`, `layout-checks.ts` |
| Visual baselines (light/dark × 390/768/1440, UI kit) | `make visual`; update with `make visual-update` | `frontend/e2e/visual.spec.ts`, `kit.spec.ts`, `e2e/__screenshots__` |
| Lighthouse + 3D frame rate | gate step 16 (frame rate on the GPU via `infra/playwright-gpu`, D28) | `frontend/scripts/lighthouse.mjs`, `frontend/e2e/perf.spec.ts` |
| Stills | `make stills` (gate checks the manifest hash) | `frontend/scripts/render-stills.mjs` |
| Contract fuzzing + property tests | `make fuzz` (gate step 11; `FUZZ_EXAMPLES=…` to change the budget) | `backend/tests/api/test_schemathesis.py`, `backend/tests/property` |
| Every module has tests | part of `make gate` step 6; `python3 backend/scripts/check_module_tests.py` | `backend/tests/module_tests.json` |
| Query counts (no N+1) | gate step 16 (`-m perf`) | `backend/tests/perf/test_query_counts.py` |
| Load (k6) | `make load [PROFILE=smoke\|full] [SCENARIO=mixed,spike,soak,limits]`; full in gate step 18 | `infra/k6/`, `backend/scripts/load_run.py`, `runs/load/<UTC>/` |
| Chaos | `make chaos [PROFILE=smoke\|full] [SCENARIO=api-kill,…] [KEEP=1] [REUSE=1]`; full in gate step 18 | `backend/scripts/chaos.py`, `infra/k6/chaos.js`, `runs/chaos/<UTC>/` |
| DAST | `make zap` (developer, client and admin, plus the API's GET operations; gate step 17) | `backend/scripts/zap_scan.py`, `runs/zap/<UTC>/<role>/` |
| Full gate | `make gate PHASE=N` | `backend/scripts/phase_gate.py` |

Phase 3 adds: `tests/unit/test_uploads.py` (detection, polyglots, PDF actions, re-encoding,
signing, storage), `tests/unit/test_question_bank_seed.py`, `tests/integration/test_rls_profiles.py`,
`tests/security/test_profiles_files.py`, `tests/security/test_skill_tests.py`,
`tests/jobs/test_profile_jobs.py`; frontend `components/ui/phase3.test.tsx` and
`features/profile/profile.test.tsx`; E2E `e2e/phase3.spec.ts` (with the GPS-tagged fixture
`e2e/files/gps-photo.jpg`). Backend tests that write files use `UPLOAD_DIR=/tmp/uploads` in the
test container.

Role assessment adds (`docs/ROLE_ASSESSMENT.md`): `tests/algorithms/test_role_blueprint.py`,
`test_assessment_selection.py` and `test_assessment_scoring.py` (179 algorithm tests, with the 35
shared vectors in `tests/fixtures/assessment_scoring_vectors.json` that the SQL scoring must match);
`tests/integration/test_role_assessment_db.py` (166: every definer as the web role, RLS on the new
tables, triggers, grants, SQL/Python scoring parity); `tests/security/test_role_assessment_api.py`
(91: lifecycle, one-way answers, window token, deadline and grace, two-leave rule, IDOR, mass
assignment, the 2 KB body limit, admin void/accommodations with step-up, and every JSON response
scanned for answer data); frontend `features/assessment/assessment.test.tsx` (22); E2E
`e2e/role-assessment.spec.ts` (6) and the rewritten Demo 1 walkthrough. The question bank has its
own checks: `make question-bank` (validator, `--check` in the gate) and `make question-checks` (99
execution checks that run each code question's snippet in Python, Node or a throwaway PostgreSQL).

Phase 9 adds:
- **Algorithms:** `tests/algorithms/test_risks.py` (every §9.11 rule at its thresholds, team
  health, and the Inventory day 12 giving exactly the four risks), `test_positions.py`,
  `test_weeks.py`, and new cases in `test_forecast.py` (exact remaining time, D161).
- **RLS:** `tests/integration/test_rls_workspace.py`.
- **Security and API** (`tests/security/`):
  - `test_tasks_api.py`, `test_checkins_api.py`, `test_comments_api.py`;
  - `test_discussion_api.py`, `test_project_files_api.py`;
  - `test_monitoring_api.py`, `test_my_projects_api.py`;
  - `test_notifications_live.py` (preferences, publish after commit, the SSE rules).
- **Unit:**
  - `test_activity_schemas.py`, `test_notification_catalogue.py` (a scan of every
    `notify` kind and email template);
  - `test_project_files_budget.py`, `test_zap_scan.py`;
  - an edge test for the stream's Nginx location.
- **Frontend:**
  - `features/workspace/{workspace,tasks,checkins,monitoring,files,discussion,evidence}.test.tsx`;
  - `components/KanbanBoard.test.tsx`, `lib/linkify.test.ts`;
  - `features/notifications/preferences.test.tsx`.
- **E2E:** `e2e/phase9.spec.ts`, the Demo 2 path:
  - the lead creates a task; the member drags it by keyboard, checks in, comments with a
    mention and uploads a file;
  - the client watches with no handles, and a move by API is 403;
  - a late critical milestone opens a CRITICAL risk;
  - the board on a phone.

  The workspace tabs are also in `stateful-screens.ts`, for axe and the viewport matrix (their
  dates follow the start day, so no pixel baselines).
- **DAST:** `make zap` (gate step 17) is ZAP's passive scan, signed in; any High or Medium alert
  fails (D157, D177).
- **Seeds and checks:**
  - `make demo-reset STAGE=2` seeds the Inventory dashboard (`DAY=3…20`, default 12);
  - `backend/scripts/monitoring_check.py` asserts its forecast and risks (gate step 19).
- **Tests use `SSE_MAX_SECONDS=2`** (the stack settings in `tests/helpers.py`), so stream
  responses end.

E2E notes: every test starts with fresh rate-limit counters (`e2e/test.ts`, D27) and runs on one
worker; signed-in tests seed users through the test-only router and sign in via the API. Screens
with a fixed address are listed in `e2e/screens.ts`; screens that need state (verification, the
email link, the admin's two-step verification and setup-2fa, a running timed test, a public
profile, a public project) are prepared by `e2e/stateful-screens.ts`, which the axe scan, the
responsive matrix and the visual baselines all iterate.

Contract fuzzing runs three ways (all seeded, so two runs send the same requests): anonymous,
200 examples per operation; signed in as a developer, client, admin and a CSRF-holding guest, 20
examples per operation and role; and a state machine for create project → publish → bid → edit →
withdraw. The signed-in runs exclude only schemathesis's "valid data is accepted" check, because
the server's own rules (password policy, Bangladeshi mobiles, known skill ids, a close time in
the future) are not expressible in JSON Schema; the state machine asserts acceptance where the
input is known to be valid.

Coverage thresholds by phase (backend / frontend): 0–3: 75 / 60; 4–9: 85 / 70; 10–15: 90 / 75.
Security-critical modules and algorithms need ≥ 95% from the phase they appear in.

Phase 10 adds:
- **Algorithms:** `tests/algorithms/test_payment_policy.py` (every §9.12.1 row to the paisa, one
  test per Eq. 20–23, the branch boundaries, pool scaling), `test_splits.py` (property: shares
  sum to 10,000), `test_decimal_money.py`.
- **Ledger and database:** `tests/integration/test_ledger_db.py` (definer rules and refusals,
  append-only, grants, RLS, guards), `test_ledger_service.py`, `test_payouts_service.py`,
  `test_idempotency_db.py`; `tests/property/test_ledger_properties.py` (Hypothesis).
- **Security and API** (`tests/security/`):
  - `test_wallet_api.py`, `test_funding_api.py`, `test_submissions_api.py`, `test_splits_api.py`,
    `test_auto_approval.py`, `test_earnings_api.py`;
  - `test_money_flags.py` (each `can_*` flag against its write), `test_money_privacy.py` (a
    member's responses scanned), `test_money_reads.py` (GETs never write; `no-store`);
  - `test_money_concurrency.py` (double approve, approve against changes, double fund, the
    deposit cap, lock order), `test_money_notifications.py`, `test_money_monitoring.py`;
  - `test_money_state_machine.py` (stateful fuzzing, `fuzz` marker), `test_money_reads_perf.py`
    and `tests/perf/test_ledger_verify_perf.py` (`perf`).
- **Jobs:** `tests/jobs/test_ledger_verify.py`; the expiry job's counters.
- **Unit:** `test_money_labels.py`, `test_money_text.py` (CSV, activity sentences, the
  notification rows), `test_money_and_clock.py` (the shared money-format vectors).
- **Frontend:** `features/payments/{money,parse,labels}.test.ts(x)`, the Start dialog in
  `features/team/team.test.tsx`, and the workspace tests for the opened Payments tab.
- **E2E:** `e2e/phase10.spec.ts`, the Demo 2 money path (fund, submit, changes, approve with
  5 stars, payouts by role, auto-approval by `as_of`, an objection freezes the escrow). The
  workspace and money screens have pixel baselines with `[data-volatile]` stand-ins (D197).
- **Keyboard-only pass (§22):** submit, review and approve by keyboard alone. _To record on the
  gate laptop with the E2E run._

Phase 13 adds:
- **Algorithms and rules (unit):** `test_code_similarity.py` (properties: renaming and layout hide
  nothing), `test_coding_rules.py`, `test_github_rules.py` (the whole list of hostile addresses),
  `test_github_client.py`, `test_judge0_client.py`, `test_judge0_fake.py`, `test_webhooks.py`,
  `test_email_hardening.py`, `test_export_fields.py`; split cases in `algorithms/test_splits.py`.
- **Database:** `test_rls_coding.py`, `test_circuit_breaker.py`, `test_github_evidence.py`.
- **Security and API:** `test_coding_api.py`, `test_coding_sessions_api.py`,
  `test_coding_integrity_api.py`, `test_admin_challenges_api.py`, `test_github_api.py`.
- **Jobs:** `tests/jobs/test_phase13_jobs.py` (a real RQ worker).
- **E2E:** `e2e/phase13.spec.ts`. The test stack has no worker, so the specs run waiting jobs through
  test-only routes.
- **No test talks to GitHub:** recorded answers are in `tests/fixtures/github/`.

### The real Judge0 (`sandbox` tests)

Everything else uses a fake judge that never runs code. These tests run hostile programs on the real
one, and every seeded reference solution:

```bash
make env                                    # adds missing Judge0 secrets to .env, changes no others
make test-stack-up
C="docker compose -p devsync-test -f docker-compose.yml -f docker-compose.test.yml --profile sandbox"
$C up -d --wait judge0-db judge0-redis judge0 judge0-workers
$C run --rm -T tests python scripts/judge0_isolation_check.py --url http://judge0:2358
$C run --rm -T -e JUDGE0_REQUIRED=1 tests pytest -q -m sandbox tests/sandbox
```

Judge0 1.13.1 needs **cgroup v1**. On a host with cgroup v2 (`stat -fc %T /sys/fs/cgroup` prints
`cgroup2fs`) every program ends with `Failed to create control group`, and the checks fail. Two things
are needed (undo them after the demo):

- the boot option `systemd.unified_cgroup_hierarchy=0` (systemd 257 also needs
  `SYSTEMD_CGROUP_ENABLE_LEGACY_FORCE=1`);
- a kernel that still has the cgroup v1 **memory** controller. `/sys/fs/cgroup/memory` must exist.
  Ubuntu 25.04's 6.14 kernels are built without it (`CONFIG_MEMCG_V1` is off); Ubuntu 24.04's 6.8
  kernel has it, and the gate laptop boots 6.8.0-163-generic for the gate.

Without Judge0 the `sandbox` tests skip; with `JUDGE0_REQUIRED=1`, as in the gate, they fail.

### Manual check of Phase 13

1. **GitHub:** as the team lead, link a public repository of yours on the Evidence tab, press Sync
   now, and compare the counts with GitHub's pull request list. Then try
   `https://github.com@evil.com/a/b`: it is refused. For Demo 3, Taeen chooses the repository to link
   on stage; the seeded one doesn't exist on GitHub, so syncing it ends as "wasn't found" and keeps
   the recorded data.
2. **Practice on a phone width (390 px):** run a challenge; the Run bar stays reachable.
3. **A scored session on a computer,** in light and dark: the rules, one leave warning, a blocked
   paste, submit, the result.
4. **As an admin:** open that session, move through the saved versions, void it.

### Phase 14: fair work and client trust

- **Pure (unit):** `algorithms/test_client_payments.py` (every row of the plan's §6 table, ±1 s),
  `algorithms/test_case_eligibility.py`, `test_workdays.py`, `test_canonical.py`,
  `test_content_checks.py` (refused and allowed lists), `test_change_order_money.py`,
  `test_decision_templates.py` (every policy 10.2 row), `test_fair_work_labels.py`,
  `test_policy_texts.py` (the draft's text with only §25.12's edits; no claim of compliance with a
  law), `test_agreement_terms.py`, `test_seed_stage3.py`.
- **Database:** `test_rls_fair_work.py` (each new table as each role), `test_dispute_stages.py`,
  `test_dispute_opening.py`, `test_dispute_process.py`, `test_phase14_check.py` (the gate check
  fails on a changed decision, an unaudited sanction and a notice naming the reporter).
- **Security and API:** `test_policies_api.py`, `test_admin_policies_api.py`, `test_policy_gate.py`
  (every write route listed), `test_restricted_mode.py` (every route), `test_agreements_api.py`,
  `test_plan_changes_api.py`, `test_questions_api.py`, `test_client_trust_api.py`,
  `test_client_filters.py`, `test_dispute_cases_api.py`, `test_case_sanctions_api.py`,
  `test_sanctions_api.py`, `test_reports_api.py`, `test_case_evidence_api.py`,
  `test_step_up_routes.py`; the ten policy scenarios in `tests/api/test_fair_work_scenarios.py`.
- **Jobs:** `tests/jobs/test_phase14_jobs.py` (idempotent and retry-safe).
- **E2E:** `e2e/phase14.spec.ts` (three Chromium tests, about 2.4 minutes): acceptance before a
  bid; a policy draft saved and previewed, never published; the long journey from agreement to an
  appeal confirmed by a senior admin and the client's response to a review.
- **Shared test database rule (§25.16):** no test, fuzz run or E2E publishes a policy version that
  becomes current on the real clock. Drafts are previewed only, publication tests use a frozen
  clock and dates ten years ahead, and `phase14_check.py` fails if more than one version of a
  policy is in effect.

### Manual check of Phase 14

1. Register as a new client: the policy box enables only after opening the policy.
2. Publish a project with criteria; as a developer, read the client profile and the agreement from
   the bid sheet, then bid. Accept the invitation and start; request changes up to the limit.
3. Open a case, decline an offer, ask for a formal case; as admin2 take it, decide from a template;
   appeal as the other party and confirm as the senior admin. The held money moves once.
4. Suspend a user: only the policy, export, deletion, their case and the appeal open.
5. Report a comment; as its author, check nothing names who reported it.
6. Repeat 2–5 at 390 px and in dark mode; `make demo-reset STAGE=3` (target 30 s, D446).

### Phase 15: load and chaos

Both run only on the load stack (`-p devsync-load`, production settings, 3 API replicas, 2
workers, PgBouncer, both Redis instances), never on the dev or demo stack. Close browsers and
other heavy programs first: on a laptop they compete with the stack for the processor.

- **`make load`** brings a fresh load stack up, seeds it (`PROFILE=smoke` small and quick;
  `full` the gate's ≈ 1,250 users and 7,000 bids), runs the k6 scenarios (mixed with
  formation runs, spike, soak with bidders, limits), compares the database's counts with k6's
  passed checks, checks the ledger, the audit chain and one team per project, samples
  `docker stats` and the metrics, and removes the stack (`KEEP=1` leaves it). **Read**
  `runs/load/<UTC>/report.md`: one row per scenario with p95/p99, error rate and the threshold
  it was judged against, then memory growth, metrics and the checks. Thresholds are in the k6
  scripts and never lowered (§16.8); a smoke run is labelled and is not the result (D474).
- **`make chaos`** plays the 11 failures of D457 under a light k6 load (20 users): API replica
  killed, Redis restarted, wiped, unreachable, the cache Redis down, workers killed during a
  formation, a payout and an email, mail down, Postgres and PgBouncer down. **Read**
  `runs/chaos/<UTC>/report.md`: per scenario the error rate against the 1 % budget, any 401
  (nobody may be signed out), how fast the 503s were during a database outage, the time back
  after the restore, what happened to the formation, payouts and emails, then the ledger, audit
  chain and one-team checks.
- **Demo 3** (two minutes, offline once the images exist): `make chaos SCENARIO=api-kill KEEP=1`
  the first time, then `make chaos SCENARIO=api-kill REUSE=1 KEEP=1`; `make load-stack-down`
  at the end.
- **Times on Sara's laptop (smoke):** load ≈ 12 min, chaos ≈ 50 min, ZAP 12 min. The gate's full
  runs take ≈ 1 h each (limits 5,400 s each, D498).
- **After Docker Desktop or WSL restarts** (`wsl --shutdown`, or the `docker` command missing
  in Ubuntu), the test stack's Postgres can come back refusing the roles' passwords
  (`password authentication failed for user "devsync_migrator"`, every database test erroring).
  Recreate the stack, then migrate:
  `docker compose -p devsync-test -f docker-compose.yml -f docker-compose.test.yml up -d --force-recreate --wait postgres redis pgbouncer api nginx`
  and the same command with `run --rm --no-deps tests alembic upgrade head`. A full suite
  takes ≈ 2 h: start it from a terminal that stays open, because it stops when that terminal closes.

### Manual check of Phase 15

1. During `make load PROFILE=smoke KEEP=1`, read `runs/load/<UTC>/metrics.md`: requests, job
   durations, queue depth, cache hits and pool use change while k6 runs.
2. With the demo stack up (`make demo-up STAGE=3`, two API replicas), click through the app in a
   browser while you stop one replica by hand (`docker kill` on one `api` container of the demo
   project): pages keep working; `docker start` on the same container brings it back. No load and no
   script on the demo stack (the scripted version is `make chaos SCENARIO=api-kill`, load stack).
3. Sign in, open a public project twice in the browser's network panel: the second answer is
   304; a signed-in page is never 304.

## Module → tests → coverage (refreshed at each gate)

The tables below are **generated** by `backend/scripts/check_module_tests.py` (gate step 6,
`make gate PHASE=N`, and `python3 backend/scripts/check_module_tests.py --write-doc` on its own).
The same scan fails the gate when a module in `backend/app/` or `frontend/src/` has no test of
its own and no reviewed entry in `backend/tests/module_tests.yml`. Test counts are **static
counts** of test functions (`def test_` in Python, `it(`/`test(` in TypeScript); parametrised and
generated tests expand at run time, so the runners report more.

<!-- module-tests:start -->

<!-- Generated by backend/scripts/check_module_tests.py at every gate; do not edit. -->

### Backend (`backend/app` → `backend/tests`)

Coverage is line + branch coverage of the latest gate run
(`runs/gates/coverage-backend.json`), weighted by statements; the busiest test files
of each package are listed.

| Package | Modules | Tests (files, static count) | Coverage |
|---|---|---|---|
| `app` | 1 | `security/test_role_assessment_api.py` (54), `security/test_rate_limits.py` (33), `unit/test_startup_refusal.py` (19), `api/test_app.py` (17), `api/test_http_hardening.py` (16), `unit/test_sms_sandbox.py` (15), … (6 more) | 99.2 % |
| `app/algorithms` | 35 | `algorithms/test_role_blueprint.py` (37), `algorithms/test_bpso.py` (33), `algorithms/test_filtering.py` (32), `algorithms/test_reputation_equations.py` (30), `algorithms/test_payment_policy.py` (24), `algorithms/test_reputation_snapshot.py` (21), … (57 more) | 99.1 % |
| `app/api` | 1 | `security/test_restricted_mode.py` (6), `security/test_policy_gate.py` (4) | 96.5 % |
| `app/api/v1` | 60 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `algorithms/test_reputation_equations.py` (30), `integration/test_dispute_process.py` (25), `security/test_coding_sessions_api.py` (25), `security/test_profiles_files.py` (24), … (103 more) | 98.0 % |
| `app/core` | 53 | `integration/test_role_assessment_db.py` (112), `security/test_role_assessment_api.py` (54), `security/test_rate_limits.py` (33), `security/test_login_sessions.py` (32), `integration/test_dispute_process.py` (25), `integration/test_ledger_db.py` (25), … (140 more) | 96.8 % |
| `app/db` | 4 | `integration/test_role_assessment_db.py` (112), `integration/test_dispute_process.py` (25), `integration/test_ledger_db.py` (25), `security/test_coding_sessions_api.py` (25), `integration/test_reviews_db.py` (23), `security/test_github_api.py` (20), … (55 more) | 97.7 % |
| `app/integrations` | 6 | `unit/test_github_client.py` (23), `security/test_github_api.py` (20), `unit/test_sms_sandbox.py` (15), `unit/test_captcha_email_totp.py` (14), `unit/test_judge0_client.py` (12), `unit/test_sms.py` (10), … (9 more) | 98.3 % |
| `app/jobs` | 22 | `security/test_coding_sessions_api.py` (25), `security/test_github_api.py` (20), `security/test_tasks_api.py` (20), `security/test_coding_api.py` (14), `unit/test_captcha_email_totp.py` (14), `security/test_admin_challenges_api.py` (12), … (29 more) | 91.6 % |
| `app/models` | 17 | `integration/test_role_assessment_db.py` (112), `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `unit/test_uploads.py` (38), `algorithms/test_reputation_equations.py` (30), `integration/test_dispute_process.py` (25), … (96 more) | 100.0 % |
| `app/repositories` | 6 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `security/test_bidding_followups.py` (25), `security/test_coding_sessions_api.py` (25), `security/test_profiles_files.py` (24), `integration/test_rls.py` (15), … (9 more) | 97.9 % |
| `app/schemas` | 56 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `algorithms/test_reputation_equations.py` (30), `integration/test_dispute_process.py` (25), `security/test_coding_sessions_api.py` (25), `security/test_profiles_files.py` (24), … (121 more) | 99.2 % |
| `app/services` | 109 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `algorithms/test_reputation_equations.py` (30), `integration/test_dispute_process.py` (25), `integration/test_ledger_db.py` (25), `security/test_coding_sessions_api.py` (25), … (141 more) | 91.0 % |
| `app/services/auth` | 6 | `security/test_login_sessions.py` (32), `security/test_registration_verification.py` (17), `unit/test_captcha_email_totp.py` (14), `unit/test_schemas_common.py` (10), `api/test_demo_signin_api.py` (9), `security/test_policies_api.py` (7), … (1 more) | 94.1 % |
| `app/services/testing` | 4 | `security/test_role_assessment_api.py` (54), `security/test_coding_api.py` (14), `api/test_demo_signin_api.py` (9), `unit/test_seed_stage2.py` (9), `integration/test_github_evidence.py` (6), `unit/test_seed_stage3.py` (5), … (5 more) | 76.3 % |
| `app/uploads` | 6 | `unit/test_uploads.py` (38), `security/test_project_files_api.py` (12), `unit/test_errors.py` (8), `jobs/test_profile_jobs.py` (5), `unit/test_client_errors.py` (5), `security/test_case_evidence_api.py` (4), … (1 more) | 100.0 % |

### Frontend (`frontend/src` → Vitest)

A page's test exercises the components it renders, so a module counts as tested when
a unit test reaches it through its imports. Per-file frontend coverage is not kept
between runs (`frontend/coverage/` is regenerated by the gate); the gate enforces the
phase threshold on statements, branches, functions and lines.

| Area | Modules reached | Tests that import them (static count) |
|---|---|---|
| `frontend/src/api` | 2 | `projects.test.tsx` (60), `plan-features.test.tsx` (22), `reputation.test.tsx` (22), `money.test.tsx` (21), `agreement.test.tsx` (20), `assessment.test.tsx` (20), … (50 more) |
| `frontend/src/app` | 8 | `guards.test.tsx` (11), `sanctions.test.tsx` (9), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), `app.test.ts` (6), … (1 more) |
| `frontend/src/components` | 64 | `projects.test.tsx` (60), `marketplace.test.tsx` (30), `profile.test.tsx` (26), `actions.test.tsx` (25), `plan-features.test.tsx` (22), `reputation.test.tsx` (22), … (77 more) |
| `frontend/src/content` | 2 | `landing.test.tsx` (13), `sample.test.ts` (2) |
| `frontend/src/design` | 4 | `projects.test.tsx` (60), `marketplace.test.tsx` (30), `profile.test.tsx` (26), `actions.test.tsx` (25), `plan-features.test.tsx` (22), `money.test.tsx` (21), … (64 more) |
| `frontend/src/features/account` | 2 | `profile.test.tsx` (26), `pages.test.tsx` (15), `settings.test.tsx` (9), `yourData.test.tsx` (4) |
| `frontend/src/features/admin` | 41 | `process.test.tsx` (17), `pages.test.tsx` (15), `challenges.test.tsx` (12), `reports.test.tsx` (12), `guards.test.tsx` (11), `disputes.test.tsx` (11), … (22 more) |
| `frontend/src/features/agreement` | 11 | `projects.test.tsx` (60), `actions.test.tsx` (25), `plan-features.test.tsx` (22), `money.test.tsx` (21), `agreement.test.tsx` (20), `process.test.tsx` (17), … (11 more) |
| `frontend/src/features/analytics` | 2 | `guards.test.tsx` (11), `sanctions.test.tsx` (9), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), `prefetch.test.ts` (6), … (1 more) |
| `frontend/src/features/assessment` | 9 | `marketplace.test.tsx` (30), `profile.test.tsx` (26), `assessment.test.tsx` (20), `session.test.tsx` (17), `practice.test.tsx` (12), `guards.test.tsx` (11), … (5 more) |
| `frontend/src/features/auth` | 13 | `marketplace.test.tsx` (30), `profile.test.tsx` (26), `actions.test.tsx` (25), `money.test.tsx` (21), `agreement.test.tsx` (20), `assessment.test.tsx` (20), … (31 more) |
| `frontend/src/features/bids` | 8 | `marketplace.test.tsx` (30), `bids.test.tsx` (18), `formation.test.tsx` (18), `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (11), … (6 more) |
| `frontend/src/features/challenges` | 18 | `profile.test.tsx` (26), `session.test.tsx` (17), `practice.test.tsx` (12), `guards.test.tsx` (11), `coding.test.tsx` (9), `sanctions.test.tsx` (9), … (6 more) |
| `frontend/src/features/clients` | 7 | `marketplace.test.tsx` (30), `guards.test.tsx` (11), `sanctions.test.tsx` (9), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), … (2 more) |
| `frontend/src/features/disputes` | 16 | `actions.test.tsx` (25), `money.test.tsx` (21), `process.test.tsx` (17), `process.test.tsx` (15), `reports.test.tsx` (12), `guards.test.tsx` (11), … (16 more) |
| `frontend/src/features/formation` | 2 | `bids.test.tsx` (18), `formation.test.tsx` (18) |
| `frontend/src/features/home` | 4 | `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (11), `sanctions.test.tsx` (9), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), … (2 more) |
| `frontend/src/features/landing` | 22 | `profile.test.tsx` (26), `pages.test.tsx` (15), `landing.test.tsx` (13), `public.test.tsx` (8), `reputation.test.tsx` (5) |
| `frontend/src/features/marketplace` | 4 | `marketplace.test.tsx` (30), `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (11), `sanctions.test.tsx` (9), `sessionEnded.test.tsx` (8), … (4 more) |
| `frontend/src/features/notifications` | 3 | `preferences.test.tsx` (6), `notifications.test.tsx` (4) |
| `frontend/src/features/payments` | 11 | `actions.test.tsx` (25), `money.test.tsx` (21), `agreement.test.tsx` (20), `home.test.tsx` (18), `guards.test.tsx` (11), `sanctions.test.tsx` (9), … (8 more) |
| `frontend/src/features/policies` | 9 | `profile.test.tsx` (26), `pages.test.tsx` (15), `policies.test.tsx` (13), `guards.test.tsx` (11), `settings.test.tsx` (9), `policies.test.tsx` (9), … (7 more) |
| `frontend/src/features/postmortem` | 1 | `postmortem.test.tsx` (6), `reviews.test.tsx` (6) |
| `frontend/src/features/profile` | 10 | `projects.test.tsx` (60), `marketplace.test.tsx` (30), `profile.test.tsx` (26), `plan-features.test.tsx` (22), `home.test.tsx` (18), `pages.test.tsx` (15), … (8 more) |
| `frontend/src/features/projects` | 11 | `projects.test.tsx` (60), `plan-features.test.tsx` (22), `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (11), `sanctions.test.tsx` (9), … (7 more) |
| `frontend/src/features/public` | 2 | `public.test.tsx` (8) |
| `frontend/src/features/reports` | 4 | `profile.test.tsx` (26), `agreement.test.tsx` (20), `process.test.tsx` (17), `process.test.tsx` (15), `reports.test.tsx` (12), `taskDrawer.test.tsx` (12), … (16 more) |
| `frontend/src/features/reputation` | 2 | `reputation.test.tsx` (22), `guards.test.tsx` (11), `sanctions.test.tsx` (9), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), … (1 more) |
| `frontend/src/features/reviews` | 5 | `postmortem.test.tsx` (6), `reviews.test.tsx` (6) |
| `frontend/src/features/sanctions` | 7 | `process.test.tsx` (17), `reports.test.tsx` (12), `guards.test.tsx` (11), `disputes.test.tsx` (11), `sanctions.test.tsx` (10), `sanctions.test.tsx` (9), … (4 more) |
| `frontend/src/features/sandbox` | 3 | `SmsSandboxPage.test.tsx` (11), `QuickSignIn.test.tsx` (7) |
| `frontend/src/features/team` | 5 | `money.test.tsx` (21), `agreement.test.tsx` (20), `home.test.tsx` (18), `team.test.tsx` (16), `pages.test.tsx` (15), `github.test.tsx` (13), … (16 more) |
| `frontend/src/features/workspace` | 27 | `projects.test.tsx` (60), `money.test.tsx` (21), `agreement.test.tsx` (20), `home.test.tsx` (18), `pages.test.tsx` (15), `github.test.tsx` (13), … (20 more) |
| `frontend/src/lib` | 16 | `projects.test.tsx` (60), `marketplace.test.tsx` (30), `profile.test.tsx` (26), `actions.test.tsx` (25), `plan-features.test.tsx` (22), `reputation.test.tsx` (22), … (80 more) |

### Modules without tests of their own (reviewed exceptions)

From `backend/tests/module_tests.json`; the gate fails on any module that is neither
covered nor listed here.

| Module | Why |
|---|---|
| `app/api/v1/auth.py` | Route layer of the auth services; covered end to end by tests/security/test_login_sessions.py, test_registration_verification.py and test_admin_totp.py. |
| `app/core/metrics.py` | Prometheus middleware; tests/api/test_app.py asserts /metrics is served with route templates and tests/edge/test_edge.py that Nginx blocks it from outside. |
| `app/services/auth/account.py` | Sessions and device list; tested through the API in tests/security/test_login_sessions.py. |
| `app/services/auth/credentials.py` | Password change, forgot and reset; tested through the API in tests/security/test_login_sessions.py (single-use tokens, expiry, sign-out of every device). |
| `app/services/public_stats.py` | Cached homepage counters; tested through the API in tests/api/test_public.py. |
| `frontend/src/app/App.tsx` | Providers and the router outlet; covered by the E2E suite, which loads the real app on every screen of e2e/screens.ts. |
| `frontend/src/app/router.tsx` | Route table; its guards and redirects are unit-tested (src/app/guards.test.tsx) and every route is visited by the E2E screens matrix. |
| `frontend/src/features/admin` | Admin console shell and navigation; Phase 12 builds the console and its tests. Today the bundle is only reachable by a TOTP-verified admin (§14.17), which the E2E a11y run checks. |
| `frontend/src/features/devtools` | Development-only pages (UI kit, stills) built with VITE_DEV_TOOLS and asserted to be absent from the deployed bundle by the gate (check_no_dev_tools, tests/build/no-inline.test.ts). |
| `frontend/src/main.tsx` | Browser entry point (mounts the app); exercised by every Playwright run — there is nothing to unit test that rendering the app does not already cover. |

<!-- module-tests:end -->

### End to end (`frontend/e2e`, Playwright; chromium, firefox, webkit, mobile)

`smoke` (2), `auth` (6), `shell` (7), `home` (11), `csp` (2), `a11y` (2, every screen in
`e2e/screens.ts`), `responsive` (3, viewport matrix), `visual` (4) + `kit` (2) (130 baselines),
`perf` (1, `@gpu`), `phase3` (4), `phase4` (3), `phase5` (6), `role-assessment` (6), `demos/demo-1` (1, the Demo 1
walkthrough), `phase14` (3). The axe, responsive and visual specs each add one run over the screens that need
state (`e2e/stateful-screens.ts`).

## Latest gate results
See `runs/gates/phase-N.json` and the gate log in `PROGRESS.md`.
