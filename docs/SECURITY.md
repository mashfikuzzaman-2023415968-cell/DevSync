# Security

Written from spec §14; grows every phase (§14.13). Each control links to its tests.

## Threat model (STRIDE)

Assets (§14.1): accounts and sessions, personal data, sealed bids, project content and files,
reputation, admin powers, platform settings, the audit log and secrets (money, reviews and
disputes arrive in later phases). The table covers every component and data flow built through
Phase 5 (see [`ARCHITECTURE.md`](ARCHITECTURE.md) and [`design/architecture.svg`](design/architecture.svg));
paths are relative to `backend/` unless they start with `frontend/` or `infra/`. Rows for
components that do not exist yet name the phase that adds them. Each control's tests are in the
"Controls implemented" tables below.

S = Spoofing, T = Tampering, R = Repudiation, I = Information disclosure, D = Denial of service,
E = Elevation of privilege.

### Edge and transport (browser ↔ Nginx ↔ API)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| S | Host-header attacks, DNS rebinding | Nginx answers 400 to unknown hosts and proxies with `$server_name` (`infra/nginx/nginx.conf`); `TrustedHostMiddleware` with `ALLOWED_HOSTS` (`app/main.py`) | Production host names are set at deployment (Phase 15) |
| S | Spoofed client IP to dodge per-IP limits | Nginx overwrites `X-Forwarded-For` with `$remote_addr` (`infra/nginx/proxy-api.conf`); the app trusts it only from `TRUSTED_PROXY_IPS` (`app/core/netutil.py`, `gunicorn.conf.py`) | Many users behind one NAT share one IP budget (D53) |
| T | Traffic tampering, downgrade | TLS 1.2/1.3 only, modern ciphers, HTTP → 301, HSTS 1 year (`infra/nginx/nginx.conf`, `proxy-api.conf`) | Self-signed/mkcert certificates in development and demos (D3) |
| T | Clickjacking, injected content | `frame-ancestors 'none'`, exact CSP without `unsafe-inline`/`unsafe-eval`, per-response style nonce (`infra/nginx/security-headers.conf`, D23); API responses carry their own `default-src 'none'` CSP (`app/core/middleware.py`) | Nonce equals the Nginx request id, which appears in internal logs (accepted, Phase 2 review) |
| I | Caching of private responses; internal endpoints | `Cache-Control: no-store` on API responses and `index.html`; `/metrics` and `/api/v1/health/ready` → 404 at Nginx; docs/OpenAPI off in production (`app/main.py`) | — |
| I | Verbose errors | One error shape with a request id; unknown errors → generic 500, trace only in server logs (`app/core/errors.py`, `UnhandledExceptionMiddleware`) | — |
| D | Floods, slowloris, oversized bodies | `limit_req` 20 r/s (5 r/s on `/auth/`) and 50 connections per IP, 1 MB body (25 MB on upload routes), 15 s body timeout, 3 s connect / 30 s read (`infra/nginx/*.conf`); app body limit 256 KB JSON (`app/core/middleware.py`), 10 s route timeout, Gunicorn 30 s, global 120/min per user, 60/min per IP (`app/core/auth_middleware.py`) | No CDN or upstream DDoS protection (out of scope); load and chaos results come in Phase 14 |
| E | Unsupported methods (TRACE) | Method allowlist → 405 JSON (`infra/nginx/nginx.conf`) | — |

### Accounts, sessions and CSRF (Phase 1)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| S | Credential stuffing, password guessing | Argon2id + rehash, zxcvbn ≥ 3, bundled breached list (`app/core/security.py`); login 5/min and 20/h per IP+email, progressive delay, 15-minute lock after 10 failures with an email notice (`app/services/auth/login.py`, `app/core/ratelimit.py`); ALTCHA CAPTCHA after failures and always for admins (`app/core/captcha.py`) | Lockout can be triggered by someone who knows the email (accepted, Phase 1 review) |
| S | Fake or duplicate accounts, bots | Phone OTP (hashed, 5 min, 5 attempts, 60 s resend) and one account per phone; email link (hashed, single use); CAPTCHA, honeypot, minimum fill time (`app/services/auth/registration.py`, `frontend/src/features/auth/Honeypot.tsx`) | SMS is simulated (`console` in development, `noop` in tests; config refuses `console` in production); a real provider arrives in Phase 15 |
| S | Session theft or fixation | Opaque 256-bit token in `__Host-ds_session` (HttpOnly, Secure, SameSite=Lax); only its SHA-256 stored; rotation every 15 min and on login/privilege change/step-up; idle 30 min (admins 15), absolute 7 days; logout-all and per-device sign-out (`app/core/sessions.py`, `app/core/auth_middleware.py`) | A stolen cookie works until rotation/idle expiry; new-device emails tell the user (`app/services/auth/login.py`) |
| S | Admin account takeover | Mandatory TOTP (AES-GCM secret, ±1 window, replay-proof `last_used_step`), 10 Argon2id recovery codes, step-up for sensitive actions (`app/services/auth/credentials.py`) | — |
| T | Cross-site request forgery | Double-submit `__Host-ds_csrf` bound to the session by HMAC + `X-CSRF-Token` + Origin/Referer = `PUBLIC_ORIGIN` on every unsafe request (`app/core/csrf.py`) | — |
| T | Open redirect after sign-in | `return_to` validated on server and client (`app/core/redirects.py`, `frontend/src/lib/redirects.ts`) | — |
| R | "I never changed my password / signed in" | Security events written to the hash-chained audit log with actor, IP and request id (`app/core/audit.py`, trigger in `alembic/versions/0001_foundation.py`) | Audit viewer and chain verification UI arrive in Phase 12 |
| I | Account enumeration | Uniform registration, login and reset responses; dummy hash for unknown users; timing tested (`app/services/auth/*`) | — |
| I | Secrets in logs | structlog redaction of keys and values (`app/core/logging.py`); auth bodies never logged | — |
| D | OTP/email flooding | OTP 1/60 s and 5/h per phone and IP; reset 3/h; email resend 3/h; auth scopes fail **closed** if Redis is down (`app/core/ratelimit.py`) | Redis outage blocks sign-in (by design) |

### Authorization and the database (all phases)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| E | Missing or wrong permission check | Deny-by-default `authorize(principal, action, resource)`; 401/403/404 semantics (`app/core/authz.py`); route × role matrix test fails for any unlisted route | — |
| E | Buggy query returns other users' rows | RLS ENABLE + FORCE on every table, transaction-local `app.user_id`/`app.role` from the server session, fail closed as GUEST (`app/db/context.py`, migrations 0002–0007, `scripts/check_rls.py`) | SYSTEM sessions (worker role) see more by design; used only after the caller is authorised (D50) |
| E | Privilege via DB role | Roles without SUPERUSER/BYPASSRLS; app has DML only; migrator owns the schema; definer functions pin `search_path`, EXECUTE revoked from PUBLIC (`infra/postgres/init/01-roles.sh`, migrations) | — |
| E | Role or ownership tampering (mass assignment) | `extra="forbid"` schemas; server sets owner ids, roles, statuses, scores (`app/schemas/*`) | — |
| E | Admin area discovery | `/admin/*` answers 404 to non-admins; admin code in a separate chunk loaded only after `/admin/session` (`app/core/authz.py`, `frontend/src/app/guards.tsx`) | Optional `ADMIN_ALLOWED_CIDRS` allowlist not configured in development |
| T | Audit log rewriting | INSERT-only grants, UPDATE/DELETE blocked by trigger, hash chain (`alembic/versions/0001_foundation.py`, D12) | A database superuser could still rebuild the chain (host compromise is out of scope) |
| D | Slow queries holding connections | `statement_timeout` 5 s (app) / 30 s (worker), `lock_timeout`, `idle_in_transaction_session_timeout` (`app/db/session.py`, `01-roles.sh`) | — |

