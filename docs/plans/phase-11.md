# Phase 11 — Reviews, review integrity, reputation updates, post-mortem (plan)

Owner: Raisa Tabassum with Claude Code. Branch `phase-11` from `origin/phase-10` (D222 item 15).
Approved by Raisa on 2026-12-01. Skills for frontend work: `devsync-ui` + `frontend-design`
(loaded before item 5).

## Context

Phase 10 moves a project `IN_PROGRESS → REVIEW_WINDOW` when every milestone is PAID and returns
the bonus pool (`payouts.finish_if_all_paid`). Phase 11 closes the loop: the review window, blind
reviews, completion, reputation from real evidence (PLATFORM history rows into the Phase 6
engine), client reputation, integrity rules, contests and the post-mortem (§17 Phase 11).

## Decisions

D223–D243 (Step 5, binding) and D244–D249 (own) are in `DECISIONS.md`. Further own decisions
made while building are recorded there from D250 and listed in the reports. Planned now:

- **D250 · Expected reviews are stored.** `review_expectations(project_id, reviewer_id,
  reviewee_id, kind)` is written when the window opens from the frozen participant list. Counts,
  "N of M", the write guard and RLS read one table. *Rejected:* recomputing from team members
  (a member who leaves after the window opens would change the list).
- **D251 · Open-flag deduplication by key.** `integrity_flags.subject_key` = sorted subject ids
  joined; a partial unique index on `(rule, subject_key) WHERE status = 'OPEN'`; the scan upserts
  `details` and `last_seen_at`.
- **D252 · Bid network hash.** `bids.network_hash bytea NULL` = HMAC-SHA256(`NETWORK_HASH_KEY`,
  /24 or /48 prefix); the key is a required secret outside `dev`/`test` like other keys.
- **D253 · `If-Match` is not used on review routes:** reviews and contests are created once and
  never edited (§14.11), so there is no version to match.

## State tables

**Project completion** (`services/reviews.py`, transition table, 409 `INVALID_STATE`):

| From → to | Guard | Trigger | Audit | Notification |
|---|---|---|---|---|
| IN_PROGRESS → REVIEW_WINDOW | every milestone PAID (Phase 10) | `finish_if_all_paid` → `open_window` same txn | `project.review_window` (exists), `reviews.window_opened` | Review window opened (participants) |
| REVIEW_WINDOW → COMPLETED | all expected reviews in, or `now ≥ closes_at` | last `submit_review`, or `lifecycle.expire` | `project.completed` | Reviews revealed (participants); then Reputation updated |

Completion also: team COMPLETED, ACTIVE members COMPLETED, their CONFIRMED reservations RELEASED,
reviews `HIDDEN → VISIBLE`, `reviews_revealed_at`, `completed_at`. Locks: project row `FOR UPDATE`
first, state re-checked inside; the race between the last review and the expiry gives one
completion.

**Review:** `HIDDEN → VISIBLE` (SYSTEM, at completion); `ACTIVE → CONTESTED` (reviewee, ≤
contest_days after reveal, once); `CONTESTED → ACTIVE | INVALIDATED` (admin, Phase 12 via
`decide_contest`); `ACTIVE|CONTESTED → INVALIDATED` (admin, `invalidate_review`). Audit for each;
"Review contested" to the reviewer and admins.

**Contest:** `OPEN → UPHELD (review INVALIDATED) | REJECTED (review ACTIVE)`; Phase 12 decides.

**Integrity flag:** `OPEN → CONFIRMED | DISMISSED` (admin, Phase 12 via `confirm_flag` /
`dismiss_flag`); created OPEN by `integrity.scan` (refreshed if already open, D251); "Integrity
flag" to admins once per new flag.

## Inputs (§9.1.1) — sources, formulas, edge cases

| Input | Source | Formula | Edge cases |
|---|---|---|---|
| `domain` | slot skill | `Skill.domain` | — |
| `client_key` | `projects.client_id` | str(uuid) | — |
| `t_days` | `milestones.actual_start/actual_finish` where the member is in the split (D187) | last finish − first start, days, ≥ 1 | no assigned milestone → member's join date to project's last finish |
| `T_d` | `projects.deadline_days` | — | engine clips (A2) |
| check-in ratio | `checkins.on_time`, D145 expected weeks from `joined_at` to completion | on time / expected | none expected → 1 (late joiner) |
| reply score | `comment.replied` to the member (`response_seconds`) | median h: ≤24 → 1, 72 → 0, linear | none → 0.5 |
| claims match | `task.done`, `task.reopened`, `work.started` | D244 | no DONE → 0.5; no tasks → 0.5 |
| R_comm | CLIENT_TO_DEV `communication` | (r−1)/4, weight > 0 | weight 0 / none → Γⁿ = E_comm |
| peer | DEV_TO_DEV `overall` after rules 3–6 | trust-weighted (trimmed ≥5) mean | none → 0.5 |
| help | `blocker.answered` by the member | min(1, n/8) | code reviews 0 until Phase 13 |
| internal slots | `milestone_ratings` with the member in `developer_ids`, approval order, then the project-end CLIENT_TO_DEV overall (rule 2 mean) | (r−1)/4, dropped at weight 0 (D245) | none → engine's newcomer_review rule |
| external slots | `external_reviews` VERIFIED dated in the project | `rating_norm` | none → A8 |

