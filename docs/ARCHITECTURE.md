# Architecture

Current through **Phase 5** (Demo 1, 2 Nov 2026). Spec §5 is the authoritative design; this
file describes what is built, with file paths, and what later phases add.

- Diagram: [`design/architecture.svg`](design/architecture.svg) (containers and data flows)
- Use cases: [`design/use-cases.svg`](design/use-cases.svg) (built through Phase 5 vs later)
- Data model: [`design/erd.svg`](design/erd.svg) (generated from the models by `make erd`)
- Security model and threat table: [`SECURITY.md`](SECURITY.md)

## 1. Containers

All services are defined in `docker-compose.yml`; overlays change them per environment:
`docker-compose.dev.yml` (hot reload, Mailpit), `docker-compose.test.yml` (ephemeral data for
the gate and CI, test runner), `docker-compose.prod.yml` (3 API replicas, 2 workers, memory
limits). **Only Nginx publishes ports** (plus Mailpit on `127.0.0.1:8025` in development).

| Service | Image / entry point | Role |
|---|---|---|
| `nginx` | `infra/nginx/Dockerfile` (Brotli module build → Vite build of the SPA on Node 22 → `nginx-unprivileged`) | TLS edge (8443 → host 443, 8080 → 301 to HTTPS), static SPA, security headers, coarse rate limits, timeouts, `least_conn` load balancing to `api`, `X-Accel-Redirect` file delivery |
| `api` | `backend/Dockerfile` → `gunicorn -c gunicorn.conf.py app.main:app_factory()` | FastAPI on Gunicorn with Uvicorn workers (`2×CPU+1`, or `GUNICORN_WORKERS`; worker recycling after ~1,000 requests; 30 s timeout). The dev overlay runs `uvicorn --reload` instead |
| `worker` | `python -m app.jobs.worker` | RQ worker on queues `high` → `default` → `low`; restarts after 500 jobs; warm shutdown on SIGTERM |
| `scheduler` | `python -m app.jobs.scheduler` | APScheduler (timezone Asia/Dhaka) that **only enqueues** RQ jobs, so a restart never loses or duplicates work |
| `postgres` | `postgres:16` + `infra/postgres/init/01-roles.sh` | Data; four least-privilege roles, Row-Level Security on every table |
| `redis` | `redis:7-alpine` (password, AOF, 256 MB, `noeviction`) | Sessions, rate-limit windows, locks, RQ queues (and the read cache in development) |
| `redis-cache` | same image, production overlay (`allkeys-lru`, 96 MB, no persistence) | The read cache only (D452); losing it only makes reads slower |
| `pgbouncer` | `edoburu/pgbouncer` 1.26 (production overlay), configured at start by `infra/pgbouncer/entrypoint.sh` | Transaction pooling between the app and Postgres (D451); migrations and seeds connect to Postgres directly |
| `mailpit` | `axllent/mailpit` (dev and demo overlays only) | Catches all outgoing email in development and demos |
| `migrate` | backend image, profile `tools` | One-off `alembic upgrade head` as `devsync_migrator` |

Networks: `edge` (nginx), `app` (nginx, api, worker, scheduler, postgres, redis, mailpit) and
`sandbox` (`internal: true`, worker only for now; Judge0 joins it in Phase 13 with no route to
`app` or the internet). Every application container runs non-root with a read-only root
filesystem, `no-new-privileges`, all capabilities dropped and a `/tmp` tmpfs (`x-hardening`).
Uploaded files live in the `uploads` volume (read-write for api/worker, read-only for nginx).

`make up` uses the base + dev overlay (one API container with reload). `make demo-up` uses
base + production + demo overlays (`docker-compose.demo.yml`): production settings and
validation, 2 API replicas behind nginx, 2 workers, the scheduler and Mailpit, with texts
delivered to Mailpit (`SMS_PROVIDER=mailpit`, refused unless `SMTP_HOST=mailpit`). The
production overlay is also exercised by the load stack (`-p devsync-load`, Phase 15: load and
chaos, §13 below) and in Phase 16 (deployment).

## 2. Request path

```
browser ──HTTPS──▶ nginx ──HTTP (app network)──▶ api (Gunicorn/Uvicorn) ──▶ Postgres / Redis
                    │ /assets, /index.html, SPA fallback served from the image
                    └ /_protected_files/ (internal only, reached via X-Accel-Redirect)
```

