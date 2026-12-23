# Phase 13: GitHub evidence, coding challenges, email hardening (plan)

Repository `~/FairCrew/DevSync`, branch `phase-13` (from `origin/phase-12` at `eb521d2`). On approval this file is copied to `docs/plans/phase-13.md` (spec §0.1) as the first commit.

## Context

- **Why:** Phase 13 (spec §17) adds optional work evidence from GitHub and stronger skill checks through auto-graded coding challenges, with strict isolation. They are Demo 3's only new features (4 Jan 2027).
- **Dates:** built and pushed by Wed 23 Dec, docs and fixes by Thu 24 Dec. Anything that clearly won't make it goes to Taeen as a list by Tue 22 Dec evening.
- **Starting point, checked 19 Dec:** 1,623 unit and 885 Vitest tests pass, the database is at `0019_disputes_admin`, the stage-2 seed is correct. Not run: the full backend suite.
- **Judge0 1.13.1 can't judge on this laptop** (cgroup v2: `Failed to create control group`). I build against the fake. Real `sandbox` tests run on the gate laptop.
- **Skills used:** `devsync-ui` and `frontend-design`, both re-read before any frontend work.

## Decisions

**D308–D331** are decisions 1–24 of the start prompt, recorded in that order with their reasons: D308 scope · D309 branch and gate order · D310 Judge0 deployment · D311 client and languages · D312 practice vs assessment · D313 hidden tests · D314 statuses, time, scoring · D315 fakes · D316 repo linking · D317 GitHub client · D318 stored GitHub data · D319 sync and breaker · D320 login matching · D321 split with PRs · D322 dispute evidence · D323 email · D324 webhook verifier only · D325 export allow-lists · D326 coding screen · D327 content and seed · D328 vocabulary · D329 build order · D330 gate and Phase 12 lessons · D331 integrity.

**My own (D332 onward):**

| No. | Decision | Why |
|---|---|---|
| D332 | Reviews on teammates' PRs feed `help_score(blockers, code_reviews_given)` | §9.1.5 and D228 expect it from Phase 13; the prompt is silent. The formula doesn't change |
| D333 | `best_evidence_by_developer` ignores voided rows; every other reader is checked | Voided coding evidence would still open the newcomer door |
| D334 | `make demo-up SANDBOX=1` also starts Judge0; plain `demo-up` is unchanged | Demo 3 solves a challenge on the demo stack |
| D335 | Judge0: own Redis password; telemetry, compiler options, command-line arguments and additional files off | Smaller attack surface. `AUTHN_HEADER`, `AUTHN_TOKEN` and `COUNT` are the real 1.13.1 names |
| D336 | `make env` appends only missing or empty Judge0 secrets to an existing `.env` | Existing passwords must survive |
| D337 | `upsert_flag` takes an optional key; `CODE_SIMILARITY` uses the two attempt ids | Keys use subject ids only, so a second match would overwrite the first |
| D338 | Python challenges belong to FastAPI, JavaScript ones to Node.js | §18.1 has no language skills |
| D339 | `attempts.expire` ends stuck attempts as `ERROR` (RUNNING over 2 min, QUEUED over 10 min) | A dead worker would block "one run at a time" for good |
| D340 | The milestone period starts at the latest `approved_at` of its direct predecessors, else the project start (adjusts D321) | Milestones run in parallel, so "previous" is ambiguous |
| D341 | Dispute `GITHUB` evidence uses the same period; 30 days back with no milestone | Both screens then show the same PRs |
| D342 | The seed upserts challenges by skill, purpose and title | `demo-reset` keeps content, so it would duplicate |
| D343 | Coding screens show Python 3.8, Node.js 12 and GCC 9 | Judge0's versions are old; newer syntax fails |
| D344 | `github_events` stores the reviewed PR's author; GitHub activity isn't copied into `activity_events` | That log is append-only and would keep a replaced repo's data |
| D345 | Tests, solution, language, limits, starter code, statement and purpose are locked while a challenge is active **or** a session on it is open or being judged; changing them clears the verification | Deactivating mid-session would otherwise change what a score means |
| D346 | The test route `judge-pending` also runs queued `coding.verify` jobs | The test stack has no worker, and E2E activates its own challenges |
| D347 | Split: no finished hours → equal task shares; the PR total counts only PRs by the split's members, and if that is 0, task share only | Otherwise shares can't sum to 10 000 when outsiders merge PRs |
| D348 | Output from hidden tests is never stored, only verdict, time and memory | Code can print its stdin, which would reveal a hidden test |
| D349 | CodeMirror's core and each language load as separate lazy chunks | Keeps each route chunk within 150 KB gzip |
| D350 | Compose gives `JUDGE0_AUTH_TOKEN` an empty default; the Judge0 server refuses to start without it | `:?` would break plain `make up` for teammates with an older `.env` |

