# Testing

| Layer | Command | Where |
|---|---|---|
| Backend unit + API (fast, no Docker) | `cd backend && .venv/bin/pytest -m "unit or api"` | `backend/tests/unit`, `backend/tests/api` |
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
| `app` | 1 | `security/test_role_assessment_api.py` (54), `security/test_rate_limits.py` (25), `unit/test_startup_refusal.py` (18), `api/test_app.py` (17), `api/test_http_hardening.py` (16), `unit/test_sms_sandbox.py` (15), … (4 more) | 99.2 % |
| `app/algorithms` | 24 | `algorithms/test_role_blueprint.py` (37), `algorithms/test_bpso.py` (33), `algorithms/test_filtering.py` (32), `algorithms/test_reputation_equations.py` (30), `algorithms/test_reputation_snapshot.py` (21), `unit/test_formation_runner.py` (21), … (36 more) | 99.0 % |
| `app/api` | 1 | — | 95.6 % |
| `app/api/v1` | 27 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `algorithms/test_reputation_equations.py` (30), `security/test_profiles_files.py` (24), `algorithms/test_reputation_snapshot.py` (21), `unit/test_formation_runner.py` (21), … (48 more) | 96.8 % |
| `app/core` | 26 | `integration/test_role_assessment_db.py` (112), `security/test_role_assessment_api.py` (54), `security/test_login_sessions.py` (32), `security/test_rate_limits.py` (25), `security/test_profiles_files.py` (24), `unit/test_security.py` (20), … (49 more) | 96.1 % |
| `app/db` | 4 | `integration/test_role_assessment_db.py` (112), `integration/test_rls.py` (15), `integration/test_rls_workspace.py` (15), `integration/test_rls_profiles.py` (14), `security/test_notifications_live.py` (12), `security/test_project_files_api.py` (12), … (21 more) | 98.1 % |
| `app/integrations` | 2 | `unit/test_sms_sandbox.py` (15), `unit/test_captcha_email_totp.py` (14), `unit/test_sms.py` (10), `unit/test_notification_catalogue.py` (5), `api/test_sms_sandbox_api.py` (4), `jobs/test_email_jobs.py` (4) | 91.9 % |
| `app/jobs` | 12 | `security/test_tasks_api.py` (20), `unit/test_captcha_email_totp.py` (14), `security/test_bid_rules.py` (12), `jobs/test_bidding_deadline.py` (11), `jobs/test_bid_notices.py` (10), `security/test_checkins_api.py` (8), … (7 more) | 92.4 % |
| `app/models` | 9 | `integration/test_role_assessment_db.py` (112), `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `unit/test_uploads.py` (38), `algorithms/test_reputation_equations.py` (30), `security/test_bidding_followups.py` (25), … (38 more) | 100.0 % |
| `app/repositories` | 6 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `security/test_bidding_followups.py` (25), `security/test_profiles_files.py` (24), `integration/test_rls.py` (15), `integration/test_rls_profiles.py` (14), … (7 more) | 97.9 % |
| `app/schemas` | 24 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `algorithms/test_reputation_equations.py` (30), `security/test_profiles_files.py` (24), `algorithms/test_reputation_snapshot.py` (21), `unit/test_formation_runner.py` (21), … (56 more) | 98.9 % |
| `app/services` | 36 | `security/test_role_assessment_api.py` (54), `security/test_projects.py` (42), `algorithms/test_reputation_equations.py` (30), `security/test_profiles_files.py` (24), `algorithms/test_reputation_snapshot.py` (21), `unit/test_formation_runner.py` (21), … (52 more) | 90.5 % |
| `app/services/auth` | 6 | `security/test_login_sessions.py` (32), `security/test_registration_verification.py` (17), `unit/test_captcha_email_totp.py` (14), `api/test_demo_signin_api.py` (9), `unit/test_schemas_common.py` (7) | 94.4 % |
| `app/services/testing` | 2 | `security/test_role_assessment_api.py` (54), `api/test_demo_signin_api.py` (9), `unit/test_seed_stage2.py` (6), `unit/test_question_bank_seed.py` (3), `api/test_seed_router.py` (2) | 83.5 % |
| `app/uploads` | 6 | `unit/test_uploads.py` (38), `security/test_project_files_api.py` (12), `unit/test_errors.py` (8), `jobs/test_profile_jobs.py` (5), `unit/test_client_errors.py` (5) | 100.0 % |

### Frontend (`frontend/src` → Vitest)

A page's test exercises the components it renders, so a module counts as tested when
a unit test reaches it through its imports. Per-file frontend coverage is not kept
between runs (`frontend/coverage/` is regenerated by the gate); the gate enforces the
phase threshold on statements, branches, functions and lines.

| Area | Modules reached | Tests that import them (static count) |
|---|---|---|
| `frontend/src/api` | 2 | `projects.test.tsx` (57), `plan-features.test.tsx` (22), `reputation.test.tsx` (21), `assessment.test.tsx` (20), `home.test.tsx` (18), `KanbanBoard.test.tsx` (11), … (11 more) |
| `frontend/src/app` | 7 | `guards.test.tsx` (8), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), `app.test.ts` (6), `prefetch.test.ts` (5) |
| `frontend/src/components` | 50 | `projects.test.tsx` (57), `profile.test.tsx` (26), `marketplace.test.tsx` (25), `plan-features.test.tsx` (22), `reputation.test.tsx` (21), `primitives.test.tsx` (20), … (33 more) |
| `frontend/src/content` | 2 | `landing.test.tsx` (13), `sample.test.ts` (2) |
| `frontend/src/design` | 4 | `projects.test.tsx` (57), `profile.test.tsx` (26), `marketplace.test.tsx` (25), `plan-features.test.tsx` (22), `primitives.test.tsx` (20), `bids.test.tsx` (18), … (22 more) |
| `frontend/src/features/account` | 1 | `profile.test.tsx` (26), `pages.test.tsx` (15), `settings.test.tsx` (9) |
| `frontend/src/features/admin` | 5 | `pages.test.tsx` (15), `guards.test.tsx` (8), `sessionEnded.test.tsx` (8), `LoginPage.test.tsx` (7) |
| `frontend/src/features/assessment` | 9 | `marketplace.test.tsx` (25), `assessment.test.tsx` (20) |
| `frontend/src/features/auth` | 13 | `profile.test.tsx` (26), `marketplace.test.tsx` (25), `assessment.test.tsx` (20), `pages.test.tsx` (15), `files.test.tsx` (10), `settings.test.tsx` (9), … (13 more) |
| `frontend/src/features/bids` | 8 | `marketplace.test.tsx` (25), `bids.test.tsx` (18), `formation.test.tsx` (18), `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (8), … (5 more) |
| `frontend/src/features/challenges` | 2 | `profile.test.tsx` (26) |
| `frontend/src/features/formation` | 2 | `bids.test.tsx` (18), `formation.test.tsx` (18) |
| `frontend/src/features/home` | 4 | `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (8), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), … (1 more) |
| `frontend/src/features/landing` | 22 | `profile.test.tsx` (26), `pages.test.tsx` (15), `landing.test.tsx` (13), `public.test.tsx` (8), `reputation.test.tsx` (5) |
| `frontend/src/features/marketplace` | 4 | `marketplace.test.tsx` (25), `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (8), `sessionEnded.test.tsx` (8), `public.test.tsx` (8), … (3 more) |
| `frontend/src/features/notifications` | 3 | `preferences.test.tsx` (6), `notifications.test.tsx` (4) |
| `frontend/src/features/profile` | 10 | `projects.test.tsx` (57), `profile.test.tsx` (26), `marketplace.test.tsx` (25), `plan-features.test.tsx` (22), `home.test.tsx` (18), `pages.test.tsx` (15), … (7 more) |
| `frontend/src/features/projects` | 11 | `projects.test.tsx` (57), `plan-features.test.tsx` (22), `home.test.tsx` (18), `pages.test.tsx` (15), `guards.test.tsx` (8), `sessionEnded.test.tsx` (8), … (4 more) |
| `frontend/src/features/public` | 2 | `public.test.tsx` (8) |
| `frontend/src/features/reputation` | 2 | `reputation.test.tsx` (21), `guards.test.tsx` (8), `sessionEnded.test.tsx` (8), `shell.test.tsx` (7), `LoginPage.test.tsx` (7), `prefetch.test.ts` (5) |
| `frontend/src/features/sandbox` | 3 | `SmsSandboxPage.test.tsx` (11), `QuickSignIn.test.tsx` (7) |
| `frontend/src/features/team` | 5 | `home.test.tsx` (18), `pages.test.tsx` (15), `team.test.tsx` (15), `files.test.tsx` (10), `monitoring.test.tsx` (9), `guards.test.tsx` (8), … (9 more) |
| `frontend/src/features/workspace` | 21 | `projects.test.tsx` (57), `home.test.tsx` (18), `pages.test.tsx` (15), `files.test.tsx` (10), `monitoring.test.tsx` (9), `guards.test.tsx` (8), … (9 more) |
| `frontend/src/lib` | 15 | `projects.test.tsx` (57), `profile.test.tsx` (26), `marketplace.test.tsx` (25), `plan-features.test.tsx` (22), `reputation.test.tsx` (21), `primitives.test.tsx` (20), … (37 more) |