**At Nginx** (`infra/nginx/nginx.conf`, `proxy-api.conf`, `security-headers.conf`): unknown
`Host` → 400; methods other than GET/HEAD/POST/PUT/PATCH/DELETE/OPTIONS → 405 (JSON body);
`/metrics` and `/api/v1/health/ready` → 404 from outside; per-IP `limit_req` (`/api/` 20 r/s
burst 40, `/api/v1/auth/` 5 r/s burst 10), 50 connections per IP; 1 MB bodies (25 MB on the four
upload routes); connect 3 s / read 30 s timeouts; one retry on another upstream for
connection errors, timeouts, 502 and 503. Each request gets `X-Request-ID`. `index.html` is
`no-store` and carries a fresh per-response style nonce (D23); hashed assets are immutable.
No upstream keepalive (D54: avoids 502s when Gunicorn recycles a worker).

**In the API** (`backend/app/main.py`, outermost first; spec §14.10):

1. Request id (`core/middleware.py`) — accepts Nginx's id or makes one, echoes it, binds it to logs
2. Trusted host (`ALLOWED_HOSTS`)
3. Body size limit — 256 KB JSON; larger only for POSTs to upload routes
4. Security headers (CSP, nosniff, `Cache-Control: no-store` on API responses, …)
5. Session load (`core/auth_middleware.py`, `core/sessions.py`) — `Principal` on `request.state`
6. CSRF for unsafe methods (`core/csrf.py`)
7. Global rate limit (`core/ratelimit.py`: 120/min per user, 60/min per IP); route scopes
   (login, registration, bids …) are dependencies in the routers
8. Timeout guard (10 s per route)
9. Router (`app/api/v1/*`)
10. Exception handling (`core/errors.py` + `UnhandledExceptionMiddleware`): domain errors map
    to `{error: {code, message, request_id}}`; unknown errors become a generic 500

A Prometheus `MetricsMiddleware` wraps the whole chain; `/metrics` is internal only.

## 3. Backend layering

`api` (HTTP only: dependencies, schemas, status codes) → `services` (business rules,
transactions, authorization calls, state transitions, audit) → `repositories` (queries) →
`models` (SQLAlchemy). `backend/scripts/check_layers.py` enforces the import rules in the gate.

- `app/algorithms/` is **pure** (no DB, web, network or clock): `cpm.py`, `forecast.py`
  (Phase 4), `filtering.py` (Algorithm 1 + newcomer rule + relaxation + shortlist, explanations,
  cheapest team), `reputation.py` (newcomer snapshot), `availability.py` (Phase 5). Called only
  from services and jobs; covered by `tests/algorithms` and `tests/property`.
- `app/schemas/` — Pydantic models with `extra="forbid"` (mass assignment → 422).
- `app/uploads/` — the upload pipeline (signature detection, polyglot/PDF checks, Pillow
  re-encode, HMAC-signed URLs, storage with random keys).
- `app/integrations/` — `email.py` (templates, SMTP), `sms.py` (`console` in development only,
  `noop` in tests). Phase 13 adds GitHub and Judge0 behind interfaces with fakes.
- `app/core/` — config (refuses insecure production settings), logging with redaction, errors,
  security (Argon2id, zxcvbn, breached list, TOTP), sessions, CSRF, CAPTCHA (ALTCHA), rate
  limits, authz, audit, money (`Decimal` → integer paisa), clock, redirects, metrics.
- `app/db/` — engines (app and worker roles, per-connection timeouts) and the RLS context.

## 4. Identity, sessions, CSRF and authorization

- **Sessions** (`core/sessions.py`): an opaque 256-bit token in `__Host-ds_session`
  (HttpOnly, Secure, SameSite=Lax). The server keeps only its SHA-256, in Redis (fast path)
  and the `sessions` table (listing, revocation, recovery). Rotated after 15 minutes with a
  30-second grace window; idle 30 min (15 for admins); absolute 7 days; rotated on login,
  privilege change and step-up. "Sign out of every device" and per-device sign-out exist.
- **CSRF** (`core/csrf.py`): double submit — `GET /auth/csrf` sets `__Host-ds_csrf`
  (bound to the session by HMAC) and echoes the token in a header (D53); every unsafe `/api/`
  request needs a matching `X-CSRF-Token` and an `Origin`/`Referer` equal to `PUBLIC_ORIGIN`.