### Profiles, files and skill tests (Phase 3)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| T | Malicious uploads (polyglots, active content, PDF actions, decompression bombs) | Type by signature with per-kind allowlists; polyglot, markup and PDF-action checks; Pillow re-encode under a pixel budget, EXIF/GPS stripped; streamed to a 0600 temp file under a size limit (`app/uploads/*`, D31) | ClamAV hook not enabled (`scan_status = SKIPPED`); rare false rejections of images (accepted) |
| T | Path traversal | Random UUID storage keys; names kept only as sanitised metadata (`app/uploads/storage.py`) | — |
| I | Reading someone else's file (IDOR) | Authorization in the `file_access` definer → 5-minute HMAC-signed URL → `X-Accel-Redirect` into an `internal` location with attachment, nosniff and sandbox CSP (`app/services/files.py`, `app/api/v1/files.py`, `infra/nginx/nginx.conf`, D32) | Anyone holding a signed link can use it for 5 minutes (accepted, D32) |
| I | Private profile data | No email/phone on public profiles; visibility setting enforced by `profile_visible` (clients-only profiles need a verified client) (migration 0004, `app/services/profiles.py`) | — |
| T | Self-verified certificates or skill evidence | Verification is admin-only in the service and a trigger (D35); evidence written only by definers | Admin verification screen arrives in Phase 12 |
| T/I | Cheating on timed tests | Correct answers never leave the DB (`attempt_questions`, `score_test_attempt`); server-side timer, late answers refused, one open attempt with an advisory lock, 30-day retake, 10 starts/h (`app/services/skill_tests.py`, D33) | Question quality depends on the human review of the 128 drafted questions (D34) |
| D | Storage exhaustion | 20 uploads/h, per-file size limits, orphan cleanup job (`app/jobs/profile_jobs.py`) | The §14.8 daily volume quota (500 MB/day) is not a separate rule yet; uploads are capped by count and file size |

### Projects and planning (Phase 4)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| I | Reading another client's draft | RLS: drafts visible only to their client and admins; non-owners get 404 (`alembic/versions/0005_projects_planning.py`, `app/services/projects.py`) | — |
| T | Lost updates / blind overwrite | `If-Match` with the project version; stale write → 409 (`app/api/v1/projects.py`) | — |
| T | Publishing an invalid or unfunded plan; editing after publish | Publish guards in the service **and** a DB trigger (verified payment method, ≥ 1 slot, shares 100 %, acyclic, risk acknowledgement); baseline frozen by trigger (D39, D40) | Payment-method verification is simulated (D39) |
| D | Cyclic or huge plans | Cycle → 422 (never a hang); bounded milestones/dependencies; 300-milestone CPM < 50 ms (`app/algorithms/cpm.py`) | — |
| R | Disputed cancellations | Cancellation requires a reason (1–500 characters) and is audit-logged | — |

### Marketplace and sealed bidding (Phase 5)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| I | Developers seeing others' bids | RLS on `bids`/`availability_reservations` (bidder, project client, admin only); `bid.view` vs `bid.read` actions; search and public lists never select bid columns (`alembic/versions/0006_marketplace_bidding.py`, `app/services/marketplace.py`) | Bid prices are visible to the client during bidding (spec), sealed from other developers |
| I | Leaking bidder data through eligibility | Eligibility computed in a SYSTEM session after the caller is authorised as owner; only verdicts returned; the developer's dry run never ranks against other bids (`app/services/bids.py`, D50, D54) | — |
| T | Late bids, bids on closed projects | Place/edit/withdraw/preview require BIDDING **and** `now < bidding_deadline` (409) (D54) | — |
| T | Bid spam, duplicate bids | One ACTIVE bid per developer (partial unique index, D49), 20 bid writes/h, mass assignment → 422 | — |
| T | Referencing someone else's portfolio | `portfolio_item_ids` must be the bidder's own (422) (D54) | — |
| T | Clients switching the filter off | Bidding terms bounded: standards only within the relaxation range, budget only up, slots only down, If-Match, audited (`app/services/bidding_terms.py`, D54) | — |
| D | Search abuse (regex/NUL/huge queries) | `plainto_tsquery`, control characters stripped, ≤ 20 skill filters, whitelisted sort, validated keyset cursors, bounded `q` and `limit` (`app/services/marketplace.py`, D52) | — |
| D | Expensive bids view | Batched reads: 200 bids in ≤ 25 queries, < 2 s (`tests/perf/test_bids_view_perf.py`) | — |
| E | Double booking of developers | Availability reservations checked at bidding (`app/algorithms/availability.py`) | Must be re-checked when invitations are accepted (Phase 8) |

### Reputation engine (Phase 6)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| T | Developers or clients writing reputation | No endpoint writes reputation (write methods 405); `reputation_history`, `reputation_snapshots`, `reputation_skill` and `reputation_log` are SYSTEM-write under RLS with `is_system()` (worker login role); the 0006 snapshot policy tightened the same way (D99) | Real evidence arrives in Phase 11 (until then histories are simulated and labelled, D84) |
| R | Rewriting how a reputation changed | `reputation_log` append-only: row trigger refuses UPDATE/DELETE for every role; no UPDATE/DELETE/TRUNCATE grant (migration 0012) | — |
| I | Reading another developer's history or evidence | History and log: developer and admins only (RLS + `reputation.history`); the newcomer basis (verified items) is returned only to the developer themself; hidden profiles' reputation is 404 (D101) | — |
| T | Bad settings skewing reputations | Settings validation refuses κ ≤ 0.5, α_x/α_e ≥ 0.5, weights not summing to 1, cap ≤ 0 | — |
| I | Simulator ground truth leaking | Latent traits stay in the simulator; only §9.1.1 inputs are stored (`test_ground_truth_is_not_part_of_the_records`) | — |

### Team formation and job streams (Phase 7)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| T | Rigging a run (seed, snapshot, result) | Seed generated by the server (a body `seed` is 422); snapshot, params, seed and settings version immutable after insert even for SYSTEM (trigger); runs never deleted; writes SYSTEM-only (`is_system()`); admin re-run verifies reproduction | — |
| I | A bidder learning other bids | Explanations readable only by the bidder and admins (authz + RLS `is_bid_owner`); they carry the selected bid's days and price in the same slot (§9.8's hint) but no id, name or person; a response-scanning API test | The selected bid's price in one's own slot is disclosed by design (§9.8) |
| E | Another client running, reading or confirming a team | Ownership in the service (404), RLS on runs and teams, `formation.*` policies, authz matrix | — |
| D | Run flooding / CPU exhaustion | 10 starts an hour per client, one run at a time per project, PSO timeout (`pso.timeout_seconds`), RQ 60 s timeout without retry, bounded settings | A dead worker's run blocks the project for at most 5 minutes |
| S | Cross-site use of the event stream | Session cookie (SameSite) + refused foreign `Origin` / cross-site `Sec-Fetch-Site`; requester-or-admin only; events limited to ids, progress and fitness by an allow-list of keys | — |
| D | Holding streams open | At most 3 streams per user (Redis counter with a 31-min expiry), 30-min cap, no DB connection held, Nginx read timeout 60 s with 20 s heartbeats | A stream that never starts holds its slot until the counter expires |

### Background jobs, email and Redis

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| E | Forged or stale job payloads | Jobs reload data and re-check state; never trust the payload (`app/jobs/tasks.py`); queue names allowlisted (`app/jobs/queues.py`) | — |
| T | Email header injection, HTML injection in emails | Header validation, HTML-escaped values, control characters stripped (`app/integrations/email.py`) | — |
| I | Lost or duplicated emails | Transactional outbox written in the business transaction, delivered with backoff (`app/services/outbox.py`, `app/jobs/email_jobs.py`) | Mailpit only in development/demos; production SMTP in Phase 15 |
| I/T | Redis access | Password required, only on the `app` network, no published port (`docker-compose.yml`) | Password visible on the Redis command line inside the container (accepted for development) |
| D | Redis down | Auth rate limits fail closed, other limits fail open and log; recommendation cache fails open | — |