## Data flow of untrusted input

| Input | Enters | Validated | Stored | Read by | Proved by |
|---|---|---|---|---|---|
| Repo URL | `PUT /projects/{id}/github` | exact form, normalised, never fetched | `projects.repo_url` | participants, admins | `test_github_url.py` |
| GitHub responses | `github.sync` | fixed host, no redirects, typed parsing, page caps | `github_*` tables, no text or code | participants, admins | `test_github_client.py` |
| Source and autosaves | runs, submission, autosave | ≤ 64 KB UTF-8 bytes; window token in sessions | `coding_attempts`, snapshots | owner, admins | `test_coding_api.py` |
| Custom input | run | ≤ 16 KB | the run row | owner, admins | `test_coding_api.py` |
| Focus events, counters | focus, heartbeat, autosave | `seq`, enum, bounds, token | session row | admins | `test_coding_sessions_api.py` |
| Window token | `X-Attempt-Token` | constant-time compare | hash only | nobody | same |
| Judge0 results | `coding.judge`, `coding.verify` | status 1–14, numbers ≥ 0, 64 KB, control characters removed | attempt results | owner (samples), admins | `test_judge0_client.py` |
| Admin tests, solutions | Content routes | D313 limits as a set, then verified | admin-only tables | admins, SYSTEM | `test_coding_leakage.py` |
| Email address, subject | outbox | D323 rules | `email_outbox` | SYSTEM | `test_email_hardening.py` |

## State tables

- **Scored session:** start → `IN_PROGRESS` [developer; verified, consent, pool ≥ 2, slot free, no open session; audit]
  - → `QUEUED` [submit in time + 5 s · expiry job (`EXPIRED`) · third leave (`FOCUS_LIMIT`, flagged)]
  - → `RUNNING` [`coding.judge`, row lock] → `PASSED` | `FAILED` | `COMPILE_ERROR` [evidence written once; `coding.similarity` queued] | `ERROR` [no evidence; frees the slot at most twice per skill in 30 days]
  - any finished session → voided [admin, step-up, reason ≥ 20; audit; `CODING_ASSESSMENT_VOIDED`]
- **Run:** `QUEUED` → `RUNNING` → a final status. Never evidence. Deleted after 30 days.
- **Challenge:** draft → verified [`coding.verify`, hash equals current tests] → active [admin; hash, language, limits, skill] → inactive [admin, always]. A change clears verified (D345). All audited.
- **`CODE_SIMILARITY` flag:** `OPEN` → `CONFIRMED` [step-up; voids the session; blocks starts for 180 days] | `DISMISSED`. No effect on reputation.
- **Sync:** `NEVER` → `RUNNING` [job, row lock] → `OK` | `PARTIAL` | `RATE_LIMITED` | `UNAVAILABLE` | `NOT_FOUND` | `FAILED`. Failure keeps the old data; changing the repo returns to `NEVER`. Structured log per transition.
- **Breaker (`github`, `judge0`):** closed → open [5 failures in a row, 60 s] → half-open [one trial] → closed | open.

## Endpoints (contract first; `StrictRequest`, `ErrorResponse`, an example on each route, `{id:uuid}`)