- **Admins** must enrol TOTP (secret AES-GCM encrypted), get 10 recovery codes and use
  step-up for sensitive actions. The admin area answers 404 to everyone else and ships as a
  separate frontend chunk loaded only after `/admin/session` confirms the session.
- **Authorization** (`core/authz.py`): `authorize(principal, action, resource)`, deny by
  default. No session → 401, wrong role → 403, not your object → 404. Every route × role is
  pinned by `tests/security/test_authz_matrix.py`.
- **Row-Level Security** (second gate, spec §14.15): every transaction starts with
  transaction-local `set_config('app.user_id' / 'app.role')` from the server-side session
  (`db/context.py`); without it the role is GUEST and user policies match nothing. Tables are
  owned by `devsync_migrator`; `devsync_app` (web, DML only, 5 s statement timeout) and
  `devsync_worker` (jobs, role SYSTEM, 30 s) have no `BYPASSRLS`; every table has ENABLE +
  FORCE RLS (`scripts/check_rls.py`). Pre-authentication look-ups, test scoring, file access,
  public stats and project visibility go through `SECURITY DEFINER` functions with a pinned
  `search_path`. Sealed bids are enforced here too (Phase 5).
- **Audit log** (`core/audit.py`): insert-only; a database trigger hash-chains each row and
  blocks UPDATE/DELETE (D12).

## 5. Background jobs

RQ jobs reload their data and re-check permissions; they never trust the queue payload
(`jobs/tasks.py`). The scheduler (`jobs/scheduler.py`) enqueues:

| Job | Every | Queue | What it does |
|---|---|---|---|
| `ping` | 5 min | low | Heartbeat |
| `email.send` | 30 s | high | Delivers the transactional outbox (`email_outbox`, written in the business transaction) with backoff |
| `lifecycle.expire` | 5 min | low | Removes expired sessions, OTPs, email tokens, idempotency keys; approves submissions whose countdown passed (4 stars), warns clients 2 days before, agrees splits by silence (D186, D187, D213) |
| `uploads.cleanup` | 1 h | low | Orphan and deleted uploads (§14.9) |
| `attempts.expire` | 1 min | default | Scores skill-test attempts and submits coding sessions whose deadline passed; ends coding attempts nobody will finish (D339) |
| `github.sync` | 6 h | default | Queues one sync for every project with a repository whose work is going on (D319) |
| `bidding.deadline` | 5 min | default | Closes bidding (→ FORMING, or too-few-bids notice + email), marks filtered-out bids INELIGIBLE, shortfall reminder at 7 days, auto-cancel at 14 days (D54) |
| `bids.new_notices` | 1 h | default | One in-app notice per project for the bids placed since its last notice (§12 "batched hourly") |
| `bids.daily_digest` | 08:00 Dhaka | low | One email per client summarising the previous Dhaka day's new bids (§12) |
| `checkin.reminders` | Monday 10:00 Dhaka | default | Reminds members who haven't checked in; records each finished missed week once (D145) |
| `monitoring.sweep` | 15 min | default | Enqueues `monitoring.evaluate` for every project in progress (time-based risks) |
| `ledger.verify` | 03:30 Dhaka | low | The six ledger invariants; one CRITICAL platform alert per problem (D190) |
| `dispute.notify_admins` | on demand | default | Tells every active admin of a new dispute, after it committed (D214) |
| `monitoring.flush` | 30 s | default | Enqueues `monitoring.evaluate` for projects marked dirty by task and milestone changes, clearing the mark first so no change is lost (D165) |

`monitoring.evaluate` (default queue, 60 s) runs the pure risk engine (`algorithms/risks.py`)
on a SYSTEM snapshot of one project, under a per-project advisory lock. It upserts the risks,
writes the day's forecast snapshot, sends CRITICAL notices once per opening, and invalidates the
project's dashboard cache.

### Money: the ledger, idempotency and verification (Phase 10, D182–D221)

- **One writer.** Every movement is one balanced transaction posted through
  `post_transaction()`, a SECURITY DEFINER that resolves accounts by owner, checks the kind's
  accounts and signs, locks balance rows in account-id order and updates them. The runtime roles
  can only read the ledger. Deposits post from the client's web session; every other money write
  runs in one SYSTEM transaction after the service checked the caller (D202).