### Modules without tests of their own (reviewed exceptions)

From `backend/tests/module_tests.json`; the gate fails on any module that is neither
covered nor listed here.

| Module | Why |
|---|---|
| `app/api/deps.py` | FastAPI dependencies (session, CSRF-safe acting context, rate-limit keys) run on every API request; tests/security/test_authz_matrix.py drives every route × role through them. |
| `app/api/v1/auth.py` | Route layer of the auth services; covered end to end by tests/security/test_login_sessions.py, test_registration_verification.py and test_admin_totp.py. |
| `app/api/v1/me.py` | Account reads used by tests/security/test_registration_verification.py (status, verification flags) and the profile suites. |
| `app/core/idempotency.py` | Idempotency keys for money endpoints; Phase 10 builds the endpoints that use them and tests replay there (the module is unused until then, 0 % coverage, noted in docs/TESTING.md). |
| `app/core/metrics.py` | Prometheus middleware; tests/api/test_app.py asserts /metrics is served with route templates and tests/edge/test_edge.py that Nginx blocks it from outside. |
| `app/db/base.py` | Declarative base, naming conventions and column mixins — no behaviour of its own; every model and migration test (tests/integration/test_foundation_db.py) loads it. |
| `app/jobs/worker.py` | RQ worker entry point (queues, connection, signal handling); the jobs suite runs tasks with a SimpleWorker, and the stack's worker container is exercised by the gate's E2E run. |
| `app/schemas/common.py` | Shared response and error-envelope helpers; tests/unit/test_errors.py checks the envelope and scripts/check_openapi.py the documented responses they generate. |
| `app/services/auth/account.py` | Sessions and device list; tested through the API in tests/security/test_login_sessions.py. |
| `app/services/auth/common.py` | AuthDeps and shared helpers of the auth services, used by every auth test. |
| `app/services/auth/credentials.py` | Password change, forgot and reset; tested through the API in tests/security/test_login_sessions.py (single-use tokens, expiry, sign-out of every device). |
| `app/services/bidding_terms.py` | Too-few-bids actions (D54); tested through the API in tests/security/test_bidding_followups.py (preview, apply, bounds, If-Match, audit, notifications). |
| `app/services/context.py` | The acting context (who acts, which session, when) passed to every service; built and asserted in every service test. |
| `app/services/public_stats.py` | Cached homepage counters; tested through the API in tests/api/test_public.py. |
| `frontend/src/app/App.tsx` | Providers and the router outlet; covered by the E2E suite, which loads the real app on every screen of e2e/screens.ts. |
| `frontend/src/app/RoleShell.tsx` | Chooses the shell for a signed-in role; covered by the shell tests and the E2E runs for each role. |
| `frontend/src/app/router.tsx` | Route table; its guards and redirects are unit-tested (src/app/guards.test.tsx) and every route is visited by the E2E screens matrix. |
| `frontend/src/features/admin` | Admin console shell and navigation; Phase 12 builds the console and its tests. Today the bundle is only reachable by a TOTP-verified admin (§14.17), which the E2E a11y run checks. |
| `frontend/src/features/challenges` | Coding challenges; Phase 13 builds the screens and their tests (§17). |
| `frontend/src/features/devtools` | Development-only pages (UI kit, stills) built with VITE_DEV_TOOLS and asserted to be absent from the deployed bundle by the gate (check_no_dev_tools, tests/build/no-inline.test.ts). |
| `frontend/src/features/legal` | Static terms and privacy text; covered by the E2E screens matrix (a11y, responsive, visual). |
| `frontend/src/main.tsx` | Browser entry point (mounts the app); exercised by every Playwright run — there is nothing to unit test that rendering the app does not already cover. |

<!-- module-tests:end -->

### End to end (`frontend/e2e`, Playwright; chromium, firefox, webkit, mobile)

`smoke` (2), `auth` (6), `shell` (7), `home` (11), `csp` (2), `a11y` (2, every screen in
`e2e/screens.ts`), `responsive` (3, viewport matrix), `visual` (4) + `kit` (2) (130 baselines),
`perf` (1, `@gpu`), `phase3` (4), `phase4` (3), `phase5` (6), `role-assessment` (6), `demos/demo-1` (1, the Demo 1
walkthrough). The axe, responsive and visual specs each add one run over the screens that need
state (`e2e/stateful-screens.ts`).

## Latest gate results
See `runs/gates/phase-N.json` and the gate log in `PROGRESS.md`.
