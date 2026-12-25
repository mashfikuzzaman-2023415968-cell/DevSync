# API

The contract is `docs/api/openapi.json` (generated from code; the gate fails on drift).
Regenerate with `make openapi`. Conventions: spec §10.1; contract rules: §10.4.

## Phase 0 endpoints
| Method | Path | Purpose | Auth |
|---|---|---|---|
| GET | `/api/v1/health` | Liveness | Public |
| GET | `/api/v1/health/ready` | DB, Redis, queue readiness | Internal network only (Nginx returns 404) |
| GET | `/metrics` | Prometheus metrics | Internal network only |

## Phase 1 endpoints
Accounts and authentication (spec §10.2 Auth, Me): `GET /captcha/challenge`, `GET /auth/csrf`,
`POST /auth/register`, `/auth/login`, `/auth/login/totp`, `/auth/logout`, `/auth/logout-all`,
`GET /auth/sessions`, `DELETE /auth/sessions/{id}`, `POST /auth/otp/send|verify`,
`/auth/email/verify|resend`, `/auth/password/forgot|reset|change`, `/auth/totp/setup|confirm`,
`/auth/recovery-codes/regenerate`, `/auth/step-up`, `GET|PATCH /me`, `GET /admin/session`.
Every state-changing request needs `X-CSRF-Token` (from `GET /auth/csrf`) and a same-origin
`Origin`. Public forms carry `captcha`, `website` (honeypot) and `started_at_ms`.

## Phase 2 endpoints
- `GET /public/stats` (public, cached 5 min; since Phase 15 `Cache-Control: private, no-cache` with an ETag, D471): live
  homepage numbers; a field is present only when it exists and is non-zero
  (`{"developers": 42}`). Aggregates come from the SECURITY DEFINER function `public_stats()`.
- `POST /client-errors` (public, CSRF + Origin, ≤ 8 KB, 10/min + 50/h per IP): frontend error
  summary `{message, stack?, path, kind: render|chunk|unhandled, request_id?}` → 204. Sanitized
  (control characters, query strings, secret-like strings) and logged; nothing is stored.

## Phase 3 endpoints
Profiles and evidence (Developer unless noted; every request body rejects unknown fields):
- `GET/PATCH /me/developer-profile` — headline ≤ 120, bio ≤ 2000, hours 1–80, GitHub username,
  IANA time zone, visibility `PUBLIC|CLIENTS_ONLY`; PATCH sends only changed fields (autosave).
- `PUT /me/skills` — replace the list: ≤ 20 `{skill_id, self_level 1–5}`, each skill once.
- `GET/POST /me/portfolio`, `PATCH/DELETE /me/portfolio/{id}`, `PUT /me/portfolio-order`
  (every id once) — ≤ 20 items, https links, ≤ 8 skills.
- `POST /me/portfolio/{id}/images` (multipart `file`, ≤ 5 per item),
  `DELETE /me/portfolio/{id}/images/{image_id}`.
- `GET/POST /me/certificates` (multipart `title`, `issuer`, `file`), `PATCH` (pending only),
  `DELETE /me/certificates/{id}` — status stays `PENDING` until an admin decides.
- `GET/POST /me/external-reviews` (multipart `source`, `rating`, `scale`, `project_date`,
  `file`; `rating_norm = rating / scale`), `DELETE /me/external-reviews/{id}`.
- `GET/PATCH /me/client-profile` (Client) — organisation, description, https website.
- `GET /skills` (any verified account) — the taxonomy.
- `GET /developers/{id}` (session) and `GET /public/developers/{id}` (public, rate limited) —
  visibility-filtered profile: skills, verified scores, portfolio with image ids, verified
  certificates; never email or phone. Hidden and missing look the same (404).

Files (D31, D32):
- `GET /files/{id}/download` (public; authorized in the `file_access` definer) → 302 to
  `/files/blob/{key}?t&n&e&s`, a 5-minute HMAC-signed link; the blob endpoint answers with
  `X-Accel-Redirect` and Nginx streams the bytes (attachment, nosniff, sandbox CSP).
  Uploads: 422 with `fields.file` for a refused file, 413 when too large, 429 after 20/hour.

Skill tests (Developer, D33):
- `GET /skill-tests` — each test with `last_score`, `next_attempt_at`, `open_attempt_id`.
- `POST /skill-tests/{id}/attempts` (10/hour) → 201 attempt: questions (text + 4 options, no
  answers), `deadline_at`, `server_now`; 409 `IN_PROGRESS` (with `attempt_id`) or
  `RETAKE_LOCKED` (with `next_attempt_at`).
- `GET /attempts/{id}` — scores an expired attempt as it stands.
- `POST /attempts/{id}/answer` `{question_id, choice 0–3}` → `{answered}`; 409 `EXPIRED`/
  `SUBMITTED` after the deadline or submit.
- `POST /attempts/{id}/submit` → `{score, correct, total, added_to_profile}`; 409 if submitted.

## Phase 4 endpoints — projects and the CPM planner (spec §10.2)

Clients own projects; drafts are private until published for bidding. All writes are CLIENT-only
and object-scoped (a foreign project → 404); reads are the owning client or an admin.

- `GET /projects` → the caller's projects (`ProjectListItem[]`). `POST /projects` → create a DRAFT
  (`ProjectCreate` → `ProjectOut`).
- `GET /projects/{id}` → `ProjectOut`. `PATCH /projects/{id}` → edit a DRAFT; requires an
  `If-Match: <version>` header (optimistic concurrency; stale → 409 `VERSION_CONFLICT`).
  `DELETE /projects/{id}` → delete a DRAFT.
- `PUT /projects/{id}/slots` → whole-set replace of skill slots (Σ count = team size, 2–10).
  `PUT /projects/{id}/milestones` → whole-set replace (Σ `share_bp` = 10000). `PUT
  /projects/{id}/dependencies` → whole-set replace of finish-to-start edges (acyclic; a cycle →
  422 with the cycle listed).