- **Idempotency at both layers.** The API stores each `Idempotency-Key` per user with a
  fingerprint of method, path and body, reserved and completed in the money transaction. The
  ledger refuses a repeated transaction key with other entries (`idempotency_key` UNIQUE). A
  retried request therefore returns the first answer and never posts twice.
- **Locks in one order:** project → milestones → escrows → submission → split → balances.
- **Verification.** `ledger.verify` (03:30 Asia/Dhaka) recomputes the six invariants: balanced
  transactions, balances = entries, each escrow's G = fee + payments + refunds + left, each bonus
  pool, the platform sum, no negative balance. Each problem opens one CRITICAL platform alert.
  `scripts/ledger_check.py` reconciles every funded milestone at the gate; `make ledger-report`
  traces one project.

### Notifications: written, published, streamed (Phase 9, D153, D162–D164)

```
service ── notify() ──► notifications row (SYSTEM session) + session.info["notif_pending"]
                         │ after_commit                          │ after_rollback
                         ▼                                       ▼
              Redis PUBLISH notif:{user} {id,type,title}      dropped
                         │
GET /notifications/stream (SSE) ── SUBSCRIBE notif:{user} ──► browser (EventSource)
        on connect: replay newer than Last-Event-ID (≤ 50) in one short session
```

- **Every notification type is in one catalogue** (`core/notification_types.py`). Each type
  belongs to a §12 category, and the user's switches are kept per category.
  - `notify` refuses unknown types and skips the in-app row when that switch is off.
  - `outbox.enqueue` skips a non-account email when its switch is off. The six account and
    security templates are always sent.
- **The stream holds no database connection:** it subscribes first, replays, then forwards what
  is published.
  - It ends after `SSE_MAX_SECONDS`, and the browser reconnects with `Last-Event-ID`.
  - Users have 3 stream slots, shared with job progress streams (`core/job_events.py`).
  - Nginx gives the stream its own unbuffered location (`proxy-sse.conf`).
- **The 60-second unread-count refresh stays** as the fallback when the stream can't connect.

### Read cache (`core/cache.py`, D151)

`cached(redis, name, scope, parts, ttl, loader)` stores JSON under
`cache:v1:{name}:{generation}:{parts}`.
- **Invalidation:** bumping `cache:gen:{scope}` invalidates everything in that scope; old entries
  simply expire.
- **Single flight:** one loader at a time per key, using `SET NX PX`; the others wait briefly.
- **Redis down:** the loader runs directly. The cache is never a security gate.
- **Use:** the project dashboard is cached for 30 s, per project and per shape (client or
  member), so two shapes never share an entry. Phase 15 adds the public project list and
  project, skills, public developer profiles and reputation, client profiles, recommendations
  and the CPM inside the plan (D454, D494; table in §13).
- **Invalidation by the writes themselves (D493):** each cache lists its tables in
  `core/cache_scopes.py`; `core/cache_tracking.py` records the tables a transaction writes and
  bumps the matching scopes after the commit. A missing generation becomes a fresh random value,
  so an evicted generation never brings back old entries; after a cache outage every scope is
  bumped.
- **Where:** `get_cache_redis()`, the `redis-cache` instance in production-style stacks.

## 6. Frontend

Vite + React 18 + TypeScript (strict), in `frontend/src`.

- **Routing** (`app/router.tsx`, React Router 7): every page is a lazy route with
  `handle.title`. Public pages (homepage, login, register, verify, reset, `/projects`,
  `/d/:id`, legal), developer pages under `/dev/*`, client pages under `/client/*`, shared
  `/settings`, and `admin/*`. Pages of later phases are registered from `app/navigation.ts`
  with a `phase` flag and show a "coming soon" page.
- **Guards** (`app/guards.tsx`): `RequireAuth` sends signed-out users to `/login?return_to=…`
  (validated by `lib/redirects.ts`), PENDING users to `/verify`, wrong roles to `/403`, admins
  without TOTP to `/admin/setup-2fa`. `AdminArea` loads the admin bundle only after the server
  confirms an admin session. Guards decide what to show; the server re-checks everything.
- **Data**: TanStack Query hooks per feature (`features/*/api.ts`) over one fetch wrapper
  (`api/client.ts`: same origin, CSRF header, `ApiError` with request id and `Retry-After`,
  offline event). Types are generated from the OpenAPI contract (`api/schema.d.ts`,
  `make openapi`). `app/queryClient.ts` turns 403/429 into toasts. Forms use React Hook Form +
  Zod schemas that mirror the backend.