### Frontend (SPA)

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| T | XSS | React escaping, no `dangerouslySetInnerHTML`/`eval` (ESLint + `scripts/check_forbidden.py`), strict CSP, Zod without eval (`frontend/src/features/auth/schemas.ts`) | — |
| I | Third-party tracking or supply-chain scripts at runtime | Everything self-hosted (fonts, 3D assets, stills); CSP `connect-src 'self'` | — |
| E | Trusting client-side guards | Guards only decide what to show; every check repeats on the server (`frontend/src/app/guards.tsx`) | — |
| I | Error reports leaking data | `/client-errors` size- and rate-limited, CSRF-protected, query strings and secrets removed (`app/services/client_errors.py`) | — |

### Supply chain, configuration and containers

| | Threat | Mitigation as implemented | Residual risk |
|---|---|---|---|
| T | Vulnerable or malicious dependencies | Hashed lock files, 14-day age rule except for security fixes (D1, D51), pip-audit, npm audit, Trivy, Semgrep, Bandit, gitleaks in the gate; Dependabot weekly | — (Node 22 LTS since Phase 6, D83) |
| I | Committed secrets | `.env` gitignored, `make env` generates secrets, gitleaks over the working tree, `.dockerignore` allowlist | — |
| E | Insecure production config | Startup refuses weak secrets, console SMS, debug, http origins, password-less Redis, `*` hosts, insecure cookies, CAPTCHA bypass (`app/core/config.py`) | — |
| E | Container escape / lateral movement | Non-root, read-only root FS, `no-new-privileges`, `cap_drop: ALL`, only Nginx publishes ports, `sandbox` network internal (`docker-compose*.yml`) | Judge0's isolation (Phase 13) depends on Judge0 |

### Later phases (to be filled in the phase that builds them)

| Component | Phase |
|---|---|
| Invitations, lead permissions, team repair | 8 |
| Workspace, comments, activity events (the SSE pattern exists since Phase 7) | 9 |
| Ledger, escrow, `post_transaction()`, idempotency keys, money property tests | 10 |
| Reviews (blind visibility, immutability, integrity, trust weighting) | 11 |
| Disputes, admin console, step-up on sensitive actions, audit viewer, data export/deletion | 12 |
| GitHub token, webhooks, Judge0 isolation, SSRF and email header tests | 13 |
| Fair work, client trust, sanctions, case evidence | 14 (done, below) |
| ZAP as three roles, load and chaos, final OWASP Top 10 checklist | 15 (done, below) |
| Production deployment, backup encryption and restore drill | 16 |

## Controls implemented (Phase 0)
| Control | Where | Tests |
|---|---|---|
| Production config validation (weak secret, console SMS, debug, http origin, Redis without password, `*` hosts, insecure cookies, CAPTCHA bypass) | `backend/app/core/config.py` | `tests/unit/test_config.py` |
| Log redaction of secrets | `backend/app/core/logging.py` | `tests/unit/test_logging.py` |
| Safe errors (no traces, request id) | `app/core/errors.py`, `app/core/middleware.py` | `tests/unit/test_errors.py` |
| Trusted hosts, 256 KB body limit, security headers, route timeout | `app/main.py`, `app/core/middleware.py` | `tests/api/test_app.py` |
| Append-only, hash-chained audit log; least-privilege grants | `alembic/versions/0001_foundation.py` | `tests/integration/test_foundation_db.py` |
| DB roles: migrator / app / worker / readonly, no superuser, no BYPASSRLS | `infra/postgres/init/01-roles.sh` | `tests/integration/test_foundation_db.py::test_app_role_has_no_ddl` |
| TLS 1.2+, HTTPS redirect, HSTS, exact CSP, headers, TRACE blocked, body limits, timeouts, internal endpoints hidden | `infra/nginx/` | `tests/edge/test_edge.py`, `frontend/e2e/smoke.spec.ts` |
| Hardened containers (non-root, read-only, no-new-privileges, cap_drop ALL) | `docker-compose*.yml`, Dockerfiles | gate step 18 |
| Forbidden patterns, layer rules, gitleaks, Bandit, Semgrep, pip-audit, npm audit, Trivy | `backend/scripts/`, `infra/semgrep/` | gate steps 5–7 |
| Dependency update policy | `.github/dependabot.yml` | — |

## Controls implemented (Phase 1)
| Control | Where | Tests |
|---|---|---|
| Row-level security on every table (ENABLE + FORCE), fail-closed context, SECURITY DEFINER pre-auth functions | `alembic/versions/0002_identity_rls.py`, `app/db/context.py` | `tests/integration/test_rls.py`, `scripts/check_rls.py` |
| Argon2id passwords with rehash, zxcvbn ≥ 3, breached list, uniform timing | `app/core/security.py` | `tests/unit/test_security.py`, `tests/security/test_login_sessions.py` |
| Registration (uniform), phone OTP (hashed, 5 min, 5 attempts, 60 s resend), email links (hashed, single use) | `app/services/auth/registration.py` | `tests/security/test_registration_verification.py` |
| Opaque rotating sessions (15 min rotate + 30 s grace, 30/15 min idle, 7 days absolute), revoke/logout-all, Redis + DB | `app/core/sessions.py`, `app/core/auth_middleware.py` | `tests/security/test_login_sessions.py`, `tests/integration/test_sessions_ratelimit.py` |
| CSRF double-submit + Origin | `app/core/csrf.py` | `tests/unit/test_csrf_redirects.py`, `tests/security/test_login_sessions.py` |
| Rate limits (§14.8), progressive delay, lockout + email | `app/core/ratelimit.py`, `app/services/auth/login.py` | security + integration tests |
| ALTCHA CAPTCHA (single use), honeypot, minimum fill time, adaptive on login, always for admins | `app/core/captcha.py`, `frontend/src/lib/captcha.ts` | `tests/unit/test_captcha_email_totp.py`, security tests |
| Admin TOTP (AES-GCM secret, ±1 window, replay-proof), recovery codes, step-up | `app/services/auth/credentials.py`, `login.py` | `tests/security/test_admin_totp.py` |
| Admin area hidden (404) + separate frontend bundle | `app/core/authz.py`, `frontend/src/app/guards.tsx` | matrix test, `frontend/e2e/auth.spec.ts` |
| Central authorization + route × role matrix | `app/core/authz.py` | `tests/security/test_authz_matrix.py` |
| Open-redirect validator (server + client) | `app/core/redirects.py`, `frontend/src/lib/redirects.ts` | unit + property tests |
| Contract fuzzing (no 5xx, schema-conformant) | — | `tests/api/test_schemathesis.py` |
| Production: no test router, no docs | `app/main.py` | `tests/api/test_app.py` |

