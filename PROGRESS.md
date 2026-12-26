# DevSync progress

## Current state
- **Phase 15 (performance, scaling and hardening) is being built** by Sara Binte Shafayet with Claude
  Code on `phase-15` (from `origin/main` at `ba32ab7`), from 2026-12-24. Plan
  `docs/plans/phase-15.md` (approved 2026-12-24); decisions D449–D466 (binding) and D467–D485
  (Sara's); sprint 13 notes in `docs/sprints/sprint-13.md`.
  - **Done:** item 1 (plan, decisions, stubs for the review and `phase15_checks`, which fails closed
    until item 9); item 2 (Redis and database outages answer 503 with a request id, sessions keep
    working from the database while Redis is down, D470, D478, D486; formation recovery, D487;
    killed-worker tests for money and email; job, queue, cache, pool and rate-limit metrics,
    D458, D480); item 3 (PgBouncer and the cache Redis in the production overlay, Nginx
    re-resolving the replicas, the load stack `make load-stack-up`/`load-stack-down`, pooler
    tests; D488; pushed at `4586c41`); item 4 tooling (`3f725dc`: the load seed, k6 mixed with
    formation, spike, soak with bidders, limits, SSE holders, `make load`, the metrics report,
    workers warming their connections before traffic; D489, D490).
  - **Item 4 done:** clean smoke baseline on Sara's WSL laptop with Windows apps closed
    (`runs/load/20261225T075843Z`, smoke, not the result): every scenario PASS; mixed p95 93 ms,
    p99 561 ms; formation p95 2.7 s; 30/30 notification streams; counts equal k6; ledger, audit,
    teams ok. The run before it found jobs firing against an empty schema on a new load stack:
    `load-stack-up` now migrates before the app starts (D491, `ba7507d`).
  - **Item 5 done (`743f8f7`, D492):** no read's statement count grows with the data (smoke vs
    full seed); the workspace name lookup now uses the primary key (33 → 0.5 ms; task board 63 →
    29 ms, activity 53 → 24 ms on the full data); four N+1 reads batched (client bids view 26 →
    116 statements for 2 → 20 bids before, flat now; plan changes; admin flags; admin contests;
    plus admin questions and the case view's admin list); `tests/perf/test_query_counts.py`
    pins every list endpoint (fails on the old code, passes now). 386 tests of the changed
    services pass.
  - **Item 6 done (D493, D494):** caches for the public project list and project, skills,
    public developer profiles, developer reputation (others' view), client profiles,
    recommendations and the CPM inside the plan; every cache invalidated by tracked table
    writes after commit (a guard test compares each loader's tables with its scope and found 4
    gaps, fixed); generations safe under eviction; after a cache outage every scope is bumped;
    ETags with 304 on the four anonymous `/public/*` reads, signed-in reads stay `no-store`.
    Hit vs miss on Sara's laptop (D494): public projects 4.7 vs 31.1 ms, recommended 13.1 vs
    52.3 ms. Checks: 43 related test files 2,450 passed (2 test-bookkeeping failures fixed and
    re-run: query counts now measure with the caches cold); edge 34 passed through Nginx; gate
    lint, types, static security, forbidden, migrations pass; npm audit 0; build; Vitest 1,171.
  - **Items 4–6 pushed** (`phase-15` on GitHub at `cf69b09`).
  - **Item 7 done (D495):** `lighthouse.mjs` also audits the signed-in developer and client
    dashboards (gate step 16 from Phase 15); profiled first, two loading changes tried and
    reverted (no gain); kept: the active-projects skeleton sized like the empty card (developer
    dashboard desktop CLS 0.056 → ≤ 0.007), the stats strip holding the research line's place
    (homepage desktop CLS 0.008 → 0), `width`/`height` on every image with a test. All pages
    meet their targets on Sara's laptop (dashboards 100 desktop, 90–92 mobile). Committed
    `7c1246b`.
  - **Item 8 done (D496, D497):** `make chaos` plays the 11 failure scenarios on the load stack
    (Demo 3: `make chaos SCENARIO=api-kill KEEP=1`). It found three real faults, all fixed: the
    cache tracker turned a database outage into 500s (test written failing first); Nginx counted
    the API's 503 as a dead replica and answered 502 for every request (`http_503` removed from
    `proxy_next_upstream`); PgBouncer kept the API on 503 for 30 s after Postgres was back
    (`server_login_retry = 1`, now 6.5–7.7 s). Smoke results on Sara's laptop: every scenario
    within its rules (api-kill 1 error of 981; Postgres outage 975 fast 503s, p95 56 ms); the
    money scenario now waits one scheduler interval (one run of four ran out of the old 180 s,
    nothing paid twice). ZAP signs in as developer, client and admin and also requests the
    API's 150 documented reads: it found the edge-blocked `/metrics` and `/health/ready` 404 had
    no CSP or HSTS (now the API's full 404), then PASS for all three (`runs/zap/20261225T165454Z`,
    730 s). `make fuzz` 1,869 passed (re-run on `6571e7f` with a fresh image: 1,869, D499). Gunicorn's unused control socket is switched off. Gate
    lint, types, static security, forbidden, migrations pass; edge 34 passed.
  - **Item 9 done (D498):** retention keeps a file while another unpurged case, appeal or report
    uses it (test written failing first); `phase15_checks` (Phase 14's checks, test stack stops,
    full load and full chaos on fresh load stacks, the stack removed in a `finally`, documents;
    5,400 s per run, to be confirmed by the first full gate run); `/security-review` of
    `ba32ab7..phase-15`: no finding (`docs/security-reviews/phase-15.md`); documents: the OWASP
    Top 10 checklist and Phase 15 controls in `docs/SECURITY.md`, ARCHITECTURE, TESTING, API,
    PAPER_ALIGNMENT (A12 → 16, checker 0 problems), BACKLOG (FR-PROJ-5, FR-POST-1, FR-POST-2
    done; P14-3 partly), OWNERSHIP, sprint 13, the plan's hand-over; a nightly `k6-smoke` CI job.
  - **Final checks (26 Dec, D499):** a stale tests image had hidden current code from the first
    full run; `test-stack-up` now rebuilds it. On `6571e7f`: backend 6,472 passed, 1 failed (a
    test-isolation fault in a killed-worker test, fixed and re-run: 9 passed), fuzz 1,869 passed.
    The run also found a 500 for a NUL in the admin search text (since Phase 12; now 422).
  - **Next:** push `phase-15`. Then Taeen: `make gate PHASE=15` (≈ 5 h 10 min) on its head,
    confirming the 5,400 s limits and the CI decision; tagging and merging are his.
  - **The dev stack is stopped** on this laptop for the load work (D474); `make up` brings it
    back with its data. The load stack is removed; the test stack is up.
  - **A new replica getting traffic early** (seen in item 3, D488) didn't show in chaos: after
    the killed replica restarted (healthy after 16.2 s) it served 89 requests with no error.
  - **Full backend suite:** not yet run on items 2–8; a run on this laptop takes about 4–5 h
    alone, so it runs before the last push with nothing else on the test stack.
  - **Starting point measured (Sara's WSL laptop):** backend unit 2,318 passed + 1 setup-only
    failure (D473); Vitest 1,171; stage-3 demo up in 245 s, three roles signed in through Nginx,
    `ledger-report DEMO=1` PASS; query baseline in the plan's §6.
- **Phase 14 (fair work and client trust) is done:** `PHASE 14 GATE: PASS` on 2026-12-24 (run
  p14d); tagged `phase-14`, merged into `main`. Built by Salwa Baki on `phase-14`; plan
  `docs/plans/phase-14.md` (with its hand-over to Phase 15); decisions D366–D448; review
  `docs/security-reviews/phase-14.md` (unresolved high findings: 0).
  - **Next:** Phase 15 (hardening), then Phase 16 (experiments, deployment, final demo).
  - **Still open:** the time of `make demo-reset STAGE=3` on the gate laptop (58 s on Salwa's, target
    30 s, D446); the lawyer's review of the policies; D364 and the Pillow upgrade (Phase 13, below).
  - **Done:** foundations (migration 0021), policies and acceptance, the project agreement and plan
    changes, client trust, disputes v2 with offers, decisions and appeals, sanctions and restricted
    mode, reports, evidence integrity; item 9: `e2e/phase14.spec.ts`, the new screens in the axe,
    layout, CSP and visual lists, `seed_demo.py --stage 3` (D445), `scripts/phase14_check.py` in
    the gate's `phase14_checks`, the security review and the documents (D447).
  - **Checked for items 1–8 (2026-12-22, Salwa's laptop):** full backend suite 4,320 passed;
    Vitest 1,170; E2E on Chromium 131; Demo 2 walkthrough; a11y 64; fuzz 1,869; ZAP High 0,
    Medium 0; gate steps lint, types, static security, forbidden, migrations.
  - **Checked for item 9:** `phase14.spec.ts` 3 passed (2.4 min); the new screens' 12 checks;
    `phase14_check.py --tested` and `--seeded` PASS; `ledger_check` on stage 3 PASS.
  - **Pre-push checks (2026-12-22 evening):** full backend suite with coverage 4,332 passed and 1
    failed under load (below); backend coverage 94.0 %, every critical module ≥ 95 %; Vitest
    1,170 passed, frontend coverage lines 88.8 %, branches 77.9 %, functions 83.8 %; gate lint,
    types, static security, forbidden and migrations pass; npm audit 0; OpenAPI has no drift;
    E2E on Chromium (every spec but the screenshots): 209 passed, 3 GPU tests skip, the one
    failure (admin queue at 768 px) fixed and rerun.
  - **Found and fixed by them:** an Unfair review case could not be previewed, so not decided (the
    preview's reason was too short for the review step); four held outcomes had no decision test
    (now tested); the admin disputes queue overflowed at 768 px (two columns hidden below 1024 px).
  - **Load-sensitive test:** `test_auto_approval.py::…two_workers_release_once` hit the 3 s lock
    timeout once in a three-container run with coverage; alone it passes (both workers 0.6 s,
    1.3 s with coverage). Nothing was changed; watch it in the gate.
  - **The test stack runs without a worker:** starting its worker races the E2E test routes.
- **Phase 14 (fair work and client trust) was designed on 2026-12-21 (Steps 0–3).** Taeen added it
  (D366): the Client Trust & Review System and the Worker & Client Rights, Responsibilities and
  Dispute Resolution Policy, in full. Spec §25 and §17 Phase 14; decisions D366–D395; the source
  briefs in `docs/policy/briefs/`. The old Phases 14 and 15 are now 15 and 16. Builder: Salwa, on
  `phase-14` (branched from `phase-13` at `570f4cc`); she merges `origin/phase-13` at each session
  start until Phase 13 is tagged, then `origin/main`. Her decisions start at D396. Phase 14's gate
  runs only after `phase-13` is tagged. Demo dates moved later (Demo 2 in January, Demo 3 after);
  record them here when confirmed.

- **Phase 13 (GitHub evidence, coding challenges, email hardening) is done:** `PHASE 13 GATE: PASS` on
  2026-12-23 (run p13l); tagged `phase-13`, merged into `main`. Built by
  Salwa Baki, from 2026-12-19, on `phase-13` (branched from `origin/phase-12` at `eb521d2`, before
  Phase 12's gate). Plan `docs/plans/phase-13.md`; decisions D308–D364; review
  `docs/security-reviews/phase-13.md`.
  - **Done:** all 13 items of D329: migration 0020; Judge0 in Compose with a fake for tests; coding
    content, practice and scored sessions; similarity and the admin's review; GitHub linking, sync and
    the Evidence tab; merged pull requests in the split and in dispute evidence; email hardening and
    the webhook verifier; allow-listed data export; the seed, E2E, `phase13_checks`, documents.
  - **For Taeen to decide:** D364. GitHub usernames aren't proven, and a milestone without an agreed
    split is paid by a suggestion that takes 30 % from GitHub.
  - **Still open:** upgrade Pillow to 13.1.0 when it is released and remove the audit exception for
    CVE-2026-137940 (D51); don't use `ImageMath` before then.
  - **Only on the gate laptop (all done, kept for the next gate run):**
    1. Judge0 needs cgroup v1: boot with `systemd.unified_cgroup_hierarchy=0` if
       `stat -fc %T /sys/fs/cgroup` prints `cgroup2fs`. Done on the gate laptop 2026-12-21
       (with `SYSTEMD_CGROUP_ENABLE_LEGACY_FORCE=1`, which systemd 257 also needs). The kernel must
       also have the cgroup v1 memory controller: 6.8.0-163-generic does, 6.14 doesn't
       (docs/TESTING.md).
    2. The isolation check and the `sandbox` tests (docs/TESTING.md, "The real Judge0"): both passed
       on the gate laptop on 2026-12-23 with kernel 6.8.
    3. Visual baselines. Changed: `skill-challenges`, `public-profile`, and any admin screen with the
       Assessments or Content page. New: `coding-practice`, `coding-result`, `admin-coding-session`,
       `workspace-evidence-github` (each 390, 768, 1440, light and dark).
    4. Firefox, WebKit and the GPU step (ZAP passed on this laptop).
    5. Gate step 9 may come close to its 60 minutes: Phase 12 used 51 there, and Phase 13's tests add
       about 9 % (my estimate from this laptop: about 57). Close other programs first.
    6. `make gate PHASE=13`: `phase-12` is tagged and `main` merged into `phase-13` (2026-12-21).
  - **Before the demo:** `make env` (adds the Judge0 secrets), a read-only `GITHUB_TOKEN`, and a real
    public repository to link on stage. A database migrated with an early copy of 0020 (only
    possible on Salwa's laptop) must be rebuilt.


- **Phase 12 is done:** `PHASE 12 GATE: PASS` on 2026-12-21 (run p12r), tagged `phase-12`,
  merged into `main`. Its build notes below are kept as history.

### Phase 12 build notes (history)
- **Current owner:** Sara Binte Shafayet, Phase 12, from 2026-12-04 (start prompt
  `phase-12-start-prompt.md`; run on the WSL 2 laptop with Claude Code).
- **Current phase:** 12 (disputes and the admin console) is **in progress** on `phase-12`
  (branched from `origin/phase-11` before Phase 11's gate, Taeen's decision; plan
  `docs/plans/phase-12.md`, approved 2026-12-04; decisions D265–D306).
  - **Done (D287 items 1–4, the demo path):**
    - item 0: one `require_step_up`; dispute payments counted in every total (`project_money`,
      Earnings, post-mortem); `finish_if_all_paid` by PAID/REFUNDED (all refunded → CANCELLED with
      the team released); REFUNDED counts as done; Phase 11's contest functions split into
      session-taking inner functions;
    - item 1: migration `0019_disputes_admin` with DB tests (downgrade with disputes in every
      state included);
    - item 2: the dispute workflow backend (every category, the snapshot, statements, the 72 h
      window, withdraw with the exact undo, ON_HOLD, the admin queue, preview and resolve with
      every outcome, notices, labels), API, integration and unit tests, authz matrix rows, OpenAPI;
    - item 3: shared admin pieces (DataTable, FilterBar, Pagination, useStepUp, ReasonDialog with
      step-up and type-to-confirm); party dispute page `/disputes/:id`, client Disputes (27), the
      workspace Disputes tab (42), admin Disputes (49) with the decision card; Vitest;
    - item 4: the stage-2 seed's open split dispute (D285: every other figure unchanged, ledger
      clean); `e2e/phase12.spec.ts` and `e2e/demos/demo-2.spec.ts`; API tests for the new test
      routes.
  - **E2E fixed (2026-12-05):** `e2e/phase12.spec.ts` (2/2) and `e2e/demos/demo-2.spec.ts`
    pass on Chromium here, each twice in a row. Causes found: (1) app bug: a split objection
    didn't refresh the cached disputes list, so the Disputes tab and its count stayed empty for
    up to 30 s (`staleTime`); the money refresh now invalidates `disputeKeys.all` (Vitest
    regression in `app/cache.test.tsx`); (2) migration bug: the backfill wrote SPLIT evidence
    in another shape (`shares` as an object, ids for names), which crashed the admin's Split
    tab; it now writes the builder's shape (DB test) and the tab ignores a malformed list;
    (3) the E2E opened an older case with the same title on the shared test database; it now
    opens this run's case; (4) the review-window test route timed out (504) finishing six
    milestones in one call; it takes `milestones` per call (D301, API test). The specs reach
    the Disputes tab through the tab bar, as a person would. Also: split editor inputs
    labelled (axe), the admin case's project link is a 44 px target, the admin page asserts
    exactly the one expected step-up 403 in its console.
  - **Item 5 done (2026-12-05):** admin flags and contests routes (queue, detail with the effect
    of confirming, confirm with step-up and optional sanction, dismiss, contest decide with
    step-up; no `status` lists every status, D302), authz matrix rows, API tests
    (`test_admin_flags_api.py`); a confirmed SELF_DEALING flag excludes the bid (D273,
    `test_self_dealing.py`); screen 47 with the contests tab, the R3 ring view (picture and
    table) and Vitest; test route `POST /__test__/integrity/flags` (R1 or R3, API test
    `test_flag_test_route.py`); a third E2E in `phase12.spec.ts` (an admin reads a circle and
    confirms it with step-up; layout and axe clean), passing twice. Shared DataTable: 44 px row
    link below `lg`, 12 px header inset (found by the layout check). Open: (a) a full page load
    of an admin page right after a decision sometimes stays on "Loading" for > 20 s in
    headless Chromium here (the lazy admin chunk); the E2E navigates in the app instead; worth
    a look on Taeen's machine; (b) `marketplace.test.tsx` "says when the open-bid limit is
    reached" failed once under heavy load (passes alone, 3/3); never run Vitest or other heavy
    work during an E2E run (it also caused two 504s).
  - **Item 6 done (2026-12-05):** users (routes, API tests, the last-admin lock test with two
    admins suspending each other, screen 44 with verifications and "Invite an admin"); projects
    (routes, D276's cancellation while the work is on, also from the client's own cancel, D303;
    API tests with the ledger checked; screen 45); dashboard (pure `gini()` with property tests,
    real fairness from formation runs, screen 43, `chart-newcomer` token validated in both themes,
    stills re-rendered). Every new admin screen is in an E2E layout + axe test.
  - **Item 7 done (2026-12-06):** platform alerts (routes, one de-duplicating `raise_alert`,
    hourly `admin.housekeeping`, `job.failed` via an RQ `on_failure` callback, `auth.failed_logins`
    queued after a lockout, screen 48); settings (ETag/If-Match with 428/409, concurrent-save
    test, history and diff, screen 54 generated from the schema, D304); audit (filters, cursor,
    CSV, chain check, screen 55). Every new screen is in the E2E layout + axe test. Also fixed:
    `test_dispute_workflow.py` left escrow-less submissions that crashed later lifecycle runs on
    the same database (it now cancels its projects; 29 leftovers on this test DB were cancelled),
    and the lifecycle key test lists `disputes_under_review`.
  - **Item 8 done (2026-12-06):** reputation tools (breakdown with the paper's terms, change log,
    recalculate one or everyone with step-up; the route creates the jobs row and the worker
    resumes it; `LONG_TASKS` for §11's 30-minute job, D305), payments (totals that sum to zero,
    by-kind totals, ledger search, a transaction's entries, a user's wallet, the latest check and
    Run now), formation runs (list with "verified", run detail, Verify with step-up); screens 50,
    51, 46 with Vitest and the E2E layout + axe test (fourteen admin screens now).
  - **Item 9 done (2026-12-06):** data export (`POST`/`GET /me/export`, the job writes an owner-only
    ZIP of your rows and files, 2 a day, purged after 24 h) and account deletion (`POST /me/delete`
    with the refusals, the typed forfeit, anonymisation; ledger and audit chain verified after),
    the settings page's "Your data" and danger-zone cards, Vitest; settings visual baselines
    updated (only those six changed, reviewed).
  - **Item 10 done (2026-12-06):** fairness analytics (E3 as a pure seeded function, real-data
    fairness for a Dhaka date range, `analytics.simulate` into `simulation_runs`, screen 52) and
    content (skills through the definers, question CSV preview/import with the shared
    `question_rules`, export, coding-challenge metadata with no delete, D306, screen 53). No
    admin nav item is a placeholder any more; sixteen admin screens in the E2E layout + axe test.
  - **Item 11 done (2026-12-06):**
    - **Gate step `phase12_checks`** (`scripts/phase12_check.py`, registered for phase 12). It
      checks, in order:
      - the audit chain after real dispute decisions;
      - the ledger and reputation after the E2E;
      - Phase 11's checks;
      - that the seed's split dispute is in EVIDENCE;
      - that the named Phase 12 tests and documents exist.
      The `forbidden` gate step passes.
    - **`/security-review`:** no findings at confidence 8 or above
      (`docs/security-reviews/phase-12.md`). Two notes below the bar are recorded:
      - the export carries the user's own integrity markers (BACKLOG P12-1);
      - a member who left can open a project file if they know its id.
      One real fix came from the forbidden-pattern scanner: the preview hash is now compared in
      constant time.
    - **Docs:** API.md Phase 12 section (the test-only routes included), BACKLOG rows, and the
      hand-over to Phase 13 at the end of `docs/plans/phase-12.md` (GitHub evidence, Judge0
      challenges, export allow-lists).
  - **Next:**
    - Gate here, 2026-12-06, after item 11:
      - `--only lint,types,static-security` PASS;
      - `--only forbidden` PASS (0 unresolved high).
      Still to run: `--only migrations` (last, then restore the test stack).
    - Push `phase-12` (Sara runs the push with the token).
    - Taeen: the full `make gate PHASE=12` once `phase-11` is merged.
  - **For Taeen's machine (so far):** `npx playwright test e2e/phase12.spec.ts` and
    `e2e/demos/demo-2.spec.ts` on Chromium, Firefox and WebKit; `make demo-reset STAGE=2` timing
    (here: reset + seed 54 s, the Phase 12 part a few seconds).
  - **Phase 11** stays as recorded below until Taeen's gate passes and it is merged.
- **Previous owner:** Raisa Tabassum, Phase 11, from 2026-12-01 (start prompt `phase-11-start-prompt.md`; Sara owned Phases 9–10).
- **Current phase:** 11 (reviews, review integrity, reputation updates, post-mortem) is **built** on
  `phase-11` (Raisa with Claude Code; plan `docs/plans/phase-11.md`, approved 2026-12-01; decisions
  D223–D263, own decisions from D244). It branches from `phase-10` and merges `origin/phase-10` at
  every session start. **The gate can only run once `main` contains "Merge phase-10".**
  - **Done (D242 items 1–12, each committed):** migration `0018_reviews` (reviews, contests,
    milestone ratings, trust, client reputation, integrity flags; guards, RLS, backfills); the
    review window, blind reviews and the reveal; `communication.py`, `teamwork.py`,
    `review_rules.py`; `reputation.update_project` (PLATFORM history, revisions, client
    reputation); the Reviews tab, reputation page and project-details rating; the post-mortem;
    contests and the Phase 12 functions (`decide_contest`, `invalidate_review`, `confirm_flag`,
    `dismiss_flag`, `flag_effect`); integrity rules R1–R4, B1–B3 and self-dealing (NetworkX 3.7)
    with `integrity.scan`; attack injection, `e4_smoke.py`, `reputation_check.py`,
    `phase11_checks`; the stage-2 seed's Phase 11 part; `e2e/phase11.spec.ts`; client Analytics.
  - **Done (Step 8):** `/security-review` 0 findings (`docs/security-reviews/phase-11.md`, with a
    Phase 12 note on admin reads of hidden reviews); docs (API, SECURITY, ALGORITHMS, SIMULATOR,
    ARCHITECTURE, UI_GUIDE, PAPER_ALIGNMENT, BACKLOG, OWNERSHIP, sprint-08, components reference,
    hand-over to Phase 12 in the plan); OpenAPI regenerated; ERD regenerated (82 tables).
  - **Results here (WSL 2 laptop, 2026-12-01/02):**
    - gate steps 3–6 and 8 (`--only lint,types,static-security,forbidden,migrations`) PASS;
    - full backend suite (`not perf and not chaos and not fuzz`, edge excluded), 2026-12-02:
      **2,899 passed, 0 failed** (1 h 49 min). The run before the last fixes had 10 failures
      (the downgrade with re-run logs, two counts that grew, the `review` rate-limit test,
      admin notices inside transactions, D263); all fixed;
    - Vitest: 62 files, 772 passed;
    - `e4_smoke.py` PASS (gain with defences 0.6 % of the gain without; every rule precision and
      recall 1.0; the clean market raises nothing); integrity perf: every rule over 5,000
      reviews in about 3 s (limit 10 s); `app/algorithms/` coverage 99 %.
  - **For Taeen's machine:**
    1. `npx playwright test e2e/phase11.spec.ts` on Chromium, Firefox and WebKit.
    2. `make visual-update` with `--grep` for `workspace-reviews-window`,
       `workspace-reviews-revealed`, `workspace-post-mortem` and client analytics, plus the
       Settings (two new notification rows), reputation and project-details baselines that Phase
       11 changes; review each by eye.
    3. Time `make demo-reset STAGE=2`: the Phase 11 part adds about 12.6 s here, about +6 s on
       the gate laptop (D261).
    4. `make gate PHASE=11` once Phase 10 is merged.
  - **For Taeen (Phase 10 code, not changed here):** `alerts.tell_admins` adds one notification
    per admin and only writes them at the commit, while `notification_prefs.switches` opens a
    connection per admin; with many admins (a full test run) the transaction passes the 10 s idle
    limit and `test_every_active_admin_is_told_once_per_call` failed once with "connection is
    closed" (it passed in the clean run, so it depends on how many admins earlier tests left).
    A `db.flush()` after each `notify` would remove the risk (D263).
  - **Open for Raisa:** the tester's human check in `docs/security-reviews/phase-11.md`.
- **Phase 11 (reviews, integrity, reputation updates, post-mortem): PHASE 11 GATE: PASS** on
  2026-12-17 17:13 Dhaka (`runs/gate-p11w.log`, commit `84d2faf`, run by Taeen with Claude Code):
  backend 2,914 tests at 94.8 % coverage, security 810, contract 992, frontend 778 at 82.9 %,
  E2E 113 (+25 edge), a11y 53, visual 245 (334 baselines), Lighthouse desktop 100/100/96/100 and
  mobile 94/100/96/100, DAST 0 high/medium, phase checks (E2E and stage-2 reputation checks,
  E4 smoke) PASS. Gate fixes: D264 items 1–20 (among them: reputation update fails closed
  without a completion date and is order-independent (newcomer β from histories, one-voice
  weights under flags), log redaction of hashes, Files upload race, payments page at 375 px,
  nginx retries a dropped API connection once). **Next:** tag `phase-11`, merge to `main`, then
  Phase 12 (Sara) merges these fixes and runs its gate.
- **Phase 10 (deliverables, escrow, payments): PHASE 10 GATE: PASS** on 2026-12-02 00:23 Dhaka
  (`runs/gate-p10m.log`, commit `48e414a`): backend 2,707 tests at 94.9 % coverage, security 791,
  contract 957, frontend 757 at 82.65 %, E2E 109, a11y 50, visual 227 (316 baselines), DAST 0
  high/medium. Gate fixes: D222 items 1–17. Below, Sara's build record for Phase 10.
  - **Done (D198 items 1–3):** migration `0017_money` (ledger, `post_transaction()` definer,
    triggers, RLS, grants), the money vocabulary and one money format (`5b1d386`); the payment
    policy and splits, pure, with every §9.12.1 number (`d727e35`); the ledger service and the
    wallet with deposits (`85c99ef`).
  - **Done (item 4, `19e2176`):** funding and the start (escrow rows, activation by §8, the
    payments overview with the start quote).
  - **Done (item 5, `8d2090f`):** submission, request changes, approval with the release
    through the payment policy (rewards, penalty refunds, REVIEW_WINDOW with the pool
    returned); D211 (an exact slot median).
  - **Done (items 6 and 8):** splits (propose, agree, object, silence, withdraw on a team
    change) and the dispute hold (D212).
  - **Done (item 7):** auto-approval and split deadlines in `lifecycle.expire`; the test
    route takes `as_of` (D195).
  - **Done (item 9):** `ledger.verify` (the six invariants, nightly at 03:30, one alert per
    problem), `make ledger-report`.
  - **Done (item 10):** monitoring reads the escrows and wallet (D193, D205); money
    notifications and emails (D192, D213, D214; admins via the `dispute.notify_admins` job);
    activity sentences for every type; `GET /me/earnings`, `/me/earnings.csv`,
    `/me/awaiting-approval` (D215, D216); the payments overview's flags and role-shaped
    payouts for the screens (D217). Full backend suite: all green but the edge tests,
    which need the nginx stack.
  - **Done (item 11):**
    - Screens: the Milestones tab (fund, submit, review, dispute, rounds, countdown,
      `?milestone=`), the Payments tab (totals, payouts by role, splits), `/client/payments`,
      `/dev/earnings`, the dashboards and the Start dialog's funding.
    - Components EscrowTimeline, RatingStars, Countdown, PayoutBreakdown, SplitEditor,
      WalletCard / DepositDialog.
    - E2E `startedProject()` deposits and starts with the quote.
    - Vitest: 716 pass. The build test passes alone; in the full parallel run it can hit
      its 20 s limit on this laptop.
  - **Done (item 12):**
    - The stage-2 seed's money history runs through the services (D219). `_system_milestone`
      is gone.
    - Seed assertions: the risk set is unchanged; one AGREED and one DEFAULT_APPLIED split;
      a reward for Arif; `ledger.verify` clean.
    - `scripts/ledger_check.py` reconciles each funded milestone from payouts and entries
      and fails if nothing was paid. `phase10_checks` runs it on the tests' ledger and the
      seed, plus the money tests.
    - The stage-2 seed takes about 63 s on this laptop: Taeen measures the 30 s target.
  - **Done (item 13, code):**
    - Every date on the workspace and money screens is a `[data-volatile]` text stand-in.
      The Gantt axis, whose shape follows the start day, is a fixed `[data-volatile-box]`
      mask.
    - The nine workspace tabs are baseline screens now (`randomContent` off). Five money
      screens are added: workspace payments for the client and the lead, the lead's
      milestones, `/client/payments` and `/dev/earnings`.
    - `e2e/phase10.spec.ts` is the Demo 2 walkthrough: fund, submit, request changes,
      approve with 5 stars, payouts by role, auto-approval by `as_of`, objection → Frozen.
  - **For Taeen's machine** (this laptop's Chromium is too slow, as in Phase 9):
    1. `make visual-update` for `workspace-`, `client-payments` and `dev-earnings`;
       review each image by eye and check it matches twice on fresh data (D197).
    2. `npx playwright test e2e/phase10.spec.ts`, once on Chromium and once each on
       Firefox and WebKit.
    3. Time `make demo-reset STAGE=2` (target under 30 s, D219).
  - **Done (Step 7, tests):**
    - Concurrency: double approve, approve against changes, double fund, deposits at the
      cap, opposite posting orders.
    - A Hypothesis ledger property; the member privacy scan (it found D220: members see
      the pool's funded amount only); `ledger.verify` on 50,000 entries under 2 minutes.
  - **Done (Step 8, 2026-11-30):**
    - `/security-review`: 0 high, 0 medium (`docs/security-reviews/phase-10.md`). Its two low
      notes are fixed: the definer's web branch posts DEPOSIT only; the CSV guard looks past
      leading spaces.
    - Cross-checked against the start prompt's Steps 7 and 8. Added:
      - tests: GETs never write; a money state machine (fuzz); read perf with fixed query counts;
        `alerts`;
      - fixes: the ZAP start URLs; a Semgrep fix (no f-string in `text()`); module tests (0
        missing); the admin Payments marker set to Phase 12.
    - Docs: API, SECURITY, ARCHITECTURE, ALGORITHMS, PAPER_ALIGNMENT (Eq. 20–23, checker
      extended), UI_GUIDE, BACKLOG, TESTING, OWNERSHIP, sprint-08, and the hand-over to Phases 11
      and 12 in `docs/plans/phase-10.md`.
  - **Results here (WSL 2 laptop, 2026-11-30):**
    - gate steps 3–6 (`--only lint,types,static-security,forbidden,migrations`) PASS;
    - backend suite (`not perf and not chaos and not fuzz`, edge excluded) 2,652 passed; its two
      paper-alignment checker tests were updated for Eq. 20–23 and pass;
    - money perf 2 passed; `make fuzz` 978 passed; Vitest 56 files passed; `make zap` PASS
      (High 0, Medium 0, Low 0);
    - `make ledger-report` on the stage-2 seed matches the hand calculation to the paisa.
  - **Open on the gate laptop:** the three items above, `make gate PHASE=10`, and the
    keyboard-only pass in `docs/TESTING.md`.
  - **Open for Sara:** the tester's human check in `docs/security-reviews/phase-10.md`.
  - **Laptop notes (2026-11-29):** WSL 2 with no GPU. Docker Desktop hung at the start of the day
    with under 1 GB free; `wsl --shutdown` and a fresh Docker Desktop fixed it. Run the scripts
    with `uv` on PATH (`~/.local/bin`) and nvm loaded. The tests container can't overwrite
    `docs/design/erd.svg`; regenerate it with `--user $(id -u):$(id -g)`.
  - **After a WSL or Docker Desktop restart** the test stack's database can come back
    empty (no roles): recreate it with `docker compose -p devsync-test -f
    docker-compose.yml -f docker-compose.test.yml up -d --force-recreate --wait
    postgres redis`. If `docker` is missing inside Ubuntu, quit Docker Desktop, run
    `wsl --shutdown` and start Docker Desktop again.
- **Phase 9:** done (gate PASS 2026-11-29 08:08 Asia/Dhaka on Taeen's laptop), merged to `main`, tagged `phase-9`.
- **Last gate result:** Phase 9 PASS, 2026-11-29 08:08 Asia/Dhaka (`runs/gate-p9c-pass.log`): backend 2,423 (94.8%), security 712, contract 866, frontend 649 (80.1%), E2E 103 + edge 25, a11y 45, visual 197 (232 baselines), Lighthouse desktop 100/100/96/100 and mobile 94/100/96/100, GPU 5/5, algorithm budgets met, ZAP 0 high/medium/low, phase checks (workspace RLS, API and engine; Inventory dashboard) and regression guard clean. Fixes needed: D178 (Makefile, SSE stream slots, touch targets, E2E synchronisation, baselines) and D179 (booleans in request bodies).
- **Open for Phase 10 (D178 item 5):** the nine Phase 9 workspace tabs have no pixel baselines (`randomContent`); give their dates stand-ins and add baselines.
- **Verified on Raisa's laptop (WSL 2, 2026-11-24):** backend suite 2,103 passed, 1 failed (`test_admin_limit_is_per_user`, the timing-sensitive test already listed under Known issues; it failed the same way here in Phase 6), coverage 95.25 %; the Phase 8 API/unit/RLS/algorithm/authz tests 59/59 after the last changes; repair perf (10 candidates, 4 members: PSO ≈ 1.4 s, exact 0.05 s, budget 5 s); frontend 568 Vitest; full Chromium `@e2e|@a11y` 128 passed, 1 failed (`phase5 › after the bidding deadline the bid sheet is closed`, a 5 s wait against this laptop's 3–5 s repaint after a reload; it failed the same way in the Phase 6 gate attempt here, untouched); Phase 8 E2E passes (the whole flow, axe and layout on the new screens); visual: 122 existing screenshot tests match, 3 baselines updated (bell badge, team-card order), 12 new reviewed by eye; stage-2 seed builds the repair demo and `repair_check.py` passes (seeded READY with 1 candidate; scripted decline → 2 ranked); `formation_check.py` reproduces the D116 team; OpenAPI 0 problems; fuzz + property 715 passed and 1 real bug found (the admin removal list returned 500 once a request existed; fixed and tested, its 20 fuzz cases pass).
- **Open human tasks:** review the 128 drafted test questions (D34); tester's human check of the Phase 3–8 security reviews; sanity-check D39 (simulated payment-method verification). `make demo-reset STAGE=2` was measured on Sara's laptop on 2026-11-27 before Phase 9 at 23 s (target < 30 s); measure it again with the Inventory project.
- **Sprint notes:** they stopped at `sprint-03.md`; from Phase 9 they resume at `sprint-07.md` (23–29 Nov) without back-filling sprints 4–6.

## Phase table
| Phase | Owner | Status | Gate | Date | Tag |
|---|---|---|---|---|---|
| 0 Foundations | Taeen | done | PASS | 2026-10-17 | phase-0 |
| 1 Accounts & security core | Taeen | done | PASS | 2026-10-17 | phase-1 |
| 2 Design system & landing | Taeen | done | PASS | 2026-10-17 | phase-2 |
| 3 Profiles & skill tests | Taeen | done | PASS | 2026-10-18 | phase-3 |
| 4 Projects & CPM | Salwa (review fixes: Taeen) | done | PASS | 2026-10-20 | phase-4 |
| 5 Marketplace & filtering | Salwa (gate fixes: Taeen) | done | PASS | 2026-10-21 | phase-5 |
| 6 Reputation & simulator | Raisa (gate fixes: Taeen) | done | PASS | 2026-11-22 | phase-6 |
| 7 Team formation | Raisa (gate fixes: Taeen) | done | PASS | 2026-11-23 | phase-7 |
| 8 Invitations, lead, repair | Raisa (gate fix: Taeen) | done | PASS | 2026-11-25 | phase-8 |
| 9 Workspace & monitoring | Sara (gate fixes: Taeen) | done | PASS | 2026-11-29 | phase-9 |
| 10 Escrow & payments | Sara (gate fixes: Taeen) | done | PASS | 2026-12-02 | phase-10 |
| 11 Reviews & reputation updates | Raisa | done | PASS | 2026-12-17 | phase-11 |
| 12 Disputes & admin console | Sara (gate fixes: Taeen) | done | PASS | 2026-12-21 | phase-12 |
| 13 GitHub, coding challenges, email | Salwa (gate fixes: Taeen) | done | PASS | 2026-12-23 | phase-13 |
| 14 Fair work & client trust (added 2026-12-21, D366) | Salwa (gate fixes: Taeen) | done | PASS | 2026-12-24 | phase-14 |
| 15 Performance, scaling, hardening (was 14) | — | not started | — | — | — |
| 16 Experiments, docs, deployment, demo (was 15) | — | not started | — | — | — |

## Gate log (newest first, appended by `make gate`)
| Finished (UTC) | Phase | Result | Tests |
|---|---|---|---|
<!-- gate-log -->
| 2026-12-24T02:41:21+00:00 | phase 14 | PASS | backend 4353 / frontend 1171 tests |
| 2026-12-23T22:18:55+00:00 | phase 14 | FAIL (step 15) | backend 4353 / frontend 1171 tests |
| 2026-12-23T19:12:39+00:00 | phase 14 | FAIL (step 10) | backend 4353 / frontend - tests |
| 2026-12-23T16:24:55+00:00 | phase 13 | PASS | backend 3741 / frontend 1005 tests |
| 2026-12-23T09:47:31+00:00 | phase 13 | FAIL (step 17) | backend 3739 / frontend 1005 tests |
| 2026-12-22T17:59:31+00:00 | phase 13 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-21T12:04:22+00:00 | phase 13 | FAIL (step 18) | backend 3733 / frontend 1005 tests |
| 2026-12-21T06:36:59+00:00 | phase 13 | FAIL (step 13) | backend 3725 / frontend 1005 tests |
| 2026-12-21T04:30:58+00:00 | phase 13 | FAIL (step 9) | backend - / frontend - tests |
| 2026-12-21T03:16:18+00:00 | phase 13 | FAIL (step 11) | backend 3725 / frontend - tests |
| 2026-12-21T01:58:01+00:00 | phase 13 | FAIL (step 11) | backend 3723 / frontend - tests |
| 2026-12-21T00:30:11+00:00 | phase 13 | FAIL (step 9) | backend - / frontend - tests |
| 2026-12-20T21:33:26+00:00 | phase 12 | PASS | backend 3144 / frontend 885 tests |
| 2026-12-19T16:08:34+00:00 | phase 12 | FAIL (step 9) | backend - / frontend - tests |
| 2026-12-19T15:06:54+00:00 | phase 12 | FAIL (step 5) | backend - / frontend - tests |
| 2026-12-18T20:03:35+00:00 | phase 12 | FAIL (step 13) | backend 3144 / frontend 885 tests |
| 2026-12-18T13:52:46+00:00 | phase 12 | FAIL (step 18) | backend 3144 / frontend 885 tests |
| 2026-12-18T10:29:09+00:00 | phase 12 | FAIL (step 13) | backend 3144 / frontend 884 tests |
| 2026-12-18T08:10:17+00:00 | phase 12 | FAIL (step 11) | backend 3143 / frontend - tests |
| 2026-12-18T04:43:36+00:00 | phase 12 | FAIL (step 3) | backend - / frontend - tests |
| 2026-12-17T22:37:21+00:00 | phase 12 | FAIL (step 13) | backend 3143 / frontend 884 tests |
| 2026-12-17T19:44:40+00:00 | phase 12 | FAIL (step 11) | backend 3142 / frontend - tests |
| 2026-12-17T17:50:38+00:00 | phase 12 | FAIL (step 12) | backend 3142 / frontend - tests |
| 2026-12-17T16:02:56+00:00 | phase 12 | FAIL (step 11) | backend 3140 / frontend - tests |
| 2026-12-17T14:28:12+00:00 | phase 12 | FAIL (step 9) | backend - / frontend - tests |
| 2026-12-17T12:56:03+00:00 | phase 12 | FAIL (step 9) | backend - / frontend - tests |
| 2026-12-17T11:18:05+00:00 | phase 11 | PASS | backend 2914 / frontend 778 tests |
| 2026-12-17T07:40:05+00:00 | phase 11 | FAIL (step 15) | backend 2914 / frontend 778 tests |
| 2026-12-17T04:34:53+00:00 | phase 11 | FAIL (step 18) | backend 2914 / frontend 778 tests |
| 2026-12-17T01:02:19+00:00 | phase 11 | FAIL (step 18) | backend 2914 / frontend 778 tests |
| 2026-12-16T21:40:17+00:00 | phase 11 | FAIL (step 13) | backend 2914 / frontend 777 tests |
| 2026-12-16T19:24:50+00:00 | phase 11 | FAIL (step 15) | backend 2914 / frontend 777 tests |
| 2026-12-16T16:25:15+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-16T16:20:54+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-16T16:14:07+00:00 | phase 11 | FAIL (step 10) | backend 2913 / frontend - tests |
| 2026-12-16T14:43:38+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-16T00:09:26+00:00 | phase 11 | FAIL (step 13) | backend 2913 / frontend 777 tests |
| 2026-12-15T19:59:56+00:00 | phase 11 | FAIL (step 13) | backend 2912 / frontend 777 tests |
| 2026-12-15T17:44:20+00:00 | phase 11 | FAIL (step 12) | backend 2912 / frontend - tests |
| 2026-12-15T15:45:51+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-06T18:59:09+00:00 | phase 11 | FAIL (step 10) | backend 2937 / frontend - tests |
| 2026-12-06T17:01:34+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-06T02:06:59+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-02T19:36:18+00:00 | phase 11 | FAIL (step 10) | backend 2937 / frontend - tests |
| 2026-12-02T17:41:40+00:00 | phase 11 | FAIL (step 10) | backend 2937 / frontend - tests |
| 2026-12-02T03:01:06+00:00 | phase 11 | FAIL (step 9) | backend - / frontend - tests |
| 2026-12-02T01:53:44+00:00 | phase 11 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-01T18:23:03+00:00 | phase 10 | PASS | backend 2707 / frontend 757 tests |
| 2026-12-01T15:16:24+00:00 | phase 10 | FAIL (step 7) | backend - / frontend - tests |
| 2026-12-01T00:16:14+00:00 | phase 10 | FAIL (step 13) | backend 2700 / frontend 755 tests |
| 2026-11-30T22:02:34+00:00 | phase 10 | FAIL (step 11) | backend 2694 / frontend - tests |
| 2026-11-30T20:07:03+00:00 | phase 10 | FAIL (step 11) | backend 2694 / frontend - tests |
| 2026-11-30T17:55:33+00:00 | phase 10 | FAIL (step 11) | backend 2686 / frontend - tests |
| 2026-11-30T16:02:07+00:00 | phase 10 | FAIL (step 12) | backend 2686 / frontend - tests |
| 2026-11-30T14:14:08+00:00 | phase 10 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-29T02:08:31+00:00 | phase 9 | PASS | backend 2423 / frontend 649 tests |
| 2026-11-28T23:48:56+00:00 | phase 9 | FAIL (step 11) | backend 2413 / frontend - tests |
| 2026-11-28T22:15:01+00:00 | phase 9 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-24T23:11:54+00:00 | phase 8 | PASS | backend 2105 / frontend 568 tests |
| 2026-11-24T21:28:46+00:00 | phase 8 | FAIL (step 15) | backend 2104 / frontend 568 tests |
| 2026-11-23T15:09:43+00:00 | phase 7 | PASS | backend 2044 / frontend 545 tests |
| 2026-11-23T13:45:54+00:00 | phase 7 | FAIL (step 16) | backend 2044 / frontend 545 tests |
| 2026-11-23T12:19:52+00:00 | phase 7 | FAIL (step 13) | backend 2044 / frontend 545 tests |
| 2026-11-23T11:07:15+00:00 | phase 7 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-23T09:58:24+00:00 | phase 7 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-23T09:54:12+00:00 | phase 7 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-23T06:26:30+00:00 | phase 7 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-23T04:45:46+00:00 | phase 7 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-23T04:02:46+00:00 | phase 7 | FAIL (step 6) | backend - / frontend - tests |
| 2026-11-22T00:15:26+00:00 | phase 6 | PASS | backend 1857 / frontend 527 tests |
| 2026-11-21T22:55:00+00:00 | phase 6 | FAIL (step 13) | backend 1857 / frontend 527 tests |
| 2026-11-21T21:54:13+00:00 | phase 6 | FAIL (step 11) | backend 1850 / frontend - tests |
| 2026-11-21T21:03:52+00:00 | phase 6 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-21T18:50:06+00:00 | phase 6 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-20T14:12:10+00:00 | phase 5 | FAIL (step 11) | backend 1694 / frontend - tests |
| 2026-11-20T13:12:16+00:00 | phase 5 | FAIL (step 11) | backend 1694 / frontend - tests |
| 2026-11-20T08:15:06+00:00 | phase 5 | FAIL (step 13) | backend 1694 / frontend 506 tests |
| 2026-11-20T05:23:55+00:00 | phase 5 | FAIL (step 11) | backend 1661 / frontend - tests |
| 2026-11-19T18:10:28+00:00 | phase 5 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-19T17:47:28+00:00 | phase 5 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-19T17:24:56+00:00 | phase 5 | FAIL (step 11) | backend 1644 / frontend - tests |
| 2026-11-19T16:38:06+00:00 | phase 5 | FAIL (step 13) | backend 1644 / frontend 506 tests |
| 2026-11-19T14:30:59+00:00 | phase 5 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-09T12:55:22+00:00 | phase 5 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-08T18:41:11+00:00 | phase 5 | FAIL (step 15) | backend 1629 / frontend 499 tests |
| 2026-11-08T15:29:20+00:00 | phase 5 | FAIL (step 13) | backend 1629 / frontend 499 tests |
| 2026-11-08T13:24:36+00:00 | phase 5 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-05T15:53:48+00:00 | phase 5 | FAIL (step 13) | backend 1592 / frontend 485 tests |
| 2026-11-05T13:51:03+00:00 | phase 5 | FAIL (step 7) | backend - / frontend - tests |
| 2026-11-05T12:27:21+00:00 | phase 5 | FAIL (step 2) | backend - / frontend - tests |
| 2026-11-03T22:24:56+00:00 | phase 5 | FAIL (step 13) | backend 1592 / frontend 485 tests |
| 2026-11-03T17:05:21+00:00 | phase 5 | FAIL (step 13) | backend 1592 / frontend 485 tests |
| 2026-11-02T21:51:13+00:00 | phase 5 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-02T19:33:15+00:00 | phase 5 | FAIL (step 9) | backend - / frontend - tests |
| 2026-11-02T17:26:31+00:00 | phase 5 | FAIL (step 13) | backend 1592 / frontend 485 tests |
| 2026-10-30T14:18:43+00:00 | phase 5 | FAIL (step 9) | backend - / frontend - tests |
| 2026-10-30T13:40:30+00:00 | phase 5 | FAIL (step 10) | backend 1590 / frontend - tests |
| 2026-10-30T09:50:00+00:00 | phase 5 | FAIL (step 13) | backend 1590 / frontend 484 tests |
| 2026-10-29T21:07:55+00:00 | phase 5 | PASS | backend 1588 / frontend 484 tests |
| 2026-10-29T17:43:17+00:00 | phase 5 | FAIL (step 2) | backend - / frontend - tests |
| 2026-10-29T17:33:42+00:00 | phase 5 | FAIL (step 11) | backend 1577 / frontend - tests |
| 2026-10-29T16:46:35+00:00 | phase 5 | FAIL (step 13) | backend 1577 / frontend 484 tests |
| 2026-10-29T15:18:49+00:00 | phase 5 | FAIL (step 11) | backend 1577 / frontend - tests |
| 2026-10-29T13:44:06+00:00 | phase 5 | FAIL (step 13) | backend 1577 / frontend 484 tests |
| 2026-10-29T04:08:52+00:00 | phase 5 | FAIL (step 13) | backend 1577 / frontend 484 tests |
| 2026-10-28T22:13:37+00:00 | phase 5 | FAIL (step 9) | backend - / frontend 484 tests |
| 2026-10-28T20:00:44+00:00 | phase 5 | FAIL (step 6) | backend - / frontend - tests |
| 2026-10-27T01:21:22+00:00 | phase 5 | PASS | backend 1215 / frontend 458 tests |
| 2026-10-26T16:36:47+00:00 | phase 5 | FAIL (step 11) | backend 1209 / frontend - tests |
| 2026-10-26T14:03:03+00:00 | phase 5 | FAIL (step 11) | backend 1202 / frontend - tests |
| 2026-10-26T12:41:23+00:00 | phase 5 | FAIL (step 7) | backend - / frontend - tests |
| 2026-10-26T12:10:24+00:00 | phase 5 | FAIL (step 6) | backend - / frontend - tests |
| 2026-10-26T11:10:14+00:00 | phase 5 | FAIL (step 5) | backend - / frontend - tests |
| 2026-10-26T08:32:28+00:00 | phase 5 | FAIL (step 5) | backend - / frontend - tests |
| 2026-10-26T07:33:51+00:00 | phase 5 | FAIL (step 3) | backend - / frontend - tests |
| 2026-10-24T05:03:15+00:00 | phase 5 | FAIL (step 7) | backend - / frontend - tests |
| 2026-10-23T19:22:37+00:00 | phase 5 | FAIL (step 13) | backend 865 / frontend 334 tests |
| 2026-10-23T12:15:25+00:00 | phase 5 | PASS | backend 839 / frontend 306 tests |
| 2026-10-23T10:36:53+00:00 | phase 5 | FAIL (step 13) | backend 839 / frontend 306 tests |
| 2026-10-23T08:19:31+00:00 | phase 5 | FAIL (step 5) | backend 839 / frontend 305 tests |
| 2026-10-22T20:01:35+00:00 | phase 5 | PASS | backend 839 / frontend 291 tests |
| 2026-10-22T18:24:59+00:00 | phase 5 | FAIL (step 12) | backend 839 / frontend - tests |
| 2026-10-22T18:06:59+00:00 | phase 5 | PASS | backend 839 / frontend 291 tests |
| 2026-10-22T14:17:43+00:00 | phase 5 | FAIL (step 13) | backend 839 / frontend 291 tests |
| 2026-10-22T12:36:38+00:00 | phase 5 | PASS | backend 839 / frontend 291 tests |
| 2026-10-22T10:47:58+00:00 | phase 5 | FAIL (step 13) | backend 839 / frontend 291 tests |
| 2026-10-22T09:26:09+00:00 | phase 5 | FAIL (step 13) | backend 839 / frontend 291 tests |
| 2026-10-22T05:58:19+00:00 | phase 5 | FAIL (step 13) | backend 785 / frontend 283 tests |
| 2026-10-21T20:00:03+00:00 | phase 5 | PASS | backend 785 / frontend 283 tests |
| 2026-10-21T17:12:45+00:00 | phase 5 | FAIL (step 13) | backend 778 / frontend 283 tests |
| 2026-10-21T14:14:09+00:00 | phase 5 | FAIL (step 13) | backend 775 / frontend 283 tests |
| 2026-10-21T11:35:34+00:00 | phase 5 | FAIL (step 3) | backend 775 / frontend 278 tests |
| 2026-10-19T20:26:29+00:00 | phase 4 | PASS | backend 716 / frontend 269 tests |
| 2026-10-19T20:05:41+00:00 | phase 4 | FAIL (step 3) | backend 716 / frontend 269 tests |
| 2026-10-19T19:17:13+00:00 | phase 4 | PASS | backend 716 / frontend 267 tests |
| 2026-10-19T16:34:19+00:00 | phase 4 | FAIL (step 13) | backend 716 / frontend 267 tests |
| 2026-10-19T15:53:38+00:00 | phase 4 | FAIL (step 13) | backend 716 / frontend 267 tests |
| 2026-10-19T15:20:24+00:00 | phase 4 | FAIL (step 13) | backend 716 / frontend 267 tests |
| 2026-10-19T13:15:27+00:00 | phase 4 | FAIL (step 5) | backend - / frontend - tests |
| 2026-10-19T13:12:14+00:00 | phase 4 | FAIL (step 4) | backend - / frontend - tests |
| 2026-10-19T13:08:46+00:00 | phase 4 | FAIL (step 3) | backend - / frontend - tests |
| 2026-10-19T13:06:36+00:00 | phase 4 | FAIL (step 3) | backend - / frontend - tests |
| 2026-10-19T06:08:02+00:00 | phase 3 | FAIL (step 13) | backend 674 / frontend 244 tests |
| 2026-10-19T05:27:47+00:00 | phase 3 | FAIL (step 12) | backend 674 / frontend - tests |
| 2026-10-19T05:09:26+00:00 | phase 3 | FAIL (step 12) | backend 674 / frontend - tests |
| 2026-10-19T04:44:45+00:00 | phase 3 | FAIL (step 6) | backend - / frontend - tests |
| 2026-10-18T20:25:28+00:00 | phase 3 | FAIL (step 7) | backend - / frontend - tests |
| 2026-10-18T06:26:08+00:00 | phase 3 | PASS | backend 640 / frontend 244 tests |
| 2026-10-18T06:07:55+00:00 | phase 3 | FAIL (step 3) | backend 640 / frontend 244 tests |
| 2026-10-17T16:43:18+00:00 | phase 2 | PASS | backend 445 / frontend 218 tests |
| 2026-10-17T16:20:47+00:00 | phase 2 | FAIL (step 7) | backend 445 / frontend 0 tests |
| 2026-10-17T14:03:25+00:00 | phase 2 | FAIL (step 9) | backend - / frontend - tests |
| 2026-10-17T12:42:39+00:00 | phase 2 | FAIL (step 5) | backend - / frontend 217 tests |
| 2026-10-17T07:17:01+00:00 | phase 1 | PASS | backend 417 / frontend 132 tests |
| 2026-10-17T06:19:59+00:00 | phase 1 | FAIL (step 13) | backend 417 / frontend 130 tests |
| 2026-10-17T06:10:47+00:00 | phase 1 | FAIL (step 5) | backend - / frontend 130 tests |
| 2026-10-17T04:48:38+00:00 | phase 0 | PASS | backend 182 / frontend 52 tests |
| 2026-10-17T04:45:33+00:00 | phase 0 | FAIL (step 9) | backend - / frontend 52 tests |
| 2026-10-17T04:40:20+00:00 | phase 0 | FAIL (step 7) | backend - / frontend 52 tests |
| 2026-10-17T04:28:22+00:00 | phase 0 | FAIL (step 3) | backend - / frontend 52 tests |

## Known issues
- **API workers can restart at the same moment (found by the Phase 13 gate, run p13e, 2026-12-21).** Gate step 13 failed once: `e2e/phase5.spec.ts:64` waited more than 5 s for `/api/v1/me`. Both gunicorn workers reached `max_requests` within 4 s (06:20:43 and 06:20:47 UTC) and drained together; a worker draining waits up to `graceful_timeout` (20 s) for open notification streams (SSE, which end only after `SSE_MAX_SECONDS`), so for a few seconds no worker answered. The same spec then passed 24/24. It is a real production gap as well as a flake. **Fixed 2026-12-21 (Taeen: end the streams on drain):** the Gunicorn worker is now `app.core.gunicorn_worker.DrainingUvicornWorker`, whose server marks the process as draining (`app.core.draining`) when shutdown starts; the notification and job streams check it every loop and end, and the browser reconnects to a live worker after `retry`. Measured with the real `gunicorn.conf.py` (one worker, `max_requests` 3, a stream open): before, the stream held the draining worker 26.5 s and a request arriving meanwhile waited 26.3 s; after, the stream ends cleanly in 0.1 s and the request waits 0.0 s. A replacement worker of the real app boots in about 2 s, so two workers recycling together now leave a gap of about 2 s instead of 20–30 s. `max_requests`, its jitter and `graceful_timeout` (spec §15.3) are unchanged. Also seen, not changed: Gunicorn 26 logs "Control server error: Read-only file system" once at start (its optional control socket can't be created on the read-only root; harmless, present before this fix).
- **`make up` can fail on Raisa's WSL laptop with npm ECONNRESET inside the Docker build (2026-12-01).** Build the images with `docker build --network=host` (backend `--target runtime` and `--target dev`, nginx), then start compose without `--build`.
- This laptop runs Apache on port 80: for `make up`, set `HTTP_PORT=8080` in `.env` or stop Apache.
- `make certs` produced a self-signed certificate; install mkcert before Demo 1 (D3). Still open on 2026-10-27: `make demo-preflight` warns, and browsers will show a certificate warning until `mkcert -install && make certs FORCE=1` (then restart nginx).
- Node 20 is end-of-life and unpatched for CVE-2026-111497 ("Node2Shell", Brotli); not exposed at runtime (no Node in the served images, Nginx builds only the Brotli encoder), but move the laptops and the edge build stage to Node 22 LTS at the start of Phase 6 (D15).
- Tester's human check of `docs/security-reviews/phase-00.md` to `phase-03.md` is pending (Sara).
- The 128 skill-test questions need a human accuracy review (D34).
- The gate's frame-rate step needs a GPU (`/dev/dri`); run the gate on a laptop (D28). Long gate runs are best started with `systemd-run --user` so closing a terminal or chat doesn't kill them.
- The 2021 STI paper is cited without a link (no DOI found); add the IEEE Xplore URL when known.
- Existing dev databases: run `make migrate` (migration 0002); create an admin with `make create-admin`.
- Phase 5 known limitations (D54): TOO_SLOW compares with the whole-project deadline, not the slot's milestones (the paper's simplification); availability must be re-checked when invitations are accepted (Phase 8); bid prices stay visible to the client during bidding (spec), sealed from other developers.
- Docker's build cache can keep an old `apt-get` layer: on 2026-10-26 a cached layer held a `libbrotli1` with a HIGH CVE that Trivy failed. Build images for a demo or a deployment with `--no-cache` (the demo stack was rebuilt that way on 2026-10-27).
- The full gate needs about 3 GB of free memory (7 GB laptop): close Chrome first.
- **Gate laptop power (2026-11-23):** on a weak or loose charger the Dell G15 reports "Not charging" and holds the CPU at ~400 MHz; step 9 then can't finish in 60 minutes. Use the original Dell barrel charger and check `cat /sys/class/power_supply/BAT*/status` before a gate. Start long runs with `systemd-inhibit --what=sleep:idle:handle-lid-switch` so closing the lid doesn't suspend them. Under swap pressure WebKit E2E runs time out, and those failures say nothing about the code.

- **Gate step 16 can't pass on WSL 2 (checked 2026-11-21).** `/dev/dri/renderD128` exists under WSLg, but inside the GPU Playwright image Chromium falls back to `llvmpipe` (software), and the `@perf|@gpu` tests correctly refuse it (5 failed). The real GPU is reached through `/dev/dxg` (Direct3D 12); the image has no Vulkan-on-D3D12 driver. Run the gate on a native Linux laptop (D28), or decide (with Taeen) whether to extend the GPU image for WSL.
- **Load flakes seen on this WSL laptop (2026-11-21), all Phase 1–5 screens, none changed:** `login-totp` responsive (the sign-in CAPTCHA asked to "complete the verification check again"), `app shell light 390` visual (profile page slow to load) and `assessment-required light 768` visual (a 401 while its setup published a project). Each passed 2/2 when re-run alone, matching its baseline. Watch them in the gate.
- **Visual baselines (2026-11-21):** 6 new — `reputation-experienced-{light,dark}-{390,768,1440}.png`, reviewed by eye (labels 12 px at every width after the chart-sizing fix); no existing baseline changed (the full `@visual` run matched all 202).
- **Gate step 17 (DAST, Phase 9) needs the ZAP image, about 3.7 GB.** Pull it before the gate:
  `docker pull zaproxy/zap-stable:2.17.0@sha256:9624669db72f54d86c4b46a7064518bd9bf79d8c61a4c31befa9923489f328af`.
  On Sara's laptop the pull took 55 minutes, and the scan takes about 3–4 minutes (D157, D171,
  D177).
- **`test_admin_limit_is_per_user` is timing-sensitive on slow machines.** It sends 300 admin requests that must all land inside a 60-second window. Alone on this WSL laptop it passes 3/3 but takes 52–54 s; under the full suite it went over and failed. Not a Phase 6 change; not modified. Watch it in the gate on a faster machine; if it fails there too, fix the test's timing at the cause (not by loosening the limit).

## Session log (newest first)
### 2026-12-26 — Sara (with Claude Code), Phase 15 final checks (WSL 2 laptop)
- Found the stale tests image behind the first full run's 13 failures; `test-stack-up` rebuilds
  it (D499). Fixed a 500 for control characters in the admin search text.
- Full backend suite on `6571e7f`: 6,472 passed, 1 test-isolation failure fixed and re-run;
  fuzz 1,869 passed. Two runs were lost to the session ending and to Docker losing WSL; the
  recovery steps are in `docs/TESTING.md`.
### 2026-12-25 — Sara (with Claude Code), Phase 15 items 4–9 (WSL 2 laptop)
- Item 4: clean smoke baseline with Windows apps closed, every scenario PASS; load stack now
  migrates before the app starts (D491).
- Item 5: query audits; one index-free lookup fixed, four N+1 reads batched, query-count tests
  (D492).
- Item 6: caching and ETags (D493, D494); the guard test found four tables a loader read but its
  scope didn't list; the gate's static checks asked for a constant-time compare in the cache lock
  release (done, though the value isn't a secret).
- Items 4–6 pushed (`cf69b09`).
- Item 7: Lighthouse on the signed-in dashboards, two layout shifts fixed, image dimensions
  (D495).
- Item 8: chaos (11 scenarios; three faults found and fixed: cache tracker 500s, Nginx marking
  every replica down on 503s, PgBouncer's 15 s login retry), ZAP as three roles plus the API's
  reads (edge 404 headers fixed, then PASS), fuzz 1,869 passed (D496, D497).
- Item 9: retention keeps shared files (D498), `phase15_checks`, security review (no finding),
  OWASP Top 10 checklist and the documents, nightly k6 smoke in CI.
### 2026-12-24 — Sara (with Claude Code), Phase 15 start (WSL 2 laptop)
- Steps 0–3 of the start prompt: laptop checked, `phase-15` branched from `origin/main`, stacks up,
  the stage-3 demo walked through Nginx as three roles, Step 2's claims verified (Redis or Postgres
  refused → 500 from middleware without a request id; generation keys unsafe under eviction).
- Plan written and approved; item 1 committed.
### 2026-12-24 — Taeen (with Claude Code), Phase 14 gate PASS
- Full gate run p14d passed every step: backend 4,353 tests (94.2 %), security 1,113, API contract
  1,842, frontend 1,171, E2E 140 and edge 27, accessibility 70, visual 311; DAST 0 high, 0 medium,
  1 low. Step 9 took 2867 s of 3600 s, step 18 2296 s.
- Before it, `phase14.spec.ts` passed on Firefox and WebKit (6 of 6). The Demo 2 walkthrough was not
  run on those two browsers.
- Committed the gate outputs, tagged `phase-14`, merged into `main`.

### 2026-12-23 — Taeen (with Claude Code), Phase 14 checks before its gate
- Merged `main` (Phase 13, gate PASS) into `phase-14`; only `PROGRESS.md` conflicted.
- Checked the build against §25: every route, error, setting and job is there. Three faults fixed
  (D448): sanctions that can't be appealed said they could; the open workspace tab could be out of
  view; the payment timeline ignored the plan's order.
- Visual baselines written for the new screens and updated for the ones Phase 14 changed; a sample
  of old and new images was compared by eye.
- Gate run p14b stopped at step 10: `test_threats_come_first_…` expected its own report first in the
  admin queue, but step 9 leaves an open threat report in the same database. The test now reads the
  whole queue and checks that no other report comes before a threat; the app was right.
- Gate run p14c failed at steps 15 and 18. Step 15: 12 visual tests (homepage footer, registration,
  settings, empty project list) still had Phase 13 baselines; updated. Step 18: a job test inserted a
  sanction without the audit entry the app writes; the test now writes it. The rest of step 18 was
  then run on its own and passed, so the check itself is unchanged.
### 2026-12-22/23 — Taeen (with Claude Code), Phase 13 gate PASS
- Full gate run p13l passed every step on kernel 6.8.0-163-generic with Node 22 (step 9 took 2161 s;
  DAST 0 high, 0 medium, 2 low). The real Judge0 contained every attack.
- Earlier runs failed on: event streams that kept a draining API worker alive; role-assessment tests
  that picked a skill without questions; CVE-2026-137940 in Pillow (no fix released, approved
  exception, D51); Nginx's own error pages without security headers; Judge0 on a 6.14 kernel
  without the cgroup v1 memory controller.
- jsdom's parse5 is overridden to 8.1.1, so the frontend tests need Node 22 or newer (D51). ZAP's
  client spider now opens 2 browsers, because 8 used up the laptop's memory.

### 2026-12-22 (evening) — Salwa (with Claude Code), Phase 14 item 9
- Item 9 built: `e2e/phase14.spec.ts`, screens registered, the stage 3 seed and
  `phase14_check.py` (D445, D446), the security review (one lower gap fixed: whoever reported an
  item can't take the case made from it), the documents (D447).
- The pre-push checks found an Unfair review case that couldn't be decided, four untested held
  outcomes and the admin queue overflowing at tablet width; all fixed with tests. Screenshot tests
  are left to the gate laptop; baselines Playwright wrote here for new screens were deleted.
### 2026-12-22 — Salwa (with Claude Code), Phase 14 items 5–8 and pre-push checks
- Items 6 (sanctions), 7 (reports) and 8 (evidence integrity) built; item 5 verified. The full suite
  found two export bugs and a test that left unposted escrows; fixed. Pre-push: `parse5` forced to
  8.1.1 under jsdom 25 (D444), semgrep fixes, module-test names. The laptop slept and restarted
  during runs: set "Sleep after: Never" while testing.
### 2026-12-21 — Salwa (with Claude Code), Phase 14 preparation
- **Done:** Steps 0–3 of the Phase 14 start prompt. `phase-14` holds `phase-13` up to `570f4cc`;
  unit tests 1,953 passed, Vitest 1,005 passed; the dev database is at `0020_integrations`; the
  stage 2 demo data is as the prompt describes. Decisions D396–D410; `docs/sprints/sprint-12.md`.
- **Found:** `make ledger-report` uses the development stack, so while the demo runs it reports the
  dev database and restarts the API with development settings. Run the demo's report with the demo
  compose files until the target is fixed (Phase 14, item 1).
- **Not run:** the full backend suite and the E2E.
- **Next:** the Phase 14 plan in Plan Mode, then Salwa's approval. No code yet.
- **Blockers:** the Phase 14 gate waits for the `phase-13` tag.
### 2026-12-21 — Taeen (with Claude Code), Phase 12 gate PASS
- Full gate run p12r passed every step (step 9 took 3010 s of 3600 s; step 13 117×3 in
  Chromium; DAST 0 high/medium/low). Earlier runs had stopped because of a forced power off,
  the network not being up after boot (semgrep), a Wi-Fi drop during step 9, and a CPU held at
  800 MHz until the charger was replugged; none of them was a code failure.
- Cross-checked Salwa's `origin/phase-13` (7d9fa8c): no weakened tests, thresholds or
  timeouts; open items are D364 and the cgroup v1 boot setting for Judge0.
- Committed the gate outputs, tagged `phase-12`, merged into `main`, pushed.

### 2026-12-19/20 — Salwa (with Claude Code), Phase 13 build (WSL 2 laptop)
- **Done:** the plan (approved 2026-12-19) and all 13 items of D329, each with its tests.
- **Found by the checks:** the recorded GitHub answers failed in the first ten minutes after midnight
  (their times were "minutes ago"; now seconds); the Task card's text touched its edge; the console
  overflowed at 1366×768; two imports crossed layers.
- **Checks:** `--only lint,types,static-security` and `--only forbidden` PASS; `npm audit` 0; production
  build passes; Vitest 1,005 pass; the full backend suite ran once (5,113 pass in 92 minutes beside
  other work; 8 failures and 11 errors, all caused by test setup, fixed and rerun in their own files);
  Phase 12 and 13 journeys, axe, the viewport matrix and the CSP checks on Chromium pass;
  `make demo-reset STAGE=2` takes 44 s here (Phase 12 noted 54 s). ZAP: High 0, Medium 0.
- **Next:** Taeen's list under "Current state".

### 2026-12-06 — Sara (with Claude Code), Phase 12 items 5–11 (WSL 2 laptop)
- **Items 5–10 built and committed**, each with:
  - API tests and authz matrix rows;
  - OpenAPI examples and regenerated types;
  - Vitest;
  - the admin E2E layout and axe test (sixteen screens, passing).
- **Item 11:**
  - `phase12_checks`;
  - the security review (0 high);
  - API docs, BACKLOG, and the hand-over to Phase 13.
- **Fixes along the way:**
  - three DetachedInstanceErrors (a value was read after its session closed);
  - E3 stored `-Infinity` (infeasible baseline teams are now counted separately);
  - `test_dispute_workflow` polluting the shared test DB;
  - 768 px table overflow and touch targets that the layout check found.
- **Decisions D302–D306.**
- **Open items:**
  - **Admin page reload.** A full page load of an admin page right after a decision can stay on
    "Loading" in headless Chromium here.
  - **The 5 s test budget.** Some API tests come close to it on this shared, large test DB
    (thousands of admins). Raising a flag skips the admin notices in tests for that reason.

### 2026-12-05 — Sara (with Claude Code), Phase 12 demo-path E2E (WSL 2 laptop)
- Phase 12 and Demo 2 E2E green on Chromium (each twice): the disputes list refresh after an
  objection (app bug), the migration's SPLIT backfill shape (crashed the admin's Split tab),
  this run's case opened by id, the review-window test route one milestone per call (D301).
- Gate `--only lint,types,static-security` PASS (generated API types run through Prettier as
  Phase 11 did; the 0019 guard and downgrade count use `exec_driver_sql`; two files ruff-formatted).
  Vitest 797/797; `npm audit` 0.
- Item 5: `admin_flags.py` lint and types clean.

### 2026-12-04 — Sara (with Claude Code), Phase 12 start and build (WSL 2 laptop)
- Steps 0–3 checked: WSL 2 (no usable GPU, gate step 16 on Taeen's laptop), Docker 29.1, Node 22,
  Python 3.12; `phase-12` from `origin/phase-11` (`608f187`); unit 1,474 and Vitest 775 green on
  a clean start; `npm audit` 0; the stage-2 seed passed (no dispute yet); `demo-reset STAGE=2`
  75 s here with the migrate step (about half the gate laptop's speed).
- D265–D288 recorded from the prompt; own decisions D289–D300.
- Real faults found and fixed: dispute payments were never counted in project totals (the join
  went through a milestone id); Phase 10's `finish_if_all_paid` would have left a refunded
  milestone's project in progress forever; two OpenAPI schemas shared a name and the generated
  types resolved to nothing.
- Built D287 items 0–4 (see "Current state"); committed after each piece.
### 2026-12-01/02 — Raisa (with Claude Code), Phase 11 build (WSL 2 laptop)
- Plan approved; D242 items 1–12 built and committed in order; Step 8's security review and docs;
  decisions D244–D263.
- Real bugs found by tests and fixed:
  - the client-analytics route read detached rows (500);
  - an integrity scan notified every admin per finding and hung (one notice per run, D262);
  - the migration's downgrade failed once a reputation log had re-runs;
  - a contest that told every admin inside the request timed out with many admins (a job, D263).
- Images are built with `docker build --network=host` (npm ECONNRESET inside the compose build
  on this laptop); rebuild `devsync/backend-dev:local` before the gate's static steps, since the
  tests container has the code baked in.
- E2E, visual baselines, the `demo-reset` timing and the gate are left for Taeen's laptop.

### 2026-11-30 to 2026-12-02 — Taeen (with Claude Code), Phase 10 gate on the native Linux laptop
- E2E on three browsers and 84 new baselines finished here; then the gate, attempts p10a–p10m,
  each failure fixed at its cause and recorded in D222:
  - coverage: `ledger_verify` to 100 % (item 8), frontend to 82.65 % with real tests (item 9);
  - contract: text refused over its `max_length` as sent (10), a multipart file part fuzzed to
    another type (11), date filters at the calendar's edge clamped by `utc_bound()` (12);
  - E2E: the Phase 8 flow funds the wallet and confirms "Start and pay" (13);
  - visual: the check-ins screen made weekday-independent, plus `expected_count` and "Nobody is
    due yet" instead of a false "Everyone has checked in" (14);
  - phase checks: `ledger_check` counts members' dispute shares as payments (16);
  - dependency audit: advisories published 2026-12-01 (`react-router`, `vite`,
    `typescript-eslint`, `cross-spawn`, `fast-uri`), deprecated Zod and Motion options (17).
- Phase 11 started early on `origin/phase-10` by decision (item 15); its gate waits for this one.
- The laptop throttled to ~500 MHz on its charger (battery "Not charging"); timing checks fail
  then. Gate only at full speed: check `scaling_cur_freq` and "Charging" first.
- PASS on `48e414a` (`runs/gate-p10m.log`). Merged to `main`, tagged `phase-10`, pushed.

### 2026-11-29/30 — Sara (with Claude Code), Phase 10 build (WSL 2 laptop)
- Plan approved; D198 items 1–13 built and committed in order, then Step 7's tests and Step 8's
  security review and docs; decisions D200–D221 recorded (own decisions from D200).
- Real bugs found by tests and fixed:
  - **D220:** members could work out a teammate's reward from the bonus pool totals.
  - **D221:** a lock cycle between two money writes returned a 500.
  - A deposit dialog ignored a late shortfall; the start reused an Idempotency-Key for another
    amount.
  - An admin-notice loop timed out with many admins (moved to a job, D214).
  - The definer's web branch allowed fundings no route used.
- Docker Desktop lost its WSL integration twice; the recovery is in Current state.
- E2E, visual baselines and the `demo-reset` timing are left for the gate laptop, as in Phase 9.
### 2026-11-29 — Taeen (with Claude Code), Phase 9 gate on the native Linux laptop
- E2E and visual baselines finished here (D178): Makefile `load` directive, SSE stream slots that leaked on cancellation (shielded cleanup, `SseResponse`), 44 px touch targets, the Phase 9 E2E synchronised on the app's own signals, 21 baselines re-created and reviewed.
- Gate attempts: step 7 (Wi-Fi drop, then a Debian `libzstd1` CVE fixed by rebuilding the images without cache), step 11 (`{"email": 0}` accepted as false; fixed in `wrong_json_type`, D179), then PASS (`runs/gate-p9c-pass.log`).
- Merged to `main`, tagged `phase-9`, pushed.
### 2026-11-28/29 — Sara (with Claude Code), Phase 9 finishing (WSL 2 laptop)
- Items 8–12 built and committed: project files, discussion, live notifications and
  preferences, My projects with the pulse and virtual lists, DAST with ZAP. Then the docs, the
  security review, sprint notes 07–08 and the Phase 9 E2E.
- Pre-push gate subset (steps 3, 4, 5, 6, 8) and `--only dast` PASS; fixes are listed under
  Current state (D175–D177 recorded).
- Full backend suite and Vitest: see Current state. Two real bugs found and fixed: a stale
  `today` field in the monitoring snapshot and the notifications route list.
- The E2E and the visual baselines can't run on this laptop (Chromium is too slow in the WSL
  container); handed to the gate machine.
### 2026-11-27 — Sara (with Claude Code), Phase 9 start and build (WSL 2 laptop)
- **Setup:**
  - Laptop set up: Ubuntu 26.04 on WSL 2, Docker 29.6, Node 22, uv, make, jq and mkcert; there is
    no `/dev/dri`, so gate step 16 runs on Taeen's laptop.
  - `main` at `f7fedc1`.
  - Unit tests 1,003 passed; Vitest 563 + 5 skipped.
  - Stage 2 verified by hand, including starting the Clinic team through the API.
  - `demo-reset STAGE=2` takes 23 s.
- **Plan and decisions:** written and approved; D141–D159 (the brief's decisions), D160–D161 from
  the study, D162–D172 from planning, D173–D174 during the build.
- **Item 1:**
  - Migration 0016 with RLS, `record_activity()` and the guard triggers, plus settings v6.
  - 15 RLS tests; migrating up, down and up again is clean; `check_rls` reports 0 unprotected
    tables.
- **Items 2–7, built:**
  - tasks and the Kanban board (one-step moves, fractional positions, dependencies, evidence);
  - weekly check-ins and the Monday reminders job;
  - comments with mentions and the safe linkifier;
  - all 22 evidence event schemas, plus the Phase 8 hooks (`member.left`, `member.replaced`,
    unassigning a departing member's tasks);
  - `member_inactive_days` with its real body (D150);
  - the pure risk engine, `monitoring.evaluate` (sweep, debounced flush, CRITICAL notices) and the
    cached role-shaped dashboard;
  - the forecast on the plan, which members can now read;
  - the Overview, Tasks, Timeline, Milestones, Check-ins and Risks tabs, and the plan page's
    baseline-vs-forecast view;
  - the Inventory dashboard seed (`DAY`, D170, D174), `monitoring_check.py` and `phase9_checks`.
- **Tests on this laptop:**
  - the backend set for items 2–6 plus the Phase 8 team suite: 665 passed and 6 failed, all six
    in my new tests or reads; all fixed, and the comments, monitoring, sessions and HTTP-hardening
    files pass (92 + 19);
  - one of the six was a bug in the test helper, not the app: `Api.request` called
    `headers.setdefault("X-CSRF-Token", self.csrf_token())`, which fetches a new cookie even
    when the caller sends its own token, so the two never matched. It now fetches only when no
    token was given;
  - full backend suite in the test stack: 3,139 passed, 2 failed. The `comment` scope was still
    listed as pending in `test_rate_limits.py` (moved to tested). The other was a schemathesis
    10 s read timeout on `POST /me/certificates`, which schemathesis itself couldn't reproduce;
    both pass on a re-run;
  - frontend: lint and typecheck clean, Vitest 48 files passed and 1 skipped;
  - `demo-reset` + `seed_demo.py --stage 2` in the test stack: Inventory day 12 forecasts 25
    (+2), CRITICAL_PATH_DELAY CRITICAL, DEADLINE_IMPACT, INACTIVE_MEMBER and SLACK_EATEN MEDIUM,
    health At risk; `monitoring_check.py` passes and is idempotent; `formation_check.py`
    unchanged (16.18 %).
- **Item 8 (project files, 2026-11-28):**
  - upload, list and soft delete;
  - §14.9 types only (Markdown keeps `.md`, served as plain text);
  - 20 uploads an hour and a reserved daily byte budget (D175), failing closed when Redis is
    down;
  - evidence links shown in the list; the orphan cleanup keeps deleted project files;
  - the Files tab, and file or screenshot evidence in the task drawer.
  - Fixed on the way:
    - the upload path was missing from `UPLOAD_PATHS`, so it got 415 (Nginx already had it);
    - a lead couldn't soft-delete a member's file under RLS. PostgreSQL checks the updated
      row against the SELECT policies, so `project_file_select` in 0016 now lets the lead see
      deleted rows of the project (D175). The test stack's database got the same policy by
      hand; the gate migrates a fresh one.
  - Tests:
    - backend: 110 passed (project files, RLS workspace, authz matrix, profile files, jobs);
    - unit and rate limits: 943 passed;
    - frontend workspace: 96 passed;
    - OpenAPI check: 0 problems.
- **Item 9 (discussion, 2026-11-28):**
  - threads with a first post, ordered by latest activity; posts with mentions, replies,
    15-minute edits (revisions kept) and soft delete;
  - `comment.posted` / `comment.replied` recorded with `DISCUSSION_POST`;
  - shares the 60/hour `comment` limit;
  - admins: 403 on the project's thread list, and 404 on a thread id (RLS hides thread rows
    from them);
  - the Discussion tab (list and thread, `?thread=` from notifications, 15-second polling)
    reuses `Comments`, which gained optional labels.
  - Tests: backend 24 passed (and 117 with the rate-limit and event-schema suites); frontend
    173 passed; OpenAPI check: 0 problems.
- **Item 10 (notifications, 2026-11-28):**
  - the catalogue (`core/notification_types.py`): 32 types in 13 §12 categories; anything
    outside it is refused;
  - `notify` is now async and honours the in-app switch;
  - `outbox.enqueue` honours the email switch for every non-account template (the six account
    templates are always sent);
  - new emails: `mentioned` (opt-in), `checkin_reminder`, `risk_critical`;
  - the new-bids job now goes through `notify`;
  - new notifications are published to Redis after commit (dropped on rollback);
  - `GET /notifications/stream` (SSE, D107 rules, shared 3-stream limit, `Last-Event-ID`
    replay) with its own Nginx location;
  - preferences GET/PUT, audited;
  - frontend: `useNotificationStream` in the app shell, with backoff when the browser gives up
    and the 60 s refresh kept as the fallback; the notification switches on Settings; a link
    from Notifications. Decisions: D176.
  - Tests: backend 125 passed (catalogue, live and preference tests plus every suite that sends
    notifications) and 47 with the edge tests; frontend 27 passed; OpenAPI check: 0 problems.
- **Item 11 (Evidence tab, My projects, dashboards, 2026-11-28):**
  - `GET /me/projects` (developers; active/completed; progress, next deadline, health and
    risk from the member-shaped dashboard, never money);
  - `/dev/projects` page (nav marker dropped);
  - the developer home's "Your projects";
  - progress, days late and risk on the client's dashboard and project list;
  - the client's "Recent activity" includes team events;
  - the Evidence tab (per-member facts and the full activity feed);
  - `@tanstack/react-virtual` 3.14.26 installed exactly (npm 10). `VirtualList` virtualizes past
    50 items: the activity feed, notifications and the check-ins feed.
  - Tests: backend 14 passed (My projects, monitoring); frontend 268 passed; no Phase 9
    placeholders left.
- **Item 12 (DAST, 2026-11-28):**
  - `make zap` and gate step 17: `backend/scripts/zap_scan.py` runs a ZAP Automation Framework
    plan, signed in through `zap_session.py`, passive rules only, against
    `https://localhost:8443`;
  - High or Medium fails; `infra/zap/ignore.json` (empty) accepts an alert only with a
    DECISIONS entry. D177.
  - Result: `--only dast` PASS (High 0, Medium 0, Low 0, Informational 2: "modern web
    application" and the cache-control review), in about 3 minutes.
  - A run with a bogus session fails as intended ("wasn't signed in").
  - ZAP echoes its plan, so the session cookie is redacted from its output and the reports. The
    reports were checked to hold no cookie value, and the earlier runs' output was redacted too.
  - D158's remaining lists now virtualize past 50: project files and discussion posts (and
    comments, through `Comments`).
  - Tests: 32 unit tests (scan rules and module checks); workspace and component Vitest 78 of
    79. The one failure, `WorkspaceTeamPage` "lists members without prices", is a timing flake
    on this laptop: alone it failed once and passed once, on a page none of this touches.
- **Laptop notes:**
  - BuildKit crashes ("frontend grpc server closed") when `tests` and `api` are built in one
    `compose build`, or alongside other load; building them one at a time works every time.
  - The ZAP image took 55 minutes to pull here.
  - Long suites need the dev stack stopped (memory).

### 2026-11-25 — Taeen (with Claude Code), Phase 8 gate on the native Linux laptop
- Ran `make gate PHASE=8` on Raisa's `phase-8` (`495cc4b`); two full runs. The first failed step 15: the 12 new `client-team-repair` and `workspace-team` baselines showed the same content in another order. Members created together tie on `created_at` and fell back to random ids; open slots were listed by random id; the recommended lead followed the acceptance order and changed too. Fix (D140): the team view sorts members by role, then name, and the blockers by role; a test pins it; the 12 baselines were re-created and matched twice on fresh data. Second run PASS (`runs/gate-p8b.log`).
### 2026-11-23 to 2026-11-24 — Raisa (with Claude Code), Phase 8 build
- Plan approved (`docs/plans/phase-08.md`); decisions D118–D136 from the start prompt, D137–D139 resolving open points (one bid per developer on a reopened place; repair impact arithmetic; the stage-2 golden file moved to `scripts/seed_data/` so `make demo-up STAGE=2` works in the production image).
- Migration 0015: lead-change requests, repair proposals (immutable inputs, never deleted), removal requests, `lead_declined_at`, reopened places; `is_team_member()` counts only current members (D130); SYSTEM-only writes, and SYSTEM may now update milestones, slots and baselines (start silently activated nothing before).
- Pure `lead.py` (§1.6 rule 1, tie-breaks, reason) and `repair.py` (locked members, top three, newcomer minimum, no-candidate reasons, CPM impact with a hand-computed test and a worked example in ALGORITHMS.md).
- Services, job and routes: invitations sent on confirm and by `lifecycle.expire`, accept with the free-hours re-check, decline, expiry; lead choose/decline/change and requests; start (D118, D119); leave; removal requests (409 until Phase 9); cancel of a pending team; repair, choose replacement, reopen place, raise budget; notifications read API; emails. Asserts replaced by explicit fail-closed checks after the forbidden-pattern scan.
- Frontend: client Team screen (#25), Teams list, dashboard invitation banners with a countdown, workspace shell with the Team tab (#33), notifications page (#18) and bell count, open places on cards and the bid sheet, next-action links; the workspace tab bar was widening phones (sr-only notes outside the scroller) and the muted tabs failed AA, both fixed.
- Stage-2 seed: "Clinic appointment booking" TEAM_PENDING with one decline and a READY repair, built through the real services; `repair_check.py` and `phase8_checks` in the gate; repair perf test; Phase 8 E2E; new stateful screens in axe, the viewport matrix and visual baselines.

### 2026-11-23 — Taeen (with Claude Code), Phase 7 gate on the native Linux laptop
- Ran `make gate PHASE=7` on Raisa's `phase-7` (`c37fb9e`); nine full runs. Fixes (D117, none in the formation logic, nothing relaxed): `# forbidden-ok` on the `one_active_lead_per_team` predicate; 46 unit tests for `app/core/task_queue.py` and `app/services/formation_runner.py`; Nginx image rebuilt `--no-cache --pull` (krb5 CVEs); `test_concurrent_writers_keep_one_unbroken_chain` opens its 30 connections five at a time and releases the writers at a barrier (asyncpg's Python SCRAM made 30 simultaneous connects exceed the 3 s connect timeout); `check_paper_alignment` test fixture extended to Eq. 13–19 and a missing formation module reported, not raised; E2E auth helpers wait out Nginx's `auth` zone (HTML 429 only) and `csrfHeaders` fails clearly; the GPU homepage test expects the real cost-of-fairness chip (D113).
- Not code: one run stopped at step 7 on a network drop; one was paused two hours by a closed lid (runs now also block `handle-lid-switch`); two timed out at step 9 because the laptop was on a charger that didn't deliver enough power (battery "Not charging", CPU held at 400 MHz) — fixed by the original Dell charger and a reboot.
- Run 9: **PHASE 7 GATE: PASS**. Committed, merged to `main`, tagged `phase-7`.

### 2026-11-22 to 2026-11-23 — Raisa (with Claude Code), Phase 7 build
- Carried over the audit-chain fix (0013, D103) and the per-screen CSP/axe checks (D104).
- Pure algorithms: fitness Eq. 17–19, binary PSO (Algorithm 2) with repair, exact solver, fairness dial, explanations (risks, comparison, why this team, why not selected with a property-tested price counterfactual), greedy baseline, `run_formation`; presets D115; E1 script.
- Migration 0014 (runs with immutable inputs, explanations sealed to the bidder, teams, members, unsent invitations; SYSTEM-only writes). Generic jobs API + SSE with an unbuffered Nginx location (D107). Formation service, runner, jobs and endpoints (D106, D108–D110), admin verify with step-up.
- Frontend: team formation screen (presets, priority sliders, standards, fairness dial, live swarm and convergence, team cards, why this team, comparison, runs, confirm), "why it wasn't selected" card; slider thumbs and breadcrumb links got 44 px touch targets.
- Stage-2 seed leaves the ordering project FORMING (D116); `formation_check.py` gate check + homepage fairness figures from the real run (D113).
- Bugs found and fixed while testing: evaluation must run in a SYSTEM session (D50); a sync Redis dependency shared one client across event loops (`loop_redis`); a non-selected bidder couldn't read their explanation (joined to a team RLS hides); touch targets; contribution bars were rose for every cost.
### 2026-11-22 — Taeen (with Claude Code), Phase 6 gate on a native Linux laptop
- Ran `make gate PHASE=6` on Raisa's `phase-6` (`45247ca`). Runs 1–2 stopped at step 9: two rate-limit tests failed under memory pressure, then the step hit its 60-minute limit (the cut-off run finished on its own: 1,850 passed, 0 failed). No test or limit was changed; later runs took 19 minutes.
- Run 3 failed step 11: schemathesis sent `budget_min=370372298551098867712` to `GET /projects/search`, which overflowed BIGINT and returned a 500 (Phase 5 code). Fixed with `le=10_000_000_000` on `budget_min`/`budget_max` (D102), tests in `tests/security/test_bids.py`, `docs/api/openapi.json` regenerated. The same run flagged `POST /me/external-reviews` for accepting a multipart "wrong type" (a number sent as text, an array sent as a file part, which are indistinguishable from valid input on the wire); it passed alone and in the next two full runs, so it was left as is.
- Run 4 failed step 13: `e2e/shell.spec.ts` still expected the Phase 2 placeholder "Reputation arrives in Phase 6". It now checks the real page (the exact "Your reputation" heading and the newcomer line), as `phase6.spec.ts` does.
- Run 5: **PHASE 6 GATE: PASS**. Committed, merged to `main`, tagged `phase-6`, pushed.

### 2026-11-21 — Raisa (with Claude Code), hand-off and Phase 6 build
- Set up the laptop (WSL 2, Ubuntu 24.04, Docker 29, Node 22, Python 3.12, uv); stack, migrations, fast tests and the demo stack (`ready (9/9)`, 10 eligible) all fine. Browser checks skipped at Raisa's request; Raisa ran `make create-admin` herself.
- Phase 6 plan approved. Built: P6-0 Node 22 (D83); Eq. 1–12 as pure functions with the change cap, newcomer values, trust formula, plain-language explanations; market simulator with personas (numpy 2.5.4); migration 0012 (history, per-skill competency, append-only log; `is_system()` writes); engine service and `reputation.recalculate_all` job; stage-2 seed with a golden fixture (10 eligible kept); `GET /developers/{id}/reputation`, `GET /me/reputation/history`; the Reputation page (ReputationPanel, radar and trend charts, "Why did this change?", newcomer card); paper-alignment check and `phase6_checks`; docs and D84–D101.
- Found and fixed: Γ⁰ ignored verified certificates (D94); the 0006 snapshot write policy accepted SYSTEM from any role (D99).
- E5 measured: Spearman 0.797 (P vs latent quality), 0.759 (C vs latent breadth + communication) (D96).
- Next: visual baselines, the gate on a native Linux machine, then Phase 7. Blockers: a gate machine with a GPU; push access.

### 2026-11-19 to 2026-11-21 — Taeen (with Claude Code), gate work after Demo 1
- Gate re-runs found and fixed: two dependency CVEs (dnspython 2.9.2, opentelemetry-api 1.45.2, D79); a flaky Firefox sign-out test (D80); a NUL character in text giving a 500 (D81); the API coercing `false`/`0` into numbers and dates (D82). Each came from a real gate failure and each fix has tests. A laptop suspend and a reboot also killed two runs (the gate now runs under a sleep inhibitor).
- Pushed with this entry: the quick sign-in tab (D78), the fixes above and the plain-wording pass on `phase_gate.py`.
- Open: `role-assessment.spec.ts:181` still times out in Firefox in some full runs (second tab to the assessment page; passes alone), so a clean full gate has not been shown on this code. Phase 6 was started without it, by Taeen's decision.

### 2026-11-09 — Taeen (with Claude Code), quick sign-in tab (D78)
- `/sandbox/sms?tab=signin`: one click signs in as a seeded demo client or developer (not admins), only where the sandbox is on (D76 switch). 15 API tests + 7 page tests; backend unit+api 1220 passed, frontend 506 passed; checked on the real demo stack. Demo stack now seeded with `DEMO_PASSWORD='DevSyncDemo#2026'` (one password for every account).

### 2026-11-08 — Taeen (with Claude Code), demo readiness for Demo 1
- Built the developer SMS inbox (`/sandbox/sms`, D76) and a fuller demo seed (D77: second client Farzana and five more open projects; no completed projects, those are stage 2).
- Gate/demo-check runs: steps 1–12 pass (1629 backend, 544 security, 521 contract, 499 frontend tests; scanners clean after rebuilding images without cache); step 13 failed on one Firefox timing test under memory pressure; the demo walkthrough passed 11 of 12 (one 502 on the seed call). Fix: the second tab waits for `domcontentloaded`. Gate re-run started 21:50.
- Wrote four role sheets for the presentation in `~/Downloads/DAA1/devsync-demo-prep/` (not in the repo).
- Open: green gate on this branch, push (token), human checks (D34 question review, tester check of the role-assessment security review), bind demo ports to 127.0.0.1 (D76 note).

### 2026-10-24 to 2026-10-27 — Taeen (with Claude Code), Demo 1 completion on `wizard-drafts`
- Closed the gaps from a review of Phases 0–5 against the spec and from two logic audits (D55–D70):
  - drafts in the create-project wizard reopen where the client left off;
  - reputation summary on profiles;
  - project details with the plan and a mini Gantt, plus role and hours filters;
  - fee, bonus pool and budget shares in the planning screens;
  - bid verdicts recorded when bidding closes;
  - reasons in plain language for developers, the full trace for clients;
  - optimistic concurrency and paging;
  - new-bid notices and the daily digest;
  - CAPTCHA difficulty read from settings;
  - request-body errors, job runs, review edits and nav prefetch;
  - hardening (D62);
  - the Demo 1 stack, texts and walkthrough tooling (D61).
- Tests went from 839 to 1215 on the backend and 306 to 458 on the frontend; visual baselines from 130 to 184. The regression baseline was raised to match.
- Root causes found on the way to a clean gate, each fixed with tests:
  - Redis clients were cached by `id(loop)`. A reused id handed a new event loop a dead loop's client, which hung the backend tests. The cache is now keyed by the loop itself.
  - Argon2 hashing ran on the event loop, causing gunicorn WORKER TIMEOUTs and 502s under WebKit E2E. It now runs on a bounded thread pool.
  - Two migrations were both numbered 0009; the later one is now 0010.
  - The `libbrotli1` CVE came from a stale build-cache layer, fixed by a `--no-cache` rebuild.
  - A multipart 400 response was undocumented in OpenAPI.
  - Visual baselines depended on volatile text, now replaced by stand-ins or masked.
- The gate now keeps a failed command's whole output in `runs/gates/failed-<stamp>.log`.
- The security review addendum (`docs/security-reviews/phase-05.md`) has no high findings.
- `make demo-check DEMO=1` passed:
  - gate: every step PASS except DAST, which is N/A until Phase 9;
  - walkthrough 12/12;
  - no API worker timeouts or kills.
- Demo stack rebuilt with `--no-cache` (Trivy: 0 HIGH/CRITICAL on both images) and started with `make demo-up STAGE=1`. `make demo-preflight` reported everything OK except one warning: the certificate is self-signed because mkcert is not installed (see Known issues).
  - OK: 2 API replicas, HTTPS edge, API docs off, Mailpit, seed loaded, demo client signs in.
- Not merged or pushed: waiting for Taeen's approval.

### 2026-10-23 — Taeen (with Claude Code), Gantt polish
- Pushed `main`, `phase-5`, `phase-5-followups` and the `phase-5` tag after the Demo 1 readiness check passed.
- Gantt (`components/Gantt.tsx`): date axis (months over days, week starts when zoomed out; days from start without a start date), finish-to-start arrows, legend, Days/Weeks zoom (weeks for long plans and phones), today line for IN_PROGRESS/ON_HOLD/REVIEW_WINDOW, names in an HTML column wrapped to two lines, a live details line on hover/focus/tap. Dependency graph names wrap to two lines; nodes are focus stops (axe `scrollable-region-focusable` once the graph scrolls). 15 new unit tests; 6 plan-page visual baselines regenerated.
- The gate's secret scanners caught a GitHub token file in the working tree (`ptoken.txt`, untracked); moved out of the repo. One gate run lost step 13 to memory pressure (Chrome open); the isolated test passed 6/6 and the rerun passed.
- Seen but not changed: WebKit/mobile axe colour-contrast checks occasionally fire mid fade-in on the developer home and homepage glow (not part of the gate, which runs axe on Chromium).

### 2026-10-22 — Taeen (with Claude Code), Phase 5 merged; follow-ups
- Merged `phase-5` into `main` (fast-forward) and tagged `phase-5`; `make demo-check DEMO=1` exposed that the seeded demo accounts (`@devsync.local`) could not sign in and that the walkthrough expected screens it never reached.
- Built every item of the external Phase 5 review on `phase-5-followups` (D54, security review findings 6–8) with property, API, job, perf, unit and cross-browser E2E tests and visual baselines for the bidding screens.
- `make demo-check DEMO=1` passed on the branch (gate PASS + walkthrough 12/12) once the laptop had free memory (an earlier run lost step 12 to swap exhaustion with Chrome open); merged into `main` (fast-forward), `phase-5` tag moved to the merge.
- Found and fixed on the way: the bundled breached-password list was never committed (`data/` ignore rule); the client view read ORM rows after its SYSTEM session closed (500); the shared dialog close button shrank on phones; `demo-check` left the test stack unseeded when the gate stopped early.

### 2026-10-21 — Taeen (with Claude Code), Phase 5 review and gate
- Reviewed Salwa's Phase 5 and ran the gate until `PHASE 5 GATE: PASS` (run 9 of the day; runs 4–6 were cut short by a battery that would not charge).
- Real defects fixed: vulnerable Pillow/certifi (D51); `/projects/{id}` shadowing search routes, query bounds, float-free ordering (D52); WebKit could send an empty CSRF header after `GET /auth/csrf` (token now echoed in a header); sign-up's automatic sign-in now solves the CAPTCHA when asked; NUL/control characters in search → 500 (now cleaned, skill filters capped at 20); sign-out does a full page load; hero headline accessible name; 44 px touch targets (D53, security review findings 3–5).
- E2E robustness: viewport-aware helpers, smooth scrolling off in tests, homepage link tests on reduced motion (software WebGL in the container), gitleaks skips Playwright output.
- Not merged or tagged; follow-ups recorded under Known issues.

### 2026-10-20 — Salwa (with Claude Code), Phase 5 build
- **Done:** approved `docs/plans/phase-05.md`; built Phase 5 end to end on `phase-5`. Backend —
  migration 0006 (bids/reservations/reputation_snapshots + project search, sealed-bid RLS, SYSTEM
  eligibility policies D50); pure `filtering.py` (Algorithm 1 + newcomer rule + relaxation +
  shortlist), `reputation.py` (newcomer_snapshot), `availability.py`; `reputation_read`; marketplace
  + bids services and 12 routes; authz matrix; bidding-deadline job; stage-1 seed + `phase5_checks`.
  Frontend — Find Projects, bid sheet with live eligibility, My Bids, client Bids + too-few banner.
- **Tests:** 35 algorithm (99%), ~60 backend in the stack (bids API, RLS bids/projects, authz
  matrix, jobs, seed self-assertion), 278 frontend (≥70% all metrics). Decisions D44–D50; security
  review phase-05 (0 unresolved high).
- **Next:** `phase5.spec.ts` + Demo-1 tooling + visual baselines, then the full gate.

### 2026-10-20 — Salwa (with Claude Code), Phase 4 merge
- **Done:** reviewed Taeen's Phase 4 fixes (DECISIONS D43) and agreed with all of them — several
  fixed real defects in the original frontend (the `"preview"` placeholder id, GET hooks on
  endpoints that don't exist, missing payment-verify UI, plan-graph edges). Re-verified on this
  laptop: `tsc -b`, eslint, prettier, vitest (269), backend `pytest -m "unit or api"` (347;
  stack-only tests skipped here, green on Taeen's gate), DB at `0005`. Skipped the full-stack
  `phase4.spec.ts` locally (2.6 GB free → D28 flake risk; already PASS on Taeen's gate).
- **Merged** `phase-4` into `main` (ff-only) and **tagged `phase-4`** at `5b4edc5`.
- **Next:** Phase 5 in Plan Mode.

### 2026-10-20 — Taeen (with Claude Code), Phase 4 review
- **Done:** pulled `phase-4`; ran the gate (PASS as delivered on this laptop); reviewed against
  the spec and wrote the missing Phase 4 E2E, which exposed broken wizard saves, impossible
  publishing, no loop demo, a plan graph without edges, and missing spec items — all fixed (D43),
  with unit/API/E2E tests and visual baselines for the planning screens. Gate PASS.
- **Next:** Salwa merges and tags `phase-4`, then Phase 5.

### 2026-10-19 — Salwa (with Claude Code), Phase 4
- **Done (backend, earlier in the day):** pure CPM + forecast algorithms (`app/algorithms/`,
  §18.2 golden verified, 300-milestone CPM < 50 ms); migration `0005` (7 tables, FORCE RLS,
  `is_project_client`/`project_visible` definers, baseline-immutability + publish-guard triggers);
  project schemas/repository/service (draft CRUD, whole-set slot/milestone/dependency replace,
  CPM-cycle → 422, publish §8 guards, extend-bidding cap, cancel, payment-verify D39); 14 routes
  with OpenAPI examples; authz policies + matrix rows; 34 backend + 35 algorithm tests; ERD
  generator (`make erd`) and `phase4_checks`. Decisions D38–D42.
- **Done (frontend, this session):** regenerated `schema.d.ts`; `features/projects/api.ts` (15
  TanStack Query hooks); custom-SVG `Gantt`, `DependencyGraph`, `CpmTable` (critical path in rose,
  slack, today/deadline lines, keyboard-focusable, table alternative); 6-step create-project
  wizard with live CPM preview and D40 schedule-risk acknowledgement; plan page; My Projects +
  reason-collecting cancel dialog; `TagPicker`; routes/nav wired (`phase:4` flags dropped); new
  client screens registered in `e2e/screens.ts`. Added a `headers` option to the API client for
  `If-Match`. 267 frontend tests pass; coverage ≥70% on all four metrics; lint/types/build green.
- **Security review:** `docs/security-reviews/phase-04.md`, 0 unresolved high, no fixes needed
  (new surface reused the Phase 1–3 authz/RLS/schema patterns).
- **Next:** run `make gate PHASE=4` with the Docker stack up (regenerate visual baselines for the
  two new client screens if the visual step flags them), then commit/tag `phase-4` for the user to
  push.

### 2026-10-18 — Taeen (with Claude Code), Phase 3
- **Done:** Phase 3 plan approved (`docs/plans/phase-03.md`); migration 0004 (profiles, skills,
  files, portfolio, certificates, external reviews, question bank, timed attempts, skill
  evidence) with RLS, guard triggers and SECURITY DEFINER test functions; 8 skills and 128 seeded
  questions; upload pipeline (`app/uploads/`: signatures, polyglot/PDF checks, Pillow re-encode
  without EXIF/GPS, signed 5-minute links, Nginx `X-Accel-Redirect`); profile, portfolio,
  evidence, file and skill-test APIs; orphan-file cleanup and expired-attempt jobs; screens:
  Profile & portfolio (autosave, drag reorder, dropzone), Skill challenges, timed test, public
  profile `/d/:id`, client organisation in Settings; real dashboard checklist.
- **Security review:** `docs/security-reviews/phase-03.md`, 0 unresolved high, 6 findings fixed
  (definer `is_system()` pitfall, self-verification guard, unverified clients, PDF escapes,
  parallel starts, upload volume permissions).
- **Also fixed:** sign-out race (guard redirected to /login before navigating home), visibility
  PATCH 500, autosave retry loop, coverage measurement under greenlets. Decisions D29–D37.
- **Gate:** first run failed on lint/types in a script; second run PASS.
- **Next:** hand-off for Phases 4–5; question-bank review by a team member.

### 2026-10-17 — Taeen (with Claude Code), Phase 2
- **Done:** Phase 2 plan approved (`docs/plans/phase-02.md`); design tokens (light/dark), theme
  and reduced-motion providers, motion system + lint rule; component library on Radix; role
  shells (sidebar, tab bar, command palette, toasts, offline/error/coming-soon pages); homepage
  per §13.11 with the 3D talent constellation (slim three entry, poster first, fallbacks),
  stills and social preview; auth screens restyled with password rules up front;
  `/public/stats`, `/client-errors`, migration 0003; `devsync-ui` skill; UI kit (dev only).
- **Security review:** `docs/security-reviews/phase-02.md`, 0 unresolved high, 5 findings fixed
  (Zod eval under CSP, Radix styles via a per-response nonce, `.dockerignore` keeping `.env` out
  of build contexts, …).
- **Gate:** several passes. Performance work from Lighthouse (desktop 78 → 97, mobile 60 → 96),
  responsive-matrix fixes, the 60 fps check moved to the laptop GPU. Decisions D21–D28.
- **Next:** manual testing of Phases 0–2 by the student; then Phase 3 in Plan Mode.
- **Blockers:** none.
### 2026-10-17 — Taeen (with Claude Code), Phase 1
- **Done:** Phase 1 plan approved (`docs/plans/phase-01.md`); migration 0002 (identity tables,
  RLS ENABLE+FORCE on every table, SECURITY DEFINER pre-auth functions, settings v2 with rate
  limits); Argon2id + breached list + zxcvbn; rotating server-side sessions; CSRF; Redis rate
  limits; ALTCHA CAPTCHA + honeypot + fill time; lockout; admin TOTP, recovery codes, step-up;
  deny-by-default authz with route × role matrix; outbox email + lifecycle jobs; frontend auth
  screens (login, admin TOTP, register, verify, forgot/reset, settings, role homes) with guards.
- **Security review:** `docs/security-reviews/phase-01.md`, 0 unresolved high, 7 findings fixed.
- **Gate:** three passes. Fixes: narrower semgrep rule, timing test with interleaved medians,
  typographic apostrophes in UI copy, forms wait out the 2 s minimum fill time instead of
  failing (fast password-manager users), smoke test ignores the expected anonymous `/me` 401.
  DECISIONS D19–D20.
- **Next:** Phase 2 in Plan Mode.
- **Blockers:** none.
### 2026-10-17 — Taeen (with Claude Code)
- **Done:** repository cloned; spec, paper and proposal studied; Phase 0 plan approved
  (`docs/plans/phase-00.md`); backend core (config, logging, errors, middleware, health,
  metrics, money, clock), migration 0001 (settings, hash-chained append-only audit log,
  jobs, idempotency keys), platform settings schema/service, RQ worker + scheduler, gate and
  checker scripts, Nginx/Compose/Postgres roles, frontend scaffold with tokens, docs, CI.
- **Gate:** four passes; fixes recorded in DECISIONS D15–D18 (frontend toolchain CVEs, Nginx
  host allowlist, SHA-pinned actions, Trivy DB source, Nginx 1.30/trixie base). Docker moved
  from the snap to Docker's apt packages (D17). Design skills installed after review (D14).
- **Next:** Phase 1 in Plan Mode.
- **Blockers:** none.
