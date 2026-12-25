# Phase 15: performance, scaling and hardening (plan)

Repository `~/DevSync`, branch `phase-15` (from `origin/main` at `ba32ab7`, which holds the Phase 14
merge `cde61a1`). On approval this file is committed as `docs/plans/phase-15.md` (spec §0.1) in the
first commit, with D449–D466 in order, then my D467 onward. Owner: Sara Binte Shafayet, with Claude
Code. **Approved by Sara on 24 Dec 2026.**

## Context

- **Why:** §17 Phase 15 asks for proof that DevSync is production-grade under load, failure and
  attack. Today the production overlay exists, but there is no pooler, one Redis, no load or chaos
  tooling, six of the seven §15.1 caches are missing, and two outages (Redis or Postgres refusing
  connections) end in a 500 raised inside middleware, with no request id.
- **Outcome:** on a production-mode stack (`api ×3`, `worker ×2`, PgBouncer, two Redis instances,
  the real rate limits) the §16.8 thresholds hold, every row of D457's failure table behaves as
  written, every cache is safe and invalidated by its writes, queries are flat, the signed-in
  dashboards meet Lighthouse, ZAP is clean including its API part, and the OWASP Top 10 checklist
  is complete with evidence.
- **Rule of the phase:** every number comes from a saved file that names its machine and commit;
  every optimisation follows a measurement and is reverted if it measured no gain.
- **Starting point (24 Dec 2026, this WSL 2 laptop, 8 threads, 7.6 GiB):** head `ba32ab7`; tags
  `phase-0`…`phase-14`; database `0021_fair_work`; backend unit 2,318 passed + 1 setup-only failure
  (D473); Vitest 1,171 passed; stage-3 demo up in 245 s, three roles signed in through Nginx,
  `ledger-report DEMO=1` PASS (42 transactions, 0 mismatches). Baseline in §6.
- **Skills:** `devsync-ui` and `frontend-design` were read in earlier phases; both are re-read
  before item 7 (`devsync-ui` wins). Item 7 expects no visible change.
- **Dependencies:** k6 and PgBouncer (both named by the spec), pinned by tag and digest. No other
  new runtime dependency. §9's equations, the [PCS] golden values and the money rules don't change.

## 1. Decisions

**Binding, recorded first, in this order:** D449 scope edges · D450 the load stack is its own
Compose project · D451 PgBouncer in transaction mode · D452 two Redis instances · D453 load
balancing (re-resolving upstream; keep-alive stays off, D54 wins; the single 502 retry stays) ·
D454 caching exactly §15.1's list plus the client profile · D455 ETags on the anonymous `/public/*`
GETs · D456 query audits · D457 failure behaviour · D458 metrics · D459 the load data · D460 k6
exactly §16.8 · D461 chaos · D462 frontend performance · D463 ZAP and fuzzing · D464 the gate ·
D465 documents and small fixes · D466 build order.

**Mine, recorded right after D466 (each open to overrule):**