## Controls implemented (Phase 2)
| Control | Where | Tests |
|---|---|---|
| Strict CSP for every screen; per-response style nonce for runtime `<style>` (D23); no inline scripts/styles in the build; Zod without eval | `infra/nginx/*.conf`, `frontend/src/lib/nonce.ts`, `frontend/src/features/auth/schemas.ts` | `backend/tests/edge/test_edge.py` (exact CSP, nonce matches the page and changes per response), `frontend/e2e/csp.spec.ts` (all screens, dialogs and menus open), `frontend/tests/build/no-inline.test.ts` |
| Nothing loaded from other origins (fonts, 3D environment, stills all local) | `frontend/src/components/three/*`, `frontend/src/assets/stills` | `frontend/e2e/csp.spec.ts`, `frontend/e2e/home.spec.ts` |
| Dev-only tools (UI kit, stills renderer) never shipped | `frontend/src/app/router.tsx` (`DEV_TOOLS`) | gate step 2 + phase checks (`check_no_dev_tools`) |
| Fetch wrapper: CSRF, 401 → guards, 403/429 toasts with wait time, offline banner | `frontend/src/api/client.ts`, `frontend/src/app/queryClient.ts` | `frontend/src/api/client.test.ts`, `frontend/src/app/app.test.ts` |
| Route guards and role shells; admin navigation only in the admin chunk | `frontend/src/app/guards.tsx`, `RoleShell.tsx`, `features/admin/*` | `frontend/e2e/shell.spec.ts`, `auth.spec.ts` |
| Public stats expose aggregates only (definer function) | `alembic/versions/0003_public_stats.py` | `tests/integration/test_rls.py`, `tests/api/test_public.py` |
| Client error reports: size, rate limit, CSRF, sanitizing (no query strings or secrets in logs) | `app/api/v1/public.py`, `app/services/client_errors.py` | `tests/unit/test_client_errors.py`, `tests/api/test_public.py` |
| No dangerous DOM sinks; accessibility checks on every screen | ESLint, `scripts/check_forbidden.py` | gate steps 3, 6, 14 |

## Controls implemented (Phase 3)
| Control | Where | Tests |
|---|---|---|
| Upload pipeline: streamed to a 0600 temp file under a size limit; type by signature; polyglot, active-markup and PDF-action checks (hex-escaped names, compressed object streams); Pillow re-encode under a pixel budget (EXIF/GPS stripped, ≤ 4096 px); random UUID keys, sanitized names as metadata only (D31) | `app/uploads/*` | `tests/unit/test_uploads.py` (100% coverage), `tests/security/test_profiles_files.py`, `e2e/phase3.spec.ts` (GPS gone after download through Nginx) |
| Downloads: authorization in the `file_access` definer → 5-minute HMAC-signed URL → `X-Accel-Redirect` into an `internal` Nginx location with attachment, nosniff, sandbox CSP (D32) | `app/services/files.py`, `app/api/v1/files.py`, `infra/nginx/nginx.conf` | expiry, tamper, other key, IDOR tests; `e2e/phase3.spec.ts` headers |
| RLS on every new table (owner / admin; question bank admin + SYSTEM only); attempts and evidence written only by definers; taxonomy read-only; verification and stored-file identity guarded by triggers (D35); `caller_is_system()` in definers (D36) | `alembic/versions/0004_profiles_files_tests.py` | `tests/integration/test_rls_profiles.py` |
| Correct answers never leave the database: questions via `attempt_questions`, scoring via `score_test_attempt`; response schemas have no answer fields | `app/schemas/skill_tests.py`, migration 0004 | `tests/security/test_skill_tests.py` (schema assertion, lifecycle) |
| Server-side timer, late answers refused, one open attempt, 30-day retake rule, advisory lock against parallel starts (D33) | migration 0004, `app/services/skill_tests.py` | lifecycle tests, jobs tests |
| Mass assignment (`user_id`, `status`, `position`, `score`, `correct`) → 422; IDOR → 404; injection corpus stored as inert text; no email/phone on public profiles | `app/schemas/profiles.py`, services | `tests/security/test_profiles_files.py`, `test_authz_matrix.py` |
| Larger body limit only for POSTs to the upload routes; JSON stays 256 KB | `app/core/middleware.py` | `test_json_endpoints_keep_the_small_body_limit`, oversize test |

## Controls implemented (Phase 4)
| Control | Where | Tests |
|---|---|---|
| RLS on all 7 project tables (ENABLE + FORCE): drafts private to their client, non-DRAFT projects public, writes owner-only; child tables and the plan baseline follow project visibility via `project_visible()`/`is_project_client()` SECURITY DEFINER helpers (pinned `search_path`, EXECUTE revoked from PUBLIC) | `alembic/versions/0005_projects_planning.py` | `tests/integration/test_rls_projects.py` |
| Deny-by-default authz: `project.create/write/read/cancel`, `payment.verify`; ownership deferred to the service and returned as 404 (existence not leaked); admins can read/cancel but not edit others' drafts | `app/core/authz.py`, `app/services/projects.py` | `tests/security/test_authz_matrix.py`, `test_projects.py` (IDOR → 404) |
| Optimistic concurrency: `PATCH /projects/{id}` requires `If-Match`; stale write → 409 `VERSION_CONFLICT` (prevents lost updates / blind overwrite) | `app/api/v1/projects.py`, `app/services/projects.py` | `test_projects.py` version-conflict test |
| Publish guards in service **and** DB trigger: verified payment method (D39), ≥1 slot, shares = 100%, acyclic plan, schedule-risk ack (D40); baseline identity/content frozen by trigger | migration 0005, `app/services/projects.py` | `test_publish_requires_payment_then_succeeds`, `test_editing_after_publish_is_rejected` |
| Mass assignment (`client_id`, `status`, `version`) → 422; CPM cycle → 422 (not a hang); whole-set replaces validated (Σ shares, Σ counts); no raw SQL (ORM only) | `app/schemas/projects.py`, `app/algorithms/cpm.py` | `test_projects.py`, `tests/algorithms/test_cpm.py` |

## Controls implemented (Phase 5)
| Control | Where | Tests |
|---|---|---|
| Sealed bids in the database: RLS on `bids`/`availability_reservations` makes a bid visible only to its developer, the project's client and admins — never another developer; writes are the bidder's while BIDDING (or SYSTEM) | `alembic/versions/0006_marketplace_bidding.py` | `tests/integration/test_rls_bids.py`, `tests/security/test_bids.py` |
| Sealed-bid authorization: `bid.view` (client/admin only) for the all-bids view, `bid.read` (developer) for `/me/bids`; a developer gets 404/403, never another's bid; marketplace responses never select bid columns | `app/core/authz.py`, `app/services/marketplace.py` | `test_authz_matrix.py`, `test_bids.py` |
| Eligibility computed in a SYSTEM session with minimal additive RLS (D50); the caller is authorised as the project owner first and only the verdict is returned | migration 0006, `app/services/bids.py` | `test_bids.py::test_client_sees_all_bids_with_eligibility` |
| Search input safety: `plainto_tsquery` (no user regex), whitelisted filters/sort → 422, tampered cursor → 422 | `app/services/marketplace.py` | search tests |
| Bid rules: one ACTIVE bid per project (partial unique), bid only while BIDDING (409), rate limit 20/h; mass assignment (`status`, `developer_id`, `ineligible_reasons`) → 422 | `app/services/bids.py`, `app/schemas/bids.py` | `test_bids.py` |
| Reputation snapshots public-read, SYSTEM-write; the "seeded" marker shows only outside production | migration 0006, `app/services/reputation_read.py` | `test_rls_bids.py` |

## Controls implemented (Phase 6)
| Control | Where | Tests |
|---|---|---|
| Reputation inputs only from server-side evidence: no write endpoint; SYSTEM-only writes via `is_system()` on all reputation tables | migration 0012, `app/api/v1/reputation.py` | `tests/integration/test_rls_reputation.py`, `tests/api/test_reputation_api.py::test_no_write_methods_exist` |
| Append-only change log (trigger + revoked grants) | migration 0012 | `test_reputation_log_is_append_only_even_for_system` |
| History and log private to the developer and admins; reputation follows profile visibility (404) | RLS, `app/core/authz.py` (`reputation.history`), `app/services/reputation.py` | `test_rls_reputation.py`, `test_reputation_api.py`, `test_authz_matrix.py` |
| Settings validation for reputation weights | `app/schemas/platform_settings.py` | `test_settings_refuse_*` in `tests/algorithms/test_reputation_snapshot.py` |
| Pure, tested algorithms (no DB/web/clock; seeded RNG) | `app/algorithms/reputation*.py`, `trust.py`, `simulator.py`; `check_layers.py` | `tests/algorithms`, `tests/property` (≥ 95 % coverage in the gate) |