**Worked example.** 3 weeks expected, 2 on time → 0.6667; reply median 36 h → 0.75; 4 DONE, 1
reopened → 0.75, started on time → 1, claims 0.875. E_comm = 0.5·0.6667 + 0.3·0.75 + 0.2·0.875 =
0.7333. Client communication 4★ → 0.75. Γⁿ = 0.6·0.7333 + 0.4·0.75 = **0.7400**. Peers 5★ (trust
0.8) and 4★ (trust 0.6) → (0.8·1 + 0.6·0.75)/1.4 = 0.8929; 3 blockers answered → 0.375; Γₘⁿ =
0.8·0.8929 + 0.2·0.375 = **0.7893**. These are unit tests.

## Data — migration `0018_reviews` (`down_revision = "0017_money"`, full downgrade)

- `projects`: `review_window_opens_at`, `review_window_closes_at`, `reviews_revealed_at`,
  `completed_at` (timestamptz NULL); backfill for REVIEW_WINDOW projects (D224).
- Enums `review_kind`, `review_visibility`, `review_status`, `contest_status`, `flag_rule`,
  `flag_status`.
- `review_expectations` (D250) UNIQUE(project, reviewer, reviewee); CHECK reviewer ≠ reviewee.
- `reviews` per §7.7 + `created_at`; UNIQUE(project, reviewer, reviewee); FK to the expectation
  (composite); CHECK overall 1–5, comment ≤ 2000, weight 0–1; index §7.9 `(reviewee_id, kind,
  status)`, `(project_id)`, `(reviewer_id, created_at)` for R3/R4.
- **Trigger `reviews_immutable`:** UPDATE of content columns raises for every role (migrator
  included); UPDATE of `visibility/weight/flags/status` only when `is_system()`; DELETE and
  TRUNCATE raise.
- `review_contests` UNIQUE(review_id), reason 20–2000, `evidence_ids uuid[]` ≤ 10, status,
  `decided_by`, `decision_reason`, `decided_at`.
- `milestone_ratings` (submission_id UNIQUE, client_id, developer_ids, rating 1–5, at) append-only
  trigger; backfill from decided submissions.
- `reviewer_trust` (user_id UNIQUE, value, components, computed_at); `client_reputation`
  (client_id UNIQUE, avg_rating, on_time_approval_rate, dispute_rate, completed_projects,
  updated_at); `integrity_flags` (§7.7 + subject_key, last_seen_at, decided_at; D251 index;
  `(status, rule, created_at)` index).
- `reputation_history`: partial unique `(developer_id, project_id) WHERE source = 'PLATFORM'`.
- `bids.network_hash bytea NULL` (D252).
- **RLS ENABLE + FORCE** on every new table. reviews SELECT: `reviewer_id = app_uid() OR
  (visibility = 'VISIBLE' AND is_participant(project_id)) OR is_admin() OR is_system()`; INSERT
  reviewer only for an expectation while open (`reviewer_id = app_uid()` + service) or SYSTEM;
  UPDATE SYSTEM only. Expectations: participants, admin, SYSTEM. Contests: the reviewee, the
  reviewer, admin, SYSTEM (evidence omitted for the reviewer by the response schema). milestone
  ratings: participants, admin, SYSTEM writes (D227). trust and flags: admin and SYSTEM.
  client_reputation: any signed-in user reads; SYSTEM writes. Grants to `devsync_app,
  devsync_worker` as 0017; `check_rls.py` passes.

## Notification catalogue additions (D162, D236)

| Type | §12 row | Recipients | Link |
|---|---|---|---|
| `review_window_opened` | Review window opened | participants | `/w/:id/reviews` |
| `reviews_revealed` | Reviews revealed | participants | `/w/:id/reviews` |
| `review_contested` | Review contested | reviewer, admins (D226) | `/w/:id/reviews` (admin: `/admin/flags` later) |
| `reputation_updated` | Reputation updated | developer | `/dev/reputation` |
| `integrity_flag` | Integrity flag / platform alert | admins | `/admin/flags` |