- `POST /projects/{id}/plan/preview` → run CPM on an unsaved plan (`PlanPreviewIn` →
  `CpmPreviewOut`: schedule, duration, all critical paths, warnings; no persistence). `GET
  /projects/{id}/plan` → the current/baseline schedule (`PlanOut`).
- `POST /projects/{id}/publish` → DRAFT → BIDDING after the §8 guards (verified payment method,
  ≥1 slot, shares = 100%, acyclic; `acknowledge_schedule_risk` required when CPM > deadline, D40);
  writes plan baseline v1. `POST /projects/{id}/extend-bidding` → extend the bidding deadline
  (capped). `POST /projects/{id}/cancel` → cancel with a reason (owner or admin).
- `POST /me/payment-method/verify` → mark the client's simulated payment method verified (D39;
  CLIENT-only, idempotent).

## Phase 5 endpoints — marketplace, sealed bids (spec §10 Marketplace/Bids, §9.2)

Marketplace is developer-only and read-only; it never returns any bid data (sealed, §14.5).

- `GET /projects/search?q=&skills=&budget_min=&budget_max=&deadline_max=&team_size=&sort=&cursor=&limit=`
  → cursor page of project cards. Full-text (`plainto_tsquery`) over title+summary; whitelisted
  filters (unknown params → 422); `sort ∈ {newest, budget, deadline}`. `GET /projects/recommended`
  → projects matching the developer's skills (§9.16). (Developer.)
- `GET /public/projects` · `GET /public/projects/{id}` → the public marketplace: open projects with
  limited columns and, for one project, its slots; never any bid data. (Anyone.)
- `POST /projects/{id}/bids` → place a sealed bid (one standing bid per project; only while
  BIDDING, else 409 `INVALID_STATE`; at most 30 open bids per developer, else 409
  `LIMIT_REACHED`, §14.8). `GET /me/bids?project_id=&status=&cursor=&limit=` → cursor page of my
  bids, newest first. `GET /bids/{id}` → one of my bids with its project, the actions still open
  and, while bidding is open, how it stands against the project's requirements.
  `PATCH /bids/{id}` · `DELETE /bids/{id}` (withdraw), both with `If-Match: <version>` (stale →
  409 `VERSION_CONFLICT`). All developer-owned; another developer's bid is 404. (Developer.)
- `POST /projects/{id}/bids/eligibility` → dry-run Algorithm 1 for the bid sheet's live preview
  (per-constraint pass/fail + reason; not persisted, D45). (Developer.)
- `GET /projects/{id}/bids` → all bids on the caller's own project with reputation (C, P) and the
  eligibility verdict + reasons, slot coverage, relaxations and the too-few flag. (Client, own;
  admin.)

## Phase 6 endpoints — reputation (spec §10.2 Reputation, D101)

- `GET /developers/{id}/reputation` → the six parameters (`omega`, `x`, `xm`, `beta`, `mu`, `t`),
  `competency`, `performance` (0–1, 3-place decimal strings), `completed_projects`,
  `distinct_clients`, `is_newcomer`, `seeded`, `simulated`, per-skill competency and — for the
  developer themself while a newcomer — `newcomer` (verified items, evidence domains, the default
  quality, the threshold). Follows the profile's visibility: hidden, unknown or non-developer ids
  are 404. (Any active signed-in user.)
- `GET /me/reputation/history?cursor=&limit=` → my completed projects, newest first, each with
  its changes (`parameter`, `old`, `new`, `raw_new`, `capped`, `reason` — one plain sentence).
  Cursor page (§10.1), `limit` 1–100. (Developer, own.)
- No endpoint writes reputation: it is computed by the `reputation.recalculate_all` job from the
  stored histories (`make reputation-recalculate`; the admin endpoint arrives in Phase 12, D92).

## Phase 7 endpoints — team formation and jobs (spec §10.2 Formation, §10.3; D106–D110)

- `POST /projects/{id}/formation-runs` (client, own FORMING project; `Idempotency-Key`; quota
  `ratelimit.formation_run` 10/h; one run at a time per project) — body `preset`
  (`balanced|quality|fast|budget`), optional `weights` {competency, teamwork, time, cost} 0–1
  (normalised; all zero is 422), `min_newcomers` 0–2, optional `min_performance` /
  `min_competency` (≥ the D54 floor). Any other field (`seed`, `status`, `result`, …) is 422.
  → 202 `{run_id, job_id, status, progress}`. 409 `INVALID_STATE` when not FORMING or no eligible
  bids, 409 `LIMIT_REACHED` while a run is in progress, 503 when the queue is down.
- `GET /projects/{id}/formation-runs` (client own, admin) → the runs, newest first, up to 50
  (`id, status, preset, min_newcomers, fitness, optimal, price_paisa, confirmed, …`).
- `GET /formation-runs/{id}` (client own, admin) → params, seed, `result` (team with each
  member's contribution, fitness, price/budget and finish/deadline shares, risks, deciding term
  and runner-up difference, exact verification, fairness with the cost of fairness, top three
  teams, convergence, relaxations), `can_confirm`, `confirmed`.
- `POST /formation-runs/{id}/confirm` (client own) → `{team_id, project_status: TEAM_PENDING,
  members, invitations_sent}` (`true` from Phase 8: the invitations go out at once, D123); 409 when the project isn't FORMING, the run has no team, or
  a chosen bidder withdrew.
- `POST /formation-runs/{id}/verify` (admin, step-up; others 404) → 202; re-runs the frozen
  inputs and records `admin_verification.reproduced` on the run.