## Controls implemented (Phase 7)
| Control | Where | Tests |
|---|---|---|
| Server-chosen seed, mass assignment refused, bounded dial/weights/standards | `app/schemas/formation.py` (`StrictRequest`), `app/services/formation.py` | `test_start_validates_and_refuses_mass_assignment` |
| Run inputs immutable, runs never deleted, SYSTEM-only writes on every formation table | migration 0014 (trigger, RLS, revoked DELETE) | `tests/integration/test_rls_formation.py` |
| Explanations sealed to the bidder; teams/members/invitations visible to the client and members only | RLS helpers in 0014, `bid.explanation` policy | `test_explanations_are_sealed_to_the_bidder`, `test_confirm_forms_the_team_and_explains_to_the_others` |
| Quotas, one run at a time, Idempotency-Key, job timeouts | `ratelimit.formation_run`, `services/formation.py`, `core/task_queue.py` | `test_only_the_owner_starts_and_one_run_at_a_time` |
| Admin verify behind step-up | `services/formation.py::verify` | `test_run_result_is_optimal_fair_and_reproducible` |
| SSE: requester/admin only, same-origin, 3 streams, safe event keys, route-timeout exemption limited to exact paths, unbuffered Nginx location | `app/api/v1/jobs.py`, `core/job_events.py`, `core/middleware.py` (`SSE_PATHS`), `infra/nginx/proxy-sse.conf` | `tests/security/test_jobs_api.py`, `tests/unit/test_sse_paths.py`, `tests/unit/test_job_events.py`, `tests/edge/test_edge.py` |
| Audit-chain ordering under concurrency (carried over) | migration 0013 | `tests/integration/test_audit_chain_concurrency.py` |

## Controls implemented (Phase 8)
| Control | Where | Tests |
|---|---|---|
| One policy per action, lead powers scoped to the project, admin removal routes behind step-up, someone else's ids 404 | `app/core/authz.py` (Phase 8 policies), `app/api/v1/team.py` | `tests/security/test_authz_matrix.py`, `tests/security/test_team_api.py` |
| Role-shaped team views: members never see each other's prices or days (D130) | `app/schemas/team.py` (`TeamForClient` / `TeamForMember`), `services/team.py::get_team` | `test_team_api.py` (response scan for prices), `tests/unit/test_team_service.py` |
| Mass assignment refused; reasons bounded (20–500; optional decline ≤ 500); NUL and wrong types 422 | `StrictRequest` schemas in `schemas/team.py`, `schemas/repair.py` | `test_team_api.py` (19/20/500/501 boundaries, injection corpus) |
| SYSTEM-only writes on the new tables; `is_team_member()` counts only INVITED/ACTIVE/COMPLETED; repair inputs immutable, never deleted | migration 0015 (RLS ENABLE+FORCE, `repair_proposal_guard`, revoked DELETE) | `tests/integration/test_rls_team_lifecycle.py` |
| Races: accept vs expiry vs choose resolved under row locks in one order (project → team → member → invitation → bid → reservation); availability re-checked inside the transaction (D124) | `services/team.py`, `services/repair.py` | `test_team_service.py`, `test_team_api.py` |
| ≤ 10 pending invitations per developer (D125), ≤ 3 lead-change requests a week, reopen ≤ 2 | `services/formation.py::build_snapshot`, `services/team.py`, migration 0015 check | `test_team_api.py`, `test_rls_team_lifecycle.py` |
| Notifications: own rows only (RLS), `link_path` validated as an in-app path | `services/notifications.py`, `core/redirects` | `tests/unit/test_notifications_read.py` |
| Email templates autoescaped; no other users' private data | `integrations/email.py` (`invitation_selected`, `invitation_replacement`, `project_started`, `team_lead`, `lead_changed`) | `tests/jobs/test_email_jobs.py` |
| Test-only routes absent outside `DEVSYNC_ENV=test` (D133) | `app/api/v1/test_seed.py` | existing test-router checks |

## Controls implemented (Phase 9)
Threats added by the workspace: one participant reading another project; a member doing the
lead's work; a client moving tasks; stored XSS in comments or names; dangerous uploads; filling
the disk; the live stream leaking someone else's notices or being opened from another site; and
money leaking to members.

| Control | Where | Tests |
|---|---|---|
| Participants only: the client and ACTIVE (reading: also COMPLETED) members; anyone else, a former member included, gets 404; admins 403 on conversations and files until Phase 12; writes only while IN_PROGRESS (D142) | `services/workspace.py::load`, migration 0016 (RLS ENABLE+FORCE on every new table; `is_participant`, `is_project_lead`, …) | `tests/integration/test_rls_workspace.py`, `tests/security/test_*_api.py` (workspace), `test_authz_matrix.py` |
| Lead powers only in the lead's own project; moves only by the assignee or the lead; the client never moves tasks (§1.6) | `core/authz.py` (workspace policies), `services/tasks.py` | `tests/security/test_tasks_api.py` (client move 403, another member 403) |
| Lost updates refused: `If-Match` required on task writes (D172) | `api/v1/tasks.py` | `test_tasks_api.py` |
| User text stays text: plain bodies, a server-built activity sentence, `linkify` only for `https://` with `rel="noopener noreferrer nofollow"`; no `dangerouslySetInnerHTML` | `components/Comments.tsx` (`CommentText`), `lib/linkify.ts`, `services/monitoring.py` (SUMMARY templates) | injection corpus in `test_comments_api.py` and `test_discussion_api.py`; `lib/linkify.test.ts` |
| Mentions kept to participants (at most 10); notices never quote message text | `services/comments.py::keep_participants`, `integrations/email.py` (`mentioned`) | `test_comments_api.py`, `test_discussion_api.py` |
| Evidence links never fetched; https only; PRs only GitHub pull URLs; evidence append-only (trigger) | `schemas/tasks.py`, migration 0016 (`reject_mutation`) | `test_tasks_api.py`, `test_rls_workspace.py` |
| Activity events only through the `record_activity()` definer (or SYSTEM), payloads checked against 22 schemas; append-only, TRUNCATE refused | `services/activity.py`, `schemas/activity.py`, migration 0016 | `tests/unit/test_activity_schemas.py`, `test_rls_workspace.py` |
| Uploads: §14.9 types by signature (polyglots, SVG, HTML, archives, executables, scripted PDFs refused); images re-encoded; per-type sizes; 20 an hour and a reserved 500 MB a day (fails closed, D175); deleted files never served, and their bytes kept for disputes | `uploads/pipeline.py` (PROJECT_FILE), `services/project_files.py`, `file_access()` in 0016 | `tests/security/test_project_files_api.py`, `tests/unit/test_project_files_budget.py` |
| Money never reaches members: role-shaped dashboard and risks (BUDGET and AUTO_APPROVAL_SOON are client-only), cache key per shape | `schemas/monitoring.py`, `services/monitoring.py` | `tests/security/test_monitoring_api.py` (response scans for `_paisa`), `test_my_projects_api.py` |
| Live notifications: session required; same-origin only (`Origin`, `Sec-Fetch-Site`); 3 streams per user, shared with jobs; only `{id, type, title}`; own channel only; replay only the caller's own rows; unbuffered exact-path Nginx location | `api/v1/notifications.py`, `services/notifications.py`, `infra/nginx/nginx.conf` | `tests/security/test_notifications_live.py`, `tests/edge/test_edge.py` |
| Preferences honoured by both writers; account and security emails always sent (D163) | `services/notification_prefs.py`, `services/outbox.py` | `tests/unit/test_notification_catalogue.py`, `test_notifications_live.py` |
| DAST: ZAP passive scan, signed in, fails on any High or Medium (D157, D177) | `backend/scripts/zap_scan.py`, gate step 17 | `tests/unit/test_zap_scan.py` |