Activity events: `review.window_opened`, `reviews.revealed`, `project.completed` (no scores, no
pairs); each has a sentence in the monitoring map.

## Endpoint table (contract-first; `StrictRequest`; errors `ErrorResponse`)

| Method path | Who | Request → response | Errors |
|---|---|---|---|
| GET `/projects/{id}/reviews/pending` | participants, admin (counts only) | → `ReviewStatus{opens_at, closes_at, revealed, submitted_count, expected_count, pending[{reviewee, kind, can_review}], completed}` | 404 |
| POST `/projects/{id}/reviews` | reviewer on the list, window open, `ratelimit.review` | `ReviewCreate` (discriminated on `kind`: typed `scores`, `overall`, `comment?`, `reviewee_id`) → 201 `ReviewOwn` | 404 not a pair, 409 duplicate, 409 INVALID_STATE, 422, 429 |
| GET `/projects/{id}/reviews` | participants, admin | → `ReviewList` (own reviews before reveal; all VISIBLE after, with weight explanation and `can_contest`) | 404 |
| POST `/reviews/{id}/contest` | the reviewee, ≤ 14 days after reveal | `ContestCreate{reason, evidence_ids}` → 201 `ContestOut` | 404, 409 dup/state, 422 |
| GET `/developers/{id}/reputation` | exists; history gains PLATFORM projects with reasons | additive | — |
| GET `/me/reputation/history` | developer | additive: project, reason, contribution history | — |
| GET `/projects/{id}/post-mortem` | participants, admin | → `PostMortemForClient` / `PostMortemForMember` | 404, 409 before COMPLETED |
| GET `/clients/{id}/reputation` | signed in | → `ClientReputationOut` (safe fields) | 404 |
| GET `/me/client-analytics` | client | → `ClientAnalytics` | 403 |
| POST `/__test__/projects/{id}/review-window` | test env | real Phase 10 services | 404 |
| POST `/__test__/projects/{id}/reputation-update` | test env | runs the job now | 404 |
| POST `/__test__/integrity/scan` | test env | runs the scan now | — |

## OpenAPI change note (§10.4)

New paths above; `ReviewCreate` is a `oneOf` with `kind` discriminator; reputation history
items gain `project_id`, `project_title`, `reason`, `contribution` (additive). No breaking change.

## Vocabulary (D241)