- **Shells**: `RoleShell` → `components/shell/AppShell.tsx` (top bar, collapsible sidebar,
  bottom tab bar + More sheet on phones, Ctrl/⌘K command palette, toasts, offline banner).
- **Design system**: tokens in `design/tokens.css` (+ `tokens.ts`, contrast-tested), motion in
  `design/motion.ts`, theme and reduced-motion preferences in `design/preferences.tsx`,
  primitives in `components/ui/*` (Radix based), domain composites `Gantt`, `DependencyGraph`,
  `CpmTable`. See [`UI_GUIDE.md`](UI_GUIDE.md).
- **Homepage 3D hero**: `components/three/TalentConstellation.tsx` (React Three Fiber, slim
  `three` entry, poster first, fallbacks for reduced motion, no or software WebGL).
- **CSP**: no inline scripts or styles; runtime `<style>` tags (Radix scroll lock) use the
  per-response nonce from `<meta name="csp-nonce">` (`lib/nonce.ts`).
- Dev-only screens (`/dev/ui-kit`, `/__stills`) exist only when `DEV_TOOLS` is set at build time.

## 7. Data model

Ten migrations (`backend/alembic/versions/0001`–`0010`) create 36 tables, grouped as:

| Group | Tables | Phase |
|---|---|---|
| Foundation | `platform_settings` (immutable versions), `audit_log`, `jobs`, `idempotency_keys` | 0 |
| Identity | `users`, `sessions`, `otp_codes`, `email_tokens`, `totp_credentials`, `recovery_codes`, `devices_seen`, `notifications`, `email_outbox` | 1 |
| Profiles and tests | `skills`, `developer_profiles`, `developer_skills`, `client_profiles`, `files`, `portfolio_items`, `portfolio_images`, `certificates`, `external_reviews`, `question_bank`, `skill_tests`, `test_attempts`, `skill_evidence` | 3 |
| Projects and planning | `projects`, `project_slots`, `milestones`, `milestone_skills`, `milestone_dependencies`, `plan_baselines`, `plan_change_requests` | 4 |
| Money | `accounts`, `account_balances`, `ledger_transactions`, `ledger_entries` (append-only), `escrows`, `milestone_submissions`, `contribution_splits`, `payouts`, `disputes`, `platform_alerts`, `ledger_verify_runs` (migration 0017) | 10 |
| Bidding | `bids`, `availability_reservations`, `reputation_snapshots` (+ project search vector, bidding terms in 0007, best verified score in 0008, bid version/evaluation and `captcha.max_number` in 0009, profile versions and job-run policy in 0010) | 5 |

Money is `BIGINT` paisa everywhere; times are `timestamptz` (UTC) and shown in Asia/Dhaka.
The ERD is regenerated from the SQLAlchemy models with `make erd` →
[`design/erd.svg`](design/erd.svg).

## 8. Key design decisions (spec §5.3)

1. **Opaque server-side sessions, not JWT in the browser** — simple revocation, nothing to steal from storage.
2. **CSRF double-submit token** plus an Origin check for every state-changing request.
3. **Heavy work is asynchronous** in RQ workers (emails and lifecycle jobs today; PSO runs, reputation updates, integrity scans and GitHub sync later), with `202` + job id.
4. **Stateless API replicas** behind Nginx `least_conn`; all shared state in Postgres/Redis.
5. **Money uses a double-entry ledger** whose entries always balance (Phase 10).
6. **Pure algorithms** for testability and paper alignment.
7. **Polling + SSE, no WebSockets** — less attack surface (job progress since Phase 7, live
   notifications since Phase 9).
8. **Self-hosted everything** (fonts, icons, 3D assets): a strict CSP with no third-party origins.

## 9. What later phases add