| Method and path | Who | Limit | Request → response | Main errors |
|---|---|---|---|---|
| GET `/coding-challenges` | developer | global | → skills (available, next date, last score) and practice titles | |
| GET `/coding-challenges/{id}` | developer | global | → active practice challenge with samples | 404 |
| POST `/coding-challenges/{id}/runs` | developer | 30/h | `{source, stdin?, session_id?}` → 202 `{attempt_id, job_id}` | 403 token, 404, 409 run going, 422 |
| POST `/coding-assessments` | developer | global | `{skill_id, accept_rules, rules_version}` → 201 `{attempt_id, token, deadline_at}` | 403 blocked, 409 open or too early |
| POST `/coding-challenges/{id}/submissions` | session owner + token | 10/h | `{attempt_id, source}` → 202 | 404, 409 closed |
| GET `/coding-attempts/{id}` | owner, admin | global | → session content while open, else result | 404 |
| POST `/coding-attempts/{id}/resume` | owner | global | → new token | 404, 409 |
| PUT `/coding-attempts/{id}/autosave` | owner + token | 6/min | `{source, paste_blocked, large_inserts}` → saved time | 403, 409, 422 |
| POST `/coding-attempts/{id}/focus-events`, `/heartbeat` | owner + token | global | `{seq, type, client_at}` → leaves, remaining time, ended | 403, 409 |
| GET, PUT `/projects/{id}/github` | read: participants, admin; write: lead, client | global | `{repo_url}` → link, sync state, members, unmatched logins | 403, 404, 409 state, 422 |
| POST `/projects/{id}/github/sync` | participants, admin | 1/10 min per project | → 202 `{job_id}` | 409 no repo, 429 |
| GET, PUT `/admin/coding-challenges/{id}/tests`, `/solution` | admin | admin | ordered list; source | 409 locked, 422 |
| POST `/admin/coding-challenges/{id}/verify`, `/activate`, `/deactivate` | admin | admin | → 202 job; challenge | 409 not verified |
| GET `/admin/coding-attempts`, `/{id}` | admin | admin | → queue; detail with events, snapshots, hidden verdicts, match | 404 |
| POST `/admin/coding-attempts/{id}/void`, `/review` | admin (void: step-up) | admin | `{reason}` → state | 403 step-up, 409 |
| POST `/__test__/coding/judge-pending`, `/__test__/github/sync/{project_id}` | test stack only | | → ids run | |

Non-admins get 404 on admin routes. `GET/PATCH /admin/coding-challenges` gain `purpose` and `duration_minutes`.

**OpenAPI change note:** additive, except that the existing challenge schemas gain fields and the evidence response gains a GitHub section. Regenerate with `make openapi` and `npm run api:types`.

**Notifications:** one new type, `CODING_ASSESSMENT_VOIDED` (category `VERIFICATION`, the twin of `ROLE_ASSESSMENT_VOIDED`, same wording pattern).

## Migration `0020_integrations` (`down_revision = "0019_disputes_admin"`)

- **Enums:** `flag_rule` + `CODE_SIMILARITY` in an `autocommit_block` (D38). New: `coding_attempt_status`, `challenge_purpose`, `github_event_kind`, `github_sync_status`.
- **`coding_challenges`:** + `purpose`, `duration_minutes` (15–90, default 45).
- **New tables:**
  - `challenge_tests` (challenge, stdin, expected_stdout ≤ 16 KB, hidden, position; unique position)
  - `challenge_solutions` (challenge PK, source ≤ 64 KB, `verified_tests_hash`, `verified_at`)
  - `coding_attempts`: challenge, user (CASCADE), session_id, scored, source, stdin, status, sample and hidden results, passed, total, score, started, deadline, judged and voided times, token hashes, consent, rules version, focus, gap, paste and insert counters, flagged, terminated_reason, reviewed by and at
  - `coding_attempt_snapshots` (attempt, seq, at, source)
  - `github_stats`, `github_events` (unique project + kind + external_id), `github_syncs` as in D318, plus D344's PR author
- **`skill_evidence`:** + `coding_attempt_id`, nullable FK, unique index.
- **Constraints:** one `IN_PROGRESS` session per developer and one queued or running run per developer (partial unique indexes).
- **Definers, pinned `search_path`:** `coding_practice_samples`, `coding_session_content` (owner, `IN_PROGRESS` only), `coding_assessment_skills`. `start_role_attempt` is replaced to refuse while a coding session is open. Starting a coding session takes the same advisory lock (`|attempt-start`) and refuses any open test attempt.
- **RLS ENABLE + FORCE everywhere:**
  - `challenge_tests`, `challenge_solutions`, snapshots: admin and SYSTEM only
  - `coding_challenges`: developers SELECT active `PRACTICE` rows only
  - `coding_attempts`: owner and admin SELECT, SYSTEM writes
  - `github_*`: participants and admin SELECT, SYSTEM writes