## Controls implemented (Phase 10)
Threats added by money: double spending (two requests, two workers, a retry); replaying a
request; tampering with the ledger or a balance; a negative balance; posting a kind or to an
account the caller has no right to; one client funding or approving another's milestone; a
member learning a teammate's reward or bid-derived V and c; formula injection through the
earnings CSV; and money created or lost by rounding.

| Control | Where | Tests |
|---|---|---|
| The ledger is written only by the `post_transaction()` SECURITY DEFINER (pinned `search_path`, EXECUTE revoked from PUBLIC); the runtime roles have SELECT only on accounts, balances, transactions and entries | migration 0017 | `tests/integration/test_ledger_db.py` (direct INSERT/UPDATE denied for both roles) |
| Per-kind rules: fixed accounts and signs; entries balance (also a deferred trigger); escrows settle in full; a web session posts only its client's own deposits (D202; tightened after the security review) | migration 0017 (`post_transaction`, `ledger_txn_balanced`) | `test_ledger_db.py` (refusals), `tests/property/test_ledger_properties.py` |
| Append-only ledger, payouts and verify runs (UPDATE, DELETE, TRUNCATE refused even for the migrator); escrow, submission and split guards: nothing leaves FROZEN but back to FUNDED, decided rounds and used splits never change | migration 0017 triggers | `test_ledger_db.py` |
| No negative balance but EXTERNAL; a wallet ceiling; deposits bounded and capped per day under a per-user advisory lock (D207) | migration 0017 (`balance_nonneg`), `services/wallet.py` | `test_wallet_api.py`, `test_money_concurrency.py` |
| Only the right person moves money: the project's client funds, starts and reviews; the lead submits and proposes; split members agree or object; all checked before the SYSTEM write, 404 for others' ids | `services/{escrow,team,submissions,splits,disputes}.py`, `core/authz.py` | `test_authz_matrix.py`, `test_funding_api.py`, `test_submissions_api.py`, `test_splits_api.py`, `test_money_flags.py` |
| Replays and races: Idempotency-Key per user, fingerprinted and stored in the money transaction; locks in one order; a lock cycle refused cleanly as "try again" (D221) | `core/idempotency.py`, `services/ledger.py` | `test_money_concurrency.py`, `tests/integration/test_idempotency_db.py`, `test_auto_approval.py` |
| Exact money: integer paisa, `Decimal` once per amount with ROUND_FLOOR; every §9.12.1 row to the paisa; six invariants nightly (`ledger.verify`, CRITICAL alert) and at the gate (`scripts/ledger_check.py`) | `algorithms/payment_policy.py`, `services/ledger_verify.py` | `tests/algorithms/test_payment_policy.py`, `tests/jobs/test_ledger_verify.py` |
| Privacy (D130, D181, D220): members never see a teammate's reward, V or c, nor how the bonus pool was used; each person's notifications carry only their own amount | `services/{payments,submissions,money_notify}.py`, `schemas/money.py` | `tests/security/test_money_privacy.py` (response scan), `test_money_notifications.py` |
| GETs never write; money responses and the CSV are `no-store`; the CSV is formula-safe (leading spaces included) | `api/v1/earnings.py`, `core/csv_safe.py` | `test_money_reads.py`, `tests/unit/test_money_text.py` |
| DAST: the money pages in the ZAP start URLs, money POSTs kept out of the spider | `backend/scripts/zap_scan.py` | `tests/unit/test_zap_scan.py`, gate step 17 |

## Dependency update policy (§14.21)
Dependabot weekly (pip, npm, Docker, GitHub Actions). Critical vulnerabilities fixed within
48 hours, high within 7 days. `make lock` re-resolves Python locks; the gate fails on unfixed
high/critical findings.

## Residual risks (§14.14)
Simulated payments only (no real money moves; deposits are free, D183); a lock cycle between
two money writes is refused as "try again" rather than prevented (D221); determined
collusion with many real identities can evade rules;
self-hosted TLS certificates in development; Judge0 sandbox strength depends on Judge0 (see
Phase 13 below);
SMS simulated in development; no third-party penetration test.

## Controls implemented (Phase 11: reviews and integrity, §14.13 row 11)

- **Blind reviews:** a HIDDEN review is readable by its reviewer, admins and SYSTEM only (RLS,
  migration 0018) and no route returns someone else's hidden review, admins included (D225).
  All reviews reveal together, in the transaction that completes the project: a revenge review
  is impossible (tested end to end).
- **Immutability (§14.11):** a trigger refuses any change to a review's content for every role,
  the migrator included; DELETE and TRUNCATE are refused; only SYSTEM changes its state, and a
  revealed review stays revealed. Contests and decided flags are fixed the same way.
- **Writes:** only SYSTEM inserts reviews, after the service checks the reviewer, the expected
  pair, its kind and the window (D254); strict typed bodies refuse mass assignment.
- **Fairness:** every weight below 1 is explained; a weight held back by an open integrity flag is
  described neutrally to participants, never naming a rule (D229, tested); flags are for an admin
  to decide (Phase 12); the reviewee can contest.
- **No money in reviews:** the post-mortem is role-shaped; a member's response carries only their
  own payments (scanned in tests); event data never holds scores or comments.
- **Network evidence:** bids store a keyed hash of the /24 or /48 prefix, never the address (D252).

### Review threats and residual risks (Phase 11)

| Threat | Control | Residual risk |
|---|---|---|
| Revenge review | Reveal-all on completion; window closes for writes | None known |
| Rating rings, repeat pairs, reciprocal inflation, new-account bursts | R1–R4, open flags weigh 0 | Patterns below the thresholds; an admin decides every flag |
| Shill bidding, churn, captive bidding | B1–B3 | Coarse device fingerprint: people on one office network share it (admin-reviewed) |
| Self-dealing | Shared device, phone pattern (D248) | Payment methods are simulated (D39) and not compared; a shared demo laptop looks like one person (D262) |
| Visibility leak of hidden reviews | RLS + response schemas + tests | Admin RLS read is allowed by §14.15; no Phase 11 route uses it |

## Controls implemented (Phase 13: code judging, GitHub and webhooks, §14.13 row 13)

Threats added: hostile programs, a server-side request to an address a user chose, a leaked GitHub
token, leaked hidden tests, cheating in a scored session, forged webhooks, and header injection.