| Phase | Architectural additions |
|---|---|
| 6 | Reputation engine ([PCS] Eq. 1–12) writing `reputation_snapshots` (replacing the seeded values, D44/D48); market simulator |
| 7 | Formation runs as RQ jobs (BPSO, exact solver ≤ 18, fairness, explanations), job status polling, run quotas and idempotency |
| 8 | Invitations, team lead, team repair; availability re-checked on acceptance |
| 9 (done) | Workspace tables (RLS, `record_activity()` definer, append-only evidence), Kanban, check-ins, comments and discussion, project files, risk engine and forecasts with the debounced evaluation jobs, the dashboard cache, live notifications (SSE + Redis pub/sub) and preferences, DAST (ZAP) in the gate |
| 10 (done) | Double-entry ledger with `post_transaction()` (SECURITY DEFINER), wallets, escrow funded at the start and per milestone, submission and review with auto-approval, contribution splits, the [PCS] payment policy, the dispute hold, `ledger.verify` and platform alerts, idempotency keys in use |
| 11–12 | Blind reviews, integrity rules, disputes, the full admin console with step-up |
| 13 (done) | GitHub evidence and Judge0 on the isolated `sandbox` network, webhook verification |
| 14 (done) | Fair work and client trust: policy, sanctions, cases with evidence manifests, reports, client reputation (§12) |
| 15 (done) | PgBouncer and the cache Redis, Nginx following replicas, caches and ETags, outage behaviour, metrics, load (k6) and chaos tests, ZAP as three roles (§13) |
| 16 | Experiments, production deployment, backups and restore drill |

## 10. Phase 11: the review and reputation jobs

- **Completion:** the last expected review (or `lifecycle.expire` when the window closes) reveals
  every review and completes the project, team and members in one transaction, then queues
  `reputation.update_project` (60 s, 3 retries): one SYSTEM transaction per project under an
  advisory lock — trust refreshed, reviews weighed (§9.14), PLATFORM history upserted, the Phase 6
  engine run, client reputation recomputed, developers notified. Idempotent; a contest or flag
  decision re-queues it.