- **Downgrade:** restores the old start function, deletes `CODING` evidence and `CODE_SIMILARITY` flags, drops tables and columns, rebuilds `flag_rule` with its partial unique index. Tested with rows present.
- No content table references `users`, so `demo_reset.py`'s cascade keeps challenges.

## Judge0 deployment (`docker-compose.yml`, profile `sandbox`)

- **Services on `sandbox` only (internal):** `judge0`, `judge0-workers`, `judge0-db`, `judge0-redis`, each with a health check. No published ports, no Docker socket. The only mount is the read-only `judge0.conf`.
- **Digests:** `judge0/judge0:1.13.1@sha256:6b5d6a66aa19a8e878a52ea3c6a560afc1086734d96e2885b561fd5c6018f082`; Postgres and Redis use the digests already in the file.
- **`infra/judge0/judge0.conf`:** D310's values and D335's switches, no secrets. Secrets arrive as environment variables; I check that the conf file doesn't override them.
- **Workers:** privileged, 2 CPUs, 1 GB. The other three keep the normal hardening where the images allow it; any exception is recorded.
- **Make targets:** `up-sandbox`, `demo-up SANDBOX=1`; `down` and `demo-down` include the profile.
- **Wiring:** `JUDGE0_AUTH_TOKEN` is added to `x-backend-env`. In the test stack `api` and `tests` use `fake://judge0`, `tests` joins `sandbox`, and the GitHub fixtures are mounted read-only into `api`, whose image has no tests folder.
- **Fallback on cgroup v2:** the fake here; Taeen applies the boot setting on the gate laptop.

## GitHub client contract (`app/integrations/github.py`)

- **Requests:** only `https://api.github.com/repos/{o}/{r}`, `/pulls?state=all&sort=updated&direction=desc`, `/commits?since=`, `/pulls/{n}/reviews` (50 newest PRs). `per_page=100`, 10 pages at most; beyond that the sync is `PARTIAL`.
- **Transport:** refuses any other host or scheme, no redirects (a renamed repo is `NOT_FOUND`), 3/10/15 s timeouts, D317's headers, token only from the environment.
- **Results:** ETag per endpoint, 304 keeps the data; 403/429 with nothing remaining → `RATE_LIMITED` until reset; 404 or private → `NOT_FOUND`; 5xx and timeouts count towards the breaker.
- **Writes:** one transaction at the end, so a failed sync changes no evidence.
- **Fixtures in `backend/tests/fixtures/github/`:** pages, 304, rate limit, 404, private, 500, timeout, malformed body.

## Split worked examples

- Hours A 10, B 30; merged PRs A 3, B 1 → A 0.7×0.25 + 0.3×0.75 = **4000**, B **6000**.
- Hours 1, 1, 1; PRs 1, 0, 0 → 5333.3, 2333.3, 2333.3 → **5334, 2333, 2333** (equal remainders: the smallest id gets the extra point, as today).
- No PRs by the members → exactly today's result.

## Vocabulary

Decision 21's wording verbatim, in `app/core/coding_labels.py`, `features/challenges/labels.ts` and `features/workspace/githubLabels.ts`: attempt statuses, five verdicts, session messages, eight sync labels, the "evidence only" note. A test compares the backend and frontend wording.

## Build order (each item ≥ 1 commit `phase-13: …`, with its tests)

**Start:** merge `origin/phase-12`; commit this plan, the sprint notes, D308–D350 and a stub `docs/security-reviews/phase-13.md`.