`app/core/review_labels.py` and `frontend/src/features/reviews/labels.ts` hold the visibility,
status, contest status, kind, category, flag rule and completion labels, the verbs ("Submit
review" → "Review submitted"; "Contest review" → "Contest sent") and the weight explanations
(neutral for open flags, D229).

## Security — §14.13 row 11 and how each is tested

Blind reveal (API + RLS tests as reviewee, client, admin route); immutability trigger (DB tests as
app and migrator); participants only and expected pairs (authz matrix, IDOR); one per pair (409);
mass assignment of `weight/flags/status/visibility/reviewer_id/trust` → 422; malicious scores (0,
6, floats, strings, missing/foreign categories); contest only by reviewee within 14 days; no rule
names in participant responses; no money/sealed prices in post-mortem (scan); flags admin-only;
rate limit; schemathesis and a stateful fuzz machine.

## Tests by layer

Unit/property: `communication.py`, `teamwork.py`, `review_rules.py`, `integrity.py`, trust from
real inputs, the worked example, every boundary of Step 7 item 1, R3 rings of 2/3/8/9.
Integration: migration up/down, trigger, RLS, backfills, completion races. API: every route ×
role × state. Jobs: update and scan under `SimpleWorker` (idempotent, retry, debounce). Perf:
scan over a few thousand reviews; endpoints < 2 s with fixed query counts. Frontend: Vitest per
component/hook/schema/label table. E2E `frontend/e2e/phase11.spec.ts`: Step 7 item 9 including
the +2-day cause and the impossible revenge review; a11y and visual registrations.

## Frontend

Reviews tab (40), Post-mortem tab (41), reputation page PLATFORM rows and contribution history
(16), client rating on project details (11), client Analytics (28). Four states, light/dark,
375–1440, 44 px targets, dates stood in, generated types, MSW handlers.

## Seed and gate

Stage 2 gains "Company website" (REVIEW_WINDOW, partial reviews, a late critical milestone), one
COMPLETED project with a post-mortem and an R1 flag over extra seeded developers (D238).
`phase11_checks`: `reputation_check.py` on the E2E's data → `phase10_checks` → `e4_smoke.py` →
`reputation_check.py` on stage 2 → named Phase 11 test files → required docs.

## Files, in D242's build order (each item ≥ 1 commit `phase-11: …`)

1. `alembic/versions/0018_reviews.py`, `models/reviews.py`, model changes; DB tests.
2. `services/reviews.py`, `schemas/reviews.py`, `api/v1/reviews.py`, authz policies, hook in
   `payouts.finish_if_all_paid`, `lifecycle.expire`, milestone ratings in `submissions`.
3. `algorithms/communication.py`, `teamwork.py`, `review_rules.py`; trust inputs.
4. `services/reputation_inputs.project_record`, `jobs/reputation_jobs.py`
   (`reputation.update_project`), `services/client_reputation.py`, notifications.
5. Frontend `features/reviews/*`, reputation page, project details rating.
6. `services/post_mortem.py`, its route, `features/postmortem/*`.
7. `services/contests.py` and the Phase 12 functions.
8. `algorithms/integrity.py` (NetworkX), `services/integrity.py`, `integrity.scan`.
9. Simulator attack injection, `scripts/e4_smoke.py`, `scripts/reputation_check.py`,
   `phase11_checks`.
10. Stage-2 seed. 11. E2E and baselines. 12. Client analytics.

## Commands

`python3 backend/scripts/phase_gate.py --phase 11 --only lint,types,static-security,forbidden,migrations`
before each push; the test stack suite; `make fuzz`; `npx vitest run`; `make demo-reset STAGE=2`;
`e4_smoke.py`; `reputation_check.py`. Images on this laptop are built with
`docker build --network=host` (Docker build networking resets here).

## Risks and mitigations

- Demo-reset time (58 s here, 27 s on the gate laptop): small projects, measured on the gate laptop.
- Golden reputations moving: only extra seeded developers get PLATFORM rows; phase 6 checks.
- Visibility leaks: RLS plus response schemas plus scanning tests.
- Phase 10 code drift: merge `origin/phase-10` each session; Phase 10 fixes go back to Taeen.

## Hand-over to Phase 12

Written at the end of Phase 11 (2026-12-01). Every function below runs its own SYSTEM
transaction, is audited, never touches the ledger, and queues `reputation.update_project` for
each affected project **after** its commit (the update is idempotent and holds a per-project
advisory lock, D232, D234). Phase 12 adds the routes, step-up 2FA and the screens.

**Reviews and contests (`app/services/contests.py`):**
- `decide_contest(review_id, outcome, reason, admin_id, now)`: `ContestStatus.UPHELD` →
  the review becomes INVALIDATED; `REJECTED` → ACTIVE again. Reason ≥ 20 characters; a decided
  contest is final (DB trigger). Returns the review's new status.
- `invalidate_review(review_id, reason, admin_id, now)`: the "remove review" outcome (an
  UNFAIR_REVIEW dispute, a confirmed flag). Upholds an open contest of the review with it.

**Integrity flags (`app/services/integrity.py`):**
- `confirm_flag(flag_id, reason, admin_id, now, *, sanction=False)`: CONFIRMED; for R1–R4 and
  SELF_DEALING the users become confirmed colluders (trust × 0, §9.14); flagged reviews stop
  counting. Returns the affected COMPLETED projects. `sanction` is only audited: account
  actions (suspend) are Phase 12's own.
- `dismiss_flag(flag_id, reason, admin_id, now)`: DISMISSED; the weights it held back come back on
  the re-run. Returns the affected projects.
- `flag_effect(flag_id, now)`: for the queue's "effect on reputation (before/after)" (§9.15):
  each affected developer's snapshot now and as it would be after confirming, computed by the
  real update inside a rolled-back transaction (nothing is written).
- Reading flags: `integrity_flags` is admin-only under RLS; labels for the rules are in
  `app/core/review_labels.FLAG_RULE_LABELS` (admin wording; participants never see a rule).

**Reputation:** `reputation_update.update_project(project_id, now)` recalculates one completed
project's members; `reputation_engine.recalculate_all` (D92) recalculates everyone. The admin
recalculation endpoint and button are Phase 12's.

**What Phase 11 left to Phase 12:**
- the flag queue screen (47; nav marker moved to `phase: 12`), the contest queue and decisions,
  the UNFAIR_REVIEW dispute category (still 422, D189) and "remove review" as a dispute outcome;
- exclusions after a confirmed SELF_DEALING flag in Algorithm 1 (§9.2 step 3): the filter's
  input is still `self_dealing=False` in `services/bids.py` (`_bid_input`); the flags now exist
  but are admin-only under RLS, so the evaluation must read them as SYSTEM (a confirmed
  SELF_DEALING flag whose subjects include both the client and the developer);
- `external_reviews` verification by admins (A8 reads only VERIFIED rows; the table is Phase 3's).