- **`integrity.scan`** (10 min, 1 retry): nightly at 02:00 Asia/Dhaka and two minutes after a
  burst of reviews (a Redis "dirty" mark swept every minute, D165's pattern); runs every §9.15
  rule, raises or refreshes flags, refreshes trust, tells admins once per run (D262); the
  admins are told after the scan commits (D263).
- **`review.contest_admins`** (2 min, 1 retry): queued after a contest commits; tells every
  active admin once per contest, like `dispute.notify_admins` (D263).

## 11. Phase 13: the sandbox network, judging and the GitHub sync

```
browser ─► nginx ─► api ─► Postgres (attempt QUEUED) ─► Redis queue ─► worker
                                                                         │ `sandbox` network (internal)
                                                                         ▼
                              judge0 (API) ─► judge0-redis ─► judge0-workers (privileged) ─► isolate
                                   └────────► judge0-db
```

- **`sandbox`** holds the four Judge0 services, in the Compose profile of the same name
  (`make up-sandbox`, `make demo-up SANDBOX=1`). Only `worker` is on it besides them, so neither
  the API nor a browser can reach Judge0, and Judge0 can reach neither Postgres nor the internet.
- **`coding.judge`** (high queue, 30 s, 1 retry) claims an attempt under its row lock, releases the
  database, asks Judge0, and stores the answer once. **`coding.verify`** runs a reference solution
  the same way. **`coding.similarity`** compares a finished session with others of its problem.
- **`github.sync`** (120 s, 3 retries) claims the project's sync row, fetches without a transaction,
  and writes everything at the end: a failed sync changes no evidence.
- **The breaker** (`core/circuit_breaker.py`, in Redis, one per service) stops calls for 60 s after
  five failures in a row, then lets one trial through.
- **Without Judge0** (`JUDGE0_URL=fake://judge0`, the test stack) a fake answers from directives in
  the code. It never runs anything.

## 12. Phase 14: fair work and client trust

- **Services:** `policies`, `agreements`, `plan_changes`, `payment_timeline`, `client_trust`,
  `review_responses`, `search_preferences`; disputes split into `dispute_opening`,
  `dispute_stages`, `dispute_offers`, `dispute_investigation`, `dispute_decisions`, `appeals`
  (`dispute_outcomes.apply` stays the only engine that moves money); `sanctions`,
  `sanction_cases`, `case_sanctions`; `reports`; `case_records`, `case_manifest`, `retention`,
  `case_export`.
- **Request path:** the session middleware sends a suspended account to the restricted allow-list
  (`core/restricted.py`) before routing; services call `require_current_policy` for GATED routes
  (`core/policy_gate.py`) and `require_not_restricted` for a restriction's scopes.
- **Jobs** (worker; scheduler times in Asia/Dhaka):

| Job | When | What |
|---|---|---|
| `client_trust.refresh` / `refresh_all` | after a project event / 02:30 nightly | Payment records, stars, history (idempotent) |
| `disputes.advance` | every 15 minutes | Stage deadlines, lapsed offers and questions, expired plan changes, held outcomes due |
| `sanctions.expire` | every 15 minutes | Ends sanctions, makes bans final, restores accounts |
| `retention.purge` | 03:40 nightly | Texts of cases closed over `retention.case_years` (5) ago |
| `case.export` | on request | The lawful-request ZIP; link valid one hour |
| `policy.notify` | on publication | POLICY_UPDATED to active users (emails only for material changes) |

- **Data:** migration `0021_fair_work` adds 17 tables with RLS (FORCE) and append-only or
  change-once triggers; `policy_documents` survive `demo-reset` (D404).

## 13. Phase 15: scale, caching and failure behaviour

**The production-style stack** (production overlay; the demo stack and the load stack use it):

```
 browser / k6 ──https──▶ nginx (least_conn over api; re-resolves replicas every 2 s, D453)
                           │
          api ×3 (2 Gunicorn workers each) ── worker ×2 (:9100 metrics) ── scheduler
             │                    │
         pgbouncer (transaction mode) ── postgres      redis (sessions, limits, queues, locks)
                                                         redis-cache (read cache, allkeys-lru)
```

- **Connections (D451):** at most 198 client connections to PgBouncer (3 replicas × 2 workers ×
  22, 2 workers × 22, the scheduler's 22) against `max_client_conn` 400; PgBouncer keeps at most
  40 server connections (`devsync_app` 20, `devsync_worker` 10, reserve 5) against Postgres's 100.
  The roles' `ALTER ROLE` timeouts apply behind the pooler; production refuses timeout settings
  that the pooler would silently drop (D469). After Postgres comes back, PgBouncer retries within
  a second (`server_login_retry = 1`, D496).
- **Caches (D454, D494):**

| Read | Shared by | TTL | Cleared by writes to |
|---|---|---|---|
| `/public/projects` (plain first page), `/public/projects/{id}` | everyone (the anonymous shape) | 60 s | projects, bidding terms, the client's status, hiding |
| `/public/stats` | everyone | 5 min | none (counts; TTL only, D471) |
| `/skills` | signed-in users | 10 min | skills |
| public developer profile and reputation (others' view) | everyone allowed to see it | 5 min | snapshots, profile, portfolio, certificates, status |
| `/clients/{id}/profile` (public part) | signed-in users | 5 min | client trust, reviews and responses, hiding, status |
| `/projects/recommended` | that developer | 5 min | their bids, skills and hours; any public project change |
| the CPM inside `/plan` | the computation only | 10 min | a new plan version |
| the project dashboard | role shape | 30 s | as in §5 |

  Never cached: bids, money, disputes, reports, sanctions, notes, admin-only data, errors. The
  four anonymous `/public/*` reads answer `If-None-Match` with 304 (`core/etag.py`, D455).
- **Failure behaviour (D457, proved by `make chaos`, D496):**

| Failure | What users see | How it recovers |
|---|---|---|
| An API replica dies | nothing (Nginx routes around it) | the replica restarts; Nginx uses it again |
| Redis restarts or loses its data | nothing; nobody is signed out | sessions are read from the database, queued jobs found again by the sweeps |
| Redis unreachable | reads work; sign-in says try again | a per-process "Redis is down" memory retries every 5 s (D478) |
| The cache Redis down | slower pages | none needed |
| A worker killed during formation, a payout or an email | "failed, start again" within 2 min; a payout happens once; an email arrives (perhaps twice) | `formation.recover` (D477); the scheduler's next run; the outbox |
| Mail service down | nothing | the outbox sends when it's back |
| Postgres or PgBouncer down | a fast 503 "try again" with a request id | the pools reconnect; back seconds after the database |

- **Metrics (D458, D480):** request latency and errors, job durations and failures, queue depth,
  cache hits, database pool use and timeouts, rate-limit rejections and outages; served on the
  internal network only (`api:8000/metrics`, `worker:9100`), read by `scripts/metrics_report.py`.
- **Load and chaos (D450, D460, D461):** `make load` and `make chaos` build a separate Compose
  project (`devsync-load`, its own networks 172.28.0.0/22 and 172.28.4.0/24), seed it
  (`scripts/seed_load.py`, refuses any other database), run k6 from 400 source addresses, check
  the database's counts, the ledger, the audit chain and one team per project, and remove it.