1. **Migration 0020** with models, `rls_exempt` check and DB tests per role, downgrade included.
2. **Judge0 in compose**, `judge0.conf`, Make targets, `gen_env.py`, `core/circuit_breaker.py`, `integrations/judge0.py` and `judge0_fake.py`, `core/coding_rules.py`. **Push.**
3. **Content:** tests, solution, `coding.verify`, activation; panels in `features/admin/content/` (split out of `AdminContent.tsx`).
4. **Practice:** `services/coding.py`, `jobs/coding_jobs.py`, `api/v1/coding.py`, the CodeMirror component in `components/`, the practice screen, the list in `ChallengesPage.tsx`.
5. **Scored sessions:** `services/coding_sessions.py`, expiry inside `attempts_expire`, scoring, evidence, D333, the session screen.
6. **Integrity:** `algorithms/code_similarity.py`, `coding.similarity`, the `services/integrity.py` exceptions, the review queue's coding kind with replay, void.
7. **Sandbox tests** and `scripts/judge0_isolation_check.py`. **Push.**
8. **GitHub:** URL validator, client, `services/github_sync.py`, `jobs/github_jobs.py`, 6-hourly schedule, `api/v1/github.py`, the Evidence section, D332.
9. **Split and disputes:** `algorithms/splits.py`, `services/splits.suggestion`, `dispute_evidence._Builder.github()`.
10. **Email and webhooks:** permanent failures in `jobs/email_jobs.py`, all line separators in `integrations/email.py`, `core/webhooks.py`.
11. **Data export:** per-table allow-lists replacing the `SECRET` pattern dump in `services/data_export.py`.
12. **Seed, E2E, gate:** six challenges, Inventory's recorded GitHub data (added last, so split and golden values don't move), `e2e/phase13.spec.ts`, visual, axe and CSP entries, `phase13_checks`.
13. **Finish:** security review, docs of Step 8, `PROGRESS.md`, hand-over. **Push.**

**Reuse, don't rewrite:** `_token_hash`, `_check_token` and `GRACE` (`services/role_assessments.py`), `TASKS` and `enqueue` (`core/task_queue.py`), `run_recorded`, `api/v1/jobs.py` SSE, `upsert_flag`, `require_step_up`, `bounded()`, `ConsentDialog`, `useFocusGuard` (its sender becomes a parameter), `CountdownTimer`, `RingProgress`, `DataTable`, `FilterBar`, `ReasonDialog`, `useStepUp`, `lib/nonce.ts`.

**Placeholders to replace:** every "Phase 13" hit in the code, `PENDING_SCOPES` in `test_rate_limits.py`, and the `features/challenges` exemption in `tests/module_tests.json`.

## Screens (loading, empty, error with request id, success; light and dark; 390, 768, 1440)

| Screen | States beyond the usual | Phone |
|---|---|---|
| Challenges list | no scored assessment yet, next date, resume | cards; scored start replaced by the computer message |
| Practice (14) | running, each verdict, compile error, judge busy | stacked panes, sticky Run bar, 16 px editor |
| Scored session (14) | consent, warnings 1 and 2, ended, expired, other window, result | message with time left, no statement or editor |
| Evidence GitHub (38) | no repo, each sync status, unmatched logins, missing username | member cards |
| Content (53) | draft, verifying, failed verification, active (read-only) | full-height sheet |
| Review queue and detail | flagged, reviewed, voided, match side by side | cards; sources stacked |

## Security controls (§14.13 row 13, §14.12) and tests by layer

- **SSRF:** Step 7's full URL list, plus a test that the transport refuses any other host.
- **Token handling:** absent from logs, errors, exports and frontend; redaction test.
- **Isolation:** only `worker` (and `tests`) share `sandbox`; network, loop, fork, memory and output attacks under `sandbox`. "Connect to the worker" passes trivially because it listens on nothing, so the check also proves that the app's `postgres`, `redis` and `api` names don't resolve or connect.
- **Hidden tests:** unique marker strings searched for in every response, job, log, notification, error and export.
- **Email and webhooks:** every case of decisions 16 and 17.
- **Unit and property:** scoring, verdict table, pinned constants, breaker, comparison, similarity, splits.
- **Integration, API, security, jobs:** Step 7 items 2, 3, 3b, 6, 9 and 10; authz matrix rows for every route; `FrozenClock` for every time rule; idempotent retries.
- **Reputation isolation:** open and confirmed `CODE_SIMILARITY` flags change nothing.
- **Fuzz:** new routes covered; the cleanup fixture also deactivates challenges it made.
- **Frontend:** Step 7 item 11 in Vitest; one Chromium E2E under 3 minutes with its own users, skill and challenges; CSP check on both coding screens with the editor open.
- **Coverage:** backend ≥ 90 %, frontend ≥ 75 %, algorithms and the five modules in Step 7 ≥ 95 %.

## Checks before each push, and the gate

