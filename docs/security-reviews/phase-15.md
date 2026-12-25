# Security review: Phase 15 (performance, scaling and hardening)

Reviewed 2026-12-25 with `/security-review` over `ba32ab7..phase-15` (head `43a557e`): the 4,957
diff lines in `backend/app`, `infra/`, the Compose files, `backend/gunicorn.conf.py`,
`frontend/src` and `.github/`, read against the code and the RLS migrations they rely on. The
host-only tooling in `backend/scripts/` (load, chaos, ZAP, seed, gate) was treated as test tooling:
it never runs in production, and the load seed refuses any database but `devsync_load`. The
reviewer was the same assistant that wrote the code; no second person has read it yet. Findings
below 8/10 confidence are not counted.

Unresolved high findings: 0

The review found no finding at any level from 7/10 up.

## What was checked

- **Caches never cross users (D454, D494):**
  - **Keys and lifecycle:** keys are `cache:v1:{name}:{scope}:{generations}:{parts}`, and a
    missing generation becomes a new random token, so an eviction can't bring back an invalidated
    entry. A loader that raises stores nothing.
  - **Developer profile:** visibility (`profile_visible`, a definer function in the caller's
    session) is checked live before any cache read. Only `PUBLIC` profiles are stored, and
    anonymous and signed-in callers have separate entries.
  - **Developer reputation:** the developer's own view is never cached. Others read only tables
    every signed-in user may read.
  - **Client profile:** `authorize` and the live client check run on every request. The loader is
    SYSTEM, and `is_you` is set after the read.
  - **Public project:** the loader refuses DRAFT projects even when RLS would show an owner their
    own. The client's name is added after the read, for signed-in callers only.
  - **Recommendations:** each developer has their own scope.
  - **The CPM:** cached only after `workspace.load` (participant or 404), keyed by a hash of its
    inputs.
  - **Invalidation:** scopes are bumped after the commit, never before.
- **ETags (D455):** `Cache-Control: private, no-cache` throughout. `Vary: Cookie` is set where a
  signed-in caller gets a part of their own. The tag is a hash of the body the caller would have
  received anyway, and a 304 has no body. Signed-in routes keep `no-store` and send no ETag.
- **Sessions while Redis is down (D478):**
  - The database path (`auth_session_restore`) still applies expiry and the inactive statuses.
    Suspended users still meet restricted mode.
  - Rotation waits; the absolute limit still applies.
  - A revoke writes the database, and once Redis returns `purge_cached()` drops the cached
    copies. As a backstop, the minute write in `touch` only matches unrevoked rows and ends the
    session otherwise.
  - Database errors in the session step now answer 503, so they fail closed.
- **RLS behind PgBouncer (D451):** the user and role are set with `set_config(..., true)` inside
  every transaction (`after_begin`). Nothing in `backend/app` sets a session-level value, so the
  empty `server_reset_query` is safe. `tests/integration/test_pooler.py` runs 50 users over 3
  server connections.
- **Metrics and internal endpoints:** `/metrics` and readiness are blocked at Nginx and now return
  the API's full 404 (D497). Worker metrics (port 9100) are on the internal `app` network only and
  published nowhere. Metric labels go through `_label`, so no ids or user data.
- **Nginx:** re-resolving the replicas and dropping `http_503` from `proxy_next_upstream` (D496)
  change routing only. The load stack publishes no port.
- **PgBouncer and secrets (D479):**
  - Passwords come from the environment only (required with `${…:?}`). They are written with
    `umask 077` to tmpfs and unset afterwards.
  - Authentication is `scram-sha-256`; the statistics user gets statistics only.
  - Production requires a password in `REDIS_CACHE_URL` and refuses `LOAD_STACK` outside the
    localhost demo stack.
- **Batched reads (D492):** each batched query was compared with the one it replaced:
  - `admin_flags`, `dispute_views._admins` and `assessment_admin.list_questions`;
  - `plan_changes.listing`, `reputation_inputs.*_many` and `reputation_read.read_many`;
  - `reports._people_projects` and `workspace.people`.

  Each keeps its filters, its session and the authorisation step before it.
- **Retention (D498):** `_still_used` only removes files from the deletion set. It can't widen
  what is deleted or shown.
- **Outage answers (D470):** the 503 body carries the standard message and the request id, and
  nothing about the dependency, connection or SQL.
- **CI:** the new `k6-smoke` job runs only on the nightly schedule, with no untrusted input.

## Found and fixed during the phase (by testing, before this review)

1. **The edge's 404 for `/metrics` and `/api/v1/health/ready` had no CSP and no HSTS** (ZAP
   Medium 10038, found when ZAP first requested every documented GET). It is now the API's own
   404 with every header, and `tests/edge/test_edge.py` checks the headers (D497).
2. **Gunicorn's runtime control socket** (opened by default since 25.1) was a management
   interface nobody used. It is switched off, with a unit test (D496).
3. **A database outage answered 500s** (the cache tracker hid the driver error) instead of the
   503 that carries no internals. It is fixed, and a test was written failing first (D496).
4. **Retention deleted a file another case still used.** It is fixed, and a test was written
   failing first (D498).

## Below the bar (noted, not findings)

1. **Revocation during a Redis outage seen by only one process.** If one API process saw Redis
   as down while another didn't, a session revoked during the outage could keep its Redis copy
   on the other process. That lasts until the minute write in `touch` ends it or the purge after
   recovery drops it, about 60 s at most. It is a timing edge case, so it isn't counted.
2. **A change made directly in the database** (not through the app) stays cached until the TTL,
   at most 10 minutes. App writes bump their scopes. Recorded as a residual risk in
   `docs/SECURITY.md`.

## Not proven here

- **On the gate laptop (Taeen):**
  - the full load profile and full chaos run;
  - `make gate PHASE=15`.
- **Sara's manual checks (`docs/TESTING.md`, Phase 15):**
  - watching the metrics during a load run;
  - stopping a demo API replica by hand while using the app;
  - the 304 on a public project, and never on a signed-in page.