- `GET /admin/formation-runs?cursor=&limit=` (admin) → cursor page of every run.
- `GET /bids/{id}/explanation` (the bidder; admin) → why the bid was not selected: `reasons`,
  `main_gap` (`comp|team|time|cost`), `hint`, `gap`, `price_counterfactual_paisa`, and `compare`
  (the selected bid's days and price in that slot — never who). 404 until a team was confirmed
  without the bid (or for anyone else's bid).
- `GET /jobs/{id}` (requester, admin) → `{id, type, status, progress, error_code, created_at,
  started_at, finished_at}`; others' jobs and system jobs 404.
- `GET /jobs/{id}/events` (requester, admin) → `text/event-stream`: a `status` event, then
  `progress` events with `id` (resume with `Last-Event-ID`), a heartbeat comment every 20 s, the
  end on a final status or after 30 min. 403 `CSRF_FAILED` for a foreign `Origin` or a
  cross-site `Sec-Fetch-Site`, 429 for a fourth open stream.

## Phase 8 endpoints — invitations, team lead, team repair (spec §10.2 Teams; D118–D138)

Every body is a `StrictRequest`: unknown fields (`is_lead`, `status`, `price_paisa`,
`expires_at`, `is_replacement`, `team_id`, …) are 422. Reasons are 20–500 characters (a decline's
reason is optional, up to 500). Ids that aren't yours are 404, never 403.

- `GET /projects/{id}/team` (the client, the team's INVITED/ACTIVE/COMPLETED members, admin;
  others 404) → role-shaped (D130): the client's view (`view: "client"`) has each member's price,
  days, invitation with `expires_at`, `fully_booked`, the lead `recommendation` with its reason,
  `can_choose_lead`, `can_start`, `start_blockers` (plain sentences), lead-change and removal
  requests and the open `repair`; a member's view (`view: "member"`) has names, slots, the lead,
  reputation 0–1 and weekly hours — nobody's price or days — and only their own requests.
- `POST /invitations/{id}/accept` · `/decline` (the invitee; others 404) — body for decline
  `{reason?}`. 409 `INVALID_STATE` when unsent, answered or expired; 409 `UNAVAILABLE` when
  accepting would put the developer over their weekly hours (CONFIRMED reservations on other
  projects overlapping the period, D124), with the sentence naming the free hours. A decline
  opens a repair (below).
- `POST /projects/{id}/team/lead` (client; `If-Match`) — `{member_id, reason?}`: an ACTIVE member
  who hasn't declined the role; after the start a reason is required (a lead change).
- `POST /projects/{id}/team/lead/decline` (the lead) — before or after the start; the client
  sees the next recommendation.
- `POST /projects/{id}/lead-change-requests` (an ACTIVE non-lead member) — `{reason,
  suggested_member_id?}`; one PENDING per member, at most 3 a week per team (D132) → 201.
  `POST /lead-change-requests/{id}/approve` · `/reject` (client; reject needs `{reason}`),
  `/withdraw` (the requester).
- `POST /projects/{id}/start` (client; `If-Match`) — TEAM_PENDING → IN_PROGRESS when every place
  is accepted and a lead chosen: start date = max(planned, today in Dhaka), reservations shifted
  and re-checked (409 `UNAVAILABLE` naming the member, nothing changed), root milestones ACTIVE,
  baseline `approved_by_lead`, the team notified (D118, D119). Otherwise 409 with
  `allowed_actions`.
- `GET /projects/{id}/repair` (client, admin; developers 404) → the latest proposal:
  `status` (`COMPUTING`, `READY`, `NO_CANDIDATES`, `CHOSEN`, `SUPERSEDED`, `CANCELLED`), the open
  slot, up to three `candidates` (name, newcomer, competency, teamwork, price, days, fitness, team
  price, `impact` {affected milestones, baseline/new days, delay, budget delta}), `reasons`
  (`NO_BIDS_FOR_SLOT`, `REMAINING_BUDGET_TOO_LOW` with `shortfall_paisa`, `NONE_AVAILABLE`, the
  note `NEWCOMER_MINIMUM_RELAXED`), `job_id` (follow it at `/jobs/{id}/events`).
- `POST /repair-proposals/{id}/choose` (client) — `{bid_id}` from the proposal's candidates: the
  bid becomes SELECTED, a replacement member is invited for 48 h with a TENTATIVE reservation.
- `POST /projects/{id}/slots/{slot_id}/reopen` (client) — from a `NO_CANDIDATES` proposal: the
  place takes bids for 48 h (at most twice, D126); a developer with a standing bid on the project
  can't bid again (D137). When the window closes the repair runs again.
- `POST /projects/{id}/budget` (client; `If-Match`) — `{budget_paisa}` ≥ the current budget plus
  the shortfall; audited old/new; the repair runs again (D127).
- `POST /team-members/{id}/leave` (that member) — `{reason}`; a lead leaving brings a new
  recommendation; the place opens for repair.
- `POST /team-members/{id}/removal-requests` (client) — `{reason, basis: INACTIVITY|DISPUTE}`;
  409 until Phase 9 supplies the inactivity signal (D121). `GET /admin/removal-requests`,
  `POST /admin/removal-requests/{id}/approve|reject` (admin, step-up; others 404).
- `GET /me/invitations` (developer) → `{invitations, memberships}`; `GET /me/teams` (client) →
  one row per team with accepted/places, the lead and `needs_attention` (`REPAIR_OPEN`,
  `INVITATION_EXPIRING`, `FULLY_BOOKED`, `CHOOSE_LEAD`).
- `GET /notifications?cursor=&limit=` → your notifications, newest first (cursor page);
  `GET /notifications/unread-count` → `{unread}`; `POST /notifications/{id}/read` (own only,
  else 404); `POST /notifications/read-all` → `{marked}` (D122). `link_path` is a validated
  in-app path or null.
- Marketplace: a project with a reopened place is listed while the window is open, with
  `open_places`; its detail marks the slot `reopened` (D126).
- Test-only (`DEVSYNC_ENV=test`, not in the schema, D133): run a repair now, run
  `lifecycle.expire` now, set an invitation's `expires_at`.

## Phase 9 endpoints — the workspace and monitoring (spec §10.2; D141–D177)

The workspace's participants are the project's client and its ACTIVE (reading: also COMPLETED)
members. Anyone else, former members included, gets 404. Admins get 403 on conversations and
files until Phase 12, and read monitoring. Writing needs the project `IN_PROGRESS` (409
otherwise). Every body is a `StrictRequest`; ids that aren't yours are 404.

- **Tasks** (D143, D172):
  - `GET /projects/{id}/tasks?status=&milestone_id=&assignee_id=&mine=&cursor=&limit=` and
    `GET /milestones/{id}/tasks` → `Page[TaskCard]`, in board order;
  - `GET /tasks/{id}` → `TaskDetail`, with `can_move_to` and the reason for each refusal;
  - `POST /milestones/{id}/tasks` (the lead);
  - `PATCH` and `DELETE /tasks/{id}` (the lead; `If-Match` required). Done tasks, and tasks with
    evidence, can't be deleted (D173).
- **Moves:** `POST /tasks/{id}/move` (the assignee or the lead; `If-Match` required) —
  `{status, after_id?, before_id?}`. Refusals, all 409: one step at a time (`ONE_STEP_ONLY`); the
  milestone must be ACTIVE (`MILESTONE_NOT_ACTIVE`); `DEPENDENCIES_NOT_DONE` or `DEPENDENTS_DONE`,
  with `fields.tasks` naming them. The client gets 403.
- **Dependencies:** `POST /tasks/{id}/dependencies` `{depends_on_task_id}` and
  `DELETE /tasks/{id}/dependencies/{other}` (the lead). Same milestone only; a cycle is 409
  `DEPENDENCY_CYCLE`, with `fields.cycle` listing the titles in order.
- **Evidence:** `POST /tasks/{id}/evidence` (the assignee or the lead) — `{kind: LINK|PR|FILE|
  SCREENSHOT, url? | file_id?, note?}`. Links must be `https://` and are never fetched; a PR must
  be a GitHub pull request URL. FILE and SCREENSHOT name one of this project's files (an image for
  a screenshot). Evidence is append-only.
- **Check-ins** (D145):
  - `GET /projects/{id}/checkins?cursor=` → the feed, newest week first, plus `this_week`
    `{week_start, due_at, posted, missing}`;
  - `POST /projects/{id}/checkins` (ACTIVE members) — `{done, next, blockers?, confidence 1–5}`.
    One per member per week (409 `CHECKIN_EXISTS`); on time until Tuesday 23:59:59 Asia/Dhaka.
- **Comments** (D146):
  - `GET /comments?target_type=TASK|MILESTONE|CHECKIN&target_id=`;
  - `POST /comments` — `{target_type, target_id, body ≤ 4000, mention_ids ≤ 10, reply_to_id?}`;
    mentions of non-participants are dropped;
  - `PATCH /comments/{id}` (the author, within 15 minutes; 409 `EDIT_WINDOW_CLOSED` after);
  - `DELETE /comments/{id}` (soft).
- **Discussion:**
  - `GET` and `POST /projects/{id}/threads` — `{title 3–120, body, mention_ids}`; the body is
    the first post;
  - `GET` and `POST /threads/{id}/posts`;
  - `PATCH` and `DELETE /posts/{id}`, with the comment rules.

  Comments, threads and posts share 60 an hour.
- **Files** (D147, D175):
  - `POST /projects/{id}/files` (multipart `file`) — PDF up to 10 MB, text or Markdown up to
    1 MB, or a PNG, JPEG or WebP image (re-encoded). Any other type is 422, by its content. Over
    the size is 413. Limits: 20 uploads an hour and 500 MB a day (429 with `Retry-After`); 503
    when the budget can't be checked;
  - `GET /projects/{id}/files?cursor=` → `Page[ProjectFile]`, with the tasks that use each file;
  - `DELETE /files/{id}` (the uploader or the lead; soft);
  - downloads stay on `GET /files/{id}/download`.
- **Monitoring** (D151, D152):
  - `GET /projects/{id}/dashboard` → `DashboardForClient` (the budget included) or
    `DashboardForMember` (no money). It carries progress, schedule, forecast and deadline
    impact, health, overall risk, top risks, the next milestone and task counts. 409 before the
    start.
  - `GET /projects/{id}/risks?status=OPEN|RESOLVED` — worst first. Members never see BUDGET or
    AUTO_APPROVAL_SOON.
  - `GET /projects/{id}/activity?cursor=` — plain sentences built from the evidence events.
  - `GET /projects/{id}/evidence` — per-member facts.
  - The plan (`GET /projects/{id}/plan`) gains `forecast`, and members can read it.
- **My projects:** `GET /me/projects?state=active|completed&cursor=` (developers; clients 403) →
  `Page[MyProject]` `{project_id, title, status, role, is_lead, progress_pct, next_deadline,
  next_milestone, overall_risk, health}`.
- **Notifications** (D153, D162–D164, D176):
  - `GET /notifications/stream` — Server-Sent Events of `{id, type, title}`:
    - same-origin only: a foreign `Origin` or a cross-site `Sec-Fetch-Site` is 403;
    - the fourth open stream (jobs included) is 429;
    - `Last-Event-ID` replays newer notifications (at most 50);
    - a heartbeat every 20 s; it ends after `SSE_MAX_SECONDS`.
  - `GET /notification-preferences` → each §12 row `{category, label, in_app, email,
    email_available}`.
  - `PUT /notification-preferences` `{items: [{category, in_app, email}]}` — only the rows sent
    change. An unknown row, a row listed twice, or email on a row without one is 422.
- Test-only: run the monitoring evaluation or the check-in reminders as of a given time.


## Phase 10 endpoints — deliverables, escrow and payments (spec §10.2 Money, Milestones; D180–D221)

Amounts are integer paisa in fields ending `_paisa` (`int64`). Money request fields are strict
integers: a float, a string or a boolean is 422 (D179). Every body is a `StrictRequest`, so an
unknown field (`balance_paisa`, `status`, `policy`, …) is 422. Ids that aren't yours are 404.
Writes that move money take an `Idempotency-Key` (uuid): a replay returns the stored response,
the same key with another body is 409 `IDEMPOTENCY_CONFLICT`, and a fresh key after the action
is 409 `INVALID_STATE`. Responses are `Cache-Control: no-store`.

- **Wallet** (D183):
  - `GET /wallet` → `{balance_paisa, can_deposit}` (clients and developers; an admin's is 404);
  - `GET /wallet/transactions?cursor=&limit=` → your own entries, newest first;
  - `POST /wallet/deposit` (clients; `Idempotency-Key`) `{amount_paisa}`: ৳100–৳10,00,000 a
    time, 20 a day (429 `DEPOSIT_LIMIT`), at most ৳20,00,00,000 in the wallet.
- **The start** (D184): `POST /projects/{id}/start` (the client; `If-Match`, `Idempotency-Key`)
  `{expected_total_paisa, bonus_pool}` funds the first milestones and the optional bonus pool in
  the same transaction as the start. A different total is 409 `AMOUNT_CHANGED`; a short wallet
  is 409 `INSUFFICIENT_FUNDS` with `shortfall_paisa`.
- **Payments** (D181, D217, D220): `GET /projects/{id}/payments` (participants, admins) →
  `PaymentsForClient` or `PaymentsForMember`. Each milestone has its stage, escrow G/F/A, the
  pending round, the frozen reason and the caller's `can_fund`, `can_submit`, `can_review` and
  `can_open_dispute`; the bonus pool; role-shaped payouts. While the project waits to start, the
  client also gets the `start_quote`.
- **Funding:** `POST /milestones/{id}/escrow/fund` (the client; `Idempotency-Key`)
  `{expected_gross_paisa}` → `EscrowOut`.
- **Review** (D185, D186):
  - `GET /milestones/{id}/submissions` → every round, newest first, with `server_time`;
  - `POST /milestones/{id}/submissions` (the lead) `{description, evidence_ids[]}`: only a funded
    milestone in progress or with changes requested (409 `ESCROW_NOT_FUNDED`, `INVALID_STATE`);
  - `POST /submissions/{id}/request-changes` (the client) `{reason, comment}`;
  - `POST /submissions/{id}/approve` (the client; `Idempotency-Key`) `{rating 1–5, comment?}` →
    `ApprovalOut` (payouts by the payment policy; `held` while a split is disputed).
  - Without a review, the milestone approves itself at 4 stars after `pay.auto_approve_days`.
- **Splits** (D187):
  - `GET /milestones/{id}/split` → shares, the suggestion, who agreed, the deadline and flags;
  - `POST /milestones/{id}/split` (the lead; `If-Match` when proposing again)
    `{shares: [{member_id, share_bp}]}` summing to 10,000 (422 `SPLIT_INVALID`); 5 proposals;
  - `POST /splits/{id}/agree` and `POST /splits/{id}/object` `{reason}` (the split's members;
    `If-Match`). An objection opens the dispute hold.
- **Disputes** (D189, D212): `POST /disputes` `{category, milestone_id, claim, requested_outcome}`
  (MILESTONE_QUALITY by the client on a submitted milestone; PAYMENT_SPLIT by a split member;
  others 422 until Phase 12; 5 a day) and `GET /disputes/{id}` (the parties, admins).
- **Earnings** (D191, D216; developers): `GET /me/earnings?project_id=&from=&to=&cursor=&limit=`
  → available, pending (an estimate), this month and the history; `GET /me/earnings.csv` (the
  same filters; formula-safe text).
- **Reviews waiting** (D215; clients): `GET /me/awaiting-approval` → submitted milestones,
  soonest automatic approval first, with `server_time`.
- The dashboard's budget now shows the escrow figures (D193, D205). The activity feed gains the
  `milestone.*` and `split.*` sentences.
- Test-only: `POST /__test__/ledger/verify`, and `/__test__/lifecycle/expire` takes `as_of`
  (D195).

Error envelope: `{"error": {"code", "message", "fields"?, "request_id"}}`.

## Phase 11 endpoints — reviews, reputation, post-mortem (spec §10.2 Reviews, Reputation; D224–D247)

| Method and path | Who | Notes |
|---|---|---|
| GET `/projects/{id}/reviews/pending` | participants, admins | The window, "N of M submitted", whether reviews are revealed, your pending reviews (D247). 409 before the window opens. |
| POST `/projects/{id}/reviews` | the reviewer on an expected pair | Typed `scores` per kind (all categories, integers 1–5), `overall`, optional `comment` ≤ 2000. 404 off the list, 409 `REVIEW_EXISTS`, 409 `INVALID_STATE` after the window, 422 for any other field (`weight`, `flags`, `status`…), 429 (`ratelimit.review`). The last expected review reveals all and completes the project. |
| GET `/projects/{id}/reviews` | participants, admins | Your own reviews before the reveal; every revealed review after it, with neutral weight reasons (D229). |
| POST `/reviews/{id}/contest` | the reviewee | Within `review.contest_days` of the reveal; reason 20–2000; ≤ 10 evidence ids of this project. 409 `CONTEST_EXISTS` / `INVALID_STATE`. |
| GET `/projects/{id}/post-mortem` | participants, admins | `PostMortemForClient` (with the budget) or `PostMortemForMember` (own payments only). 409 before COMPLETED. |
| GET `/clients/{id}/reputation` | any signed-in user | Smoothed stars for display, completed projects, rates; "new client" before the first completion. |
| GET `/me/client-analytics` | clients | Screen 28: on-time rate, spend vs budget, revisions per milestone, ratings given. |

`GET /me/reputation/history` items gain `project_id` and `contribution` for PLATFORM projects;
`ProjectDetail.client` gains `reputation` (no ids). Test-only (`DEVSYNC_ENV=test`, D239): POST
`/__test__/projects/{id}/review-window`, `/__test__/projects/{id}/reputation-update`,
`/__test__/integrity/scan`; `/__test__/lifecycle/expire` now also closes review windows.

## Phase 12 endpoints — disputes and the admin console (spec §10.2 Disputes, Admin; D265–D306)

Every `/admin/*` route answers 404 to anyone who isn't an ACTIVE admin with a TOTP-verified
session (D270). "S" = step-up: 403 `STEP_UP_REQUIRED` until `POST /auth/step-up` within
`security.step_up_minutes`. Reasons are 20–2000 characters unless noted.

**Disputes (parties)**

| Method and path | Who | Notes |
|---|---|---|
| POST `/disputes` | client or team member per category (D266) | `category`, `milestone_id?`, `review_id?`, `project_id?`, `subject_user_id?`, `claim`, `requested_outcome`. Opens straight into EVIDENCE with the snapshot (D267); freezes the escrow / holds the submission; MEMBER_LEFT puts the project ON_HOLD. 409 if one is already open on that milestone or review, or while ON_HOLD (D289); 429. |
| GET `/disputes/{id}` | parties (party view), participants (observer view), admins | 404 otherwise. |
| GET `/me/disputes` · GET `/projects/{id}/disputes` | your own cases · participants | Cursor lists (D292). |
| GET `/disputes/{id}/evidence/{kind}` | parties | One snapshot kind, party view (D293); hidden reviews never included (D271). |
| POST `/disputes/{id}/statements` | parties, EVIDENCE only | Body 1–4000, ≤ 10 live file ids of the project; ≤ 20 per party (D290). The last party's statement moves the case to UNDER_REVIEW. |
| POST `/disputes/{id}/withdraw` | the opener, OPEN/EVIDENCE, not a cancellation case | `Idempotency-Key` (D295). Undoes the hold exactly (clock resumed, fresh split window). |

**Admin**

| Method and path | S | Notes |
|---|---|---|
| GET `/admin/disputes` · `/{id}` · `/{id}/evidence/{kind}` | – | Queue (status, category, age, amount); admin view. |
| POST `/admin/disputes/{id}/preview` | – | Outcome → postings in paisa, state changes, `preview_hash` (SHA-256 of canonical JSON, D291). 422 lists the outcomes allowed for the case. |
| POST `/admin/disputes/{id}/resolve` | ✓ | Outcome + reason + `preview_hash`, `Idempotency-Key`. 403 for a party; 409 `PREVIEW_STALE` / `INVALID_STATE`. One `DISPUTE_PARTIAL` transaction (D268). |
| GET `/admin/flags` · `/{id}`; POST `/{id}/confirm` (S, optional sanction) · `/{id}/dismiss` | confirm ✓ | Not for a subject of the flag (403). |
| GET `/admin/contests` · `/{id}`; POST `/{id}/decide` | ✓ | UPHELD invalidates the review; resolves its dispute too. 409 while the dispute is collecting evidence. |
| GET `/admin/alerts` · `/{id}`; POST `/{id}/resolve` | – | Job failures, lockouts, unresolved disputes, approval spikes (D274). |
| GET `/admin/users` · `/{id}`; POST `/{id}/suspend` · `/{id}/restore` | ✓ | Reason 20–500; not yourself, never the last admin (403). |
| POST `/admin/admins` | ✓ | Email + name → 202, same answer whether or not the email exists. |
| GET `/admin/verifications`; POST `/admin/certificates/{id}/verify\|reject`, `/admin/external-reviews/{id}/verify\|reject` | – | D294. |
| GET `/admin/projects` · `/{id}`; POST `/{id}/cancel` | ✓ | `Idempotency-Key`; refunds unspent escrow; 409 names what must happen first (D276). |
| GET `/admin/dashboard` | – | Counts, queues, fairness of the last 30 days. |
| GET `/admin/analytics/fairness?from&to`; POST `/admin/analytics/simulate`; GET `/admin/analytics/simulations` | – | Dhaka dates; E3 simulation as a job (D280). |
| GET `/admin/settings` (ETag) · PUT (`If-Match`, reason) · `/history` · `/diff?a&b` | PUT ✓ | 428 without `If-Match`, 409 when stale (D277). |
| GET `/admin/audit` · `/admin/audit.csv` · `/admin/audit/verify` | – | Filters by Dhaka day; CSV is spreadsheet-safe. |
| GET `/admin/reputation/{user_id}`; POST `/admin/reputation/recalculate` | ✓ | One developer or everyone, as a job; 409 while one runs (D279, D305). |
| GET `/admin/payments/summary` · `/admin/ledger/transactions[/{id}]` · `/admin/users/{id}/wallet`; GET/POST `/admin/ledger/verify` | – | Read-only money views. |
| `/admin/skills` (GET, POST, PATCH) · `/admin/question-bank` (GET, `.csv`, PATCH, approve, retire, `import/preview`, `import`) · `/admin/coding-challenges` (GET, POST, PATCH) | – | CSV ≤ 1 MB, all-or-nothing; skills are never deleted, challenges have no delete (D281, D306). |

**Your data (D282)**

| Method and path | Who | Notes |
|---|---|---|
| POST `/me/export` · GET `/me/export` | self | 202 queues a ZIP (two a day, 429 after); status with a fresh download link; deleted after 24 h. |
| POST `/me/delete` | self | Password, `confirm: "DELETE"`, `forfeit_paisa` equal to the wallet balance; S for admins; 409 with the reason while work, escrow or a dispute is open, or for the last admin. 204 and signed out everywhere. |

`RemovalRequestIn` gains `dispute_id`. Test-only (`DEVSYNC_ENV=test`): POST
`/__test__/step-up/expire`, POST `/__test__/integrity/flags` (R1/R3 on your own project), GET
`/__test__/totp` gains `offset` (−1…1, D288), POST `/__test__/projects/{id}/review-window` gains
`milestones` (≤ 20 per call); `/__test__/lifecycle/expire` also moves expired evidence periods to
UNDER_REVIEW. Each has an API test.

## Phase 13 endpoints — coding challenges and GitHub evidence (spec §10.2, §14.12; D308–D362)

Ids in paths are UUIDs. "T" = the window token in `X-Attempt-Token` (403 when it is missing, wrong
or replaced by another window). Judging is a job: follow `GET /jobs/{id}`, then read the attempt.

**Coding (developers)**

| Method and path | T | Notes |
|---|---|---|
| GET `/coding-challenges` | – | Each skill with whether a scored session is offered, the next allowed date and the last score; the practice challenges; the open session. Scored problems are never named. |
| GET `/coding-challenges/{id}` | – | An active practice challenge with its sample tests; 404 for a scored or inactive one. |
| POST `/coding-challenges/{id}/runs` | in a session | 202. `source` ≤ 64 KB, `stdin` ≤ 16 KB. Sample tests only. 30 an hour, one at a time (409). |
| POST `/coding-assessments` | – | 201 with the token. `skill_id`, `accept_rules: true`, `rules_version`. The server picks the problem. 409 while another assessment is open or before the next date; 403 without both contacts verified, or 180 days after a confirmed similarity flag. |
| POST `/coding-challenges/{id}/submissions` | ✓ | 202. One per session, final; accepted until 5 s after the deadline. 10 an hour. |
| GET `/coding-attempts/{id}` | – | Its developer and admins. The problem while the session is open, then the result: score, sample results, and how many hidden tests passed. |
| POST `/coding-attempts/{id}/resume` | – | A new token; the old window stops writing. |
| PUT `/coding-attempts/{id}/autosave` | ✓ | The code and the two counters; 6 a minute. |
| POST `/coding-attempts/{id}/focus-events` · `/heartbeat` | ✓ | Leaves, time left, whether it ended. The third leave ends and submits. |

**GitHub evidence**

| Method and path | Who | Notes |
|---|---|---|
| GET `/projects/{id}/github` | participants, admins | The link, the sync state, each member's counts, logins that match nobody. |
| PUT `/projects/{id}/github` | client, team lead | `repo_url`: exactly `https://github.com/<owner>/<repo>`, or null. Another repository deletes the old one's data. |
| POST `/projects/{id}/github/sync` | participants, admins | 202. Once every 10 minutes per project, and not before GitHub's own limit ends (429). |

**Admin**

| Method and path | Step-up | Notes |
|---|---|---|
| GET, PUT `/admin/coding-challenges/{id}/tests` · `/solution` | – | 409 while the challenge is active or a session on it is open (D345). |
| POST `/admin/coding-challenges/{id}/verify` · `/activate` · `/deactivate` | – | Activation needs a verification of exactly the current tests. |
| GET `/admin/coding-attempts` · `/{id}` · `/{id}/snapshots/{seq}` | – | The review queue; one session with its signals, hidden verdicts, saved versions and matches. |
| POST `/admin/coding-attempts/{id}/review` · `/void` | void ✓ | `reason` 20–500 characters. Voiding removes the evidence and frees the slot. |

Changed: a split has `suggestion_uses_prs`; coding challenges have `purpose` and `duration_minutes`;
a dispute's `GITHUB` evidence has items. Test-only: POST `/__test__/coding/judge-pending`,
`/__test__/github/sync/{project_id}`.

## Phase 14 endpoints — fair work and client trust (spec §25.10; D366–D447)

Conventions as before: `StrictRequest` bodies (unknown fields → 422), `ErrorResponse` for
401/403/404/409/422/429, 404 for an object that isn't yours and for admin routes to non-admins.
**SU** = step-up (authenticator code within 10 minutes), **G** = refused with 403
`POLICY_ACCEPTANCE_REQUIRED` until the user has accepted the versions in effect (D415; reads, the
policy routes, export, deletion and appeals are never gated). A suspended account reaches only the
restricted-mode allow-list (403 `ACCOUNT_SUSPENDED` elsewhere, D403).

**Policies and acceptance** (public reads)

| Method and path | Who | Notes |
|---|---|---|
| GET `/policies` · `/policies/{kind}` · `/policies/{kind}/versions/{n}` | anyone | Sections, SHA-256, effective date, legal-review status. `/download` gives `text/plain`. |
| GET `/me/policy-status` · POST `/me/policy-acceptances` | session | 409 `POLICY_VERSION_OUTDATED` when the versions sent aren't the ones in effect. 10 an hour. |
| GET, POST `/admin/policies`; GET, PATCH `/admin/policies/{id}` | admin, G | A draft copies the version in effect; 409 when it isn't a draft. |
| POST `/admin/policies/{id}/publish` · `/legal-review` | admin, SU, G | `effective_at` ≥ now; a material change ≥ 14 days ahead. A test never publishes one in effect (§25.16). |

**Agreement, plan changes, payments timeline**

| Method and path | Who | Notes |
|---|---|---|
| GET `/projects/{id}/agreement` · `/versions` · `/versions/{n}` | participants, bidding developers, admins | Terms, SHA-256, status, who accepted and who is awaited. |
| PATCH `/projects/{id}/agreement` | client, G | While bidding; writes a new version. |
| POST `/projects/{id}/agreement/accept` | client, members, G | `{version}`; 409 when outdated. Invitations carry the version too. |
| GET, POST `/projects/{id}/plan-changes` | read: participants; write: client or lead, G | `EXTEND_MILESTONE` or `CHANGE_ORDER` (its own price, deliverables, criteria). One pending at a time (409). 5 per project a day. |
| POST `/plan-changes/{id}/approve` · `/reject` · `/withdraw` | the other side; the proposer | G, `Idempotency-Key`; 409 once answered or expired. |
| GET `/projects/{id}/payments/timeline` | client and lead: everything; a member: their own payouts | Every funding, release, refund and decision. |

**Client trust**

| Method and path | Who | Notes |
|---|---|---|
| GET `/clients/{id}/profile` · `/reputation` · `/reputation/history` · `/reviews` · `/payment-records` | signed in | Stars ("New client" without reviews), categories, payment counts, would-work-again from 3 answers; no amounts. |
| POST `/reviews/{id}/response` | the reviewed client, G | Once, within 30 days, 20–1000 characters; 422 `CONTENT_REJECTED` for contact details, secrets or ID numbers. 10 a day. |
| GET, PUT `/me/search-preferences`; `/projects/search` filters | developer | `client_min_rating` (1.0–5.0 by 0.5), `client_min_projects` (0–50), `client_no_open_disputes`, `include_new_clients`. |

**Disputes, offers, appeals** (parties)

| Method and path | Who | Notes |
|---|---|---|
| POST `/disputes` | participant, G | Category, the item it is about, description 50–4000, 1–20 events, the outcome wished for, up to 10 project files. One open case per milestone (409). 5 a day. |
| GET `/disputes/{id}` · `/evidence/{kind}`; GET `/me/disputes`, `/projects/{id}/disputes` | parties, admins | Others on the project see the state only. |
| POST `/disputes/{id}/statements` · `/escalate` · `/withdraw` · `/accept-decision` | party | Stage rules as §25.6 (409 `INVALID_STATE`). |
| GET, POST `/disputes/{id}/offers`; POST `…/offers/preview` | party | One open offer; `preview_hash` must still match (409 `PREVIEW_STALE`). 5 per case a day. |
| POST `/offers/{id}/accept` · `/decline` · `/withdraw` | the other party; the offerer | `Idempotency-Key`; accepting settles the case and moves the money once. |
| GET, POST `/disputes/{id}/appeals`; POST `/appeals/{id}/withdraw` | party | Within 7 days of the decision (409 `APPEAL_WINDOW_CLOSED`); grounds ≥ 50. 3 a day, shared with sanction appeals. |

**Admin: cases and appeals**

| Method and path | Who | Notes |
|---|---|---|
| GET `/admin/disputes` · `/overview` · `/{id}` · `/{id}/evidence/{kind}`; GET `/admin/decision-templates` | admin | Counts by stage, overdue, appeals waiting. |
| POST `/admin/disputes/{id}/claim` · `/recuse` · `/senior-review`; `/assign` (senior) | admin, G | `{no_conflict: true}`; 403 `CONFLICT_OF_INTEREST` names the rule (party, member, opener, reporter, decider, investigator). |
| POST `/admin/disputes/{id}/info-requests`; GET, POST `/notes` | the investigator | Notes are admin-only (RLS). |
| POST `/admin/disputes/{id}/decision/preview` · `/decision` | the investigator; decide SU, `Idempotency-Key` | The full record; held money waits for the appeal window. |
| POST `/admin/disputes/{id}/escalate-misconduct` · `/close` | investigator, senior | Close refuses while anything is pending (409 names it). |
| GET `/admin/appeals`; POST `/admin/appeals/{id}/claim` · `/decision/preview` · `/decision` | eligible senior; decide SU | Confirmed, changed, reversed or sent back once. |
| POST `/admin/disputes/{id}/resolve` · `/preview` | admin, SU | Phase 12 cases (`process_version = 1`) only (D409). |
| GET `/admin/disputes/{id}/manifest`; POST `…/verify` | admin (verify G) | Every record with its SHA-256; a mismatch raises one critical alert. |
| GET, POST `/admin/disputes/{id}/export` | senior, SU, G | 202; reason 50–1000; the ZIP's link lasts one hour; audited. |
| GET `/admin/retention/upcoming` | admin | Cases whose texts go in the next 30 days. |

**Sanctions and reports**

| Method and path | Who | Notes |
|---|---|---|
| GET `/me/sanctions`; POST `/me/sanctions/{id}/appeal` · `/appeal/withdraw` | the user | Reachable in restricted mode. |
| GET, POST `/admin/users/{id}/sanctions`; POST `/admin/sanctions/{id}/lift` | admin, SU, G; a ban needs a senior | Reason 50–2000, sections, six factors, ≤ 90 days. 409 `LAST_ADMIN`. |
| POST `/admin/users/{id}/senior` | senior, SU | The last senior can't be removed. |
| GET `/admin/sanction-appeals`; POST `…/{id}/claim` · `/decision` | eligible senior | Not the subject or the issuer. |
| POST `/reports`; GET `/me/reports` | session, G | Target visible to the reporter (404 otherwise), 20–2000 characters, ≤ 5 files. 5 a day; a threat is never restricted. |
| GET `/admin/reports` · `/{id}`; POST `/{id}/action` | admin, G; hide and sanction SU | Never a report the admin made or one about them. |
| POST `/admin/reviews/{id}/hide-comment` · `/admin/review-responses/{id}/hide` | admin, SU, G | Names the report and the rule. |

Changed: `POST /auth/register` takes `accept_policy`, `accept_role` and `policy_versions`
(instead of `accept_terms`); the login answer has `restricted`; request changes needs
`unmet_criteria`; a submission has `third_party_components`; DEV_TO_CLIENT reviews use the v2
categories and `would_work_again`; suspend and restore create and lift a sanction (SU);
`ACCOUNT_SUSPENDED` is 403 (was 401). Test-only: `seed/user` gains `accept_policies` and `senior`;
POST `/__test__/disputes/advance`, `/sanctions/expire`, `/client-trust/{user_id}/refresh`,
`/disputes/{id}/stage-deadline`, `/projects/{id}/agreement/accept-all`.

## Phase 15 — caching, ETags and outages (D454, D455, D470; no new routes)

- **ETags on the anonymous public reads:** `GET /public/stats`, `/public/projects` (the plain first
  page), `/public/projects/{id}` and `/public/developers/{id}` send a strong `ETag` (SHA-256 of the
  body) with `Cache-Control: private, no-cache`; a request with a matching `If-None-Match` (weak
  comparison, `*` and lists accepted) gets `304 Not Modified` with no body and the same security
  headers. `/public/projects/{id}` and `/public/developers/{id}` also send `Vary: Cookie` (a
  signed-in caller gets a part of their own: the client's name, or the developer's own extras). Every signed-in route stays `Cache-Control: no-store` with no ETag.
- **Outages:** when Redis or the database can't be reached, any route answers `503` with the
  standard error body, `code: "DEPENDENCY_UNAVAILABLE"` and the request id; nothing about the
  dependency, connection or SQL is in the body. Retry later; the frontend's GET retry handles it.
- **Server-side caches** (no change to responses): the public project list and project, skills,
  public developer profiles and reputation (others' view), client profiles, recommendations and
  the CPM inside `/plan`, each cleared by the writes that change it (D493, D494).