```bash
cd frontend && npx npm@10 audit && npx vitest run && npm run build
make test-backend && make fuzz && make zap      # heavy runs one at a time (5.6 GB laptop)
make demo-reset STAGE=2
python3 backend/scripts/phase_gate.py --phase 13 --only lint,types,static-security
python3 backend/scripts/phase_gate.py --phase 13 --only forbidden
python3 backend/scripts/phase_gate.py --phase 13 --only migrations   # last: resets the test stack
```

- **Pushes:** you give the token for each one; it is never stored or printed. Only `refs/heads/phase-13`.
- **`phase13_checks`** chains to `phase12_checks`, starts the `sandbox` profile, waits for Judge0, runs the isolation check, then the named tests and documents. It fails, never skips, without Judge0.
- **On the gate laptop:** `sandbox` tests, visual baselines, GPU step, then `make gate PHASE=13` after `phase-12` is tagged and merged into `phase-13`.

## Risks

| Risk | Mitigation |
|---|---|
| Judge0 untested until Taeen's laptop runs it | Push item 2 early; contract tests on recorded shapes |
| `MAX_FILE_SIZE=64` may stop C++ compiling, or turn 10 MB output into a crash instead of truncation | Test first on the gate laptop. If it fails, keep the 64 KB output limit and raise only what the compiler needs, with a decision entry |
| 1 GB for four workers is tight | Measure; fewer workers before more memory |
| CodeMirror under the strict CSP, and bundle size | `EditorView.cspNonce`, `csp.spec.ts`, separate chunks (D349) |
| GitHub's 60 requests/hour without a token | ETags, page caps, `RATE_LIMITED`; set `GITHUB_TOKEN` for the demo |
| Gate step 9 near its 3,600 s limit (3,066 s last time) | Fake judge without sleeps; report time before and after |
| False positives (leaves, similarity) | Warnings, human review, 60-token minimum, no automatic void |
| Changing `start_role_attempt` | Phase 11's tests stay unchanged; one new test |
| A flag reaching reputation | Three explicit exceptions and an isolation test |
| Docker filling the disk again | Check `C:` and `D:` before builds; no ZAP pull without room |

**Schedule (2–3 working days):** Sun 20: items 1–4 · Mon 21: 5–7 · Tue 22: 8–11, then the go/no-go list · Wed 23: 12–13 and push · Thu 24: fixes.

## Verification (end to end)

1. Migration up, down, up; `alembic check`; `check_rls.py` reports 0.
2. `make up`: practise a challenge at phone width; take a scored session on desktop in light and dark (consent, leave warning, blocked paste, submit, result). The fake judge is used here.
3. As admin: verify and activate a challenge, review a flagged session with its replay, void it with step-up.
4. Link a public repo, sync, compare PR counts with GitHub; try a malicious URL.
5. `make demo-up STAGE=2`: Inventory shows recorded GitHub data offline; the ledger and golden checks still pass.
6. On the gate laptop: `make up-sandbox`, all six seeded solutions pass on the real Judge0, then the gate.

## Hand-over to Phase 14

Written at the end of the build (2026-12-19). Deviations from this plan are D351–D363.

- **OpenAPI change note:** additive. New routes are in `docs/API.md` ("Phase 13 endpoints"). Existing
  schemas gained `purpose` and `duration_minutes` (coding challenges) and `suggestion_uses_prs`
  (splits).
- **Load:** one worker judges one attempt at a time, up to 25 s each, and Judge0 has four workers.
  Phase 14's load test should submit 20 sessions at once and watch the high queue. No judge time is
  measured yet: on the build laptop (cgroup v2) the real Judge0 starts but can't run programs.
- **Chaos:** stop `judge0` during a session: the attempt ends as "We couldn't run your code", leaves
  no evidence and frees the slot. Stop the worker while judging: `attempts.expire` ends the attempt
  after 2 minutes. Cut off GitHub: the sync ends as "unavailable" and keeps the old evidence. Stop
  Redis: the breaker lets calls through, and the clients' timeouts bound them.
- **Open:** proving GitHub usernames (D364, Taeen decides); the webhook route (stretch, the verifier
  is `core/webhooks.py`); Judge0's workers on their own machine; newer compilers than Judge0 1.13.1's.
- **GitHub's limit** without a token is 60 requests an hour for the whole server, about one sync of a
  busy repository. Set `GITHUB_TOKEN` (read-only, no scopes) for the demo.