| No. | Decision | Why / rejected |
|---|---|---|
| D467 | The query baseline is measured in-process (ASGI, no Nginx), warm (first call discarded, median of 5), production settings, statements counted on every engine; edge latency comes from k6 | isolates the app; rejected: timing through Nginx on a laptop that also runs the stack |
| D468 | Behind PgBouncer: `max_prepared_statements = 200`, asyncpg's statement cache left on; repeated on the real stack (600 concurrent transactions over 3 server connections); `statement_cache_size=0` is the recorded fallback | keeps prepared plans (fewer round trips); both passed Taeen's test |
| D469 | `ignore_startup_parameters = statement_timeout,lock_timeout,idle_in_transaction_session_timeout,application_name,extra_float_digits`. When `DB_POOLER=pgbouncer`, production validation refuses `DB_STATEMENT_TIMEOUT_MS ≠ 5000` and `DB_JOB_STATEMENT_TIMEOUT_MS ≠ 30000`, because the roles' `ALTER ROLE` values apply; the asyncpg `command_timeout` stays as a client-side bound | a silently ignored setting is worse than a refused one; rejected: `SET` per transaction (one more round trip per request) |
| D470 | A dependency outage is an ordinary error: a Redis or database connection failure becomes 503 `DEPENDENCY_UNAVAILABLE` with the request id, also when raised in middleware (an outermost guard inside `RequestIdMiddleware`) | today's middleware 500 has `request_id: null` (found in Step 3) |
| D471 | `/public/stats` keeps a TTL-only cache (aggregate counts, 5 min; no invalidation: a count a few minutes old misleads nobody) and moves from `public, max-age=300` to D455's `private, no-cache` + ETag | D455 is the rule for anonymous public GETs |
| D472 | The plan cache holds only the CPM computation per (project, plan version); the plan response carries per-caller money flags and is never shared | a shared plan response could show one role's flags to another |
| D473 | The one host-venv unit failure is a setup difference (`DEVSYNC_ENV` unset on the host); no code change; `docs/TESTING.md` says to run host unit tests with `DEVSYNC_ENV=test` | the same commit passed the gate |
| D474 | The full load profile runs on this laptop only with the dev and test stacks stopped, and its numbers are labelled "Sara's WSL laptop, not the result"; the smoke profile is the normal check here | memory (§5) |
| D475 | k6 accounts: a separate account pool per scenario, sessions created just before each scenario starts; think times and pools sized by the arithmetic in §9 so no user passes an app limit and no address passes Nginx's | D460 |
| D476 | Load networks: `load_edge` 172.28.0.0/22 (Nginx 172.28.0.2, k6 172.28.0.3, k6's extra addresses 172.28.1.1–172.28.2.144), `load_app` 172.28.4.0/24; `make load` refuses to start if either overlaps an existing Docker network | inside `172.16.0.0/12` (trusted proxy range, unchanged); the laptop already uses 172.17–172.23 |
| D477 | Formation recovery: a scheduler job `formation.recover` every minute marks a QUEUED or RUNNING run FAILED (`WORKER_LOST`) once it is older than its RQ timeout + 30 s (90 s) and RQ no longer runs it; the client sees "failed, start again" within 2 minutes. No automatic retry (`formation.run` has none, D-phase 7); a team is still created only by `confirm`, which already allows one per project | rejected: RQ retries for formation (a half-finished run could write twice) |
| D478 | "Redis is down" memory per process (`core/redis_health.py`): after a connection error, Redis is skipped for 5 s, then one call tries again. While down: sessions load from the database (`auth_session_restore` checks revoked, expired and the user's status, so revoked, expired and suspended sessions stay refused); rotation waits (it needs the Redis lock; the token stays valid); touch writes `last_seen_at` to the database. A revoke while down writes the database and remembers the outage start; on recovery the process deletes the cached copies of every session revoked since then; as a backstop `touch`'s minute write becomes `… WHERE revoked_at IS NULL` and a 0-row result ends the session | D457; `core/circuit_breaker.py` keeps its state in Redis, so it can't do this |
| D479 | PgBouncer is configured at container start by `infra/pgbouncer/entrypoint.sh` from environment variables: `pgbouncer.ini` and `userlist.txt` written to its tmpfs (mode 0600), `auth_type = scram-sha-256`; nothing in the image, the repository or a log | D451 |
| D480 | Worker metrics: each worker container serves `prometheus_client` on port 9100 on `app` only (multiprocess mode, because RQ forks a work-horse per job); queue depth is read from Redis by a collector on scrape; Nginx never proxies either | D458 asks for job metrics; workers have no HTTP server today |
| D481 | Signed-in Lighthouse in step 16: `lighthouse.mjs` takes a session cookie from a `zap_session.py`-style helper (test router, test stack) and audits `/dev` and `/client` dashboards, desktop and mobile; SEO is not scored there (signed-in pages are `noindex`) | D462 |
| D482 | Cache scope names: `public-projects`, `project:{id}`, `skills`, `developer:{id}`, `client:{id}`, `recommended:{developer}`, `plan:{project}`; one module `core/cache_scopes.py` lists every scope with the writes that bump it, and a unit test greps the services for every write named there | one table to review for leaks |
| D483 | The test stack gets a `pgbouncer` service; only tests marked `pooler` use it (`POOLER_DATABASE_URL`); everything else stays direct | D451 |
| D484 | `make load [PROFILE=smoke\|full] [SCENARIO=…]`, `make chaos [PROFILE=smoke\|full] [SCENARIO=api-kill]`; both create `-p devsync-load`, run, and remove only that project with its volumes in a `finally` (`trap`) | D450, D461 |
| D485 | `make demo-up` gets PgBouncer and `redis-cache` through the production overlay; `demo-preflight` checks they are healthy and their images are on the laptop | D451 |

## 2. §15 line by line (built / built differently / missing → fixed in item n)

| Clause | State | Where / decision |
|---|---|---|
| 15.1 Nginx static: hashed assets immutable, `index.html` not cached, gzip + brotli | built | `infra/nginx/nginx.conf` (`/assets/`, `/index.html` `no-store` for the per-request nonce, D23) |
| 15.1 Redis cache-aside, versioned keys, TTL, invalidation after commit, single flight | partly (dashboard only); generation key unsafe under eviction; a failed loader keeps the lock | item 6 (D454, D482) |
| 15.1 HTTP ETag / 304 on public GETs; private `no-store` | missing (`no-store` built) | item 6 (D455, D471) |
| 15.1 TanStack `staleTime` per resource, refetch on focus for dashboards | built (`app/queryClient.ts`, 30 s default, 10 min reference data) | — |
| 15.1 DB indexes (§7.9), `selectinload`, query-count tests on key endpoints | built for money; missing for the other lists | item 5 (D456) |
| 15.2 `least_conn`, `max_fails=3 fail_timeout=10s` | built | `nginx.conf` |
| 15.2 keep-alive to upstreams | built differently: off | D54 wins (D453) |
| 15.2 replicas come and go | missing: addresses fixed at start | item 3 (D453 `resolve`) |
| 15.2 SSE in the same pool, Redis pub/sub fan-out | built | D107, D153 |
| 15.2 RQ workers scale, queue priorities | built | `jobs/queues.py` |
| 15.2 PgBouncer transaction mode | missing | item 3 (D451, D468, D479) |
| 15.3 Nginx timeouts | built; SSE read 60 s with 20 s heartbeats instead of 35 min | D107 |
| 15.3 Gunicorn 30/20/5/1000+100 | built | `gunicorn.conf.py` |
| 15.3 route guard 10 s | built | `TimeoutMiddleware` |
| 15.3 Postgres 5 s / 30 s / lock 3 s / idle 10 s | built (role + startup params) | behind the pooler: role values (D469) |
| 15.3 Redis 1 s / 1 s / retry once | built | `core/redis.py` |
| 15.3 httpx 3/10/15 s, backoff, breaker 5/60 s | built | `integrations/*`, `core/circuit_breaker.py` |
| 15.3 RQ `job_timeout`, `result_ttl` 1 day | built differently: `task_queue.enqueue` keeps results 1 h (scheduler and long jobs 1 day) | recorded as is: results aren't read after the run row is written (no behaviour depends on it) |
| 15.3 frontend abort 15 s, GET retry ×2 | built | `api/client.ts` |
| 15.4 container limits | built in `docker-compose.prod.yml`; `redis` 256 MB | — |
| 15.4 separate cache Redis with `allkeys-lru` | missing | item 3 (D452) |
| 15.4 algorithm bounds, pagination caps, streamed uploads, export jobs, RQ restart after 500 | built | phases 3–14 |
| 15.5 HTTP→HTTPS, trailing slash 308, SPA fallback, role redirects | built | `nginx.conf`, `TrailingSlashRedirectMiddleware` |
| 15.5 `www.` → apex | out (Phase 16, D449) | — |
| 15.6 `/health`, `/health/ready` internal | built | `services/health.py`, Nginx 404 |
| 15.6 graceful shutdown, outbox, idempotent jobs, migrations up/down | built | D-phase 13 drain fix, outbox, gate step 8 |
| 15.6 formation run whose worker died | missing | item 2 (D477) |
| 15.6 backups, restore drill | out (Phase 16) | — |
| 15.7 JSON logs, hashed user id, slow query log > 500 ms, client errors | built | `core/logging.py`, prod Postgres `log_min_duration_statement=500` |
| 15.7 metrics: job durations/failures, queue depth, cache hit ratio, DB pool, rate-limit rejections; correct with several processes | missing (latency and 5xx only, per process) | item 2 (D458, D480) |
| 14.19 private bucket check | not applicable: files are on a local private volume, no object storage (D449) | — |

## 3. Stack (load stack = `docker-compose.yml` + `docker-compose.prod.yml` + `docker-compose.load.yml`, `-p devsync-load`)

```
 k6 (root, +NET_ADMIN only; 400 extra source IPs)      sse_holders.py
        │ https://localhost:8443 (mapped to Nginx)          │
 ── load_edge 172.28.0.0/22 ───────────────────────────────────────────────
        │
      nginx (resolver 127.0.0.11 valid=2s; upstream zone + resolve; least_conn)
        │
 ── load_app 172.28.4.0/24 ────────────────────────────────────────────────
   api ×3 (2 Gunicorn workers each) ── worker ×2 (:9100 metrics) ── scheduler
        │                │
    pgbouncer ─── postgres (devsync_load; migrate and seed connect directly)
        │
    redis (sessions, limits, queues, locks; AOF, noeviction)   redis-cache (allkeys-lru, no persistence)
    mailpit (DEMO_STACK mail capture; no published port)
```

| Service | Image (tag @ digest) | Limit | Networks | Secrets (env at start only) |
|---|---|---|---|---|
| nginx | `devsync/nginx:local` (1.30.4, built) | 128 MB | load_edge, load_app | certs (read-only mount) |
| api ×3 | `devsync/backend:local` | 512 MB each | load_app | SECRET_KEY, CAPTCHA_HMAC_KEY, app/worker DB passwords, both Redis passwords |
| worker ×2 | same | 768 MB each | load_app | same + none for Judge0 (not in this stack) |
| scheduler | same | 128 MB | load_app | same |
| pgbouncer | `edoburu/pgbouncer` 1.26.2 @ `sha256:60da975e9d47dd4785df5f855ee803dd54a185cc9509a6c81497b18756cabc08` | 64 MB | load_app | app, worker passwords (userlist on tmpfs, 0600) |
| postgres | `postgres:16@sha256:ca0bd484cb98bf4b24eb1010e73fb3fcbd6714d240fbc1a10eea5b7dbecb641d` | 1 GB | load_app | role passwords |
| redis | `redis:7-alpine@sha256:858f009f9709ce576febc734aa78b8f6d624b82571f9ddb6bda4377c833b3499` (unchanged command) | 256 MB | load_app | REDIS_PASSWORD |
| redis-cache | same image, `--maxmemory 96mb --maxmemory-policy allkeys-lru --save "" --appendonly no` | 128 MB | load_app | REDIS_CACHE_PASSWORD |
| mailpit | `axllent/mailpit:v1.27@sha256:e22dce5b36f93c77082e204a3942fb6b283b7896e057458400a4c88344c3df68` | 64 MB | load_app | — |
| k6 | `grafana/k6:2.4.0@sha256:<pulled and recorded in item 4; ≥ 14 days old, D157's rule>` | 1 GB | load_edge | the session file (0600, `runs/load/`, deleted after) |

All backend, Nginx and PgBouncer containers keep the hardening anchor (read-only root, tmpfs,
no-new-privileges, `cap_drop: ALL`). No port is published; no Docker socket is mounted anywhere.
Production overlay changes for every production-style stack (demo too): `pgbouncer` and
`redis-cache` services; `DATABASE_URL`/`WORKER_DATABASE_URL` → `pgbouncer:6432`; migrate and
`demo_reset.py` stay on `postgres:5432`.

## 4. Settings and environment (with production validation)

| Variable | Default | Production rule |
|---|---|---|
| `REDIS_CACHE_URL` | = `REDIS_URL` | must have a password; may not equal `REDIS_URL` when `DB_POOLER` is set (production-style stacks have both instances) |
| `DB_POOLER` | empty | `pgbouncer` in the prod overlay; then D469's timeout rule |
| `DB_POOL_SIZE` / `DB_MAX_OVERFLOW` | 10 / 5 | unchanged bounds; the plan sets the prod overlay values after the soak measures them (expected 5 / 5) |
| `PROMETHEUS_MULTIPROC_DIR` | `/tmp/prometheus` (tmpfs) | must exist and be empty at Gunicorn start (`on_starting` clears it; `child_exit` marks the dead worker) |
| `WORKER_METRICS_PORT` | 9100 | — |
| `GUNICORN_WORKERS` | 0 | load overlay sets `2` explicitly (D450) |
| `REDIS_CACHE_PASSWORD` | `make env` adds it (like Phase 13's secrets) | `gen_env.py` + `.env.example` |
| PgBouncer: `PGB_POOL_APP=20`, `PGB_POOL_WORKER=10`, `PGB_RESERVE=5`, `PGB_MAX_DB_CONNECTIONS=40`, `PGB_MAX_CLIENT_CONN=400` | as listed | entrypoint refuses an empty password |

The seed script refuses any database whose name is not `devsync_load` and any environment without
`LOAD_STACK=1` (set only by `docker-compose.load.yml`); production validation refuses
`LOAD_STACK=1` unless `DEMO_STACK=1` and the origin is localhost, so it can't reach a real
deployment.

## 5. Budgets

**Connection budget**

| Clients of PgBouncer | Max client connections |
|---|---|
| api: 3 replicas × 2 workers × (web 10+5, job 5+2) | 132 |
| workers: 2 × one work-horse at a time × 22 | 44 |
| scheduler | 22 |
| **total** | **198 ≤ `max_client_conn` 400** |

PgBouncer → Postgres: `devsync_app` 20 + `devsync_worker` 10 + reserve 5 → `max_db_connections`
40. Direct to Postgres: migrate, `demo_reset`, seed, read-only and `psql` checks. Postgres
`max_connections` stays 100 (≥ 50 spare). The soak asserts PgBouncer's `cl_waiting` stays 0 for
more than 1 s and SQLAlchemy's pool never times out (`devsync_db_pool_timeouts_total` = 0).

**Memory**

| | Limits | Expected use |
|---|---|---|
| load stack | 4.75 GiB (api 1.5, worker 1.5, postgres 1, redis 0.25, cache, nginx, scheduler 0.125 each, pgbouncer, mailpit 0.06 each) | ≈ 2.5 GiB (api 374 MiB each after the Phase 14 gate) |
| k6 + SSE holders | 1.06 GiB | ≈ 0.5 GiB at 400 VUs (measured in item 4) |
| gate laptop (6.9 GiB) | after D464 stops the test stack | fits |
| this laptop (7.6 GiB) | smoke only, or full with dev and test stopped (D474) | fits |

**Gate time** (whole gate today 3 h 41 min)

| Step | Today | Added | Limit |
|---|---|---|---|
| 9 backend + coverage | 2,867 s | ≤ 150 s (unit + integration of this phase) | 3,600 s unchanged |
| 10 security | 1,474 s | ≤ 60 s | 1,800 s unchanged |
| 11 contract + fuzz | 1,361 s | ≈ 0 (no new routes; ETag/304 documented) | 1,800 s unchanged |
| 16 performance | Lighthouse + GPU + perf | + 2 signed-in Lighthouse pages ≈ 120 s; query-count tests (`perf`) ≈ 120 s | per command, unchanged |
| 17 DAST | 138 s per role | 3 roles + API scan ≈ 900 s | 2,400 s unchanged |
| 18 phase checks | 2,296 s | load stack up + seed ≈ 300 s; mixed + formation 600 s; spike ≈ 180 s; soak 1,800 s; limits ≈ 120 s; chaos ≈ 1,500 s; checks ≈ 120 s → ≈ 4,700 s | each new command its own limit from a measurement (≈ 1.5 × measured) |

Expected whole gate ≈ 5 h 10 min.

## 6. Query baseline (before; D456, D467) and what item 5 checks

Stage-3 data (25 users, 15 projects, 33 bids, 287 notifications), this laptop, warm, in-process,
file `runs/load/baseline-step3-<UTC>.json` (gitignored; copied into the final report).

| Read | Statements | Median ms |
|---|---|---|
| `/public/projects` · `/public/projects/{id}` | 4 · 4 | 13.5 · 12.2 |
| `/projects/search` · with client filters | 5 · 5 | 19.1 · 18.3 |
| `/skills` · `/projects/recommended` · `/notifications` | 2 · 2 · 2 | 10.6 · 15.5 · 12.1 |
| `/public/developers/{id}` · `/developers/{id}/reputation` | 3 · 15 | 13.7 · 25.1 |
| `/clients/{id}/profile` · reviews · payment records | 6 · 5 · 3 | 16.1 · 16.2 · 12.8 |
| `/me/bids` · `/me/earnings` · `/wallet/transactions` | 3 · 13 · 5 | 15.6 · 52.3 · 27.7 |
| `/projects/{id}/dashboard` · plan · payments | 3 · 7 · 19 | 13.3 · 27.6 · 51.7 |
| `/projects/{id}/activity` · tasks · risks | 6 · 6 · 6 | 22.3 · 19.0 · 21.5 |
| `/projects/{id}/bids` (client) | 14 | 41.6 |
| `/admin/disputes` · `/admin/disputes/{id}` · users · dashboard · audit | 4 · **44** · 4 · 11 · 2 | 36.9 · 72.0 · 17.1 · 32.8 · 20.4 |

(The " · " separators are for this table only.) Item 5 asserts the same count for 2 and 20 rows on
every list endpoint, re-measures this table on the load data with `EXPLAIN (ANALYZE, BUFFERS)` for
the five heaviest, and adds an index only with a before/after plan in §15 of the hand-over. The
admin case view and `/developers/{id}/reputation` are the first suspects.

## 7. Cache table (final shape; authorisation and visibility run before any read)

| Read | Key (`cache:v1:{name}:{scope}:{gen}:…`) | Shared by | TTL | Invalidated by (service, after commit) | Tests |
|---|---|---|---|---|---|
| `/public/projects`, plain first page (no `q`, no cursor) | `public_projects`, `public-projects`, limit | everyone (anonymous shape) | 60 s | publish; any status change into or out of BIDDING (deadline job, formation, cancel); bidding terms; budget raise; client hidden, suspended or banned; project hidden | write → read; two users both orders; hide → gone at once; cache down |
| `/public/projects/{id}` | `public_project`, `project:{id}`; the client's name is added after for signed-in callers | everyone; caller part not cached | 60 s | every write that bumps `public-projects` for that project; client renamed, suspended | signed in then out (and reverse) through Nginx with `Vary: Cookie`; ETag differs |
| `/public/stats` | existing key | everyone | 300 s | TTL only (D471) | ETag 304 through Nginx, weak compare |
| `/skills` | `skills`, `skills` | signed-in users (route needs sign-in) | 10 min | admin skill create, edit, deactivate | deactivated skill gone; anonymous still 401 before the cache |
| `/public/developers/{id}`, `/developers/{id}/reputation` | `developer_public`, `developer:{id}`; the developer's own extra part added after | everyone allowed to see the profile; self part never cached | 5 min | reputation update job (snapshot write), profile edit, portfolio or certificate change, suspension or ban, deletion, hiding | self vs. other both orders; hidden profile → 404 at once; error never cached |
| `/projects/recommended` | `recommended`, `recommended:{developer}`, + gen(`public-projects`) | that developer only | 5 min | own bid or withdraw (exists), own skills or hours, any `public-projects` bump; `_fresh_trust` stays live | another developer never gets it; bid → gone |
| CPM result inside `/plan` | `cpm`, `plan:{project}`, plan version | the pure computation only | 10 min | a new plan version (key changes); `plan:{project}` bumped by approved plan changes | member vs. client responses differ; new version recomputed |
| `/clients/{id}/profile` (public part) | `client_public`, `client:{id}`; `is_you` added after | every signed-in user allowed to see it | 5 min | `client_trust.refresh` and `refresh_all`, developer review or client response written, comment hidden or restored, client profile edit, suspension, ban, deletion | own profile; hidden comment gone at once; two users both orders |
| Dashboard (exists) | `dashboard`, `project:{id}`, shape | role shape | 30 s | as today | as today + generation eviction test |

**Never cached:** bids, money, disputes, reports, sanctions, notes, anything only an admin sees,
any error. `core/cache.py` changes first: a missing generation becomes a fresh unique value
(`SET NX` of a random token, never "0"); the lock is released in a `finally`; `cached()` uses the
`redis-cache` client; reads fall back to the loader when the cache is down (exists).

**ETags (D455):** strong `ETag` = SHA-256 of the body on stats, the project list (plain page), one
project, one developer; `If-None-Match` compared weakly (`W/` stripped, `*`, lists); 304 keeps the
security headers; `Cache-Control: private, no-cache`; `Vary: Cookie` on `/public/projects/{id}`.
Signed-in-only routes keep `no-store` and no ETag. Tested against the API and through Nginx with
gzip and brotli.

## 8. Failure table (final) and metrics

| Failure | User sees | API returns | Recovery | Test |
|---|---|---|---|---|
| one API replica killed | nothing, at most one retried request | < 1 % errors; Nginx routes around; idempotent writes never twice | chaos restarts it (`docker kill` doesn't); Nginx re-resolves (2 s) and uses it again | chaos `api-kill`: k6 errors, ledger, duplicate count for writes without a key (reported, D453) |
| `redis` restarted, data kept | nothing | 200 | — | chaos `redis-restart` |
| `redis` restarted, data lost | stays signed in | sessions from the database; lost queued jobs found | `jobs` rows QUEUED > timeout re-enqueued by the existing sweeps; outbox resends | chaos `redis-wipe` + jobs tests |
| `redis` unreachable | reads work; sign-in "try again" | auth 503; reads 200 within the 10 s limit (measured; target p95 < 1 s with D478); revoked/expired/suspended still refused; writes needing a Redis lock 503 | D478 memory, 5 s retry | integration tests written failing first; chaos `redis-down` (network disconnect) |
| `redis-cache` down | slower | 200 | none | unit + chaos `cache-down` |
| worker killed during formation | "failed, start again" ≤ 2 min | one team at most | D477 `formation.recover` | jobs test written failing first; chaos `worker-kill-formation` |
| worker killed during a money job (`lifecycle.expire` auto-approvals) | — | each release once | RQ retry; ledger idempotency key | jobs test; chaos `worker-kill-money` + `ledger_check` |
| worker killed while sending email | email arrives, perhaps twice | outbox row resent | outbox backoff | jobs test; chaos `worker-kill-email` (Mailpit count ≥ outbox rows) |
| mail service down | pages fast | outbox keeps rows | sent when back | chaos `mail-down` |
| GitHub / Judge0 slow or dead | other pages fast | timeout + breaker | breaker half-opens after 60 s | existing integration tests (not in this stack, D461) |
| Postgres down | "service unavailable, try again" | fast 503 (< 4 s: connect timeout 3 s), standard body, request id | pool reconnects (pre-ping); no restart | integration test written failing first; chaos `postgres-restart` |
| PgBouncer down | same | same | same | chaos `pgbouncer-restart` |

**Metrics (D458; labels never hold ids, emails or raw paths)**

| Metric | Type | Labels |
|---|---|---|
| `devsync_http_request_duration_seconds` (exists) | histogram | method, route template, status |
| `devsync_http_errors_total` (exists) | counter | method, route template |
| `devsync_job_duration_seconds` | histogram | task name (from the registry), outcome |
| `devsync_job_failures_total` | counter | task name, error class |
| `devsync_queue_depth` | gauge (collector on scrape) | queue (`high`, `default`, `low`, `failed`) |
| `devsync_cache_requests_total` | counter | cache name (§7), result (`hit`, `miss`, `error`) |
| `devsync_db_pool_checked_out` / `_overflow` / `devsync_db_pool_timeouts_total` | gauge / gauge / counter | engine (`web`, `job`) |
| `devsync_rate_limited_total` | counter | scope (fixed list) |
| `devsync_dependency_unavailable_total` | counter | dependency (`redis`, `database`) |

`/metrics` stays 404 at Nginx (test through the edge); `scripts/metrics_report.py` reads every api
replica (:8000) and worker (:9100) on `load_app` during a run and writes
`runs/load/<UTC>/metrics.md`.

## 9. k6 scenarios (`infra/k6/`, thresholds inside each script, summary JSON in `runs/load/<UTC>/`)

**Rate-limit arithmetic.** Limits stay as they are: Nginx 20 r/s (burst 40) and 50 connections per
address; app 120/min per user, bids 20/h, comments 60/h, formation 10/h per client and 1 concurrent
per project, SSE 3 per user, 30 open bids per developer, one standing bid per developer and project.

| Scenario | VUs and accounts | Per-VU pace | Per-user worst case vs. limit | Per-address |
|---|---|---|---|---|
| Mixed, 10 min | 200 VUs = 160 developers + 40 clients, one account and one source address each | one request, then 1.5–2.5 s think → ≈ 0.5 req/s ≈ 30/min | 30/min ≪ 120/min; bids 5 % × 0.5 × 600 s = 15 ≤ 20/h and ≤ 30 open (each developer bids on 15 distinct open projects from 80); comments ≈ 7.5 % × 300 = 22.5 ≤ 60/h | 0.5 r/s ≪ 20 r/s |
| Mix check | developers: search 60, dashboard 15, task move or comment 19, bid 6 % · clients: search 60, dashboard 40 % | | totals: search 60 %, dashboards 20 %, moves/comments 15 %, bids 5 % (k6 counters checked against the target ± 2 points) | |
| Formation (during mixed) | 10 clients × 3 projects ready to form | one run every 20 s → 30 runs | 3 runs per client ≤ 10/h; one per project | — |
| Spike | 0 → 400 VUs in 30 s, hold 60 s, down; own 400 accounts (reads, moves, comments; no bids) | 1 s think | ≤ 60/min | 1 r/s |
| Soak, 30 min | 100 VUs (80 developers, 20 clients) + a bidder pool of 300 developers | 3 s think ≈ 20/min | bids: 5 % × 33 r/s × 1,800 s ≈ 3,000 bids over 300 bidders = 10 each ≤ 20/h, ≤ 30 open, each on distinct projects from 80 | ≪ limits |
| Limits | 1 client over its 120/min from one address + 20 normal users | the client at 4 r/s | the client gets 429 with `Retry-After`; the others' p95 and error rate unchanged | 4 r/s ≤ 20 r/s, so the 429 is the app's |

**Thresholds (k6 fails the run):** mixed `http_req_duration{expected:true}` p95 < 400 ms, p99 <
1 s; `http_req_failed` < 0.5 %; a custom `server_errors` counter = 0; unexpected 429 counted as
errors; formation end-to-end (start → final status via `GET /formation-runs/{id}`) p95 < 8 s; spike:
no 5xx after 60 s from the peak and p95 back under 400 ms within 60 s; soak: API RSS growth < 100 MB
(sampled by `metrics_report.py` from `docker stats` each minute), pool timeouts 0.

**Checks look at content:** search returns items; a dashboard has its project id; a moved task's
new status reads back; a comment appears in the list; a bid returns its id and, after the run, the
seed check counts bids, moves and comments in the database against k6's success counters.

**Mechanics:** k6 runs as root with only `NET_ADMIN`, adds 400 addresses with `ip addr add … dev
eth0`, then `k6 run --local-ips 172.28.1.1-172.28.2.144`; `noCookiesReset: true`;
`insecureSkipTLSVerify` in k6 only; host `localhost:8443` mapped to Nginx with `--add-host`. The
API is checked to see the different addresses (access log sample). `infra/k6/sse_holders.py` keeps
100 notification streams open during mixed and soak (one per user, ≤ 3). k6's and the containers'
CPU and memory are recorded next to the summary.

**Load data (D459, `scripts/seed_load.py`, fixed seed):** ≈ 1,100 developers, 150 clients, 80
projects open for bids, 40 running projects (teams of 4 from the mixed developers, tasks and
milestones, funded escrows), 30 projects ready to form with enough eligible bids, 7,000 bids,
reputations; policy acceptances and agreements through the existing helpers; real server-side
sessions written to `runs/load/sessions.json` (0600, deleted after the run, never printed). After
every run: `ledger_check` and the audit-chain check on `devsync_load`. Seed time measured; target
≤ 5 min.

## 10. Chaos (`scripts/chaos.py`, load stack only, under a light k6 load of 20 VUs)

Each scenario: start the light load → wait 30 s (steady) → inject → keep the load 90 s → measure
→ restore (the script restarts what it stopped and waits for health and for Nginx to serve from
the replica again). Measured from k6's JSON output (one line per request): error rate in the window,
time from injection to the first and last error, time to the first success after restore. The
report goes to `runs/chaos/<UTC>/report.md` plus `report.json`; after all scenarios the ledger, the
audit chain and "one team per project" are checked. Scenarios: `api-kill`, `redis-restart`,
`redis-wipe`, `redis-down`, `cache-down`, `worker-kill-formation`, `worker-kill-money`,
`worker-kill-email`, `mail-down`, `postgres-restart`, `pgbouncer-restart`. The §16.1 location
`e2e/chaos` and the `chaos` marker are replaced by this host script (it has to stop containers);
the `chaos` marker stays registered and unused, recorded in D461. `make chaos SCENARIO=api-kill`
is the two-minute Demo 3 version and works offline.

## 11. Tests by layer and time budget

- **Unit (≈ 40 s in step 9):** cache keys, scopes and generation eviction; ETag matching (`*`,
  lists, weak tags, garbage); new settings and production validation (missing cache password,
  `LOAD_STACK`, D469); metric labels (a test lists every label value source); the load seed's
  refusal; `cache_scopes` grep test; D478 memory.
- **Integration (≈ 80 s):** through the test-stack pooler (`pooler` marker): RLS with 50 concurrent
  users over 3 server connections, empty context on a fresh transaction, timeouts (`SHOW` both
  roles; a `pg_sleep(6)` cut), prepared statements, rollback after an error; both Redis clients
  and what uses which (a test lists every caller); sessions with Redis lost and unreachable
  (revoked, suspended, expired); Postgres unavailable → 503 and recovery; single flight under
  concurrency; a failing loader releases the lock. The failing tests of Step 3 are written first.
- **Cache correctness:** one test file per row of §7 (write then read; other user's rights both
  orders; hidden content gone at once; cache down).
- **Query counts (`perf`, step 16, 0 s in steps 9–10):** every list endpoint 2 vs. 20 rows; search
  with client filters, client profile, workspace dashboard, admin case view.
- **Security (≈ 40 s in step 10):** rate limits across three replicas share one count (test stack
  with `--scale api=3` in the pooler job); forged `X-Forwarded-For` doesn't help; `/metrics`,
  `:9100` and readiness blocked at the edge; no personal route cacheable (a test over every GET:
  signed-in routes carry `no-store` and no ETag); 503 bodies carry no connection string, SQL or
  trace; retention keeps a file another case still uses.
- **Jobs:** formation, money and email with a killed worker, each with D457's rule.
- **Load and chaos:** `make load`, `make chaos`, gate step 18 only.
- **Frontend (Vitest):** `VirtualList` keyboard and screen-reader use on each converted list;
  prefetch on focus; existing Vitest, E2E, a11y and visual tests unchanged.
- **Manual (§17):** watch `metrics_report` during a k6 run; kill an API replica on the demo stack
  (two replicas) while using the app in a browser.
- **Coverage:** backend ≥ 90 %, frontend ≥ 75 %, critical modules ≥ 95 % (`core/cache.py`,
  `core/sessions.py`, `core/redis_health.py` join `CRITICAL_MODULES`). Changed behaviour means a
  rewritten test, never a deleted one. `pytest --durations=30` in every report.

## 12. Files, in D466's order (each item ≥ 1 commit `phase-15: …`, with its tests)

1. **Start:** this plan → `docs/plans/phase-15.md`; DECISIONS D449–D485; stub
   `docs/security-reviews/phase-15.md` (`Unresolved high findings: 0`); `phase15_checks` stub in
   `phase_gate.py`; `docs/sprints/sprint-13.md`; PROGRESS.
2. **Failure behaviour and metrics:** failing tests first; `core/redis_health.py`, `core/sessions.py`,
   `core/auth_middleware.py`, `core/middleware.py` (outermost 503 guard), `core/errors.py`,
   `db/session.py` (connection errors → 503), `services/formation.py` + `jobs/scheduler.py`
   (`formation.recover`), `core/metrics.py`, `gunicorn.conf.py`, `jobs/worker.py` (metrics server),
   `core/task_queue.py` (job metrics), `core/ratelimit.py` (counter).
3. **Stack → push:** `docker-compose.prod.yml` (pgbouncer, redis-cache, URLs), `docker-compose.load.yml`,
   `docker-compose.test.yml` (pooler), `infra/pgbouncer/entrypoint.sh`, `infra/nginx/nginx.conf`
   (resolver, zone, `resolve`), `core/config.py` (+ `validate_production`), `core/redis.py`
   (cache client), `scripts/gen_env.py`, `.env.example`, `Makefile` (`load`, `chaos`, demo),
   `scripts/demo_preflight.py`; pooler tests.
4. **Load data and k6:** `scripts/seed_load.py`, `infra/k6/{lib.js,mixed.js,formation.js,spike.js,soak.js,limits.js,sse_holders.py}`,
   `scripts/load_run.py` (orchestration, summary, machine and commit), `scripts/metrics_report.py`;
   first full-profile baseline on the gate laptop (Taeen) and smoke here **before** item 5.
5. **Query audits:** `tests/perf/test_query_counts.py` + fixes in the services; an `0022_…`
   migration only for a measured index.
6. **Caching and ETags → push:** `core/cache.py`, `core/cache_scopes.py`, `core/etag.py`,
   `api/v1/public.py`, `profiles.py`, `reputation.py`, `clients.py`, `marketplace.py`,
   `projects.py` (CPM), the invalidating services; tests per cache row.
7. **Frontend:** profile first (React profiler + Lighthouse); `app/prefetch.ts` where missing,
   image dimensions, `memo` on measured-slow charts, `VirtualList` on measured lists > 50 rows;
   `scripts/lighthouse.mjs` signed-in pages (D481).
8. **Chaos, ZAP, fuzzing:** `scripts/chaos.py`; `scripts/zap_scan.py` (three roles, OpenAPI GET
   operations with real ids, Phase 14 irreversible actions excluded); fuzz run.
9. **Finish → push:** `services/retention.py` (failing test first; every `file_ids` table in
   `models/money.py` and `models/fair_work.py`); `phase15_checks`; `/security-review`; documents
   (§14); PROGRESS.

## 13. Gate (`phase15_checks`, D464)

1. `phase14_checks` (needs the test database the tests and E2E left);
2. stop the test stack including Judge0's `sandbox` profile (its Postgres is in memory: nothing
   after this needs it);
3. `make load PROFILE=full` (seed, mixed + formation, spike, soak, limits) → k6 thresholds; then
   `make chaos PROFILE=full`; then `ledger_check`, the audit chain and one-team checks on
   `devsync_load`;
4. remove the load stack in a `finally`; check the documents exist (`docs/plans/phase-15.md`,
   `docs/security-reviews/phase-15.md`, the OWASP section in `docs/SECURITY.md`,
   `runs/chaos/*/report.md` written this run).

Lighthouse stays in step 16, ZAP in step 17. `DEMO_PHASES` unchanged. CI's `gate` job (90 min) is
not changed; a nightly `k6-smoke` job is added (§16.9).

**Before every push:**

```bash
python3 backend/scripts/phase_gate.py --phase 15 --only lint,types,static-security
python3 backend/scripts/phase_gate.py --phase 15 --only forbidden
(cd frontend && npx npm@10 audit && npm run build && npx vitest run)
python3 backend/scripts/phase_gate.py --phase 15 --only migrations   # last: resets the test stack
```

Before the last push also: the full backend suite in the test stack, `make fuzz`, `make zap`, the
Chromium E2E if it runs here, `make load PROFILE=smoke` and `make chaos PROFILE=smoke`; after any
API change `make openapi` and `npm run api:types`. Pushes use `refs/heads/phase-15` with your token
per command (entered in your own terminal so it never appears in the chat).

## 14. Documents (Step 8)

`docs/ARCHITECTURE.md` (stack, cache table, failure table, phase table corrected),
`docs/SECURITY.md` (OWASP Top 10 checklist: item, control, file, test, evidence; "Later phases"
numbers corrected; residual risks honest), `docs/TESTING.md` (how to run and read load and chaos;
D473 note), `docs/API.md` (ETags, 503), `docs/PAPER_ALIGNMENT.md` row A12 → Phase 16 (then
`check_paper_alignment.py`), `docs/BACKLOG.md` (FR-PROJ-5, FR-POST-1, FR-POST-2 checked against
Phases 11 and 14 with evidence; P14-3 done), `docs/OWNERSHIP.md`, `.env.example`, `gen_env.py`,
sprint notes, this plan's hand-over, PROGRESS every session. Every performance number names its
result file, machine and commit.

## 15. Risks

| Risk | Mitigation |
|---|---|
| A cache leaks one person's data | caller parts never cached; two users in both orders per row; hidden/suspended at once; `cache_scopes` review table |
| PgBouncer drops a timeout or mixes RLS contexts | pooler tests in step 9 through a real PgBouncer; D469 refuses a value that wouldn't apply |
| k6 "passes" on 401s, empty lists or cached errors | content checks; database counts after the run; unexpected 429 = error |
| Laptop memory or CPU is the limit | measure k6 and containers; report evidence to Sara and Taeen; never lower a threshold |
| Workers of a replica all recycle at once under load | watch `max_requests` drains in the soak; the D-phase 13 drain fix; report if seen |
| Step 9 / 10 over time | ≤ 150 s / ≤ 60 s budget; perf tests in step 16; measured after items 2, 3, 6 |
| `docker kill` leaves a replica down | the chaos script restarts and verifies Nginx uses it |
| Load networks collide with another project | D476 overlap check before start; never stop another project's containers |
| Seed too slow for the gate | services in batches; measure; cut nothing the thresholds need |
| Redis-down memory hides a real outage | 5 s window only; `devsync_dependency_unavailable_total`; readiness still reports it |

**Estimate:** 5–6 working days here, mostly runs. Items 3, 4 and 8 are the largest. Taeen measures
after items 3 and 6 and runs the gate.

## 16. Later sessions (Step 1 part A)

```bash
cd ~/DevSync && git fetch origin --tags
git checkout phase-15
git ls-remote --exit-code origin refs/heads/phase-15 && git merge origin/phase-15   # Taeen's fixes
git merge origin/main
make env && make up && make migrate
```

Never a rebase or a plain `git pull`. Then re-read `CLAUDE.md`, PROGRESS "Current state", this plan
and DECISIONS from D449, and carry on from the last commit.

## 17. Hand-over to Phase 16

- **E9's result files:** `runs/load/<UTC>/{report.json, report.md, summary-mixed.json,
  summary-spike.json, summary-soak.json, summary-limits.json, metrics-before.json,
  metrics-after.json, stats.jsonl, machine.json}` from the gate laptop's full run (commit and
  machine inside; formation's end-to-end times are k6's formation trend in `summary-mixed.json`);
  `run_experiments.py` reads the newest gate run, never a smoke run (`machine.json` says which).
- **Demo 3 load-and-kill (as built, D496):** on the load stack, never the demo stack (it has one
  replica set for the demo and chaos never touches it): `make chaos SCENARIO=api-kill KEEP=1` the
  first time (stack up and seed, then two minutes), then `make chaos SCENARIO=api-kill REUSE=1
  KEEP=1` for each showing; `make load-stack-down` at the end. It starts the light k6 load, kills
  one API replica, restarts it and prints the errors and the time until Nginx uses it again.
- **Gate time limits to confirm (D498):** the full load and chaos runs have 5,400 s each, set from
  smoke runs plus the fixed lengths; Taeen's first full gate run measures them.
- **Deployment guide needs:** the production overlay with PgBouncer and `redis-cache`, the
  connection budget (§5), `REDIS_CACHE_PASSWORD`, `DB_POOLER`, the metrics ports kept internal, the
  CI decision for the 5-hour gate (Taeen), the nightly k6 smoke.
- **Gate chaining:** Phase 16's checks that need the test stack must run before `phase15_checks`
  or start it again (step 2 above stops it).
- **CI:** the `gate` job still stops at 90 minutes while the gate takes over 5 hours: Taeen
  decides what CI runs (D464). The nightly `k6-smoke` job is added (`.github/workflows/ci.yml`).
- **Left over:** P13-5, P13-7 (Taeen), P13-6 and P14-4; P14-3's two jobs (`client_trust.refresh_all`,
  `disputes.advance`) not yet load-tested; the `www` → apex redirect, backups and the restore
  drill; the RLS helper rewrite if larger data shows a need (D492); `make demo-reset STAGE=3`
  timed on the gate laptop (P14-2, D446).

## 18. Verification (end to end)

1. `make up`, `make migrate`; the pooler and failure tests pass in the test stack.
2. `make load PROFILE=smoke` here and `PROFILE=full` on the gate laptop: summaries in
   `runs/load/`, every threshold met, database counts match k6.
3. `make chaos PROFILE=smoke` here, full on the gate laptop: every D457 row as written; ledger,
   audit chain, one team.
4. Caches: write → read shows the new data; hidden content gone at once; `/public/*` 304 through
   Nginx.
5. Lighthouse dashboards ≥ 90/85/95/95; ZAP 0 high/medium; fuzz clean.
6. Manual: watch the metrics report during a run; kill a replica on the demo stack while clicking.
7. Taeen: `make gate PHASE=15` → `PHASE 15 GATE: PASS` on the head of `phase-15`.