| Control | Where | Tests |
|---|---|---|
| Submitted code runs only in Judge0, on the internal `sandbox` network that only `worker` shares. No published port, no Docker socket, no internet | `docker-compose.yml`, `infra/judge0/judge0.conf` | `tests/sandbox/`, `scripts/judge0_isolation_check.py` (real Judge0, at the gate) |
| Limits per test: 2 s processor time, 5 s in all, 128 MB, 64 KB output; compiler options, extra files and callbacks off | `judge0.conf`, `core/coding_rules.py` (same values) | `test_coding_rules.py`, `test_judge0_client.py`, `tests/sandbox/` |
| Judge0's answers are untrusted: known status, sane numbers, output cut and cleaned | `integrations/judge0.py` | `test_judge0_client.py` |
| Only `https://github.com/<owner>/<repo>` is accepted, and it is never fetched as given: the client builds `api.github.com` addresses from the two names, and its transport refuses any other host and every redirect | `core/github_rules.py`, `integrations/github.py` | `test_github_rules.py`, `test_github_client.py` |
| The GitHub token is optional, read-only, from the environment only, and never in logs or errors | `core/config.py`, `core/logging.py` | `test_github_client.py` (redaction) |
| From GitHub we keep who, when and which number; never a title, message, file name or code | `models/github.py`, `services/github_sync.py` | `test_github_api.py` |
| Hidden tests, solutions and unopened scored problems are readable by admins and SYSTEM only (RLS); a hidden test's output isn't stored at all (D348) | migration 0020 | `test_rls_coding.py`, marker searches in `test_coding_api.py` and `test_coding_sessions_api.py` |
| The server picks the problem, owns the clock and ends the session; one window may write; one submission | `services/coding_sessions.py` | `test_coding_sessions_api.py` |
| A slow or dead Judge0 or GitHub trips a breaker shared by all workers (5 failures, 60 s) | `core/circuit_breaker.py` | `tests/integration/test_circuit_breaker.py` |
| Line breaks of any kind are refused in email headers; a permanent failure is never retried | `integrations/email.py`, `jobs/email_jobs.py` | `test_email_hardening.py` |
| Webhook verifier ready, no webhook route exposed (§14.23) | `core/webhooks.py` | `test_webhooks.py` |
| The data export lists every allowed column; a new column fails a test until it is decided | `services/export_fields.py` | `test_export_fields.py` |

### Residual risks (Phase 13)

| Risk | What limits it | What remains |
|---|---|---|
| Judge0's workers run as privileged containers, because its sandbox (`isolate`) needs kernel features | An internal network with nothing else on it, read-only settings, no secrets besides Judge0's own, limits, a pinned image | A kernel or `isolate` flaw could reach the host. Production should run them on a separate machine |
| Judge0 1.13.1 needs cgroup v1, and its compilers are old (Python 3.8, Node.js 12, GCC 9) | Pinned digest; the versions are shown to developers | No newer release to move to today |
| Help from an AI assistant or a second device during a scored session | Leaves, paste blocking, saved versions, similarity check, an admin's review | Not prevented. Signals never lower a score by themselves |
| Browser-side signals (leaves, blocked pastes) can be faked by someone who changes the page | The clock, the one submission, the window token and silence ("connection gap") are the server's | A determined cheater can hide leaves. A score is one input next to delivered work |
| Similar code that was written independently | A 60-token minimum, the 85 % threshold, side-by-side view; nothing happens until an admin decides | An admin can still be wrong; voiding frees the slot at once |
| GitHub usernames are typed, not proven (D320). A member can enter an outsider's login and collect their pull requests, or a teammate's login, and then those count for neither | The Evidence tab shows every username, marks a shared one and lists the logins that match nobody; a split every member agreed to always wins; an objection or a dispute stops the payment | If the team agrees no split, the release pays by the suggestion, and 30 % of it comes from these counts. Proving a username (GitHub sign-in) is BACKLOG P13-7 |
| GitHub counts can be inflated (tiny pull requests) | 30 % of the suggestion at most | Same as above |

## Controls implemented (Phase 14: fair work and client trust, §14.13 row 14, §25.11)

| Threat | Control | Test |
|---|---|---|
| Working without accepting the policy in effect | Every write route listed GATED or FREE in `core/policy_gate.py` (D415); an unlisted route fails a test. Reads, policy routes, export, deletion and appeals are never gated | `tests/security/test_policy_gate.py` |
| A suspended account doing more than defend itself | Restricted mode: an allow-list in `core/restricted.py`, enforced in the session middleware, closed by default (D403) | `test_restricted_mode.py` enumerates every route |
| A restriction ignored | `require_not_restricted(ctx, scope)` on each scope's routes; a threat report always passes | `test_sanctions_api.py` |
| An admin judging a case they are tied to | `algorithms/case_eligibility.refusal` on claim, assign, decide and appeal: party, member, opener, reporter of what became the case, decider, investigator | `tests/algorithms/test_case_eligibility.py`, `test_dispute_cases_api.py`, `test_reports_api.py` |
| Decisions, bans and exports without the admin present | Step-up on every action §25.10 lists | `test_step_up_routes.py` |
| Money moved twice | Row locks, the `dispute:{id}` ledger key, unique constraints, `Idempotency-Key`; a held outcome runs once and freezes with an alert when it can't (D407) | `test_money_concurrency.py`, `tests/jobs/test_phase14_jobs.py` |
| The reported person learns who reported them | Reports never joined into user-facing schemas; misconduct cases are written in the admin's words | `test_reports_api.py`: a marker and the report id searched in the target's responses (reviews, notifications, `/me`, sanctions) and their notices; `phase14_check.py` checks every notice to a report's target |
| Case records changed afterwards | Canonical SHA-256 of each record, decisions and appeals sealed, append-only triggers, the manifest's verify raising one critical alert | `test_case_evidence_api.py`, `test_phase14_check.py` |
| A banned person registering again | HMAC digests (HKDF label `devsync:banned-identity:v1`), neutral refusal; no raw value stored or logged | `test_sanctions_api.py` (ban digests) |
| Mass assignment of status, hashes, deciders, `admin_senior`, `held_outcome` | Strict schemas (422) | each API file |
| Secrets and contact details in client responses and reviews | `core/content_checks.find_problems` (422 `CONTENT_REJECTED`) | `tests/unit/test_content_checks.py` |
| Admin-only notes and assignments read by parties | RLS: admin-only tables, `is_dispute_party()` with a pinned `search_path`, no DELETE grants | `tests/integration/test_rls_fair_work.py` |
| A lawful-request export leaking | Senior admins, step-up, a 50-character reason, audit; the link lasts one hour | `test_case_evidence_api.py` |

### Residual risks (Phase 14)

| Risk | What limits it | What remains |
|---|---|---|
| Admin judgement can be wrong or biased | Conflict rules, a written record citing terms, evidence and sections, a 7-day appeal to a senior admin who had no part, money held until then | Two people still decide. With two admins, a returned case can come back to the senior who returned it (D414) |
| False or retaliatory reports | Reports are never findings; the reported person is heard in a case; "Retaliation or a false complaint" is itself a report category; 5 a day | A report still costs the target an admin's attention |
| Would-work-again guessed in a small team | Shown only from 3 answers, never per review or in an export | With exactly 3 answers, a reviewer may infer the others |
| The policy is not legally reviewed | Every page and notice says it is proposed; the legal boundary text on every decision; no text claims compliance with a law (a test) | Its terms are not legal advice until a qualified lawyer in Bangladesh reviews them (spec §23 item 14) |
| A suspended user still signs in | Only the allow-list opens; sessions end when the sanction starts | They can read the policy, export, delete, answer their own case and appeal, by design (policy 9.3) |

## Controls implemented (Phase 15: performance, scaling and hardening, §14.13 row 15)

Threats added: a cache that shows one person's data to another, a pooler that mixes users'
database settings, an outage that turns into errors with internals or a signed-out user, a dead
worker leaving money or a team half-done, the edge answering without its headers, and load used
to get around limits.

| Threat | Control | Test |
|---|---|---|
| A cached answer shown to someone it wasn't for | Only shared shapes are cached, after authorisation and visibility; the caller's own part is added after the cache; money, bids, disputes, reports, sanctions, notes and admin-only data are never cached; errors are never cached (D454, D494) | `tests/api/test_cache_scope_reads.py` (two users in both orders per cache), `tests/api/test_cache_rows.py` |
| A stale cache after a change, a hide or a suspension | Every cache's tables are tracked; any write to them bumps its scope after the commit; a guard test compares each loader's tables with its scope; after a cache outage every scope is bumped (D493) | `tests/unit/test_cache_tracking.py`, `test_cache_core.py` |
| Signed-in pages kept by a browser or proxy | Signed-in routes stay `no-store` with no ETag; only the four anonymous `/public/*` reads get `private, no-cache` and an ETag (D455, D471) | `tests/unit/test_etag.py`, `tests/edge/test_edge.py` (through Nginx) |
| One user's row-level security context reused by another through PgBouncer | Transaction pooling with the context set inside each transaction; timeouts the pooler would drop are refused in production (D451, D469) | `tests/integration/test_pooler.py` (50 users over 3 server connections, timeouts, rollback) |
| An outage answering 500s with internals, or signing people out | Redis or database errors become 503 `DEPENDENCY_UNAVAILABLE` with a request id, also inside middleware; sessions are read from the database while Redis is down, revoked and suspended ones still refused (D470, D478); Nginx doesn't count a 503 as a dead replica, so the 503 reaches the user (D496) | `tests/integration/test_dependency_outages.py`, `scripts/chaos.py` (11 scenarios: no 401, fast 503s) |
| A killed worker paying twice or leaving a stuck team | Ledger keys and money locks (once only); `formation.recover` fails a run whose worker died within 2 minutes; the outbox resends email (D477) | `tests/security/test_killed_workers.py`, `test_formation_recovery.py`, chaos `worker-kill-*` |
| Internal endpoints reachable from outside | `/metrics`, readiness and worker metrics (port 9100) on the internal network only; at the edge they get the API's own 404 with every header (D480, D497) | `tests/edge/test_edge.py` |
| Load used to get past the limits | Limits unchanged and shared by all replicas through Redis; k6 counts an unexpected 429 as an error, so the load test can't pass by being limited (D460) | `tests/security/test_rate_limits.py`, k6 `limits` scenario |
| Retention deleting a file another case still needs | A file goes only when no unpurged case, appeal or report refers to it (D498) | `tests/security/test_case_evidence_api.py` |
| An unused management interface | Gunicorn's control socket switched off (D496) | `tests/unit/test_gunicorn_worker.py` |

## OWASP Top 10 checklist

The final checklist (OWASP Top 10, 2021), as of Phase 15. Each row names the control, where it is,
the test that holds it and the evidence a reviewer can rerun.

| Item | Control | File | Test | Evidence |
|---|---|---|---|---|
| A01 Broken access control | Deny by default: every route authorises an action (`authorize`), every table has row-level security, objects of other users answer 404; admin API only from allowed networks | `app/core/authz.py`, `alembic/versions/`, `infra/nginx/nginx.conf` | `tests/security/test_authz_matrix.py`, `tests/integration/test_rls*.py`, `tests/edge/test_edge.py` | Gate step 6 (`check_rls.py`: no table without RLS), step 10, ZAP's API part as three roles (D497) |
| A02 Cryptographic failures | TLS 1.2/1.3 only, HSTS; Argon2id passwords; session, CSRF and token values random and hashed at rest; HKDF-derived keys for digests | `infra/nginx/nginx.conf`, `app/core/security.py`, `app/core/sessions.py` | `tests/unit/test_security.py`, `tests/edge/test_edge.py` | Gate steps 5 (bandit, semgrep), 17 (ZAP: no HSTS or cookie findings above Low) |
| A03 Injection | SQLAlchemy with bound parameters only; raw SQL text in f-strings refused by the checker; strict Pydantic schemas; React text rendering and a strict CSP with no inline script; email headers refuse line breaks; CSV cells that start a formula are escaped | `app/repositories/`, `scripts/check_forbidden.py`, `app/core/csv_safe.py`, `integrations/email.py` | `tests/security/test_request_bodies.py`, `tests/unit/test_email_hardening.py`, `tests/api/` (422 for unknown fields) | Gate steps 5–6, 11 (schemathesis fuzz: 1,869 passed in Phase 15) |
| A04 Insecure design | A threat model per phase (this file); money only through `post_transaction()` with idempotency keys and locks; sealed bids; algorithms pure and tested; fail closed | `post_transaction()` in `alembic/versions/0017_money.py`, `app/services/ledger.py`, `app/algorithms/` | `tests/property/`, `tests/security/test_money_concurrency.py`, `scripts/ledger_check.py` | Ledger check after every load and chaos run (D464) |
| A05 Security misconfiguration | Production settings refuse defaults, debug, missing passwords and settings a pooler would ignore; security headers on every answer, the edge's own included; containers read-only, no capabilities, no Docker socket | `app/core/config.py`, `infra/nginx/*.conf`, `docker-compose.prod.yml` | `tests/unit/test_config.py`, `tests/unit/test_startup_refusal.py`, `tests/edge/test_edge.py` | ZAP 0 High, 0 Medium for developer, client and admin (`runs/zap/`) |
| A06 Vulnerable and outdated components | Locked, hashed Python and npm dependencies; images pinned by digest; weekly Dependabot; fixes within 48 h (critical) and 7 days (high) | `backend/requirements*.lock`, `frontend/package-lock.json`, Compose files | — | Gate step 7 (pip-audit with `--require-hashes`, npm audit, Trivy on the images) |
| A07 Identification and authentication failures | Server-side sessions (rotated, revocable, idle and absolute limits); CSRF double submit; captcha and rate limits on sign-in; TOTP for admins and step-up for sensitive actions; email verification | `app/core/sessions.py`, `app/core/csrf.py`, `app/core/captcha.py`, `app/core/ratelimit.py` | `tests/security/test_login_sessions.py`, `test_admin_totp.py`, `test_step_up_routes.py`, `tests/unit/test_csrf_redirects.py`, `tests/integration/test_sessions_ratelimit.py` | Chaos: no one signed out during Redis outages (D496) |
| A08 Software and data integrity failures | Hash-chained, append-only audit log; double-entry ledger with a nightly check; sealed decisions and case manifests with SHA-256; webhook signatures verified; dependencies installed by hash | `app/core/audit.py`, `app/services/ledger.py`, `app/core/canonical.py`, `app/core/webhooks.py` | `tests/integration/test_audit_chain_concurrency.py`, `tests/integration/test_ledger_db.py`, `tests/security/test_case_evidence_api.py`, `tests/unit/test_webhooks.py` | Audit-chain and ledger checks after every load and chaos run |
| A09 Security logging and monitoring failures | JSON logs with request ids, hashed user ids and secrets redacted; admin actions audited; platform alerts; metrics for errors, jobs, queues, pools, caches, limits and outages | `app/core/logging.py`, `app/core/audit.py`, `app/core/metrics.py` | `tests/unit/test_logging.py`, `tests/security/test_admin_audit_api.py`, `tests/security/test_alert_sources.py` | `scripts/metrics_report.py` during every load run |
| A10 Server-side request forgery | The only outside addresses the server builds are GitHub's, from two validated names; any other host and every redirect refused; Judge0 on an internal network with no internet | `app/core/github_rules.py`, `app/integrations/github.py`, `docker-compose.yml` | `tests/unit/test_github_rules.py`, `tests/sandbox/` | `scripts/judge0_isolation_check.py` |

### Residual risks (Phase 15)

| Risk | What limits it | What remains |
|---|---|---|
| The load numbers come from laptops | Every number names its machine and commit; smoke runs are labelled; the gate runs the full profile | Not a production-sized machine; Phase 16's deployment is measured again |
| A cache serves data up to its TTL after a change the tracker can't see | Writes through the services bump scopes after commit; a guard test lists each loader's tables | A change made directly in the database (not through the app) stays cached until the TTL (at most 10 minutes) |
| A killed worker during an automatic approval | The release happens once (locks, ledger key) | It may wait for the scheduler's next run, up to 5 minutes (D496) |
| Nginx's one retry of a POST after a dropped connection | Only Nginx's own 502, never a timeout; money writes carry idempotency keys | A write without a key can run twice if a replica dies after saving and before answering (D264, D453) |
| No third-party penetration test | ZAP as three roles, fuzzing, chaos, this checklist | Still none |
