# Decisions

Every deviation, ambiguity resolution and dependency choice (spec §0.2 rule 14).
Format: date · decision · reason · alternatives considered.

## 2026-10-17 — Phase 0

**D1 · Lock files via `uv pip compile --generate-hashes`.** Same hashed requirements format as
pip-compile (spec §14.12); uv is installed and much faster. Locks are resolved with
`--exclude-newer` two weeks back so no brand-new release is pinned. *Alt:* pip-tools.

**D2 · Integration tests use the test-compose Postgres/Redis, not testcontainers.** The test
runner itself runs in a container, and mounting the Docker socket into containers is forbidden
(spec §14.12). The compose services are ephemeral (tmpfs) and use the real DB roles.
*Alt:* testcontainers on the host (needs host Python 3.12 and Docker socket access from tests).

**D3 · `make certs` falls back to openssl when mkcert is missing.** mkcert is not installed on
the team leader's laptop; a self-signed cert is enough for Phase 0. mkcert (trusted cert) is
required before Demo 1 for real-phone testing (§13.14, §17.0).

**D4 · Scanners run from pinned Docker images** (gitleaks, semgrep, trivy, Playwright), so no
host installs are needed and versions are identical on every laptop and in CI.

**D5 · Development uses 2 Gunicorn/Uvicorn workers.** `2×CPU+1` = 33 on a 16-core laptop with
7 GB RAM; production keeps the formula (`GUNICORN_WORKERS=0`).

**D6 · Shortlist size follows §9.2:** `K_s = max(3·count_s, 6)` per slot. §6.2's
"K = max(3·N, 20)" contradicts it; settings expose `filter.shortlist_factor` (3) and
`filter.shortlist_min` (6).

**D7 · Logout returns to `/`** (§13.4, §13.11 — two sections) instead of `/login` (§15.5).

**D8 · Settings keys and DB role added.** Keys the spec uses but §6.2 omits:
`rep.newcomer_review` (null = platform mean, fallback `rep.newcomer_review_fallback` 0.6),
`rep.gamma0_max` (0.60), `algorithm.mode`, `filter.newcomer_competency_check`,
`filter.shortlist_min`, `filter.relax_step`/`relax_max_steps` (0.05 / 3, §9.2),
`fitness.include_performance`, `fitness.use_skill_competency`, `exact.max_combinations`
(2,000,000), `bidding.max_extensions` (2), `trust.*` coefficients (§9.14). Role
`devsync_worker` (§14.15) is created in Phase 0 although §17 Phase 0 lists three roles.
`ratelimit.*` is added in Phase 1 with the rate-limit framework.

**D9 · Paper vs spec findings (open; for the supervisor / later phases).**
1. A3 quotes Eq. 17 as "1 otherwise"; the paper prints **−1**. −∞ remains the right choice
   because feasible fitness can be below −1 (Phase 7).
2. Algorithm 1 line 6 prints `argmin` for a ∈ {P, C}; almost certainly a typo. The spec's
   descending order for P/C will be recorded as resolution "A14" (Phase 5).
3. Algorithm 2 initialises positions `x ~ U(b_l, b_u)` and velocities
   `U(−|b_l,b_u|, |b_l,b_u|)`; the spec uses Bernoulli(N/k) positions and `U(b_l, b_u)`
   velocities. To be listed as an explicit resolution and tested (Phase 7).
4. Eq. 21's on-time condition is `t_i < T^d` (strict, deadline); the spec uses
   `actual_finish ≤ baseline EF` per milestone. To be confirmed (Phase 10, §23).
5. §9.12.1 row 3 computes the reward with c = bid × share (720,000) while the payout base
   is the split share (1,368,000). Both are kept as specified; flagged for the supervisor.
6. Farhan's seeded C = 0.7·0.55 + 0.3·0.60 = 0.565 exactly; the stage-1 seed check must use
   a tolerance (±0.005), not 2-decimal rounding (Phase 5).
7. E7 uses teams of 5–30, beyond the product's 2–10 limit: experiments call the pure
   algorithms directly (Phase 15).

**D10 · `--text-subtle` (#64748B) is used only on `--surface`.** On `--bg` (#F7F8FA) it is
4.48:1, below WCAG AA (4.5:1); on white it is 4.76:1. Tokens are unchanged; the contrast test
enforces the usage rule. Dark-theme status colours were chosen as lightened variants with
≥ 4.5:1 on their soft backgrounds (spec §13.1 asks for this without listing values).

**D11 · Playwright lives in `frontend/e2e/`** instead of a root `e2e/` folder, so it shares
`frontend/node_modules` (one lock file). Root `e2e/README.md` points there.

**D12 · Audit log has a `seq` identity column** giving the hash chain a total order; the chain
(`prev_hash`, `hash`) is computed by a database trigger under an advisory lock, so the
application cannot forge it.

**D13 · Placeholder metrics/health under `/api/v1`.** Liveness and readiness live at
`/api/v1/health` and `/api/v1/health/ready`; Nginx returns 404 for the readiness and
`/metrics` paths from outside (spec §10.2 lists them as `/health…` relative to the API base).

**D14 · Design skills installed after review (§0.4).** `frontend-design` from
`anthropics/skills` @ `dbd4588f9e1033efb41dad4bef2f7947c8993d44` (Apache-2.0) and ten
`threejs-*` skills from `CloudAI-X/threejs-skills` @ `b1c623076c661fc9b03dac19292e825a5d106823`
(MIT). Markdown only; no runtime downloads, keys or security-setting changes. Conflicts noted
and overridden in `.claude/skills/README.md` (spec tokens win; no remote HDR/CDN assets).
Phase 0's frontend is a placeholder; `frontend-design` became available after the scaffold,
and it will be applied from Phase 1 screens onward (Phase 2 restyles everything).

**D15 · Frontend build toolchain upgraded beyond the spec's pins (approved by Taeen,
2026-10-17).** §3 names Vite 5 and Tailwind CSS 3, but `npm audit` reported 3 critical and
6 high advisories in that toolchain (Vitest 2 / tinypool RCE gadget, Vite 5 path traversal,
Tailwind 3's `braces`/`micromatch` chain, which has no patched release in the 3.x line), and
the gate must fail on high/critical (§16.5 step 7, §16.10). Chosen: **Vite 6.4.4, Vitest
4.1.12, @vitest/coverage-v8 4.1.12, Tailwind CSS 4.3.3 (+ @tailwindcss/vite)** — the
oldest patched versions that still run on Node 20 (Vite 7+/Vitest 5 need Node ≥ 20.19/22).
`npm audit`: 0 vulnerabilities. Tailwind 4 moves theme config from `tailwind.config.ts` into
CSS (`@theme` in `src/index.css`); the §13.1 tokens are unchanged. `playwright-core` is
pinned to 1.63.0 via `overrides` to match `@playwright/test` and the gate's Playwright image.
React stays 18. *Alternative rejected:* keep the pinned versions and allowlist the advisories
(weakens a security gate). *Note:* Node 20 reached end of life in April 2026; moving the team
to Node 22 LTS (and then Vite 8 / Vitest 5) is recommended before Demo 1. npm 9 hits an
arborist bug when resolving this tree; use `npx npm@10 install` when changing dependencies
(`npm ci` works with npm 9).

**D16 · Gate findings fixed on the first full run (2026-10-17).**
- Nginx serves an explicit `server_name` (`localhost` in development; production names are
  set at deployment, Phase 15). Catch-all default servers return 400 for any other `Host`,
  and redirects/proxying use `$server_name`, never the client-supplied `$host` (Semgrep
  `request-host-used`; host-header attacks, spec §14.3).
- GitHub Actions pinned by commit SHA; Dependabot `cooldown` of 14 days (Semgrep
  supply-chain rules; consistent with D1's "no brand-new releases").
- `Page[T]` uses `typing.Generic` instead of PEP 695 syntax because Semgrep 1.95 cannot parse
  the latter (the module would otherwise go unscanned).
- `check_forbidden.py` scans what git would commit (tracked + untracked, honouring
  `.gitignore`), so local `.env` and dev certificates are not false positives; gitleaks and
  the git hooks still guard commits.
- Trivy downloads its database from `ghcr.io` (Google's `mirror.gcr.io` was unreachable) and
  caches it in the `devsync-trivy-cache` volume.
- The test stack publishes no host ports (tests use the internal network). Note for `make
  up`: this laptop runs Apache on port 80; set `HTTP_PORT=8080` in `.env` or stop Apache.
- Backend image sets `PYTHONPATH=/app` so Alembic and scripts can import `app`; tool caches
  (ruff, mypy, hypothesis) go to tmpfs in the read-only test container.

**D17 · Docker on the team leader's laptop moved from the snap to Docker's apt packages.**
The Docker snap (rev 3618) was denied all DNS traffic by AppArmor on Ubuntu 25.04 / kernel
6.14, so images could not be pulled. Docker CE from download.docker.com (already installed)
is now the only engine. Teammates should use Docker's apt packages too (as CI does).

**D18 · Nginx base moved to the 1.30 stable line on Debian trixie; images apply security
updates at build.** `nginxinc/nginx-unprivileged:1.28.0-bookworm` carried 60+ fixable
HIGH/CRITICAL Debian CVEs (OpenSSL, GnuTLS, Perl, expat…) and bookworm tags are no longer
rebuilt. Now `1.30.4-trixie` (brotli compiled against 1.30.4 on `debian:trixie-slim`), and
both runtime images run `apt-get upgrade` during the build. Rebuild with `--pull` before
each demo so the upgrade layer is refreshed (`make deps-update`, Phase 14).

## 2026-10-17 — Phase 1

**D19 · Phase 1 dependencies and design choices.**
- Backend: `argon2-cffi`, `pyotp`, `zxcvbn`, `altcha` (spec-named) plus `cryptography`
  (AES-GCM + HKDF for TOTP secrets) and `email-validator` (pydantic `EmailStr`).
- Breached-password list: SecLists "100k most used passwords (NCSC)" (MIT) bundled as a
  gzipped plain list (272 KB) — the spec allows either the plain list or SHA-1 prefixes, and
  hashes don't compress (2.3 MB).
- CAPTCHA widget: an in-house ALTCHA v1 solver (`frontend/src/lib/captcha.ts`, Web Crypto)
  instead of the npm widget, whose injected styles and blob workers conflict with the strict
  CSP. The server uses the spec's `altcha` library; a unit test proves both agree.
- Pre-authentication lookups (login, session restore, consuming email tokens, registration)
  run through narrow SECURITY DEFINER functions owned by `devsync_migrator`; a
  `TO devsync_migrator USING (true)` policy lets them (and migrations) see rows under FORCE
  RLS. `is_system()` requires the `devsync_worker` role so web requests can't act as SYSTEM.
- Registration answers 202 uniformly and the browser then signs in with the same
  credentials (a session is never created for an existing account by registration).
- Password strength meter in the browser is a lightweight heuristic; zxcvbn (~400 KB gzip)
  would break the §13.7 route budget. The server's zxcvbn + breached-list check is the
  authority.
- Rate limits (§14.8) live in `platform_settings.ratelimit` (settings v2). The API layer may
  import `app.db` only to open the request's DB session (layer checker updated).

**D20 · React Router 7.18.4 instead of 6.x; one ESLint rule relaxed.** React Router 6 has
open-redirect (backslash in `<Link>`/`useNavigate`) and SSR-hydration advisories with no 6.x
fix; 7.18.4 supports React 18 and keeps the data-router API. `security/detect-object-injection`
is off: it only flags typed `Record` lookups with union keys (false positives in TypeScript);
real sinks stay covered by other ESLint rules and `check_forbidden.py`.

## 2026-10-17 — Phase 2

**D21 · No algorithm figures on the homepage until Phase 7 (decided with the student).**
Rule 0.2.6 says every homepage number comes from a real run of DevSync's filtering and PSO on
the sample project; those algorithms arrive in Phases 5–7. Until then the hero chip reads
"✓ Balanced team" and the fairness dial shows how many places are kept for newcomers (an
illustration of the rule, no named team, no cost-of-fairness %). Phase 7 adds
`scripts/build_homepage_example.py`, `src/content/homepage-example.json`, the % chip and the gate
freshness check. Other homepage values come only from the seed in spec §18.2/§18.4
(`src/content/sample.ts`, with a test that recomputes the CPM and C/P) or from `/public/stats`.

**D22 · Phase 2 dependencies and limits.** Spec-named: `framer-motion` 12.43 (mature line; 13
and 14 were 15 days old), shadcn-style components on `@radix-ui/react-*`,
`class-variance-authority`, `clsx`, `tailwind-merge`, `lucide-react`, `cmdk`, `three` 0.186,
`@react-three/fiber` 8.18 + `@react-three/drei` 9.122 (the React 18 line); `get-nonce` (already
used by Radix, imported directly for D23); dev: `lighthouse` 13.5. No postprocessing package
(glow from emissive materials). New rate-limit scopes in settings v3: `public_stats` 60/min,
`client_errors` 10/min + 50/hour (the spec's §14.8 table has no rows for these endpoints).

**D23 · CSP: per-response style nonce for runtime `<style>` elements.** Radix's scroll lock
(`react-remove-scroll` → `react-style-singleton`) adds a `<style>` element when a dialog or
sheet opens, which `style-src 'self'` blocks. Following the spec's fallback (§14.3), Nginx puts
`$request_id` (128 random bits) into `style-src 'self' 'nonce-…'` and into `index.html` via
`sub_filter`; `index.html` is `no-store`; the app passes it to `get-nonce` and Framer's
`MotionConfig`. `script-src` stays `'self'` only; `'unsafe-inline'` is never used. Framer's
`popLayout` mode (which also injects styles) is not used. Zod 4 runs `jitless`, because its
`new Function` probe would otherwise trigger `script-src` violations.

**D24 · Still renders without image dependencies.** `/__stills` (development builds only) draws
the scene at fixed moments; `npm run render:stills` (`make stills`, pinned Playwright image)
saves `canvas.toDataURL("image/webp")` at 1x/2x in light and dark plus a 1200×630 social
preview PNG, and writes `stills-manifest.json` with a SHA-256 of the scene files and tokens,
which the gate recomputes.

**D25 · Slim `three` entry for the production bundle.** R3F v8 imports the whole THREE
namespace, which made the 3D chunk 242 KB gzip (budget 220). Vite aliases the bare `three`
import to `src/components/three/three-slim.ts`, which re-exports only what R3F, drei's `Html`
and `PerformanceMonitor` and our scene use (186 KB gzip). `three-slim.test.ts` scans those
libraries for every THREE member they reference, so a library update cannot silently break
production. drei's `Environment` is not used (it pulls HDR/EXR loaders); the two light panels
are rendered locally with `PMREMGenerator`.

**D26 · Homepage LCP and hero details.** The headline's words animate as inline spans (fade +
blur, 40 ms stagger) while the heading rises 8 px as one block (a per-word rise needs
inline-block spans, which Chrome would then report one by one as LCP candidates). When the
reveal finishes the heading becomes plain text, so the whole headline is the LCP element; the
poster is drawn on a 2D canvas (never an LCP candidate) and the 3D chunk is fetched only after
the reveal. The sticky navbar ignores restored scroll positions and anchor jumps when deciding
to hide. Measured with Lighthouse, the scene's start-up was the main cost, so it now builds a
32 px lighting environment and compiles its shaders asynchronously (with a 1.5 s fallback
for drivers that never report completion) before the first frame, and the per-frame loop
allocates nothing. On phone-sized screens the scene loads on the first scroll or touch (it
sits below the calls to action, and scrolling drives it); the poster shows until then. The
stats strip reserves its height, the first-screen Inter files are preloaded, and inactive
"How it works" steps use colour instead of opacity (AA contrast). Result: desktop 96–97,
mobile 94, CLS ≤ 0.008.

**D27 · E2E rate limits.** All E2E traffic comes from one container IP, so the real per-IP
limits (§14.8) would make independent tests throttle each other. The test-only router
(`DEVSYNC_ENV=test` only) gains `GET /__test__/ratelimits/reset` (a GET so it works while the
CSRF endpoint is throttled), the test environment alone exempts `/api/v1/__test__` from the
global limit (asserted by a test), Playwright resets before every test and between screens in
long loops, and runs one worker. Tests that check limits still build up their counts within
the test. Production limits are unchanged.

**D28 · The 60 fps check runs on the laptop's GPU.** Spec §13.12 asks for a steady 60 fps
"on the demo laptop, measured with the Playwright performance trace". The stock Playwright image
renders WebGL in software (SwiftShader, ~41 fps here), which measures the container, not the
laptop. Gate step 16 therefore builds `infra/playwright-gpu` (the pinned Playwright image plus
Mesa drivers) and passes one GPU in through `/dev/dri`, preferring Intel/AMD: NVIDIA's open NVK
driver stalled the GPU process intermittently. The test asserts the renderer is real hardware
(not SwiftShader/llvmpipe) and runs without trace recording, whose screenshots cost frames.
Measured: 60.0 fps, p95 frame 16.7 ms on the Intel UHD (Raptor Lake). A machine without a GPU
cannot pass this step.

## Phase 3 — profiles, files, skill tests

**D29 · New dependencies.** Backend: `python-magic` (+ `libmagic1` in the API image) and
`Pillow`, both named in spec §14.9; `python-multipart`, which FastAPI needs to parse the
multipart bodies of the upload endpoints (spec §10.2 names multipart uploads). Frontend:
`@dnd-kit/core`, `@dnd-kit/sortable` and `@dnd-kit/utilities` (spec-named for drag and drop),
used for portfolio reordering with pointer, touch and keyboard sensors. All releases are older
than 14 days and pinned exactly.

**D30 · Image "crop preview" without a cropping library.** The spec asks for an image preview
with crop/fit. Adding a cropper would be a new dependency and a second image pipeline in the
browser. Instead the dropzone previews the chosen file in exactly the frame it is shown in
(16:10, `object-fit: cover`), says so, and the server stores the full re-encoded image
(≤ 4096 px, no metadata). Developers see what clients will see; nothing is cropped away.

**D31 · Upload pipeline details (§14.9).** Accepted by signature only: PNG/JPEG/WebP for
portfolio images; PDF or image for certificates; PDF, UTF-8 plain text or image for external
review evidence. Size limits: images `MAX_UPLOAD_MB`, PDF 10 MB, text 1 MB. Polyglots are
refused: more than 16 bytes after an image's end marker, foreign signatures (ZIP, RAR, 7z,
PE, ELF) anywhere in the body, HTML/script/SVG markup; PDFs with JavaScript, actions, forms,
launch or embedded-file keys, including hex-escaped names (`/J#61vaScript`) and keys hidden in
Flate-compressed object streams (inflated under a 64 MB budget). Links (`/URI`) are allowed
because real certificates carry verification links. Images are decoded under a 40 MP budget
and re-encoded into a fresh image, so EXIF/GPS/ICC/comments never survive. Stored files are
mode 0640 in a 0750 directory owned by the API user (uid/gid 10001); Nginx joins group 10001
(`group_add`) to serve them from its `internal` location. The signed blob endpoint answers with
`X-Accel-Redirect`, `Content-Disposition: attachment` and `Cache-Control: private, no-store`;
Nginx adds `nosniff`, a sandbox CSP, CORP same-origin and no-referrer.

**D32 · Who may download a file.** `GET /files/{id}/download` is public in the API contract
because visitors of a public profile load its portfolio images. Authorization happens in the
`file_access` definer: owner, admins, SYSTEM, or — for portfolio images only — anyone who may
see the profile (visibility rules). Certificates and review evidence are owner/admin only.
Everything else is 404. The redirect target is a 5-minute HMAC-signed URL bound to the storage
key, type, name and expiry.

**D33 · Skill-test rules.** 10 random active questions per attempt from ≥ 15 per skill
(seeded shuffle; the seed is stored), 600 s on the server clock, answers rejected after the
deadline (409 `EXPIRED`), one open attempt at a time (409 `IN_PROGRESS` with its id), one
scored attempt per test per 30 days counted from the start of the previous attempt (409
`RETAKE_LOCKED` with `next_attempt_at`), no practice mode. An attempt left open past its
deadline is scored as it stands on the next read or by the `attempts.expire` job (every
minute). Scoring happens inside the database; responses report the score and the number
correct, never which answers were right. A parallel start is serialised with an advisory lock.

**D34 · Question bank v1 needs a human review.** The 128 questions (16 per skill) in
`alembic/seed/skills_and_questions_v1.json` were drafted by the AI assistant from
`scripts/build_question_bank.py` (answer positions balanced by a seeded shuffle, asserted by a
test). They are plausible but have not been checked by a subject expert; the hand-off asks a
team member to review them before the demo. Corrections go into a new seed version, not edits
to v1.

**D35 · Verification is admin-only, also in the database.** Owners may edit and delete their
certificates and external reviews, but a trigger (`guard_verification`) refuses any change to
`status`, `reviewed_by`, `reviewed_at` or `reason` unless the caller is an admin or SYSTEM, and
new rows must start PENDING. A second trigger makes a stored file's identity (owner, key, type,
size, hash, name) immutable. The taxonomy tables `skills` and `skill_tests` are RLS-exempt
(public catalogue) and read-only for the runtime roles.

**D36 · `is_system()` inside definer functions.** `is_system()` checks `current_user`, which
inside a SECURITY DEFINER function is the function's owner, so it is always false there. The
Phase 3 definers use `caller_is_system()`, which checks `session_user = 'devsync_worker'`
(the login role, unchanged by SET ROLE) together with the SYSTEM context. A test proves the web
role claiming SYSTEM still cannot score someone else's attempt, while the worker can.

**D37 · Coverage counts code run in greenlets.** SQLAlchemy's async layer runs the ORM in
greenlets; coverage.py missed lines after an `await` in services (profiles showed 63% though
every path was exercised). `concurrency = ["greenlet", "thread"]` fixes the measurement; no
threshold changed.

## 2026-10-19 — Phase 4 (planning; approved by Salwa Baki)

**D38 · Full project/milestone enums created up front.** Migration `0005` defines the complete
`project_status` (DRAFT, BIDDING, FORMING, TEAM_PENDING, IN_PROGRESS, ON_HOLD, REVIEW_WINDOW,
COMPLETED, CANCELLED) and `milestone_status` (PLANNED, FUNDED, ACTIVE, SUBMITTED, APPROVED,
CHANGES_REQUESTED, AUTO_APPROVED, PAID, DISPUTED, REFUNDED) enums from spec §8, even though
Phase 4 only drives DRAFT↔edit, DRAFT→BIDDING, BIDDING→BIDDING (extend) and →CANCELLED. *Reason:*
`ALTER TYPE … ADD VALUE` cannot run inside a transaction and would churn later migrations; the
service still rejects every not-yet-implemented transition via the transition table
(`InvalidStateTransition` → 409 `INVALID_STATE`). *Alt:* add enum values per phase.

**D39 · Simulated payment-method verification.** Spec §8's DRAFT→BIDDING guard needs "payment
method verified". Payments are simulated (spec §0.2 rule 17), so a client marks their method
verified through `POST /me/payment-method/verify` (CLIENT only, idempotent, sets
`users.payment_verified_at`); the wizard's publish step calls it. No real gateway. *Alts
considered:* admin-set only (adds friction to the demo) or seed-only (can't be shown live).
To be sanity-checked with Taeen since the hand-off flagged it; recorded so Phase 4 can proceed.

**D40 · CPM-over-deadline is an acknowledged warning, not a block.** When CPM duration >
`deadline_days`, DRAFT→BIDDING is still allowed if the client acknowledges
(`publish` body `acknowledge_schedule_risk: true`), matching spec §8 ("CPM duration ≤ deadline
**or client acknowledged warning**"). The wizard surfaces the warning in step 6. *Alt:* hard
block (contradicts §8).

**Demo-1 risk rule (confirmed with Salwa; §17.0, hand-off §6).** If Demo 1 is at risk, only skill
tests and recommended projects may move to Demo 2. The **CPM planner and sealed bidding with
Algorithm 1 filtering never move.**

**D41 · Flake fix in a Phase 3 test (`guards.test.tsx`), found re-running the Phase 3 gate on
Salwa's laptop.** The admin area is a separate lazy code-split chunk (§14.17); under coverage
instrumentation on a lower-spec machine (5.6 GB RAM) its dynamic import + `/admin/session` fetch
exceeded React Testing Library's `findBy` **default 1 s** timeout, so the full `vitest run
--coverage` failed one test (`loads the admin area…`) while it passed 3/3 in isolation. Fix:
pass `{ timeout: 10_000 }` to that one `findByRole` (well under the 20 s `testTimeout`); **the
assertion is unchanged** — not a weakened test, a race made robust across machines (spec §16.10,
"find the race; don't add blind retries"). Flagged to Taeen (Phases 0–3 owner). The gate's two
earlier failures this session were environment-only (Trivy cache SIGBUS after the Docker restart;
a stale tmpfs test-Postgres with out-of-date role passwords) and were cleared by re-pulling and
recreating the test stack — no code or security default changed.

**D42 · Flake fix in a Phase 2 E2E test (`home.spec.ts`), same cause as D41.** "the render loop
stops when the hero is off screen" assumed the 3D loop pauses within a fixed 600 ms after the hero
scrolls off-screen; on Salwa's slower laptop the IntersectionObserver pause took longer under CPU
load, so the frame count was still rising when sampled (1/40 E2E flaked). Fix: poll until the
frame count stops rising (the loop has actually paused), then assert it stays paused for 800 ms —
the behaviour under test (loop stops off-screen) is unchanged. Flagged to Taeen.

**D43 · Phase 4 review fixes (Taeen, with Claude Code, before Salwa's merge).** The Phase 4 gate
passed on Taeen's laptop as delivered, but a review against the spec and a new end-to-end test
of the Demo 1 path found these defects, now fixed on `phase-4`:
1. *The wizard could not save its first step.* `useUpdateProject` was bound to the placeholder
   id `"preview"`, so the first PATCH went to `/projects/preview` (422). The draft is now patched
   by its real id; after slot/milestone/dependency replaces (which bump the version) the wizard
   re-reads the version so the Budget step's `If-Match` is current.
2. *Publishing was impossible from the UI.* Publishing needs a verified payment method (D39),
   but nothing in the UI verified it. `GET /me` now returns `payment_verified`, and the Review
   step offers "Verify payment method" (simulated, one click); Publish stays disabled until then.
3. *A circular dependency could not be shown* (Demo 1 walkthrough): "Must finish after" offered
   only earlier milestones. It now offers every other milestone; a loop shows the alert and
   blocks Continue, and the server still rejects it.
4. *The plan page's dependency graph had no edges*: it called `GET /projects/{id}/dependencies`,
   which the spec doesn't define (405). `GET /projects/{id}/plan` now includes `edges`
   (spec §10: the plan is the read path); unused GET hooks for slots/milestones were removed.
5. Spec items that were missing: the unsaved-changes prompt on the wizard (screen 21) and typing
   the project title to cancel (§17 Phase 4).
6. Polish found by the new checks: touch targets ≥ 44 px on touch screens (segmented control,
   tag chips, remove buttons, toast close), the shared Select's runtime `<style>` now carries the
   CSP nonce (a latent Phase 2 bug first exercised here), "A · B" meta strings replaced, and the
   test fixture's §18.2 Frontend row corrected to the spec (ES 4, EF 13, LS 8, LF 17).
7. Tests added: `e2e/phase4.spec.ts` (the spec's Phase 4 E2E: §18.2 plan via the wizard,
   critical path and slack, loop rejected, payment verification, publish, cancel a draft, leave
   prompt; plus CSP/axe/layout on the wizard's milestones step and the plan page), visual
   baselines for My projects, Create project and the plan page, and unit/API assertions for
   each fix. *Lesson:* mocked frontend tests can't catch a wrong URL or a missing endpoint; the
   spec's E2E for each phase is not optional.

## 2026-10-20 — Phase 5 (marketplace, sealed bidding, Algorithm 1 filtering; Salwa with Claude Code)

**D44 · Fixed reputation snapshots in Phase 5.** Experienced developers get hand-set snapshot
values (`scripts/seed_data/stage1_reputation.json`, §18.4); only `newcomer_snapshot()` is computed.
The seed recomputes `C` (Eq. 4) and `P` (Eq. 12) from the stored sub-scores and asserts them so the
table can't drift. The single read path is `services/reputation_read.py`, so Phase 6 swaps computed
values in without touching filtering.

**D45 · Eligibility dry-run endpoint.** `POST /projects/{id}/bids/eligibility` (developer, not
persisted) returns per-constraint pass/fail + the would-be reason for the bid sheet's live preview.
Not in the §10 table; added for screen 11. *Confirmed by Salwa.*

**D46 · Shortlist size.** Per-slot `K_s = max(shortlist_factor·count_s, shortlist_min)` (default
3/6, §9.2) — the algorithm text, which is what the Phase 7 PSO consumes — rather than the §6.2
"max(3·N, 20)" phrasing. *Confirmed by Salwa.*

**D47 · Too-few-bids actions in Phase 5.** The banner's "lower standards" stores client P0/C0
overrides and "reduce team" edits slots while BIDDING; both reflect immediately in the eligibility
counts. Formation (Phase 7) consumes them. Extend/cancel reuse the Phase 4 endpoints.
*Correction (Taeen, 2026-10-22):* when the phase was first merged only extend/cancel existed (the
banner offered a link); the stored overrides, reduce team and raise budget arrived with the
follow-ups in D54, which is where their rules are recorded.

**D48 · "Seeded" reputation marker.** `reputation_read` returns `seeded = (settings_version is
None)`; the bid table and profile show the marker only outside production. Phase 6 sets
`settings_version` when it computes a snapshot, flipping the flag off.

**D49 · One ACTIVE bid per developer via a partial unique index.** A plain `UNIQUE(project,
developer)` (§7.4) conflicts with the `WITHDRAWN` state and re-bidding (the B2 churn check, §9.15),
so `bids` uses `UNIQUE(project_id, developer_id) WHERE status='ACTIVE'`: a withdrawn row is kept and
a fresh bid can be placed.

**D50 · Eligibility is computed in a SYSTEM session.** Algorithm 1 reads each bidder's skills,
skill evidence and reputation, which neither the project's client nor a plain web user may read
under RLS. The client-bids view and the bidding-deadline job evaluate eligibility in a SYSTEM
session; migration 0006 adds minimal, additive SYSTEM policies (read on bids/reservations/snapshots/
developer_skills/skill_evidence/developer_profiles/users; INSERT on skill_evidence; UPDATE on
projects for the BIDDING→FORMING transition). The Phase 3/4 owner policies are unchanged; RLS is
permissive, so these only widen the SYSTEM role. The caller is authorised as the project owner first
and only the eligibility verdict — never raw developer data — is returned.

**D51 · Security fixes may skip the 14-day dependency age rule (Taeen, Phase 5 gate).** The
first Phase 5 gate run found newly published vulnerabilities: Pillow 12.3.0 (8 CVEs, fixed in
13.0.0, released 2026-10-16) and certifi 2026.7.22 (fixed in 2026.10.19). Spec §14.21 requires
critical fixes within 48 hours and high within 7 days, which outranks our 14-day supply-chain
precaution (D1). Only these two packages were upgraded (`uv pip compile --upgrade-package`; every
other pin unchanged). Pillow 13 is a major version: the upload pipeline's tests (100% coverage,
EXIF/GPS stripping, bomb guard, polyglots) pass unchanged. *Rule from now on:* a package may be
newer than 14 days only to fix a published vulnerability, recorded here with the CVE source. *2026-10-22:* `opentelemetry-api` 1.45.0 → 1.45.1 (CVE-2026-114603, published
that day; found by the gate's pip-audit) under the same exception, only that package re-resolved
(`uv pip compile … --upgrade-package opentelemetry-api==1.45.1`). *2026-10-24:* `filelock` 4.0.8 → 4.2.1
(dev/test only, via schemathesis; CVE-2026-112907, CVE-2026-112913, CVE-2026-112940, found by the
gate's pip-audit; 4.2.1 released 2026-10-17) under the same exception, only that package
re-resolved. *2026-12-23:* `parse5` 7.3.0 → 8.1.1 (test only, via jsdom; GHSA-wp8c-jm64-5g84, found by
`npm audit`) through the `package.json` override Salwa made on `phase-14`, taken over unchanged.
parse5 8 is an ES module that jsdom loads with `require`, so Vitest needs the Node ≥ 22 that
`package.json` already asks for; the gate laptop's system Node 20.18 fails, so gates run there with
Node 22 first on `PATH`. *2026-12-23, temporary exception approved by Taeen:* the gate's pip-audit
skips CVE-2026-137940 (GHSA-rr9w-vmjp-9cg9, medium) while the lock pins `pillow==13.0.0`. The fix is
in 13.1.0, which isn't released. The bug is a crash in Pillow's `ImageMath` divide and modulo;
DevSync never uses `ImageMath` and the upload code doesn't load it. Every other advisory still fails
the gate, and any other Pillow version ends the exception (`AUDIT_EXCEPTIONS` in `phase_gate.py`).
Upgrade to 13.1.0 when it is out, and don't use `ImageMath` before then.

**D52 · Phase 5 gate fixes (Taeen, before review fixes).**
1. `/projects/{project_id}` (GET/PATCH/DELETE) uses Starlette's `uuid` path convertor, so the
   spec's static paths `/projects/search` and `/projects/recommended` are never shadowed (an
   unsupported method on them now answers 405, not a CSRF 403). The OpenAPI paths are unchanged.
2. Query contracts declare what the server enforces: page cursors `min_length=1, max_length=200`;
   `/public/projects` bounds `q` (≤ 200) and `limit` (1–100) like the signed-in search; `sort` is
   an enum (`newest | budget | deadline`).
3. Contract fuzzing: a fuzzed page cursor (an opaque server-issued token the fuzzer can't
   produce) may get a 422 that names `cursor`; any other response to such a request, and every
   request without a cursor, is validated in full (no check is switched off).
4. The partial unique index `one_active_bid_per_developer` keeps its constant `text()` predicate
   with a reviewed `forbidden-ok` marker (DDL, no input); the advancement sort key keeps prices
   as integer paisa (no `float`, spec §0.2 rule 10); one line formatted.

**D53 · First cross-browser E2E run (Phase 5 is the first demo phase: chromium, firefox, webkit,
mobile).** Chromium passed everything; the other engines exposed issues never tested before.
*App fixes:* touch targets on Find Projects (title links, recommended buttons) and My Bids
("View project"); the Find Projects search field is "Search projects" (it shared the accessible
name "Search" with the header's command-palette button); sign-out now clears the session only
after the navigation home has finished (slower engines still lost the D43 race and landed on
/login). *Test fixes (behaviour by design, now tested per viewport instead of desktop-only):*
phones load the 3D scene on the first interaction (D26), use the bottom tab bar + "More" sheet
instead of the sidebar, and put the homepage header links in the menu sheet; `mainNav()` and the
header checks choose by viewport width (never an instantaneous visibility check). *3D on
non-reference engines:* in the test container Firefox has no WebGL and WebKit only software
WebGL, so the hero correctly shows its poster (or never finishes compiling). Chromium remains the
reference engine and must reach the live scene; on the others the test verifies the poster
fallback and skips only the live-scene part, with the reason in the report (real devices use the
GPU; the 60 fps check runs on the laptop GPU, D28). On phones the LCP element may be the hero's
lead paragraph rather than the headline (both hero text, never the canvas); desktops still
require the headline. *Also found by this run:* (1) after registering, the automatic sign-in sent no CAPTCHA,
so a person on a shared IP with ≥ 3 recent failed sign-ins (an office or campus NAT; in the E2E
container, another browser's throttling test) got "complete the verification check" although
the account existed — the follow-up sign-in now solves the check and retries when the server
answers `captcha_required`, like the login page (unit-tested, incl. no retry on other errors).
(2) Sign-out ends with a full page load of "/" (`location.replace`), not an in-app
navigation. React Router reports a navigation done before React commits it, so clearing the
signed-in data afterwards let the page being left (its guard) send WebKit users to /login; a
fresh load also drops every cached piece of the person's data. It happens even when the
sign-out request fails, so a stale session is never left on screen. (3) The plain hero headline has a space before each `<br>`, so its accessible name is
"project. Hire…" in every engine (WebKit/Firefox joined the sentences). (4) `GET /auth/csrf` echoes the
token in an `X-CSRF-Token` header: in WebKit `document.cookie` can show a cookie set by a `fetch`
response only a moment later, so the next POST sometimes went out with an empty header
(`csrf_rejected` in the gate's API log). The client prefers the echoed token and shares one
fetch between concurrent callers; the server check (cookie = header, signature, Origin) is
unchanged. (5) The clients-only profile E2E waits for every card to finish loading before
clicking the visibility radio (a card arriving mid-click moved the radio and the click was lost;
the trace showed no PATCH), and asserts the radio is checked before waiting for "Saved".
That alone was not enough: the app scrolls smoothly (`scroll-behavior: smooth`, kept for users
and the homepage anchors), so in Firefox and WebKit the scroll Playwright starts to bring an
element into view was still animating when it clicked, and the click landed where the element
used to be (profile radio, footer links; traces show "not stable" / "outside of the viewport"
right before the click). The shared fixture (e2e/test.ts) turns scroll animation off on every
test page (inline `scroll-behavior: auto`, re-applied after parsing because WebKit has no
<html> yet and Firefox replaces it); nothing asserts on scroll motion. The homepage link tests
also request reduced motion: in the container WebKit renders WebGL in software and the 3D
shader compile blocked the page for ~8 s, swallowing clicks; the 3D hero has its own tests.
Follow-up for the user (not done, changes §13.12 fallbacks): also show the poster when WebGL
would render in software (`failIfMajorPerformanceCaveat`), which would move the live-scene
E2E check to the GPU project. 48/48 repeated runs on three engines. (7) Search input: schemathesis
sent `q=\x00…` to `GET /public/projects` and got a 500 (PostgreSQL rejects NUL in text).
`services/marketplace.search` now cleans `q` and each skill name like profile one-line fields
(control characters removed, NFC, trimmed, empties dropped) and allows at most 20 skill filters
(422 `skills: too_many`). (6) gitleaks scans the working tree
(`--no-git`), so after any failed E2E run the next gate failed step 5 on Playwright traces in
`frontend/test-results/` (115 `generic-api-key` hits, all session cookies of the throwaway test
stack). That folder and `frontend/playwright-report/` are gitignored generated output, so they
join the allowlist next to `frontend/dist/`, `frontend/coverage/` and `runs/`; tracked files are
scanned exactly as before.

**D54 · Phase 5 follow-ups (Taeen, 2026-10-22, after an external review of Phase 5).**
*Bidding closes by time.* Placing, editing, withdrawing and previewing a bid also require
`now < bidding_deadline` (409 `INVALID_STATE`), so a late deadline job can't let late bids in;
search, the public list and recommendations hide projects past their deadline, and project cards
carry a server-computed `open_for_bids`. Extending after the deadline counts from now.
*Bids reference only the bidder's own portfolio items* (422 otherwise, duplicates refused).
*Too-few-bids actions (§9.19).* `POST /projects/{id}/bidding-terms/preview` re-runs Algorithm 1
under proposed terms without saving; `PATCH /projects/{id}/bidding-terms` applies them. Rules:
standards per project (`projects.min_performance/min_competency`, NULL = platform default) within
[default − relax_max_steps·relax_step, default] — P 30–45, C 25–40 by default — so a client
can't switch the filter off (automatic relaxation still runs on top, as §9.2 says); the budget
only goes up; slot counts only go down (≥ 1 per slot, ≥ 2 per team); at least one value must
change; If-Match; audited with before/after; every active bidder is notified (SYSTEM session,
like D50); when bidding already closed and the team is now covered the project moves to FORMING
at once. Once bids exist these actions plus extend/cancel are the only ways to change budget,
standards or team (the project is otherwise not editable after publishing, §8). Cancelling a
bidding project notifies the bidders; the deadline job's too-few notification names the
shortfall per slot. *A shortfall left alone* (the spec says what to offer, not when to stop): one
reminder 7 days after bidding closed, and the project closes on its own after 14 days
(CANCELLED, free before a team forms; client and bidders told; audited as SYSTEM). The Bids page
shows that date in the too-few banner from the start, so it is never a surprise.
*Replication mode relaxes like the paper.* [PCS] Algorithm 1 lines 3–5 re-initialize P0/C0 only
when S' is empty, so `pcs_replication` relaxes only while no bid qualifies (devsync keeps
relaxing while any slot is short); the 0.05 step stays the documented default (A-list).
*Explanations.* `explain_bid()` (pure) returns every Algorithm 1 check with required and actual
values in precedence order; the client's bids view shows it per bid ("How the filter decided"),
plus the thresholds used after relaxation, the cheapest eligible team against the budget after
fee (`cheapest_team_cost()`, pure, verified by brute force in property tests), hours a week,
teamwork, proposal, contribution, portfolio titles and the newcomer evidence ("React test 85%").
Eligibility is evaluated **live** when the client opens the view (reputation as of now, shown as
"Eligibility checked …"); Phase 7 formation snapshots the candidate set it uses. The developer's
dry-run preview never ranks against other bids (no NOT_SHORTLISTED; tested).
*Performance.* Bidder data (skills, evidence, hours, reservations) is read in batches: a project
with 200 bids is evaluated with a fixed number of queries (≤ 25) in < 2 s (`tests/perf`).
*Search.* Keyset pagination on (sort key, id) for every sort (a cursor names its sort; another
sort's cursor is 422); text search also matches the slots' skill names.
*Recommendations (§9.16).* A project is recommended when it needs one of the developer's skills
with a deadline ≥ their typical days for that skill (median of their past bids; any deadline
without history) and its period fits their free hours; ranked by matching skills then newest;
cached 5 minutes per developer (fails open) and forgotten when they bid or withdraw.
*Sign-in with reserved domains.* Login and forgot-password look an address up with a syntax-only
`LookupEmail` (lower-cased; emails are citext): strict `EmailStr` refused `.local`, which locked
the seeded demo accounts (`@devsync.local`, §18.4) out of the login form. Registration keeps
`EmailStr`. `make demo-preflight` now signs in as the demo client.
*Homepage hero on software WebGL.* The poster is shown when WebGL would run without a GPU
(`failIfMajorPerformanceCaveat` or a software renderer name such as SwiftShader/llvmpipe): a
software shader compile froze the page for seconds. In the gate's step 13 Chromium renders WebGL
with SwiftShader, so its hero (correctly) shows the poster there; the live-scene tests are tagged
`@gpu` and run on `chromium-gpu` with the real GPU in step 16 next to the frame-rate check (the
gate now quotes Playwright arguments with `shlex.join`). The headline must be the LCP element on Chromium (the
engine Lighthouse uses); WebKit's LCP can name the hero's lead paragraph once the headline is
swapped in after its reveal, so other engines accept either hero text block (never the canvas).
The gate keeps a failed E2E pass's screenshots and traces in `runs/gates/e2e-failures/`. WebKit in the container renders
WebGL in software but reports "Apple GPU", so its hero starts the live scene and the compile once
froze a page past a full test run's timeout; on WebKit the `@gpu` tests therefore start with
reduced motion (poster, headline and LCP still checked), Chromium (software WebGL detected) and
Firefox (no WebGL) fall back on their own, and the live scene is checked on `chromium-gpu`.
*No upstream keepalive in nginx.* Gunicorn recycles each worker after ~1,000 requests; a POST sent
on a kept-alive connection the exiting worker had just closed came back as a 502 (nginx rightly
won't retry a POST). nginx now opens a fresh local connection per API request.
*E2E fixtures.* Test-only routes (DEVSYNC_ENV=test only) close a project's bidding, give a
developer a skill with test evidence and set a reputation snapshot, for the newcomer, relaxation
and closed-bidding walkthroughs. The bid sheet also takes hours a week, expected contribution and
up to three of the developer's own portfolio items (§13.5 #11).
*Known limitations (documented, not changed):* TOO_SLOW compares a bid with the whole-project
deadline, not the milestones the slot works on (the paper's simplification; future work);
availability is checked at bidding and must be re-checked when invitations are accepted (Phase 8);
the SYSTEM sessions of D50 stay limited to the listed read policies and are used only after the
caller is confirmed as the project's owner.


**D55 · Reopening a draft in the create-project wizard (Taeen, 2026-10-23, found in manual testing).**
The wizard saved every step to a DRAFT (§13.5 #21 "Draft autosaves") but kept the draft id only in
memory, so leaving and coming back started an empty wizard, and My projects offered a draft only
"View plan" and "Cancel". Now the address carries the draft and the step
(`/client/projects/new?draft=<id>&step=N`); a reload, the browser's back button or "Continue
editing" in My projects reopens it at that step (never past the first step that still needs input),
and a plain visit to `/client/projects/new` starts a new project. The wizard loads the draft from a
new read, `GET /projects/{id}/draft` (project + slots + milestones with shares and skills +
dependencies), under `project.write`: only the owning client (others, admins included, get 404 or
403), only while the project is a DRAFT (409 otherwise). The sidebar now marks only the most
specific matching item, so "Create project" no longer also lights up "My projects".

**D56 · Fixes from the Phase 0–5 logic audit (Taeen, 2026-10-24).**
A read-through of every non-visual flow (accounts, projects, bidding, profiles, client caching)
found these, each now covered by a test that failed before the fix:
*Sessions.* Signing out (one device or all), a password reset or an ended session now also
replace the CSRF cookie with an anonymous one, and the client fetches a fresh token and retries
once after `CSRF_FAILED` — a stale token blocked every later sign-in until the browser closed.
Routine rotation happens once per token (a Redis lock), the old token's 30 s grace entry no longer
asks to rotate again and is never extended, and ending a session deletes every token it had in
grace (`sesstok:<session>`), so "sign out of every device" and password changes end them all. The
device list hides sessions past their idle timeout.
*Projects.* A bidding close time must be in the future when saved and at publish; publish also
needs a budget and slot counts equal to the team size (422s, not database 500s); a malformed plan
preview is a 422. The deadline job notifies once per closing (read or not) and again after an
extension; cancellations and terms changes notify every bidder each time. A draft reopened on
Review re-runs the schedule check. The plan's Finish date is the last working day.
*Bidding.* Bids can be edited (the API existed; the UI didn't call it). Recommendations refresh
after a bid, edit or withdrawal. A racing second bid is a 409. No "minimums relaxed" without bids.
The dry run says "may be filtered out" for minimums that relaxation can still lift.
*Profiles and tests.* Autosave compares values as the server stores them (it saved forever after
editing hours or leaving a trailing space), saves a pending edit when the page is left, and adopts
changes made elsewhere. The test countdown uses the clock offset measured when the attempt arrived
(a cached attempt showed the time spent away as extra time). Public profiles show each skill's best
verified score, as bidding uses it (migration 0008). Review dates compare Dhaka calendar dates.
*Client.* A sign-in drops every cached query of the previous user; a failed `/me` shows an error
with retry instead of the sign-in page.

**D57 · Fixes from the second logic audit (Taeen, 2026-10-24).**
*Public projects.* `/projects` was still the Phase 2 placeholder (always "no projects"); it now
lists `GET /public/projects` with search and "Load more", and `/p/:id` shows one project (public
columns only) with "Sign in to bid" returning to the bid sheet.
*Jobs.* The email job claims a batch (lease + attempt counted) and commits before SMTP, then
records each result on its own — no transaction stays open across SMTP, so a slow server can't
get the same emails resent every run and the retry limit always applies. The deadline job handles
one project per transaction, row locked and re-checked (SKIP LOCKED); every project write locks
the row too, so a cancel or extension can't be overwritten. Moving to FORMING bumps the version.
The reminder's date is in Dhaka time.
*Validation.* Messages lose Pydantic's "Value error, " prefix. PATCH /projects refuses null for
required fields and a close time without a time zone (422, not 500). Phones: "+880"+"01…" and
"01…" mean +8801…, and Bangladeshi numbers must be mobiles (both sides). The wizard and bid sheet
check every number with the server's limits and show the server's field errors next to the
field; text limits count code points after NFC like the server; URL and GitHub rules equal the
server's regexes; ratings have at most 2 decimals; password minimums ignore end spaces; reset and
change password show the server's reason. Share totals keep one decimal.
*Today's changes.* Browser back/forward into a draft reopens it; a bid edit drops deleted
portfolio items; a request losing the rotation lock doesn't refresh the old token.

**D58 · Reputation summary on developer profiles (Taeen, 2026-10-24; spec §13.5 #7/#9, §17 Phase 5).**
`GET /developers/{id}` and `GET /public/developers/{id}` add `reputation = {competency,
performance, is_newcomer, seeded}` (C/P as 3-place decimal strings on 0–1). It is read through
`reputation_read.read_stored()` in the caller's own session, only after the profile itself proved
visible — no SYSTEM session (D50's stay limited to project owners). Reputation snapshots are
readable only when signed in (migration 0006), so anonymous visitors get `reputation: null` and
the page invites them to sign in, rather than a misleading "newcomer". A developer with no stored
snapshot gets null C/P ("Building a record") and `is_newcomer: true`; the on-the-fly newcomer
prior used by filtering is not shown, as it would need other users' private data. `seeded`
(D48) is forced false when `DEVSYNC_ENV=production`.

**D59 · Project details and the role / hours filters (Taeen, 2026-10-24; spec §10, §13.5 #11–12, FR-MKT-2/4).**
`GET /public/projects/{id}` adds the description, start date, the milestones (name, duration,
state) and a CPM schedule with edges. The schedule is computed from the milestones and
dependencies (readable for published projects), not from `plan_baselines` (owner/admin only, and
it stores no edges), and is empty until a baseline exists. The client's organisation, else
display name, is returned to signed-in callers only (guests get null). It is read in a SYSTEM
session limited to those two columns, after the caller's own session has found the project (D50
precedent). Never any bid data. `/projects/search` adds `role` (a slot skill name, matched
case-insensitively, ≤80 chars; combines with `skills`, which still means "any of these") and
`hours` (1–168, the hours a week the developer can commit). A project is kept when that
commitment fits next to their confirmed reservations over the project's period (start date, else
today, plus deadline days) within their profile hours (20 without a profile row): the §9.17 check
of `algorithms/availability.py` that recommendations use. More than the profile's hours returns
an empty page. The hours filter runs after each SQL page and reads at most 5 pages to fill one;
the cursor continues after the last project examined, so a page can be short with a next cursor
(the UI offers "Search further"). The developer's role list puts their own skills first and warns
when a role would be filtered out, rather than hiding the other roles.

**D60 · Fee, bonus pool and budget shares in the planning screens (Taeen, 2026-10-24; spec §6.2, §13.5 #21–22).**
The plan preview returns `platform_fee_bp` and `bonus_pool_bp` from `pay.*`, and each CPM node
carries an optional `share_bp` (preview, plan, dependency replace). The wizard's Budget step
takes the bonus pool as a switch plus a percentage (0–50 %, one decimal, suggested from
`pay.bonus_pool_bp`) and stores `round_half_up(budget × pct / 100)` paisa. A "Where the money goes"
box shows the fee (rounded so the team share is rounded down, like `services/bids.py`), in integer
paisa (`lib/money.ts`, BigInt). The Review step shows the plan (Gantt or table) and blocks
publishing on a cycle or shares ≠ 100 % (the server already refused both). The Gantt gains a
Months zoom (auto for plans over 180 days); the dependency graph opens a milestone panel.

**D61 · Demo 1 stack, texts, passwords and walkthrough (Taeen, 2026-10-24; spec §18, D3, D5).**
`make demo-up` = base + prod + `docker-compose.demo.yml`: production settings and validation,
2 API replicas × 2 Gunicorn workers (laptop memory and the Postgres connection limit, D5),
2 workers, the scheduler and Mailpit. It shares the `devsync` project, so `make demo-reset` wipes
development data; demo one-off containers run with `--no-deps`. `make up` is unchanged. Texts on
the demo stack use `SMS_PROVIDER=mailpit`: each arrives in Mailpit as an email to
`<digits>@sms.devsync.local`. Production validation allows this only with `SMTP_HOST=mailpit` and
the sender checks again, so one-time codes cannot reach a real relay; `console` stays
development-only. Demo passwords are random per account on every seed, written once to
`runs/demos/accounts-N.txt` (gitignored, 0600); `DEMO_PASSWORD` (12+ chars) sets one for
rehearsals, and `make demo-check` generates its own and passes it by name only. A test-only route
`GET /__test__/attempts/{id}/answer-key` (DEVSYNC_ENV=test only, like the whole test router) lets
the walkthrough pass a timed test through the UI. `make demo-preflight` verifies the edge
certificate against the system store plus the mkcert root: FAIL when mkcert is installed and the
certificate is untrusted, WARN (self-signed, D3) when it isn't.

**D62 · Hardening before Demo 1 (Taeen, 2026-10-26; spec §14.12, §14.17, §14.18, §10.1).**
*(a) Mailpit in production.* Startup refuses Mailpit (`SMTP_HOST=mailpit` or
`SMS_PROVIDER=mailpit`) under `DEVSYNC_ENV=production` unless `DEMO_STACK=1`, which only
`docker-compose.demo.yml` sets and which is honoured only when `PUBLIC_ORIGIN` is localhost,
127.0.0.1 or ::1 — so a copied variable cannot turn on mail capture on a real deployment, and
production must name a real relay. D61's offline demo is unchanged.
*(b)* Startup also refuses auto-reload and debug switches (`--reload*`, `--debug`,
`UVICORN_RELOAD`, `GUNICORN_CMD_ARGS --reload`, debug/trace log levels) and any `/__test__` or
`test_seed` route outside `DEVSYNC_ENV=test`; the worker and scheduler run the same validation.
*(c) `ADMIN_ALLOWED_CIDRS`* is enforced twice: Nginx renders it into a `geo` block at container
start (a bad entry stops Nginx) and the API checks the address it trusts (`X-Forwarded-For` only
from `TRUSTED_PROXY_IPS`, right-most entry). Admin API requests from other networks get the
ordinary JSON 404 with identical headers, before any session or database work. The `/admin` SPA
route is served like any other SPA path, because a different answer would confirm the area
exists. Both lists are validated at startup in every environment; malformed entries, `*` and
networks with host bits set are refused.
*(d) noindex.* Admin pages and all API responses carry `X-Robots-Tag: noindex, nofollow`;
robots.txt no longer names `/admin`.
*(e) Access log.* One structured line per request: method, route template, status, `duration_ms`,
`request_id` and a keyed 16-hex hash of the user id. Raw paths, query strings, headers and bodies
are never logged.
*(f)* API paths with a trailing slash get a relative 308 to the canonical path (query kept);
suspicious paths are never redirected and Starlette's absolute 307 slash redirect is off.
*(g)* Base images are pinned by digest to the versions already in use, each at least 14 days old
(D51); the builds still run `apt-get upgrade`, so security fixes still apply.
*(h)* mypy strict now covers every `app.services.auth` module.

**D63 · Abuse-control caps are constants, not settings (Taeen, 2026-10-26; spec §14.8).**
§14.8 names "maximum open bids per developer (30)" and "maximum active projects per client (20)"
but §6.2 has no key for either, so they live as `services/bids.MAX_OPEN_BIDS` and
`services/projects.MAX_ACTIVE_PROJECTS` rather than inventing settings keys. Both are counted
inside the writing transaction under a per-user advisory lock (`app/db/locks.py`), so two
requests at once cannot both pass; exceeding either is 409 `LIMIT_REACHED` with the number in the
message. "Active" projects are BIDDING, FORMING, TEAM_PENDING, IN_PROGRESS, ON_HOLD and
REVIEW_WINDOW; drafts are bounded by the 10/day create limit instead. Withdrawn and ineligible
bids do not count as open.

**D64 · Bids carry a recorded verdict once bidding closes (Taeen, 2026-10-26; spec §8).**
While bidding is open, eligibility is only ever evaluated live (the client's view, the
developer's dry run). When the deadline job closes bidding — or a terms change re-evaluates
afterwards — Algorithm 1's verdict is written onto the standing bids: filtered out → `INELIGIBLE`
with the reason code, otherwise `ACTIVE`, with `evaluated_at`. Shortlist rank is never recorded
on a bid (it would leak other sealed bids). Extending bidding sets every INELIGIBLE bid back to
ACTIVE, clears its reasons and tells the bidder, so the bid can be improved. Because an
INELIGIBLE bid can become ACTIVE again, the partial unique index becomes
`one_standing_bid_per_developer` over `status IN ('ACTIVE','INELIGIBLE')` (migration 0009);
WITHDRAWN rows are still kept (D49).

**D65 · Developers see reasons in plain language, clients see the trace (Taeen, 2026-10-26; spec §13.5 #12).**
The bidder's `BidOut.reasons` maps each stored Algorithm 1 code to a sentence plus a hint; a code
the server doesn't recognise is dropped rather than echoed. The client keeps the per-check trace
of D54. The bid detail page `/dev/bids/:id` shows the bid, its project, the status timeline,
those reasons and — while bidding is open — the same dry run the bid sheet uses, never a ranking
against other bids. Another user's bid is 404 from the server.

**D66 · Optimistic concurrency and paging (Taeen, 2026-10-26; spec §10.1).**
Bids, whole-set plan replaces (`slots`, `milestones`, `dependencies`) and both profile PATCHes
take `If-Match`; a mismatch is 409 `VERSION_CONFLICT` (the spec's code, not 412) and nothing is
written, the row being locked for the check-and-write. A replace's body is a list, so the new
version comes back in an `X-Version` header that the wizard chains into the next save instead of
re-reading the project. Profiles get their own `version` column (migration 0010); a profile never
saved reports version 0, so the first save sends `If-Match: 0`, and the row is created with
`ON CONFLICT DO NOTHING` + `FOR UPDATE` so two first saves race safely. The client serialises
autosaves and, on a 409, re-reads and offers "Reload" rather than overwriting another tab.
`GET /me/bids` and `GET /projects` are cursor pages (`{items, next_cursor}`, keyset on
`(created_at, id)`, limit ≤ 100); a cursor minted for another list is 422. Both lists offer
"Load more", and the client dashboard reads one page of 100 and shows its counts as lower bounds
("3+") when older projects exist.

**D67 · New-bid notices and the daily digest (Taeen, 2026-10-26; spec §11, §12).**
`bids.new_notices` runs hourly and writes one in-app notice per project covering the bids placed
since that project's last notice; the notice's own `created_at` is the watermark and bids newer
than one minute wait for the next run, so a bid still committing is never skipped.
`bids.daily_digest` runs at 08:00 Asia/Dhaka and emails each client a summary of the previous
Dhaka calendar day; the outbox payload carries that date, so a retry or a second scheduler cannot
send it twice. The bidding-deadline job emails "bidding closed" and "too few bids" (with the
per-slot shortfall) in the same transaction as the in-app notice, and tells each newly-ineligible
bidder once per closing. Suspended or deleted accounts receive nothing.

**D68 · CAPTCHA difficulty and the remaining literals come from settings (Taeen, 2026-10-26; spec §6.2, §14.16).**
`captcha.max_number` (settings v4, default 50 000, bounded 1 000–1 000 000 so a mistake can
neither switch the check off nor freeze slow phones) replaces the hard-coded ALTCHA difficulty;
`DEVSYNC_ENV=test` still forces the minimal difficulty. CAPTCHA now also guards the OTP send and
the email-verification resend (§14.16). `bidding.min_bids_factor` drives Algorithm 1's "enough
bids" test — `required_bids(places, factor) = max(places, ceil(factor × places))` in `Decimal`, so
1.1 × 10 is exactly 11 — for `too_few`, the shortfall and the relaxation loop. The newcomer
starting values take `rep.f_default`, `rep.g`, `rep.gamma0_*` and `rep.neutral` from the active
settings through a pure `NewcomerParams`, so `algorithms/` stays pure; the demo seed uses the
same values instead of its own copies.

**D69 · Request bodies, job runs, review edits and nav prefetch (Taeen, 2026-10-26; spec §10.1, §7.8, §11, §10.2, §13.7).**
*(a)* `JsonBodyMiddleware` is the single place enforcing "JSON only": a non-empty body on
`/api/v1` that is not `application/json` (UTF-8) is 415; multipart is accepted only on POSTs to
the upload endpoints. Nesting deeper than 20 levels is 422, decided by a linear byte scan
**before** parsing, so a deep body never reaches the recursive parser; `NaN`/`Infinity` are 422.
Requests to a path or method no route serves pass through untouched, so unknown routes stay 404
and unsupported methods 405.
*(b)* Two new 401 codes, `SESSION_EXPIRED` and `ACCOUNT_SUSPENDED`, are returned only when the
request carried a session cookie that no longer signs anyone in; anonymous requests keep the
uniform `UNAUTHENTICATED`, and a DELETED account reads as expired so deletion isn't disclosed.
Login refuses a suspended account only after the correct password (no enumeration). The client
drops cached data and goes to `/login?return_to=…&reason=…`, rendering only the two known
reasons; any 503 opens `/maintenance`, whose "Try again" reloads the validated `return_to`.
*(c)* `jobs.run_recorded()` writes a RUNNING row before a §11 job and SUCCEEDED/FAILED after it,
each in its own SYSTEM transaction; `error_code` stores the exception's class name only, never
its message. A crash leaves a RUNNING row that `lifecycle.expire` closes as FAILED/`ABANDONED`
after an hour and prunes after 7 days (system runs only). Migration 0010 adds the missing
SYSTEM-only DELETE policy and an index on `(type, created_at)`. The Phase 0 `ping` heartbeat is
deliberately not recorded: it is not a §11 job and must work without the database.
*(d)* `PATCH /me/external-reviews/{id}` changes `source`, `rating`+`scale` and `project_date`
while the review is PENDING; a verified or rejected one is 409 `INVALID_STATE` with
`allowed_actions: ["delete"]`. The evidence file never changes here.
*(e)* `app/prefetch.ts` holds a null-prototype table of built nav destinations → the module the
router imports, used on hover, focus and touch; each chunk is fetched at most once and a failed
prefetch is forgotten. A test fails if a built destination is missing from the table.

**D70 · The gate confirms the fuzz suite instead of running it twice (Taeen, 2026-10-26; spec §16.5).**
The schemathesis tests carry the `fuzz` marker, which the backend-tests step did not deselect,
so the gate ran its most expensive suite twice. The backend-tests step now deselects it and the
API-contract step runs it once, with its full example budget. Backend coverage without the fuzz
tests is 95.8 % against a floor of 85 %, so nothing is lost by leaving them out of that run. Two
alternatives were rejected: halving the authenticated example budget (20 → 10) to pay for the
second run, which would weaken a test threshold to fit the gate's time budget; and confirming the
first run from its JUnit report, which meant parsing XML in the gate (semgrep's
`use-defused-xml-parse`, and a parser we would rather not add a dependency for).

**D71 · Role assessment replaces generic tests as newcomer evidence (Taeen, 2026-10-28; role assessment spec §3 decisions 1–16).**
`ROLE_ASSESSMENT_BUILD_SPEC.md` wins over the build spec for this feature only. Its sixteen
decisions are adopted as written:
1. Newcomers bid on a role assessment's result; the generic skill tests become **practice**
   (still on profiles, labelled practice).
2. Blueprints are per project slot, rule-based, deterministic and versioned
   (`BLUEPRINT_ALGO_VERSION = 1`), frozen at publish.
3. A pass counts for any slot with the same fingerprint for 180 days.
4. One scored attempt per fingerprint per 30 days, and one open attempt of any kind.
5. Pass ⇔ overall ≥ 60 % and every competency weighing ≥ 20 % scores ≥ 40 %.
6. Difficulty weights are 2/3/4.
7. Navigation is one-way, with one 15-minute timer for 12 questions.
8. Focus mode with the two-leave rule.
9. Terminated attempts count toward the retake limit.
10. A slot whose assessment can't be served falls back to the practice test of its skill.
11. Bids from newcomers without a valid pass are rejected at creation (409
    `ROLE_ASSESSMENT_REQUIRED`), and the evidence is linked to the bid.
12. No LLM at runtime.
13. Bid drafts are kept in `sessionStorage` through an allowlisted helper.
14. The bank is self-verified before Demo 1 and human-reviewed after it (behind
    `assessment.require_human_review`).
15. New questions are never practice questions.
16. Times are stored in UTC and shown in Asia/Dhaka.

**D72 · How the role assessment fits the existing code (Taeen, 2026-10-28; role assessment spec §4–§10, plan `docs/plans/role-assessment.md`).**
- **Migration and grace.** The migration is `0011_role_assessment`; the spec's `0007` example
  was taken.
- **Bind parameters.** Function DDL runs on the raw driver cursor, because SQLAlchemy and psycopg
  would read array slices and plpgsql `%` as parameters.
- **Enum change.** `evidence_source` gains `ROLE_ASSESSMENT` in its own transaction. This is the
  first enum change in the repo, and the downgrade rebuilds the type.
- **Grace period.** The 5 s grace after the deadline applies to role attempts only; practice
  tests keep their own rule.
- **Practice functions and open attempts.** The four practice-test functions now refuse role
  attempts. Without that, `attempt_questions` would have served a role attempt's questions all at
  once and bypassed one-way navigation. Practice starts also take the per-developer lock and
  refuse while any attempt is open (decision 4).
- **Question `slug` column.** Questions gain a `slug` column, the stable YAML id. Migration 0011
  finds the 128 original questions by text and tags them.
- **Duplicate competency codes.** Competency codes are unique across skills, because a blueprint
  mixes skills' competencies and keys them by code. UI/UX `accessibility` became
  `accessible_design` and Node.js `error_handling` became `node_errors`; the names shown are
  unchanged.
- **Bank thresholds.** A competency whose bank has fewer than `min_approved_per_competency`
  approved questions is left out before selection, so a better-stocked one can take its place.
  One that can't supply its difficulties is removed and the weights are redone without
  backfilling (§5.1 step 9).
- **Retired tokens.** The window token is stored hashed. The last ten retired hashes are kept so
  an old window gets `ATTEMPT_MOVED` and a forged token gets `ATTEMPT_TOKEN_INVALID`. The token is
  compared in constant time in Python and again in SQL.
- **Idempotent start.** A repeated `Idempotency-Key` on start resumes the attempt with a fresh
  token. The idempotency record holds only the attempt id, so the token is never stored in plain
  text.
- **Blueprints for older projects.** Projects published before this feature get their slot
  blueprints on first need, in a SYSTEM session, with the same result publishing would have
  given.
- **Voided evidence.** A bid whose linked evidence was voided uses a later valid pass for the same
  blueprint if one exists, so a retake restores the bid. Otherwise it is ineligible with "Role
  assessment voided by an admin".
- **Unverified accounts.** The `assessment.take` policy lets a PENDING developer through, so the
  status endpoint can answer `BLOCKED / ACCOUNT_NOT_VERIFIED` (§8.1) instead of a bare 403.
  Starting needs an ACTIVE account (403 `ACCOUNT_NOT_VERIFIED`).

**D73 · The demo stack gets its own database; the answer key is an operator tool (Taeen, 2026-10-28; role assessment spec §14.1).**
- **Separate demo database.** The answer-key tool must refuse any database whose name doesn't end
  in `_demo`, but the demo stack used `devsync`. The demo overlay therefore runs `devsync_demo` on
  its own volume (`pgdata_demo`), with the name parameterised in compose (`DEVSYNC_DB_NAME`).
  Development and demo data no longer share a database, and the first `make demo-up` after this
  starts empty (it migrates and seeds anyway).
- **How the answer key runs.** `make demo-answer-key USER=…` runs `scripts/demo_answer_key.py` on
  the host. It uses only the standard library, has no HTTP route and isn't imported by the app.
  It reads through the Postgres container as the migrator and passes the password by name, so it
  never appears in a command line. It refuses without `DEVSYNC_DEMO_TOOLS=1`, against a
  non-`_demo` database and inside a container.
- **E2E answer key.** The Playwright container has no database access and no Python, so the E2E
  suite can't spawn the script. On the TEST stack it uses the test-only route
  `/__test__/assessment-attempts/{id}/answer-key`, mounted only when `DEVSYNC_ENV=test`
  (`assert_no_test_routes`). That route calls the same answer-key query the seed helpers use.
- **Seeded attempts are real.** Seeded and test-fixture role results are real attempts, taken
  through the definer functions in the developer's own session (`services/testing/role_attempts`).

**D74 · Question bank verification for Demo 1 (Taeen, 2026-10-28; role assessment spec §13.3).**
- **Writing and checking.** Claude Code wrote the bank: 370 questions over 8 skills, 128 of them
  the original ones, now tagged and explained. 99 code questions have execution checks (Python,
  Node with the app's React 18, PostgreSQL 16) proving the marked option right and each
  distractor wrong.
- **Blind second solve.** Every question was solved again by a separate reviewer that saw only the
  question and options. 354 passed every check and are `APPROVED / SELF_VERIFIED`.
  - One question (`postgresql-sql-queries-03`) stays a draft. Its execution check shows the key is
    right, but the blind reviewer chose another option, and the spec requires agreement.
  - Seven weak original questions stay practice-only. So do seven originals whose labelled
    difficulty was two levels off, because their difficulty can't change while 0004's rows are
    matched as they are.
- **Report and team review.** Results are in `docs/question-review/verification-report.md`. The
  team's human review follows after Demo 1, through `docs/question-review/{skill}.md` and
  `scripts/question_review.py approve`. After it, `assessment.require_human_review` is switched
  on.
- **Lint policy.** The execution checks follow the tests' lint policy (`pyproject.toml`
  per-file rules), since they are test code.

**D75 · Gate fixes found while closing the role assessment branch (Taeen, 2026-10-29).**
- **A documented 413 counts as rejecting invalid data in the fuzz suite.** `POST /client-errors`
  refuses an oversized body before parsing it (as it should), so a body that is both invalid and
  too large gets 413, not 422. Schemathesis's negative-data check doesn't list 413, and failed
  the first time the derandomised fuzzer drew such a body. Only that one check is skipped, and
  only for a 413 response; the status must still be documented, and every other check (no 5xx,
  response schema, headers) applies. Same shape as the existing fuzzed-cursor exception.
- **Profile text is held to its documented maxLength before it is cleaned.** `Line120`,
  `Title`, `SourceName` and `Text2000` stripped control characters first and measured after, so
  a value padded with control characters past the limit was accepted (201) although the schema
  says it is refused (found by the fuzz suite on `POST /me/portfolio`). The raw input is now
  checked first (`string_too_long`, 422); cleaning is unchanged.
- **`make demo-reset` keeps the question bank.** The bank's `reviewed_by_user` foreign key (0011)
  put it in the `TRUNCATE users … CASCADE`, so every demo reset emptied it and the demo seed then
  failed with BLUEPRINT_UNAVAILABLE (the test stack never runs the reset, so the gate didn't see
  it). The reset now holds the bank's rows in memory and puts them back without the reviewer link
  (the migrator may not create temporary tables). A test fails if another table gains a foreign
  key to `users` without being classified as user data or preserved. The demo database's bank,
  already emptied once, was refilled from the test database's migration-seeded rows by skill name
  and competency code.
- **Smooth scrolling is off on every test page**, including pages a test opens in a context of
  its own (`noSmoothScroll` in `e2e/test.ts`, extending D53).
- **Answer cards stack in a flex column** (`Choice.tsx`): in a one-column grid WebKit kept a row
  at its old height after a resize made the text wrap, so a long option spilled out of its card.
- **`dnspython` 2.9.0** for CVE-2026-114605 (transitive, via `email-validator`; only that
  package re-resolved).

**D76 · Developer SMS inbox for demos and development (Taeen, 2026-11-08; not in the original
plan, added on request so a presenter can show the phone-code step without a phone).**
- **What:** `/sandbox/sms` (page) over `GET|DELETE /api/v1/dev-sandbox/sms`. Every text sent
  through `deliver_sms` is also kept in a Redis list (newest 100, six-hour expiry) when
  `Settings.sms_sandbox_enabled`. The page shows the newest code, copy buttons, a number filter,
  live refresh and a link to Mailpit. Email already has Mailpit, so nothing new for email.
- **Where it exists:** development, the test environment, and the offline demo stack
  (`DEVSYNC_ENV=production` **and** `DEMO_STACK=1`, which production validation allows only with
  a localhost origin). In a real deployment the routes are not mounted, nothing is recorded, the
  page says the inbox is off, and `create_app` refuses to start if the router is mounted there.
- **No sign-in:** the first code is read before an account exists. The routes are left out of
  OpenAPI (so the contract check, the fuzzers and the authz matrix never see them) and are
  exempt from the global per-IP limit like the test router, because the page polls every 3 s and
  shares an IP with the demo browser (anonymous limit 60/min). The exemption exists only where
  the routes do.
- **Known limit:** the base compose file publishes Nginx on all interfaces, and the demo stack
  inherits that (only Mailpit is bound to 127.0.0.1). A host-name check (`ALLOWED_HOSTS`) blocks
  casual access by IP, but someone on the same network who forges the `Host` header could read
  demo codes. Demo accounts hold fake data. To close it, bind the demo's ports to 127.0.0.1 in
  `docker-compose.demo.yml`; not done here because it changes how the demo stack is reached.
- **Tests:** unit (code extraction incl. non-ASCII digits, the switch, the guard, capping,
  filtering, a failing Redis never blocks a real send), API (sign-up → inbox → the code verifies
  the account, filter, clear, bad query values), app wiring (absent in production, present on the
  demo stack, exemptions only where mounted), page tests (14) and a four-browser E2E
  (`e2e/sms-sandbox.spec.ts`: axe, CSP, no sideways scroll, the shown code verifies the account).

**D77 · A fuller demo marketplace: a second client and five more open projects (Taeen, 2026-11-08; spec §18.4).**
- **Why:** the stage-1 seed had one client and two open projects, so Find Projects, its filters
  and a guest's public list looked empty.
- **What:** `seed_demo.py` adds Farzana (Studio Nokshi, payment verified) and five BIDDING projects
  (Boutique online store, Clinic appointment portal, Delivery rider tracking, School results
  dashboard, Restaurant website refresh) across all eight skills, each with slots, a valid plan
  (shares sum to 100 %, CPM duration within the deadline) and role-assessment links. They carry no
  bids, so the documented "Online ordering system" numbers (12 bids, 10 eligible) are unchanged.
- **Not added:** completed, in-progress or disputed projects. Those lifecycle states are built in
  Phases 9 to 12 and stage 2 loads them; showing them now would show features that do not exist.
  Guests can browse open projects and public developer profiles only.

**D78 · Quick sign-in tab in the developer sandbox (Taeen, 2026-11-09; extends D76).**
- **Why:** a demo switches between about a dozen seeded people; typing a password each time costs
  minutes. `/sandbox/sms?tab=signin` lists them and signs in with one click.
- **How:** `GET /api/v1/dev-sandbox/accounts` and `POST /api/v1/dev-sandbox/sign-in` sit in the
  same router as the SMS inbox, so they exist only where `sms_sandbox_enabled` (development, test,
  the offline demo stack), are left out of OpenAPI and are refused by `assert_no_sandbox_routes`
  anywhere else. The sign-in starts a normal session through `login.start_session`
  (`services/auth/demo_signin.py`) and is audited as `auth.demo_signin`.
- **Narrow on purpose:** only addresses ending `@devsync.local` (registration cannot create one),
  never an administrator (they keep their TOTP step), never a suspended or deleted account, and
  everything else is a plain 401. The POST still needs the CSRF token and Origin like any other.
- **Known limit (same as D76):** it needs no sign-in, so on a machine whose demo port is reachable
  from a network, someone there could open a demo account (fake data) with a forged `Host`.
  Binding the demo ports to 127.0.0.1 would close it; not done.
- **Tests:** 15 API tests (list, sign-in for both roles, case-insensitive email, admin refused,
  non-demo address refused, malformed and unknown addresses, bad bodies, CSRF, session works) and
  7 page tests (order, one click, refusal, admin note, off, empty, tab switching).


**D79 · Two dependency security fixes (Taeen, 2026-11-19; D51 exception).** The gate's pip-audit
(step 7) found `dnspython` 2.9.0 (CVE-2026-128089, fixed in 2.9.2) and `opentelemetry-api` 1.45.1
(CVE-2026-126360, fixed in 1.45.2). Both were upgraded with
`uv pip compile requirements.in --python-version 3.12 --generate-hashes -o requirements.lock
--upgrade-package dnspython==2.9.2 --upgrade-package opentelemetry-api==1.45.2`; the diff touches
only those two pins and their hashes. Under D51 a package may be newer than 14 days to fix a
published vulnerability. The application code and tests are unchanged.

**D80 · Flake fix in an E2E test: "signing out of every device" (Taeen, 2026-11-19; same kind as D41, D42).**
In a full gate run, the Firefox run of `auth.spec.ts` "signing out of every device ends the other
browser's session" timed out: the screenshot showed the Settings page loaded and the confirmation
dialog not open, so the first click on "Sign out of every device" was lost while the machine was
loaded (the test passed 12 of 12 alone, and 232 of 232 in the earlier full run). The app was not
at fault. The test now clicks again until the dialog is visible (`expect(...).toPass`), then
confirms as before. Nothing was relaxed: the dialog must still open, and the other browser must
still be signed out. Checked 9 of 9 on Chromium, Firefox and WebKit.

**D81 · A NUL character in request text is a 422, not a 500 (Taeen, 2026-11-19; found by the gate's fuzzing).**
Step 11 (Schemathesis, signed in as a client) sent `POST /projects` with the title `"0000\u0000"`.
PostgreSQL cannot store a NUL character in text, so the insert failed and the API answered 500
(`unhandled_exception`). Earlier gate runs did not generate that string, so it was a latent bug.
Two first attempts were wrong and are recorded so they are not repeated: refusing NUL in
`JsonBodyMiddleware` broke `test_control_characters_are_removed_from_text` (profile text is meant to
be cleaned, not refused), and stripping NUL from every field in `StrictRequest` turned the login
email `x\0@y.z` into the valid-looking `x@y.z` (`test_sign_in_still_rejects_malformed_emails`);
silently altering an identifier is the wrong behaviour. The fix is a field validator on
`StrictRequest` (`app/schemas/common.py`) that runs *after* each field's own rules and refuses a
NUL that is still there with a 422 naming the field. Fields that clean their text keep cleaning it,
and an email still fails as malformed, exactly as before. Tests: 16 unit cases (strings, lists,
tuples, dicts, nested models, a field that cleans its own text) and an API test on `POST /projects`.

**D82 · Request fields refuse the wrong JSON type instead of coercing it (Taeen, 2026-11-20; found by the gate's fuzzing).**
Step 11 sent `POST /projects` with `"budget_paisa": false` and `"start_date": 0`; the API answered
201, taking `false` as a budget of 0 and `0` as 1970-01-01 (pydantic's lax mode). The OpenAPI file
says integer and date, so the API accepted input that breaks its own contract.
`StrictRequest` (`app/schemas/common.py`) now has a *before* validator on every field
(`wrong_json_type`): a true/false value is refused where the field is not boolean, and a number is
refused where the field is a date or a date-time (including pydantic's `AwareDatetime`). Everything
else is left to the field's own rules; a field that allows several types, or an unusual annotation,
is not touched. Tests: 48 unit cases in `tests/unit/test_schemas_common.py` (refused, still
accepted, and the helper itself) and an API test on `POST /projects`.
*Same run, second failure, not changed:* `POST /me/external-reviews` (a multipart upload form) was
reported as accepting a "null" `source` and a numeric `file`. In a form every value is text, so
the fuzzer's null arrives as the string "None", which is a valid source name. The case passed
twice when that operation was run on its own, so it is a rare quirk of the fuzzer and not a
change in behaviour; no test was relaxed. If it comes back in a full run, it will be looked at
again before any exception is considered.

## 2026-11-21 — Phase 6 (reputation engine and market simulator; Raisa with Claude Code)

**D83 · Node 22 LTS for the frontend toolchain (backlog P6-0; follows D15).** Node 20 reached end
of life in April 2026. The Nginx build stage now uses `node:22.23.4-bookworm-slim`, pinned by
digest (`sha256:5ec23b7c…`, last rebuilt 2026-11-05, so it meets the 14-day rule; 22.23.5 was
10 days old). CI uses `node-version: "22"`, `package.json` requires `>=22`, and
`frontend/.nvmrc` says 22. The toolchain versions are unchanged (Vite 6.4, Vitest 4.1, D15); the
move to Vite 8 / Vitest 5 is a separate follow-up, not part of Phase 6. Verified on Node
22.23.5 (laptop) and 22.23.4 (image): `npx vitest run` 501 passed, `npm run build` passed, the
rebuilt test stack's `home.spec.ts` on Chromium 10 passed. README, ARCHITECTURE and SECURITY
no longer mention Node 20.

**D84 · Phase 6 reputation inputs come from a history table, simulated for now.**
`reputation_history` (migration 0012) holds one row per completed project per developer with
exactly the §9.1.1 inputs (domain, client, t, T^d, Γ^n, Γ_m^n, internal and external rating
slots, completion time) and `source` SIMULATED or PLATFORM. The market simulator writes
SIMULATED rows now; Phase 11's `reputation.update_project` will write PLATFORM rows from real
reviews and evidence into the same table, so the engine doesn't change. Only SYSTEM writes it.
Simulated values are labelled "Simulated history" everywhere they show (§0.2 rule 6): the
snapshot carries a `simulated` flag so other users' views can say so too, although the history
itself is private. *Alt:* run the engine straight from simulator JSON (no table) — rejected,
Phase 11 would need a second pipeline.

**D85 · Reputation arithmetic.** Every equation runs in `Decimal` on exact 4-place inputs; only
stored outputs are rounded, half-up to 3 places (`numeric(4,3)`), as Phase 5's
`newcomer_snapshot()` did. Explanations show values ×100 as whole numbers.

**D86 · The change cap applies per project, in order.** For X, X_m and β, each project's value
is clamped to ±`rep.max_change_per_project` around the value after the previous project; the first
project is clamped around the newcomer starting values (Γ⁰, Γ_m⁰, the newcomer β). ω, μ and T are
never capped. The log keeps both the raw and the capped value.

**D87 · Projects without external reviews are skipped in Eq. 8.** ε is an EWMA over the projects
that have verified external reviews, in order; with none at all, β = λ (A8).

**D88 · ω with one project.** For N < 2, ω is the newcomer ω⁰ from skill evidence (§9.1.3 says
"with exactly one completed project and no evidence, ω = 0", which this gives); from N ≥ 2,
Eq. 1 over the project domains, and evidence no longer counts.

**D89 · `pcs_replication` in reputation.** Off: the change cap, the §9.1.3 starting values, trust
weighting and per-skill competency. Replication starts from the paper's "set to zero" (Γ⁰ =
Γ_m⁰ = 0), and the values the paper leaves undefined — ω and μ below two projects, β with no
reviews — are 0. Kept: the A2 clip. These replication resolutions are added to the §23 list for
the supervisor.

**D90 · Reviewer trust, formula only, in Phase 6.** `algorithms/trust.py` implements the §9.14
trust formula and the trust-weighted mean; the simulator uses them for peer ratings. The rules
that raise flags, the consistency check, trimming and the `reviewer_trust` table come with
reviews in Phase 11, as does attack injection in the simulator.

**D91 · The ambiguity tests are written with the code they test.** Phase 6 has `test_A1`, `A2`,
`A4`, `A5`, `A6`, `A8` and `A9` (reputation). A3, A7, A10 and A13 belong to Phase 7's fitness and
BPSO, A11 to Phase 10's payment policy and A12 to Phase 15's experiments; `docs/PAPER_ALIGNMENT.md`
lists all thirteen with their phase. These spec-named tests carry a per-line `noqa: N802`
(ruff's lowercase rule) citing §9.0; the rule itself is unchanged.

**D92 · Admin recalculation moves to Phase 12.** The `reputation.recalculate_all` job (30 min, no
retries) and `make reputation-recalculate` exist now (the stage-2 seed uses the engine).
`POST /admin/reputation/recalculate` and the admin page need `GET /jobs/{id}` (Phase 7) and the
admin console, so they come with Phase 12; the admin nav marker is now `phase: 12`. The
"Reputation updated" notification belongs with `reputation.update_project` in Phase 11.

**D93 · Stage-2 personas.** `seed_data/stage2_personas.json` fixes traits and history shape for
the named developers (simulator seed 2026) so the §18.1 stories hold with computed values. Zahid
keeps 3 projects (as the stage-1 seed, not §18.1's "2": with 2 he would be a newcomer and the
documented 10-eligible result would break). Imran's persona works in testing **and** DevOps: under
the real Eq. 1 a single-domain specialist has ω ≈ 0 and C ≈ 0.3·X < C₀ = 0.40, which would filter
his bid out; §18.1 only says his projects were for one client. Rafsan gets one project, so the page
can show "1 of 3 projects done". The seed asserts the computed values against
`tests/fixtures/stage2_reputation_golden.json` (`--write-golden` after a reviewed change) and the 10
eligible bids. Stage 1 keeps its fixed values, so Demo 1 is unchanged.

**D94 · Γ⁰ counts a verified certificate (bug fix).** §9.1.3 lists four verified items; Phase 5's
`_verified_items` counted phone, email and profile only, although its docstring named the
certificate. `reputation_inputs.verified_items` now counts an admin-verified certificate (a
pending one doesn't); tested.

**D95 · Phase 6 dependencies.** `numpy==2.5.4` (spec-named, §3; released 2026-10-10, ≥ 14 days;
2.5.5 was 6 days old), only that package added to the lock. No Recharts: the radar and trend
charts are custom SVG like `Gantt.tsx` (CSP-proven), each with "View as table".

**D96 · E5 as a test.** On simulator seed 2026 (200 developers; 141 with ≥ 3 projects), Spearman ρ
between computed P and latent quality (0.6·skill + 0.4·reliability) must be ≥ 0.5, and between
computed C and latent breadth + communication (0.7·primary domains/3 + 0.3·communication) ≥ 0.5.
Measured: 0.797 and 0.759; seeds 1, 7, 99, 123 give 0.75–0.83 and 0.68–0.78. A first latent target
for C (every domain with skill ≥ 0.6, including ones never worked in) gave only 0.38–0.56; ω can
only observe the domains of completed projects, so the latent counterpart was corrected — no
reputation setting changed. The simulator's late-finish model was also made to depend more on
reliability (late share 0.7 % → 3.9 %) before any threshold was set.

**D97 · Per-skill competency (§9.1.7) interpretation.** "ω computed over projects in skill s's
domain" read literally is Simpson's diversity of a single domain, always 0. DevSync uses the
developer's expertise in that domain: the share of their projects in it, n_i^l / N_i, with a floor
of 0.2 (one domain of ω⁰) for a newcomer with passing evidence there. Display and the optional
`fitness.use_skill_competency` only (off by default). Added to the supervisor list.

**D98 · The newcomer β is the platform mean of computed reputations.** With `rep.newcomer_review`
unset (D8), β with no reviews is the mean β of developers with ≥ `newcomer.threshold` projects
over **engine-computed** snapshots only (hand-set stage-1 values are not engine output, so stage 1
keeps the 0.6 fallback and Demo 1 is unchanged; stage 2 gets 0.664). `recalculate_all` computes it
from the histories alone (a first pass from the fallback), so the result never depends on what was
stored before. Phase 5's `tests/integration/test_reputation_settings.py` asserted 0.6 "while no
platform mean exists"; in the shared test database that now depends on test order, so the test
computes the expected mean independently and checks the fallback with a threshold no snapshot
reaches — every assertion stays exact.

**D99 · SYSTEM writes to reputation tables need the worker's login role.** The new tables' SYSTEM
clauses use `is_system()` (it also checks `current_user = devsync_worker`), and migration 0012
tightens 0006's `reputation_snapshots` write policy the same way: before, a web connection with
`app.role = SYSTEM` would have passed it (no code path does that; the database shouldn't rely on
it). Tested: the web role claiming SYSTEM can write neither a snapshot nor a history row.

**D100 · Test maintenance in Phase 6.** `src/app/prefetch.test.ts` used `/dev/reputation` as its
example of an unbuilt placeholder; the page now exists, so the example is `/dev/earnings`
(Phase 10) — the check is unchanged. `test_demo_reset.py` classifies the three new user-scoped
tables. The responsive matrix and the visual baselines ran every stateful
screen inside **one** test per theme and width (300 s and 180 s budgets); with the 14th screen
(the Reputation page) the shared budget ran out on this laptop, so the run stopped on whichever
screen happened to be last. Each stateful screen now has its own test (120 s responsive, 90 s
visual) with exactly the same checks and the same screenshot names, so every existing baseline
is unchanged and a slow screen fails on its own and by name. No check, threshold or baseline was
relaxed; the test count only grew.

**D101 · Reputation API shape.** `GET /developers/{id}/reputation` is a public value for active
accounts and follows the profile's visibility (404 when hidden, unknown or not a developer). A
newcomer without a stored snapshot sees their own starting values with where they come from
(`newcomer`); everyone else sees nulls for them, as computing them would need that developer's
private data (D58). `GET /me/reputation/history` is the developer's own, newest project first,
cursor-paged, each project with its latest log entries and a plain sentence per change; when a
change was capped the sentence says so. Neither endpoint writes; write methods are 405.

**D102 · Search budget filters are bounded.** The Phase 6 gate's contract fuzzing (step 11, run
on 2026-11-22) sent `budget_min=370372298551098867712` to `GET /projects/search`; the value
passed `ge=0`, overflowed PostgreSQL's BIGINT and became a 500. `budget_min` and `budget_max`
now also have `le=10_000_000_000`, the same cap as a project's budget, so anything larger is a
422 naming the field. Tests: `test_search_budget_out_of_range_is_a_422_never_a_500` and
`test_search_budget_at_the_cap_is_accepted` (`tests/security/test_bids.py`). These were the only
integer query parameters without an upper bound. Nothing was relaxed.

## Phase 7 (team formation; Raisa with Claude Code)

**D103 · Audit chain: a row is numbered after it takes the chain lock (bug fix, found by the
Phase 6 gate).** The first Phase 6 gate run (WSL laptop, heavy load) failed Phase 1's check that
`audit_verify_chain()` finds no break: rows 5703 and 5705 both pointed back to 5704. `seq` is an
identity column, so a row was numbered when its INSERT started, **before** `audit_log_chain()`
took the chain's advisory lock; a writer descheduled between the two could chain after a row with
a higher number, forking the chain, and verification reported tampering that never happened (in
production `/admin/audit/verify` would raise a false alarm). Migration `0013_audit_chain_order`
redefines the trigger to draw `seq` from the column's sequence **after** the lock, so numbering
order and chain order are the same by construction (the identity default still draws first, which
leaves gaps; verification needs order, not contiguity). Rows already written keep their hashes
(append-only). Test: `tests/integration/test_audit_chain_concurrency.py` holds the lock from
another connection while an insert waits and checks the waiting row is numbered after a value
drawn meanwhile — it fails on the old trigger (`6648 > 6649`) and passes on the new one — plus a
30-writer stress check of the chain. Phase 0 code; written on the Phase 6 branch after it went
to the gate (as D102 there, on Raisa's local branch only) and carried into Phase 7 as its first
change, as approved with the Phase 7 plan.

**D104 · CSP and axe checks run one test per screen (extends D100).** `csp.spec.ts` and
`a11y.spec.ts` checked all of a role's signed-in screens inside one test (Playwright's default
60 s), and the stateful axe check all 14 stateful screens inside 240 s; with the Phase 6 screens a
slow machine ran out of budget and the failure named whichever screen happened to be last. Each
screen now has its own test with exactly the same checks (CSP violations, console errors,
off-origin requests; serious/critical axe rules in both colour schemes). The gate selects by tag,
not by count, so only the test count grows. Written on the Phase 6 branch and carried into
Phase 7 with the plan.

**D105 · Formation arithmetic.** PSO and fitness run in NumPy/Python floats (float64), as the spec
allows for the algorithms; money is always integer paisa (prices, budgets, counterfactual prices
rounded down to ৳100). Every score that is stored or shown is rounded half-up to 3 places
(fitness to 4 when stored, 2 on screen per §13.8). Ties between equal-fitness teams break by the
candidate index, so a run is reproducible from its snapshot, parameters and seed.

**D111 · Two paper findings resolved (D9 items 1 and 3).** (1) A3: an infeasible team scores −∞;
[PCS] prints −1, but a feasible team can score below −1 (with all weight on time and t̄ = 1 for
two members, F = −2), so −1 would rank an invalid team above a real one
(`test_A3_infeasible_fitness`). (2) Initialisation: positions Bernoulli(N/k), velocities
U(b_l, b_u); the paper draws positions from U(b_l, b_u) — not a 0/1 vector — and velocities from
U(−|b|, |b|) (`test_initialisation_resolution`: over 3,000 particles the share of ones is
N/k ± 0.01 and every velocity lies in [b_l, b_u)).

**D112 · PSO optimality and E1.** §17's bar — PSO optimal in ≥ 95 % of 200 small instances with a
mean gap ≤ 2 % — is a unit test (`test_pso_is_optimal_on_small_instances`) on the seeded generator
`app/algorithms/formation_bench.py`. `scripts/e1_bpso_vs_exact.py` runs §19's E1 (300 instances,
8–18 candidates, teams of 3–6, three presets, both modes) and writes one CSV row per instance;
it exits 1 below the bar, so the gate runs it with `--instances 20`. Measured on 2026-11-22
(simulated data): 298 solvable instances, PSO optimal in 98.3 %, mean gap 0.042 %.

**D114 · Feasibility in each mode.** `devsync`: exactly N members, each slot exactly its count,
distinct developers, Σ price ≤ the budget after fee (A10), every skill the plan needs held by a
member, and at least `min_newcomers` newcomers. `pcs_replication`: only the paper's Eq. 13
(Σ x = N) and distinct developers — [PCS] has no slots, team budget, coverage or newcomer minimum;
they are DevSync extensions. With `fitness.include_performance` (A7, off by default) the extra
weight C5 equals C1 before the five weights are normalised.

**D115 · Presets are Balanced plus emphasis on one term.** The spec names the presets (Quality→P,
Balanced→C, Fast→t, Budget→c for Algorithm 1) but not their weights. A first choice (Budget =
0.2/0.15/0.15/0.5) sometimes picked a *dearer* team than Quality: Eq. 18 divides each price by the
whole budget after fee, which compresses price differences to about 0.1 a member while time
differences span about 0.8. Weights alone can't make "Budget never costs more than Quality" a
guarantee (even 0.12/0.08/0.07/0.73 left 1 counter-example in 200), and Eq. 18 is not changed.
So each preset is Balanced (0.35/0.25/0.20/0.20) plus 1.0 on its own term, normalised: Quality
0.675/0.125/0.1/0.1, Fast 0.175/0.125/0.6/0.1, Budget 0.175/0.125/0.1/0.6. By an exchange argument
each preset's best team is then never worse than Balanced's on its own term — Budget never dearer,
Quality never less competent, Fast never slower — tested on every instance without exception. The
spec's Budget-vs-Quality comparison is a strong tendency (measured: Budget no dearer in 189 of 200
random instances, Quality at least as competent in 195; asserted as lower bounds) and is checked
exactly on the seeded project in the service tests.

**D107 · Generic jobs API and live progress over SSE.** `GET /jobs/{id}` and
`GET /jobs/{id}/events` serve any job with a requester: its requester or an admin; anyone else,
system jobs and unknown ids get 404 (service check and the `jobs_select` RLS policy). Workers append
small events to a capped Redis list `job:{id}:events` (500 events, 1 h TTL; only the keys `type`,
`status`, `progress`, `iteration`, `best_fitness` and `run_id` are accepted, so no candidate data
can be streamed). The stream sends the current state, then each event with its index as `id`
(`Last-Event-ID` resumes), a heartbeat comment every 20 s, and ends on a final status or after
30 min; at each heartbeat the job row is re-read so a worker that died without a final event still
ends the stream. It holds no database connection while open. Cross-site use is refused (403
`CSRF_FAILED`) when `Origin` is present and not the public origin, or when `Sec-Fetch-Site` is
present and not `same-origin`/`none`: browsers omit `Origin` on same-origin EventSource GETs, so
requiring it would break the feature, while the session cookie is SameSite. A user's fourth
concurrent stream is 429 (`sse:concurrent:{user}`, a slot expires after 31 min if a web worker
dies). The route timeout spares exactly the SSE paths (`SSE_PATHS`), and Nginx has a dedicated
location for them (`proxy-sse.conf`: `proxy_buffering off`, no compression, `X-Accel-Buffering:
no`, read timeout 60 s).

**D106 · How a formation run starts.** Only the project's client starts a run, and only while the
project is FORMING (the bidding-deadline job moves it there; a BIDDING project whose deadline has
just passed gets 409 "try again shortly" rather than a second copy of the close logic). The body
takes a preset (Quality→P, Balanced→C, Fast→t, Budget→c for Algorithm 1's advancement; D115
weights), optional weights C1–C4 (0–1, normalised server-side, all-zero refused), the fairness dial
`min_newcomers` 0–2 (default 1 when a newcomer is shortlisted, else 0) and optional minimum
standards within the D54 floor. Any other field — `seed`, `status`, `result`,
`candidate_snapshot`, … — is 422. Algorithm 1 is re-run through `bids.evaluate` in a SYSTEM
session (D50: the client can't read bidders' skills) and its per-slot shortlist, with the slot
counts, budget after fee, deadline, required and critical-path skills, is frozen as the run's
candidate snapshot next to the parameters (weights, dial, PSO/exact settings, mode) and a
server-generated 31-bit seed. One run at a time per project (a QUEUED/RUNNING run older than 5 min
belongs to a dead worker and no longer blocks), 10 starts an hour per client
(`ratelimit.formation_run`, refused requests count, like bids), and an Idempotency-Key replays the
first 202. Services queue jobs by name through `core/task_queue.py` (an allow-list with each
job's §11 timeout and retries), because the layering forbids services importing `app.jobs`.

**D108 · Invitations are recorded, not sent, in Phase 7.** Confirm (FORMING → TEAM_PENDING) marks
the team's bids SELECTED and every other ACTIVE bid NOT_SELECTED (INELIGIBLE ones stay), creates
the team, its members (INVITED), one invitation row each with `sent_at`/`expires_at` NULL (a check
constraint keeps them NULL together) and TENTATIVE availability reservations over the project
period (§9.17). Phase 8 sends the invitations and starts their 48 h clock, so nobody is invited to
something they can't answer yet. Phase 7 tells the client "Team formation finished" and each
non-selected bidder "Your bid was not selected" (link to the bid, where the explanation is shown);
"You were selected" arrives with Phase 8's invitation. A confirmed run's "why not selected" rows
are written by `formation.explanations` (idempotent per bid and run): a full analysis (gap,
counterfactual price, main gap) for up to 50 bids within a 90 s budget, a reason code for the rest
(NOT_SELECTED, NOT_SHORTLISTED or the Algorithm 1 reason under the run's standards).

**D109 · Saved runs and reproduction.** Every run is kept (deleting is refused by a trigger and the
grants) and listed for the client at `GET /projects/{id}/formation-runs`, newest first, up to 50
(not in the §10 table; it backs "earlier runs" and Recalculate). A run's inputs can't change after
insert, even for SYSTEM (trigger). Re-running the frozen snapshot, parameters and seed gives the
same team and fitness (`run_formation` is pure; tested in the API test through the admin verify
job, which records `admin_verification.reproduced` on the run).

**D110 · Admin pieces and nav markers.** Built now as API only: `POST /formation-runs/{id}/verify`
(admin with step-up, queues `formation.verify`, 202) and `GET /admin/formation-runs` (cursor
page). The admin page moves to Phase 12 (admin nav "Team formation runs" → 12) and the client's
"Teams" page to Phase 8 (nav marker → 8), where a confirmed team becomes something to manage.

**D113 · Homepage fairness figures from a real run.** `backend/scripts/formation_check.py` (the
Phase 7 gate check) runs the stage-2 "Online ordering system" (Balanced, seed 20261207) with the
dial at 0, 1 and 2 and writes `frontend/src/content/homepage-example.json` (`--homepage PATH`):
newcomers in the team and the cost of fairness per setting, no names. The hero chip reads "Fair
team, X cost of fairness" (dial 1) and the fairness spotlight shows each setting's figure; the
gate compares the committed file with a fresh run, so it can't go stale. One script instead of
the planned `build_homepage_example.py`: the same run feeds both the gate fixture and the page.
Measured on the seed: dial 0 → no newcomer, 0 %; dial 1 → 1 newcomer, 16.2 %; dial 2 → 2
newcomers, 38.7 % (the team scores are small sums of positive and negative terms, so relative
costs read large; they are shown as computed). The stills are unaffected (they render no chip).

**D116 · The stage-2 seed leaves the ordering project FORMING.** Spec §18.4 says stage 2 holds
"everything in stage 1", where the ordering project is BIDDING, but Demo 2 runs team formation on
it. After asserting the 10 eligible bids, stage 2 closes that project's bidding through the real
deadline job (verdicts on the bids, notices, BIDDING → FORMING). Expected result with the dial at
1 (`tests/fixtures/formation_expected_team.json`): Mehjabin Chowdhury (newcomer), Nusrat Jahan,
Sadia Islam, Tanvir Ahmed — fitness 0.8287, exact-verified optimal. E2E tests, which build their
own projects, reach FORMING through the test-only `start-forming` route (the test stack runs no
scheduler) and execute queued runs through `formation-runs/{id}/execute` (no worker); both exist
only when `DEVSYNC_ENV=test`. The run code lives in `services/formation_runner.py` so that route
and the RQ entry points in `jobs/formation_jobs.py` share it.

**D117 · Phase 7 gate fixes on the native Linux laptop (2026-11-23).** Four problems the WSL
laptop could not show, none of them in the formation logic: (1) the partial unique index
`one_active_lead_per_team` uses `text()` for a constant DDL predicate and now carries the
`# forbidden-ok:` reason, like `one_standing_bid_per_developer`; (2) `app/core/task_queue.py`
and `app/services/formation_runner.py` had no test of their own, so they got
`tests/unit/test_task_queue.py` and `tests/unit/test_formation_runner.py` (46 tests: listed tasks
only, real job functions, queues the worker listens on, the problem rebuilt from the frozen
snapshot, refused bad snapshots and params, rounding of NaN/inf/−0, downsampling, a real small
run, same seed → same result, newcomer minimum, infeasible budget, early stop) rather than
allowlist entries; (3) the Nginx image was rebuilt with `--no-cache --pull` for the
`krb5 1.21.3-5+deb13u2` fixes Trivy reported; (4) `test_concurrent_writers_keep_one_unbroken_chain`
failed every time here: asyncpg's client-side SCRAM is a Python loop (~180 ms CPU per connect on
this laptop), so 30 connects started together ran past the 3 s connect timeout. The test now opens
its connections five at a time, holds all 30 writers at a barrier on bare connections (no
transaction, so the idle-in-transaction limit doesn't apply) and releases them together, which
guarantees the overlap; it also checks that all 30 rows were written. The writer count, the
chain assertions and the app's connect timeout are unchanged. Production pools its connections,
so it doesn't open 30 at once. (5) `check_paper_alignment.py` was extended to Eq. 13–19 but its
unit test still built an Eq. 1–12 repository, so it crashed on the missing `bpso.py`; the fixture
now covers all 19 equations, three tests cover the formation rules (a function in `bpso.py` or
`fitness.py`, not elsewhere), and a missing formation module is reported as a problem instead of
an exception. (6) Once the laptop ran at full speed, the new Phase 7 E2E flows
(seven users signed in one after another) ran faster than Nginx's `auth` zone allows (5 r/s,
burst 10; the test reset can't clear the edge) and failed with a 429 at sign-in, or with a
misleading 403 `CSRF_FAILED` because `csrfHeaders` ignored a 429 on `/auth/csrf`. The E2E helpers
now send auth requests through `throughAuthZone`, which waits and retries only the edge's HTML
429 (at most 10 tries, 1 s apart) and returns the app's own JSON 429s unchanged, and
`csrfHeaders` fails with a clear error when it gets no token. Nginx's limits are unchanged. (7) The GPU-only homepage test
`scrolling snaps the constellation into a team with the chip` still expected "✓ Balanced team";
since D113 the chip shows the real run's cost of fairness at dial 1. It now expects
"✓ Fair team, <cost> cost of fairness", with the cost read from the same generated
`src/content/homepage-example.json` the page uses and formatted as `fairnessCost` formats it
(16.2 % today), so it can't drift from the figures. (The Playwright runner loads plain Node ESM,
which won't import that JSON without an import attribute, so the test reads the file.)

## Phase 8 (invitations, team lead, team repair; Raisa with Claude Code)

Decisions D118–D136 were made by Raisa with Taeen (team leader) before the plan
(`phase-08-start-prompt.md` Step 5, decisions 1–19, in that order); D137–D139 resolve points the
prompt left open.

**D118 · Milestones at project start.** §8 says first milestones activate at project start but
also `FUNDED → ACTIVE`; escrow (`FUNDED`) arrives in Phase 10. At start, every milestone with no
predecessors moves `PLANNED → ACTIVE` with `actual_start` = the start date. The rule lives in one
guard, `milestone_may_activate()` in the project state table, whose docstring says Phase 10
tightens it to require `FUNDED`. Later milestones stay `PLANNED`; activating them on predecessor
completion is Phase 9/10 work.

**D119 · What "Start project" does (one transaction).** Guard: every slot count is filled by
`ACTIVE` members and a client-confirmed lead exists (409 `INVALID_STATE` with `allowed_actions`
otherwise). Start date := max(planned `start_date`, today in Asia/Dhaka); CPM dates derive from it
and the active members' reservations move to the same window. Because moving the window can create
an overlap, §9.17 availability is re-checked for every `ACTIVE` member over the new period; if
anyone would be overbooked the start is refused (409), the member is named, and the client is told
what to do (wait for that member to free hours, or use leave/repair) — nothing is half-applied.
Then: project `IN_PROGRESS`; team `ACTIVE`; D118 for milestones; the current baseline (v1, written
at publish) gets `approved_by_lead = true` (§7.3 needs both approvals once a team exists); audit;
"Project started" to the team and the client; "You are team lead" to the lead (in-app + email).
Workspace content (tasks, threads, check-ins) is Phase 9, so §17's "create workspace defaults"
creates no placeholder rows. The client starts it explicitly ("Start project", enabled only when
the guard holds): the client makes the final choice (§1.6).

**D120 · A minimal workspace shell (screen 33 before the workspace).** `/w/:projectId/team`: the
workspace header and §13.4 tab bar, the Team tab real, the others "arrives in Phase 9"
(`ComingSoonPage`). Only the project's client and its members (404 for anyone else); admins don't
use this route (admin UI is its own bundle, §14.17; the admin project view is Phase 12) but can read
the team API. Phase 9 fills the shell. Developers reach it from the dashboard card of a started
project; `/dev/projects` stays Phase 9.

**D121 · Removal after inactivity.** Phase 8 builds the client's removal request (reason 20–500)
and the admin approve/reject API under `/admin/…` (step-up TOTP, 404 for non-admins, audited);
approval makes the member `REMOVED` with the same follow-ups as leaving. A request needs a basis:
a linked dispute (Phase 12) or the member inactive ≥ 10 days, checked by one function,
`member_inactive_days(member)`, which in Phase 8 returns "no signal yet" — so inactivity requests
are refused (409, "the activity signal arrives in Phase 9"). Tests swap that function for a stub
(dependency override or monkeypatch); there is no production bypass. Phase 9 replaces its body.

**D122 · Notifications page now, live stream later.** Phases 6–7 write in-app notifications that
no screen shows. Phase 8 builds `GET /notifications` (cursor page), `POST /notifications/{id}/read`,
`POST /notifications/read-all`, `GET /notifications/unread-count`, the Notifications page (screen
18: grouped by day, unread dot, mark all read) and the bell's unread badge (refreshed on focus and
every 60 s while visible). Phase 9 adds the SSE stream and preferences. The nav marker drops.
`link_path` stays validated by `core/redirects.py` (§14.6).

**D123 · Invitations confirmed under Phase 7 are still unsent.** Confirm now sends invitations
immediately. `lifecycle.expire` also sends any unsent invitation of a `TEAM_PENDING` team
(idempotent: only `sent_at IS NULL`), starting the 48 h clock when it sends. No data migration.

**D124 · Availability re-check on accept (D54).** If Σ CONFIRMED reservations on other projects
overlapping the period + this commitment > the profile's `hours_per_week`, accept is refused with
409 `UNAVAILABLE`, saying how many hours are free and suggesting raising the weekly hours or leaving
another project. The invitation stays open until it expires; the client sees "can't accept: fully
booked". TENTATIVE reservations (including the member's own for this project) never count (§9.17).

**D125 · At most 10 pending invitations per developer (§14.8).** Enforced where candidates are
chosen: a developer with 10 sent, unanswered invitations is excluded from new formation runs' and
repairs' candidate sets, with `TOO_MANY_PENDING_INVITATIONS` in the explanation ("You had 10
invitations waiting for an answer, the most allowed at once; answer them to be considered"). A race
that still hits the limit at confirm or choose is refused with 409 and the client is told to
recalculate; the client is never left half-confirmed.

**D126 · Reopen a slot for 48 h.** `project_slots.reopened_until timestamptz NULL` and
`reopen_count smallint` (≤ 2 per slot, mirroring the two bidding extensions, §9.19). Allowed only
from a repair proposal with no candidates, while `TEAM_PENDING` or `IN_PROGRESS`. While open,
developers bid for that slot only through the normal endpoint and Algorithm 1 eligibility under the
confirmed run's standards; the project appears in search with "1 open place" (no bid data).
`lifecycle.expire` closes the window, queues `formation.repair` and notifies the client.

**D127 · Raise the budget.** Only from a repair proposal whose reason is `REMAINING_BUDGET_TOO_LOW`,
while `TEAM_PENDING` or `IN_PROGRESS`. New budget ≥ current + shortfall, ≤ 10,000,000,000 paisa;
`budget_paisa` changes, C (budget after fee, A10) is recomputed, `version` bumps (`If-Match`), audit
with old and new values, the repair is recomputed. Dependency: Phase 10 computes escrow from the
then-current budget.

**D128 · Repair uses current data, frozen per proposal.** Candidates are evaluated with current
reputation, eligibility (Algorithm 1 under the confirmed run's standards) and availability, read in
a SYSTEM session (D50). `repair_proposals` stores its own `candidate_snapshot`, `params`, `seed`
and `settings_version` (immutable once written, trigger, the D109 principle). One open proposal per
departed member: a recomputation supersedes the old one (`SUPERSEDED`). Statuses `COMPUTING`,
`READY`, `NO_CANDIDATES`, `CHOSEN`, `SUPERSEDED`, `CANCELLED`. The repair job's `jobs.requested_by`
is the project's client whoever triggered it, so the client's Team screen can follow it (D107
answers 404 to anyone else). Choosing a replacement moves its bid `NOT_SELECTED → SELECTED`: added to
the §8 bid transitions here. The developer, earlier told "not selected", gets "You were selected as
a replacement"; the bid detail shows the sequence and marks the old "why not selected" superseded.

**D129 · Which milestones a departure affects.** Before start: every milestone whose skills include
the departed member's slot skill. After start: the same, limited to milestones not yet done. If no
milestone lists that skill, the impact is budget-only, and the screen says so.

**D130 · Who sees a team.** `is_team_member()` (0015) counts only `INVITED`, `ACTIVE`, `COMPLETED`
members. A developer who declined, expired, left or was removed sees only their own `team_members`
row and invitation. Prices and days are sealed among members: developers never see other members'
`price_paisa` or `days_needed`, only the client and admins do — enforced by role-specific response
models (`TeamMemberForClient` vs `TeamMemberForMember`, the §14.5 pattern). RLS tests for both.

**D131 · Lead recommendation inputs (§1.6 rule 1), a pure function in `algorithms/`.** Values come
through `services/reputation_read.py` (stored snapshot, or the §9.1.3 newcomer values computed on
the fly), so newcomers rank on the same footing. `ACTIVE` members by X_m, then `completed_projects`,
then C, then the earlier `invitations.responded_at`, then `developer_id`. Members who declined the
lead role on this project (`team_members.lead_declined_at`) are skipped. The reason reads "Highest
teamwork capacity: 86; led 2 past teams" (completed teams where they were the active lead; the clause
is omitted at 0, i.e. everyone until Phase 11). Values shown 0–100 (§13.8).

**D132 · The lead role, once chosen.** The client can choose a lead once every slot has an `ACTIVE`
member; it takes effect immediately. If a non-lead member leaves before start, the lead stays and the
start waits for the repair. The chosen developer may decline the role before or after start; the
project then has no lead until the client confirms the next recommendation (an `IN_PROGRESS`
project may briefly have none; it can't start without one). Lead-change requests: one open per
member per project, at most 3 per member per project per week, reasons 20–500. Approving one makes
the current lead a normal member and shows the client the next recommendation (excluding the
outgoing lead; a named `ACTIVE` `suggested_member_id` is pre-selected); the client confirms.
Rejecting needs a reason the requester sees. Leave and removal reasons: 20–500. Caps with no §6.2
setting are named constants (`MAX_PENDING_INVITATIONS = 10`, `MAX_LEAD_CHANGE_REQUESTS_PER_WEEK =
3`), like `MAX_OPEN_BIDS`.

**D133 · `formation.repair` in tests.** The test stack has no worker or scheduler (D116), so
test-only routes run a queued repair now, run `lifecycle.expire` now, and set an invitation's
`expires_at`. They exist only when `DEVSYNC_ENV=test` (`assert_no_test_routes`).

**D134 · Endpoints §10.2 doesn't list** (contract in `docs/API.md` and OpenAPI): `POST
/projects/{id}/start`, `POST /projects/{id}/budget`, `GET /me/invitations`, `GET /me/teams`, `POST
/lead-change-requests/{id}/withdraw`, `POST /team-members/{id}/removal-requests`, `GET
/notifications/unread-count`, `GET /admin/removal-requests`, `POST
/admin/removal-requests/{id}/approve|reject`. §10.2's names are kept for the routes it lists. `GET
/projects/{id}/team` is role-shaped and carries everything the Team screen needs: members,
invitations, the lead recommendation and reason, lead-change requests (all for the client, own for a
member), removal requests (client only), the latest repair proposal's status (details from `GET
/projects/{id}/repair`, client only).

**D135 · Cancellation.** `TEAM_PENDING` stays free to cancel (§8): team `CANCELLED`, open
invitations closed, every reservation `RELEASED`, members and the client notified, audit.
`IN_PROGRESS` is not cancellable in Phase 8 (outside `CANCELLABLE`): §8's refund/freeze/dispute
rules need Phases 10 and 12; the 409 says so and a test pins it.

**D136 · Account changes during a team.** Admin suspension and self-deletion are not built yet
(admin users and data export/deletion are Phase 12, `docs/BACKLOG.md`); today only sign-in checks
the `SUSPENDED`/`DELETED` statuses. A suspended developer can't sign in, so their invitations
expire and repair follows. The rule for Phase 12's deletion, recorded now and built then: refuse
deletion while `ACTIVE` in an `IN_PROGRESS` project; a pending invitation is treated as declined
(repair follows); an `ACTIVE` member of a `TEAM_PENDING` team is treated as having left.

**D137 · One bid per developer per project on a reopened slot.** Decision 9 assumes a
`UNIQUE(project, developer)`, but `one_standing_bid_per_developer` covers only `ACTIVE` and
`INELIGIBLE` bids, so a developer whose bid is `NOT_SELECTED`, `DECLINED` or `EXPIRED` could bid
again. The bid service refuses a reopened-slot bid from anyone with a non-`WITHDRAWN` bid on the
project (a withdrawn bid may still be replaced, D49). No schema change.

**D138 · Repair impact arithmetic (§9.9).** "The candidate's days applied to the departed member's
unfinished milestones": each affected milestone's (D129) duration is scaled by candidate days ÷
departed member's days, rounded up, at least 1. Before start CPM is recomputed (`cpm.compute_cpm`);
after start the §9.10 forecast (`forecast.forecast`). Delay = new finish − the baseline duration;
budget delta = the team's price with the candidate − C (A10). Worked example in `docs/ALGORITHMS.md`
and a hand-computed test.

**D139 · The stage-2 golden file lives with the seed data.** `make demo-up STAGE=2` failed in the
production-style image (`FileNotFoundError: /app/tests/fixtures/stage2_reputation_golden.json`):
that image ships `app/`, `alembic/` and `scripts/` but not `tests/`. Broken since Phase 6, unseen
because the gate seeds in the tests container. The file moved to
`backend/scripts/seed_data/stage2_reputation_golden.json`, next to `stage2_personas.json`; content
unchanged.

**D140 · The team view reads in a stable order: role, then name (Phase 8 gate, step 15).** The
new `client-team-repair` and `workspace-team` baselines failed on the gate laptop: same content,
rows in another order. Confirm creates every member in one transaction, so `created_at` ties and
`_members` fell back to the random member id; open slots were listed by random slot id, so the
"Start the project" blockers shuffled too. The test setup accepts invitations in the listed order,
and the lead recommendation breaks equal scores by the earlier acceptance (D131), so even the
recommended lead changed between runs. `get_team` now sorts members by slot label, then developer
name (case-folded), then id, and the blockers by slot label (the Phase 7 formation cards use the
same order). `_members` keeps creation order for the locking paths. Test:
`test_the_team_reads_in_a_stable_order_role_then_name`; the 12 baselines were re-created and pass
twice in a row on fresh data.

## Phase 9 (workspace and monitoring; Sara with Claude Code)

Decisions D141–D159 were made by Sara Binte Shafayet (tester, owner of Phases 9–11) with Taeen
(team leader) before the plan (`phase-09-start-prompt.md` Step 5, decisions 1–19, in that order).
D160 onward are open points Claude Code resolved while studying, by Sara's instruction for this
phase ("decide, record, report"; it overrides CLAUDE.md's "ask, don't guess" for Phase 9 only).

**D141 · Phase 9's scope edges.** Built now: workspace tabs Overview (29), Tasks (30), Timeline
(31), Check-ins (34), Files (35), Discussion (36), Evidence (38, the activity part), Risks (39), and
the existing Team tab (33) gains "contribution so far"; developer My projects (13); the progress
parts of both dashboards (9, 20); baseline vs forecast on the plan page (22); the notification
stream (18) and preferences (19). A **read-only Milestones tab** is built now (§17 Phase 9's E2E
opens "Milestones", while screen 32 belongs to Phase 10): status, share, planned and forecast
dates, progress from tasks, revision count; Phase 10 adds submission, review, escrow and the
auto-approval countdown to the same tab. Later: Payments (37) "arrives in Phase 10"; Reviews and
Post-mortem Phase 11; Disputes tab Phase 12; Evidence's GitHub part Phase 13 (the tab says so);
the admin's read-only project view Phase 12 (screen 45). Task evidence is Phase 9 (§17 lists
"evidence attachments"), so `docs/BACKLOG.md` FR-DEL-1 moves from Phase 10. Plan change requests
(FR-PROJ-5, `/plan-changes`) are not in §17 Phase 9: deferred to after Demo 2 (backlog row says so
with this decision); FR-PROJ-6 (baseline vs forecast) is built. Phase 13's `github_stats` table,
`POST /projects/{id}/github/sync` and the sync button are not created now. Phase 9's DAST is the
ZAP **baseline**; the OpenAPI-driven API scan (§16.1) comes with full DAST in Phases 14–15.

**D142 · Who may see and change the workspace.** Migration 0016 adds the §14.15 helpers
`is_project_member(project)` (an `ACTIVE` member; `COMPLETED` also counts for reading, so Phase 11
can show finished projects) and `is_participant(project)` (the project's client or a member),
`STABLE`, `search_path` pinned. Read: participants; members who are `INVITED`, `DECLINED`,
`EXPIRED`, `LEFT` or `REMOVED` get 404, like D130. Write: `ACTIVE` members within §2.2; the client
may comment, post in discussion and upload files and nothing else — task create, assign, move,
evidence and check-ins are 403 for the client, and the UI shows no drag handles or task actions
(§1.6). §17 Phase 9 says the client's tabs are read-only "except comments/discussion", while §2.2
also lets the client "Upload project files (own project)": the permission matrix is the more
specific rule, so the client may upload. Writes need the project `IN_PROGRESS` (409
`INVALID_STATE` otherwise); a `TEAM_PENDING` project shows only the Team tab. `GET
/projects/{id}/plan` (client or admin today, `_load_for_read`) is readable by members too (§10.2
"Client, members, admin"; the Timeline needs it); the client-only paths keep their own loader.
Admins read the dashboard, risks, activity and plan through the API (§2.2 "read-only"); comments,
discussion and files for admins come with Phase 12's dispute context, so those routes are 403 for
admins until then. Admins never use `/w/...` (D120).

**D143 · Tasks.** The lead creates and assigns tasks in any unfinished milestone (`PLANNED`,
`FUNDED`, `ACTIVE`, `CHANGES_REQUESTED`); a task leaves TODO only while its milestone is `ACTIVE`
or `CHANGES_REQUESTED`. The assignee is an `ACTIVE` member of the project or nobody; only the lead
moves an unassigned task. Moves follow §8's chain one step at a time (TODO ↔ IN_PROGRESS ↔ REVIEW ↔
DONE); the board shows a refused drop target with the reason. DONE only if every dependency is
DONE (409 naming them); a task can't leave DONE while a task that depends on it is DONE (409
naming them); leaving DONE records `task.reopened`. `progress_pct` derives from the status weight
(0, 50, 85, 100; §9.10), never typed in. Dependencies: same milestone, acyclic (409 with the cycle
in order), ≤ 20 per task. Delete: the lead, only when not DONE; its dependency rows go with it; the
deletion is recorded. A member who leaves or is removed has their unfinished tasks unassigned and
the lead is notified. Tasks carry `version` (`If-Match`); a stale move is 409 and the board rolls
back. `PATCH /tasks/{id}` is the lead's (title, description, assignee, deadline, estimate,
difficulty, milestone); a task changes milestone only to another unfinished milestone, only while
TODO and only with no dependencies either way (dependencies never cross milestones), else 409
naming which to remove. The assignee moves the task and adds evidence and comments. Bounds: title
1–160; description ≤ 5000; estimate > 0 and ≤ 999.9 h, one decimal (`Decimal`, `numeric(5,1)`);
difficulty `EASY|MEDIUM|HARD`; deadline optional, not before the project's start date; named caps
(D63): 1000 tasks per project, 20 dependencies and 20 evidence items per task. `last_activity_at`
is updated by every move, evidence and comment (STALLED_TASK reads it). Task is a §8 state machine,
so every status move, creation, reassignment and deletion writes an audit entry (`write_audit`)
besides the activity event; reordering within a column is not a transition. `task.done` and
`task.moved` record the task's milestone, its assignee at that moment and its estimate (§9.13
credits completed hours to whoever finished them; §9.1.1's t comes from the member's milestones).

**D144 · Card order: fractional positions.** `position` is a text key generated by the server
from the neighbours the client names (`after_id` / `before_id` in the same column); every list
orders by `(position, id)`, so it never ties (the D140 lesson). The key generator is a small pure
module with property tests (between any two keys there is another; keys stay short under repeated
inserts); no new dependency. Moves into a column take a per-milestone advisory lock
(`app/db/locks.py`) so two simultaneous drops between the same neighbours can't produce the same
key; if the neighbours' keys are equal or a key grows past a set length, the server re-keys that
column inside the same lock. Neighbours must be in the target column and milestone, or the move is
422.

**D145 · Check-ins.** A check-in belongs to the week (Monday–Sunday, Asia/Dhaka) it is posted
in: one per member per week (`UNIQUE(member, week_start)`), immutable once posted (reputation
evidence; corrections go in a comment). Fields: `done` and `next` required, 1–2000 characters;
`blockers` optional ≤ 2000; `confidence` integer 1–5; `week_start` and `on_time` set by the
server. On time = posted by Tuesday 23:59 Asia/Dhaka of that week (the Monday 10:00 reminder gives
a day and a half). Expected weeks run from the first Monday on or after the member became `ACTIVE`
in an `IN_PROGRESS` project until they leave or the project leaves `IN_PROGRESS`.
`checkin.reminders` (Monday 10:00, §11) reminds every member who hasn't posted this week (in-app +
email, §12) and records `checkin.missed` for every finished expected week with neither a check-in
nor a `checkin.missed` yet, so a run skipped while the scheduler was down is caught up; idempotent
per member-week. A check-in with non-empty `blockers` notifies the lead (`blocker.reported`);
anyone in the project may reply (a `CHECKIN` comment, D146), the client too; the first reply by
**another member** records `blocker.answered` with who answered (§9.1.5 counts teammates helping,
so replies from the client or the author don't count).

**D146 · Comments and discussion.** Comment targets are `TASK`, `MILESTONE` and `CHECKIN` (an
addition to §7.5's enum, for blocker replies). A comment may name a `reply_to` on the same target;
when the replied-to comment's author had mentioned the replier, the reply records
`comment.replied` with the response time in seconds (§9.1.4 reply score). Mentions: the client
sends user ids explicitly (picked from a member list); the server keeps only participants of that
project and drops anyone else silently (§17 "mention of non-member ignored"); at most 10 per
comment or post. Bodies are plain text ≤ 4000, rendered as text (the injection corpus comes back
inert); §13.7's linkifier turns only `https://` URLs into links with `rel="noopener noreferrer
nofollow"` (`javascript:`, `data:`, `http:` never become links; unit-tested). Authors may edit for
15 minutes ("edited" label; previous versions in `comment_revisions` / post revisions) and
soft-delete their own (`deleted_at`, shown as "Comment deleted"). Discussion: threads per project
(title 3–120), posts ≤ 4000 with optional `reply_to`, the same mention and edit rules, polled every
15 s while the tab is visible. A post records `comment.posted` (and `comment.replied` under the
reply rule) with `entity_type` `DISCUSSION_POST`, so §9.1.4 sees both places people talk.
Participants never see a deleted comment's or post's earlier text or revisions; rows are kept for
Phase 12's dispute evidence (admin only). Comments and posts share one 60/hour bucket per user
(§14.8).

**D147 · Project files.** `files` gains `project_id NULL` and the kind `PROJECT_FILE` (CHECK:
project files have a project, others don't). Allowed types are exactly §14.9's (images
re-encoded, PDF ≤ 10 MB, plain text/markdown ≤ 1 MB; ZIP and everything else refused by
signature), through the existing pipeline. Participants upload; the uploader or the lead deletes
(soft). `file_access()` and the `files` RLS policies are extended so project participants can read
project files and nobody else can; downloads keep the signed-URL path (5 min, `attachment`,
`nosniff`, `sandbox`). Limits: 20 uploads/hour (`ratelimit.upload`, existing) and 500 MB/day per
user; the byte budget gets a new settings key (e.g. `ratelimit.upload_bytes_per_day`) in
`alembic/seed/platform_settings_v6.json`, inserted as a new settings version by 0016 exactly as
0011 added v5; every settings test that checks the seed files against the schema defaults passes
with v6. `files.project_id` joins the columns `files_identity_immutable()` protects. Deleted
project files are hidden and never served, but their bytes are kept (Phase 12 evidence), so the
24-hour orphan cleanup must not purge them. Evidence of kind `FILE` must reference a project file
of the same project. Screen 35's "linked task/milestone" comes from that evidence; no link columns
are added to `files` (Phase 10's submissions link milestones through `evidence_ids`).

**D148 · Task evidence.** Kinds `FILE`, `LINK`, `PR`, `SCREENSHOT`. URLs `https://` only, ≤ 2048
characters, **never fetched** (no previews, no unfurling); a `PR` must look like
`https://github.com/<owner>/<repo>/pull/<n>` (format check only; Phase 13 verifies). Note ≤ 500.
Added by the task's assignee or the lead (§2.2), recorded as `task.evidence_added`.

**D149 · Activity events (§9.1.6).** One Pydantic schema per event type in one module, covering
all 22 catalogue types (Phases 10–13 emit the later ones); every write is validated and the Phase 9
tests validate every schema. The table is append-only (`reject_mutation()` trigger, like the audit
log; UPDATE and DELETE fail at the DB level; tested). Events are written in the same transaction as
the change they record, through a `SECURITY DEFINER` function (`record_activity()`) that checks the
actor is the caller (`app_uid()`), the caller is a participant of the project and the type is in
the catalogue; direct INSERT stays SYSTEM-only (§14.15); the definer pins `search_path` and has its
own RLS tests. Paths that already run as SYSTEM (team services through `_system()`, jobs such as
`checkin.missed`, admin decisions such as removal approval) insert directly in their own
transaction — the definer would rightly refuse an admin, who isn't a participant. Event `data`
never holds money or another member's private data (no prices, days, or reasons for leaving):
every participant reads the feed and D130 keeps prices sealed among members; the schemas enforce
it and a test scans the feed as a member. Phase 8 paths start recording too: `member.left` (leave
and removal) and `member.replaced` (a replacement accepts). Every input §9.1.4–9.1.5 needs is
recoverable from events (on-time ratio, reply times, DONE-not-reopened, work start, blockers
answered); the plan says which event carries which input.

**D150 · Inactivity.** `member_inactive_days()` (D121) gets its real body: whole days since the
member's last `checkin.posted`, task event, comment or discussion post in that project; with none,
since they became `ACTIVE`. `INACTIVE_MEMBER` uses the same function. Removal for inactivity now
works at ≥ `alerts.repair_days`: D121's "no signal" 409 is replaced by the real check, and the
tests and `docs/BACKLOG.md` P8-7 are updated.

**D151 · The risk engine and monitoring.** A pure engine in `algorithms/risks.py` (§4): every
§9.11 rule, team health, overall risk, schedule progress, budget usage; one function per rule,
every threshold from settings; the project day is calendar days since `start_date` in
Asia/Dhaka. Saving settings rejects `alerts.inactive_days ≥ alerts.repair_days`. CAPACITY compares
a member's open task hours with their committed hours for this project (the reservation's
`hours_per_week`) × weeks until those tasks' deadlines (≥ 1 week; a task without a deadline uses
its milestone's forecast finish). SKILL_DEPENDENCY's "skill held by exactly one active member"
means the member's slot skill on this team. Severities: STALLED_TASK LOW at ≥
`alerts.stalled_days`, MEDIUM at ≥ 2 × it; INACTIVE_MEMBER MEDIUM at ≥ `alerts.inactive_days`,
CRITICAL at ≥ `alerts.repair_days`; for SKILL_DEPENDENCY "inactive ≥ 5 days" means ≥
`alerts.stalled_days` and "overloaded" means an open CAPACITY risk on that member.
CRITICAL_PATH_DELAY and SLACK_EATEN look at started (`ACTIVE`) milestones only; not-started
milestones pushed by a late predecessor aren't flagged again, the ripple shows once in
DEADLINE_IMPACT (otherwise the seeded Inventory project would show three CRITICAL risks and
"Critical" health, where §13.9 shows one CRITICAL and "At risk"). Milestone → forecast state:
`APPROVED`, `AUTO_APPROVED`, `PAID` → DONE; `ACTIVE`, `SUBMITTED`, `CHANGES_REQUESTED`, `DISPUTED`
→ ACTIVE; `PLANNED`, `FUNDED` → NOT_STARTED; p from tasks (§9.10 weights; no tasks → 0). BUDGET
and AUTO_APPROVAL_SOON are written and unit-tested now but fed zeros until Phase 10 (they can't
fire; the budget donut honestly shows released 0, committed 0). One computation,
`monitoring.evaluate(project, now)`: risks upserted by (project, type, entity), OPEN ones unique;
a severity change updates the row; a risk resolves when its rule stops firing; today's
`forecast_snapshots` row is upserted with every milestone's planned and forecast start and finish,
the project finish and impact, and which milestones caused the delay (Phase 11's post-mortem reads
the causes). A risk that opens as or is raised to CRITICAL notifies the client and the lead once
(in-app + email, §12, subject to preferences); re-evaluations don't repeat it. Triggers: the
scheduler every 15 min per `IN_PROGRESS` project; task and milestone events debounced 30 s per
project with a Redis key, designed so the last event of a burst is never lost (e.g. a dirty flag
re-checked at the end of the job; tested). `GET /projects/{id}/dashboard` reads the latest
evaluation plus live task counts and shows when it was evaluated; it is cached 30 s in Redis per
project and per response shape (client and member never share an entry); the triggering events
invalidate it; the cache goes through a new `core/cache.py` (§4, §15.1: cache-aside, versioned
keys, invalidation after commit, single-flight lock) with its own tests; p99 < 2 s. Dashboard and
risks are role-shaped: the budget part (released, committed, remaining) and the BUDGET and
AUTO_APPROVAL_SOON risks are for the client and admins only; members get progress, schedule,
forecast, health and the other risks; separate response models (`…ForClient` / `…ForMember`, the
D130 pattern) and a test scanning a member's responses for budget fields. INACTIVE_MEMBER at
CRITICAL suggests "Request removal / find a replacement" to the client — a suggestion only (§9.9)
linking to the Phase 8 removal request; it never starts a repair by itself.

**D152 · Forecast on the plan and the Timeline.** `GET /projects/{id}/plan` adds the forecast
when the project is `IN_PROGRESS`: per-milestone forecast start and finish, the forecast finish,
the impact in days and the critical paths, taken from the same latest evaluation so Overview,
Timeline and plan page never disagree. Screen 22 gets the baseline/forecast toggle; screen 31
shows baseline vs forecast with the critical path and a today line. The read-only Milestones tab
(D141) reads this response too: for an `IN_PROGRESS` project each node also carries its status,
task progress (0–100), revision count and actual dates, so no extra endpoint is needed.

**D153 · Notifications: stream and preferences.** `GET /notifications/stream` exactly as
D107/§10.3: session cookie, the Origin/`Sec-Fetch-Site` rule, the same `sse:concurrent:{user}`
counter (job streams and the notification stream together ≤ 3), heartbeat 20 s, close after 30
min, `Last-Event-ID` resume, no DB connection held while open. Events carry only the notification
id, type and the user's own title, through Redis pub/sub (§15.2; the demo stack runs two API
replicas, so no in-process state), published only after the notification's transaction commits.
Because pub/sub drops what nobody heard, on connect and on resume the stream first sends the
user's notifications newer than `Last-Event-ID` with one short query, releases the connection, then
follows the channel. Nginx gets its location (like `jobs/{id}/events`) and an edge test. The bell
and page update live; the 60 s refresh stays as the fallback. Preferences: the
`notification_preferences` table, `GET/PUT /notification-preferences` and a Settings section
(screen 19) linked from Notifications, covering every §12 row (including those Phases 5–8 already
send) except account and security emails (verification, password reset, new-device sign-in),
which can't be turned off. Enforced in one place — `notify`/`notify_users` and the email enqueue,
keyed by type — with a test that an existing Phase 8 notification respects a turned-off
preference. One catalogue (an enum) of notification types; every existing `notify(..., kind)`
string and email template is mapped to a §12 row in the plan, and `notify` refuses an unknown type
(a test greps every caller). Defaults follow §12's columns; mentions are in-app on and email off by
default (§12 has no mention email, §17 says "email outbox for … mentions": the email exists but is
opt-in); CRITICAL risks and check-in reminders are in-app and email on. Preferences may move to
Demo 3 only if the Demo 2 walkthrough itself is at risk (§17.0); then the stream stays, the move is
recorded and reported.

**D154 · The Inventory dashboard seed (§18.2 item 2).** Stage 2 gains "Inventory dashboard"
`IN_PROGRESS` on project day N (default 12; `make seed-demo STAGE=2 DAY=N`) with §18.2's numbers:
Requirements done 0→3; UI design done 3→8 with `revision_count = 1`; Inventory API active from
day 4 at p = 0.7; Dashboard frontend active from day 8 at p = 0.4; Integration and Testing not
started; planned 23, forecast 25 (+2); one member inactive 8 days. The team goes through the real
services (publish, bids, a formation run with `formation_runner`, confirm, accept, lead, start)
with the clock frozen at past days so the start date is today − N. The start (D118) activates only
Requirements; every later milestone change is done by one commented SYSTEM seed helper (approval
and activation after a predecessor are Phase 10's services): Requirements `APPROVED` finished day
3; UI design `ACTIVE` from day 3 then `APPROVED` finished day 8, `revision_count = 1`; Inventory
API `ACTIVE`, `actual_start` day 4; Dashboard frontend `ACTIVE`, `actual_start` day 8. No money
rows (ledger history and the disputed split on UI design come with Phases 10 and 12). The history
is fixed in project days and `DAY` only moves "today": every task move, check-in and comment has a
project day ≤ 12 and the seed writes only those ≤ `DAY` (`DAY=12` is §18.2 exactly; `DAY=14`
shows the inactive member at 10 days → CRITICAL and the forecast slipping; `DAY=10` is quieter;
the gate asserts `DAY=12` only). Tasks, moves, check-ins and comments go through the Phase 9
services under a `FrozenClock` per simulated day; append-only rows are never rewritten. Task
estimates and statuses give exactly p = 0.7 and 0.4. Only the documented risks: exactly one
CRITICAL_PATH_DELAY (Dashboard frontend, forecast finish 18 vs 16), SLACK_EATEN (Inventory API),
DEADLINE_IMPACT MEDIUM (2 ≤ 10 % of 23), INACTIVE_MEMBER MEDIUM (8 days); health "At risk",
overall CRITICAL. The inactive member is chosen so SKILL_DEPENDENCY and STALLED_TASK don't fire
and estimates fit everyone's hours so CAPACITY doesn't; the seed asserts its end state. If §18.2's
numbers can't produce exactly this set, the gate- and demo-visible result is kept (forecast 25, +2,
one CRITICAL on Dashboard frontend, "At risk") and only details §18.2 doesn't fix are adjusted,
recorded and asserted. Must not change: the ordering project's eligible bids and D116 team, the
golden reputations, the Clinic repair, the homepage figures; Inventory reservations must not
overlap the ordering project's period; `make demo-reset STAGE=2` stays under 30 s (measured).

**D155 · Test-only routes (D133 pattern, `DEVSYNC_ENV=test` only, `assert_no_test_routes`).**
Run `monitoring.evaluate` for a project now with an optional `as_of` date (the engine's `now`;
how E2E and API tests move time forward without rewriting append-only rows), and run
`checkin.reminders` now with an optional `as_of`. No route changes stored timestamps.

**D156 · Endpoints §10.2 doesn't list** (contract in the plan, `docs/API.md` and OpenAPI; §10.2's
names are kept for the routes it lists): `GET /projects/{id}/tasks?milestone_id=&assignee_id=&mine=&status=&cursor=&limit=`
(the board's "All milestones", "Only mine" and each column's "Show more" after 50 cards, D158);
`GET /tasks/{id}` (the drawer); the discussion post edit and delete (exact paths fixed in the
plan); `GET /me/projects` (developer My projects, active and completed); `GET
/projects/{id}/evidence` (the Evidence tab's per-member activity summary); the two test-only
routes of D155. The final list is recorded here when the plan is approved.

**D157 · The DAST step (gate step 17) and `make zap`.** Implemented in Phase 9 and must pass from
now on. Image: ZAP, pinned to an exact version tag and digest, at least 14 days old (recorded here
when chosen). The baseline (passive) scan runs against the running test stack through Nginx over
HTTPS with an authenticated context (a seeded test user's session from the test router, injected
as a header), excluding sign-out and every state-changing URL from the spider, with start URLs for
the main signed-in pages and the workspace. The report goes to `runs/zap/`; the gate note gives
the alert counts. Any High or Medium fails; a rules file may ignore an alert only with a DECISIONS
entry naming it and showing why it is a false positive; never relax a header or security default.
Findings on pages from Phases 1–8 are fixed at their cause (a trial run on day one). ZAP accepts
the test stack's self-signed certificate for this target only; TLS is never turned off.
`--offline` records a skip, like step 7; Taeen pre-pulls the image (Known issues line).

**D158 · Phones and long lists (§13.14).** Kanban on phones: one column per screen with
horizontal snap scrolling and column tabs, long-press drag (300 ms) with edge auto-scroll, a "Move
to…" menu on every card, "New task" as a floating action button for the lead. Timeline on phones
defaults to the CPM list (cards with dates, slack, critical badge) with "Show timeline" for the
scrollable Gantt (sticky name column, zoom buttons), built once in the shared components and used
on the plan page too. Comments and discussion on phones open as a full-screen thread with the input
fixed above the keyboard. Lists over 50 items are virtualized (activity feed, notifications,
discussion posts, files, check-ins feed); Kanban columns instead show 50 cards then "Show more"
(cursor). The one new frontend dependency is `@tanstack/react-virtual` (TanStack family, no
dependencies, positions rows through the CSSOM — no injected `<style>`, D23), pinned to an exact
version ≥ 14 days old, installed with `npx npm@10 install` (D15), version and reason recorded here,
proven by `csp.spec.ts` on a long list and the route-chunk budget. If it breaks CSP or the budget:
no hand-written virtualizer — cursor pages of 50 with "Show more", at most 200 rows mounted, the
dependency removed, and the change recorded.

**D159 · Order of work (Demo 2 first).** (1) migration and RLS; (2) tasks, Kanban and evidence;
(3) check-ins; (4) comments with mentions; (5) activity events; (6) monitoring (engine, job,
dashboard, risks, forecast) and the Overview, Timeline, Milestones and Risks tabs; (7) the
Inventory seed and `phase9_checks`; (8) files; (9) discussion; (10) the notification stream and
preferences; (11) Evidence tab, My projects, the dashboards' progress parts; (12) the DAST step.
The gate still needs everything; if behind, keep this order, report items at risk, never cut tests
or security. The only scope §17.0 lets move to Demo 3 is notification preferences (D153).

**D160 · The workspace tab bar follows §13.4 (all eleven tabs).** The Phase 8 shell lists nine
tabs, matching the §13.9 wireframe (no Discussion, no Evidence), while §13.4 lists Overview ·
Tasks · Timeline · Milestones · Team · Check-ins · Files · Discussion · Payments · Evidence · Risks,
and Phase 9 builds Discussion (36) and Evidence (38) under D141. §13.4 is the layout rule (the more
specific section for navigation); §13.9's wireframes say they fix structure but are illustrative in
detail. So the bar has §13.4's eleven tabs in §13.4's order; Payments stays "arrives in Phase 10"
(D141). *Rejected:* keeping nine tabs (Discussion and Evidence would be unreachable); appending the
two tabs at the end (breaks §13.4's order for no reason). The `workspace.test.tsx` placeholder
count and the `workspace-team` baselines change accordingly (reviewed by eye).

**D161 · The forecast's remaining time is computed exactly, not in binary floating point.** While
checking §18.2 against `algorithms/forecast.py` (Phase 4, pure, called by no service yet), the
Dashboard frontend (p = 0.4, elapsed 4 days) gives `remaining = max(8·0.6, 4·0.6/0.4)`; in float64
the second term is `5.999999999999999`, which `ceil` turns into 6 (forecast finish 18, as §18.2
says) only by luck — other progress values land a hair above an integer and `ceil` adds a whole
day (e.g. forecast 19, impact +3), so a monitored project could show a delay that doesn't exist.
§9.10's rule (ours, not [PCS]) is unchanged: `forecast finish = today + ceil(max(dur·(1−p),
e·(1−p)/p))`; only its arithmetic becomes exact: progress comes from `numeric(5,1)` estimates and
fixed weights, so it is a rational number, and the service passes it as a `Fraction` (from
`Decimal`) that the pure function uses for both terms before `ceil`. Unit tests pin the boundary
(remaining exactly 6 → 6, never 7) and a property test checks the exact and the old result agree
whenever the float error can't cross an integer. *Rejected:* rounding the float to n decimals
before `ceil` (an arbitrary tolerance that would also round genuine fractions); leaving it and
relying on the seed's assertion (the seed would pass while real projects could show a phantom
day). This changes `forecast.py`'s input type for `progress` (float → `Fraction | float`, floats
still accepted for existing tests) and adds tests; `milestone_progress` gains an exact variant.

**D162 · One notification catalogue; preferences per §12 row.** `app/core/notification_types.py`
defines `NotificationType` (StrEnum): every kind Phases 5–8 send plus Phase 9's (TASK_ASSIGNED,
TASKS_UNASSIGNED, MENTIONED, BLOCKER_REPORTED, CHECKIN_REMINDER, RISK_CRITICAL). Each type belongs
to exactly one `Category`, which is a §12 row (`bids_received`, `bidding_outcome`, `formation`,
`selected`, `bid_updates`, `invitation_responses`, `team`, `task_assigned`, `mentions`,
`blockers`, `checkin_reminder`, `critical_risk`, `verification`; the mapping table is in
`docs/plans/phase-09.md`). `notification_preferences.type` stores the category key, so one switch
in Settings covers one §12 row. Defaults follow §12's columns; email can only be switched on where
§12 has an email, except mentions (email exists, off by default, D153). `notify()` refuses
anything that isn't a `NotificationType`; a test checks every caller. *Rejected:* a preference per
type (about 30 switches nobody understands); keeping free strings (nothing stops a typo or an
unmapped kind).

**D163 · Preferences are enforced in the two writers.** `notify` becomes `async` and skips the
in-app row when the recipient switched its category off. `outbox.enqueue` gains `user_id` and
`notification_type`; the six account templates (`verify_email`, `reset_password`,
`account_exists`, `account_locked`, `new_device`, `password_changed`) form `ACCOUNT_TEMPLATES`,
are always sent and take no type; every other template must name a type and is skipped when the
category's email is off. A test lists every template and asserts it is an account template or
mapped. *Rejected:* a database trigger that silently drops rows (invisible in review, can't cover
email).

**D164 · Live notifications are published only after commit.** `notify` appends
`(user_id, id, type, title)` to `session.info["notif_pending"]`; a SQLAlchemy `after_commit`
listener publishes them to Redis channel `notif:{user_id}` and `after_rollback` discards them. A
rolled-back change never reaches a browser and no caller has to remember to publish. *Rejected:*
Postgres `LISTEN/NOTIFY` (§15.2 names Redis pub/sub, and it holds a database connection per
listener); publishing inside the service before commit (leaks rolled-back events).

**D165 · Debounced evaluation that never loses the last event.** After commit, task and milestone
changes do `ZADD NX mon:dirty <now> <project_id>`. A scheduler job `monitoring.flush` every 30 s
enqueues `monitoring.evaluate` for each project whose score is ≥ 30 s old and removes exactly that
member with that score (a Lua compare-and-remove), so an event arriving during the evaluation
re-adds the project and the next flush evaluates again. Worst case ≈ 60 s after the last event; the
15-minute sweep stays as the backstop. *Rejected:* `enqueue_in` (no RQ scheduler runs); sleeping
30 s inside a worker (ties up a worker per project).

**D166 · Workspace rows carry `project_id`.** `tasks`, `task_dependencies`, `task_evidence`,
`comments`, `checkins`, `discussion_threads` and `discussion_posts` store `project_id NOT NULL`;
a guard trigger checks it matches the parent (milestone, task, target, thread or team member) and
keeps it immutable. RLS policies are then one helper call per row (`is_participant(project_id)`)
and the §7.9 queries stay index-only. *Rejected:* joins inside every policy (slower and easy to
get subtly wrong).

**D167 · `activity_events.subject_id`.** A nullable column for the member an event is about when
that differs from the actor or there is no actor (`checkin.missed` and `member.left` written by
SYSTEM). The Evidence tab and Phase 11 aggregate on it; `data` holds no user ids except mentions
and reply targets. *Rejected:* the subject inside `data` (can't be indexed or constrained).

**D168 · Evidence kinds and immutability.** `FILE` references any live project file of the same
project; `SCREENSHOT` references an image project file; `LINK` and `PR` carry an `https://` URL
(D148). Evidence rows are immutable (no edit or delete; reputation evidence, like check-ins), and
the 20-per-task cap counts them. *Rejected:* a URL for screenshots (would mean trusting or fetching
remote images); deletable evidence (a member could erase evidence after a dispute starts).

**D169 · Comment and post revisions are captured by a trigger and readable only by admins.** A
`BEFORE UPDATE` trigger on `comments` and `discussion_posts` (definer, pinned `search_path`) copies
the old body into the revisions table. Participants see only the "edited" label, which keeps
earlier and deleted text private (D146) without per-row rules; the rows stay for Phase 12's
disputes. *Rejected:* showing edit history (not in §13.5, and it leaks text the author replaced).

**D170 · `make seed-demo DAY=N` without `STAGE` means stage 2.** §17 writes the command without a
stage, and only stage 2 has the Inventory project. `DAY` with `STAGE=1` is refused; `DAY` must be
3–20 so the fixed history fits. *Rejected:* requiring `STAGE=2` (breaks §17's literal command);
silently ignoring `DAY` on stage 1 (hides a mistake).

**D171 · The two new Phase 9 dependencies, pinned** (completes D157 and D158).
`@tanstack/react-virtual` **3.14.26** (published 2026-11-03, 24 days before pinning); its only
dependency is `@tanstack/virtual-core` (same family, no dependencies of its own), recorded here
because D158 said "no dependencies". ZAP: `zaproxy/zap-stable:2.17.0@sha256:9624669db72f54d86c4b46a7064518bd9bf79d8c61a4c31befa9923489f328af`
(published 2026-11-03). *Rejected:* newer react-virtual 3.14.27/28 (5 days old, under the 14-day
rule); ZAP's `weekly` image (not a fixed release).

**D172 · Task writes require `If-Match`.** `PATCH /tasks/{id}`, `POST /tasks/{id}/move` and
`DELETE /tasks/{id}` refuse a missing `If-Match` with 422 (`fields.If-Match`), unlike bids where
it is optional: a board drag without a version could silently overwrite a teammate's concurrent
drop, and §13.7's rollback relies on the 409. *Rejected:* optional as for bids (lost updates on a
shared board).

**D173 · Evidence keeps its task, and project files follow the project, not the uploader.** Two
consequences of append-only evidence (D148, D168) and participant-only files (D142, D147), found
while writing migration 0016:
- A task that has evidence can't be deleted (409 `INVALID_STATE`, "This task has evidence
  attached, so it stays on the board"); `task_evidence.task_id` has no cascade, so the database
  refuses it too. D143 lets the lead delete any task that isn't DONE; evidence already attached is
  reputation evidence and can't vanish with it. *Rejected:* cascading the evidence away (breaks
  append-only); soft-deleting tasks (a hidden-row rule on every board query for a rare case).
- `file_access()` admits a project file to the project's participants and SYSTEM only — not its
  uploader after they leave the project, and not admins until Phase 12's disputes (D142 "files
  for admins come with Phase 12"). *Rejected:* keeping 0004's owner and admin access for project
  files (a former member could keep downloading the team's files; admins would get files before
  the dispute context exists).
- Smaller points fixed in the same pass: card positions sort with `COLLATE "C"` (byte order, so
  base-62 keys compare as numbers in any database locale); keys are appended with "the next digit
  up" rather than a midpoint, so 1,000 appends stay about 33 characters (a midpoint toward the
  end grows a digit every ~5 appends); `GET /projects/{id}/plan` moves to the `workspace.read`
  account gate so members pass it and the service decides (client, admin, or a participant).

**D174 · The Inventory dashboard seed's free details** (the parts §18.2 leaves open, D154).
- **Team:** Arif (React, the lead), Farhan (FastAPI), Nusrat (UI/UX) and Imran (Testing), one bid
  per place, so the formation run's team is forced. Each commits **10 hours a week** and has 30 or
  more on their profile. The ordering project starts in 3 days and overlaps this one, so its
  20-hour bids stay feasible: its 10 eligible bids and the D116 team can't move.
- **The inactive member is Nusrat:** UI design is done, so no unfinished critical milestone needs
  her skill (no SKILL_DEPENDENCY), and she has no task in progress (no STALLED_TASK). Her last
  activity is day 3 at about 22:30 Dhaka, so on day 12 she has been inactive 8 whole days at any
  hour of the day.
- **Exact progress:**
  - Inventory API: ten 2-hour tasks for Farhan, 7 done, so p = 0.7.
  - Dashboard frontend: ten 1.5-hour tasks for Arif, 4 done, so p = 0.4.
  - No task is left in progress.
  - Open hours (6 and 9) fit inside 10 hours a week, so CAPACITY doesn't fire.
- **Milestone skills:** Integration needs React and FastAPI; Testing needs Testing. Each is held by
  one active, recently active member, so SKILL_DEPENDENCY doesn't fire.
- **Rows not written through a service:** only the milestone transitions that Phase 10 will own
  (approvals and activating a successor), set by one commented SYSTEM helper.
- **History:** the bidding, the run, confirm, accept and the lead choice happen on day −1, and the
  start on day 0. A member never checks in twice in one week; Imran's day-9 blocker is answered
  by Farhan on day 10 (`blocker.answered`).
- **Result:** at day 12 the engine gives exactly forecast 25 (+2) and the documented four risks;
  the seed asserts it.

*Rejected:* using developers with fewer hours (Rafi, Zahid), because the overlap would make
their ordering bids infeasible; leaving a task in progress, because it would add a STALLED_TASK.

**D175 · Project files: the daily byte budget and Markdown names.** Decided by Claude Code
during the Phase 9 build (item 8), by the brief's order (spec intent, then secure).
- **The budget counter:** one Redis counter per user and Dhaka calendar day,
  `rl:upload_bytes:<hashed user>:<date>`. It sits under `rl:` with the other limits, so the
  test-only limit reset also clears it.
- **Reserve, then settle:** before the body is read, the request's `Content-Length`
  (capped at `MAX_UPLOAD_MB`) is reserved in one atomic script; without a usable
  `Content-Length`, the whole `MAX_UPLOAD_MB` is reserved. After the upload is stored, the
  counter is corrected to the stored size; a failed upload gives back everything it reserved.
  Two parallel uploads therefore can't both slip under the budget, as a check-then-charge would
  allow.
- **Over budget:** 429 `RATE_LIMITED` with `Retry-After` until midnight in Dhaka.
- **Redis down:** the budget fails closed with 503. The plan said the `upload` scope already
  fails closed, but it fails open (`FAIL_CLOSED_SCOPES` doesn't list it). It stays as it is
  (changing it isn't part of this phase). The budget is new and fails closed, because an
  unmetered disk is the thing it exists to prevent.
- **Markdown:** a file detected as plain text keeps a `.md` name when it was uploaded as `.md` or
  `.markdown`. It is still stored and served as `text/plain`, as an attachment, so it can't be
  rendered. Every other type gets the extension of its detected type, as before.

*Rejected:* a check-only budget (races between parallel uploads); naming every text file
`.txt` (it breaks the §14.9 "markdown" promise for no security gain).
- **The lead's delete and RLS:** PostgreSQL also checks an UPDATE's new row against the SELECT
  policies, and a soft-deleted project file was visible only to its owner. So a lead couldn't
  delete a member's file (500 in the API test). In 0016, `project_file_select` now also lets
  the project's lead see deleted rows of that project. Everyone else still can't, and the
  list and downloads hide deleted files for everyone (the service filters them, and
  `file_access()` checks `deleted_at`). *Rejected:* a SECURITY DEFINER delete function
  (it would repeat the uploader-or-lead rule in SQL); dropping the `deleted_at` condition for
  every participant (wider than needed).

**D176 · Notification delivery details (item 10).** Decided by Claude Code during the Phase 9
build, within D153 and D162–D164.
- **One path for every notice:**
  - Every in-app notification goes through `notify` / `notify_once` / `notify_users`. That
    includes the hourly new-bids notice, which used to insert rows itself and skipped both the
    switch and the live push. It now keeps its watermark through `notify(..., at=cutoff)`.
  - The recipient's switches are read in a short SYSTEM session (`notification_prefs.switches`),
    because the writer usually acts for someone else and RLS keeps preference rows to their
    owner.
  - `outbox.enqueue` reads the same switch for every non-account template.
- **The three new §12 emails:** `mentioned` (opt-in), `checkin_reminder` and `risk_critical`.
  They go with their notifications through `EmailSpec` and never quote message text.
- **Publishing:**
  - The `after_commit` listener publishes `{id, type, title}` with a small synchronous Redis
    client, because listeners can't await. A publish that fails is logged and skipped: the row
    is stored, and the browser catches up through `Last-Event-ID` or the 60 s refresh.
  - `after_rollback` drops the pending entries.
- **The stream:**
  - It subscribes first, then replays the notifications newer than `Last-Event-ID` (a
    notification id; at most 50; an unknown, malformed or foreign id replays nothing). Live
    messages already replayed are dropped.
  - The stream's length is the setting `SSE_MAX_SECONDS` (30 min). The test stack sets it to
    2 s so tests get complete responses; the production default is unchanged.
- **Known limit:** with someone's in-app switch off there is no row to de-duplicate against.
  So a job re-run for the same occasion (the Monday reminder, for example) can email twice.
  The jobs that de-duplicate this way run once per occasion.

*Rejected:* publishing from an asyncio task created in the listener (an RQ job's event loop
ends before it runs); polling the database from the stream (holds connections, D107).

**D177 · How the DAST step runs (item 12, completes D157).** Decided by Claude Code during the
Phase 9 build.
- **An Automation Framework plan, not `zap-baseline.py`:** `backend/scripts/zap_scan.py` writes
  ZAP's own plan, which gives exact control over:
  - the context and its exclusions: the test-only router, sign-out, both SSE streams and signed
    blob URLs;
  - the session, added to every request by the `replacer` job;
  - explicit start requests: the main signed-in pages, a workspace and the API reads behind
    them;
  - both spiders, two minutes each.

  Only passive rules run: nothing is attacked or changed.
- **Target:** ZAP runs in Nginx's network namespace against `https://localhost:8443`. That is
  the test stack's `PUBLIC_ORIGIN`; the day-one trial aimed at port 443, where nothing listens.
  ZAP's own proxy listens on 8099, because 8080 is Nginx's.
- **The session:**
  - `backend/scripts/zap_session.py` seeds a throwaway verified developer through the
    test-only router and signs in through Nginx, as a browser would.
  - The cookie travels on stdout to the scan script and into the plan file. The plan file is
    deleted when ZAP ends. No log, report or summary contains the cookie; failures print only
    the error code.
- **TLS:** ZAP accepts any upstream certificate, and the test stack's is self-signed. ZAP has no
  per-target switch, so the limit is the target itself: the scan only ever talks to the test
  stack inside its own network. TLS stays on.
- **Pass rule:**
  - any High or Medium alert fails;
  - `infra/zap/ignore.json` may list an alert only with a DECISIONS entry that exists, and the
    script checks that it does;
  - the list starts empty.

  Reports go to `runs/zap/<timestamp>/` (JSON, HTML, a one-line summary and ZAP's output).
- **`--offline`:** records N/A, as step 7 does.

*Rejected:* `zap-baseline.py` with `-z` replacer flags (the cookie would show in the process
list, and there's no way to exclude paths from the spider); an API key instead of a session
(the app has none, and adding one for a scanner would widen the attack surface).

**D178 · Phase 9 gate fixes on the native Linux laptop (2026-11-29).** The Phase 9 E2E had never
run (the WSL laptop was too slow); on the gate laptop it found these, each fixed at its cause:
1. **Makefile:** removing `zap` from the placeholder line left it starting with `load`, which GNU
   make reads as its `load` directive, so every `make` command failed. Targets reordered.
2. **Stream slots leaked (since D107).** Each user's live-update streams count against a limit of
   three (`sse:concurrent:{user}`). Three page loads in a row left three slots taken for up to 31
   minutes, so the user got 429 instead of live notifications or job progress. Two causes: the
   slot was taken in the endpoint, before the response began streaming, so a browser that left
   first never ran the generator's `finally`; and when a browser leaves, Starlette cancels the
   stream while it waits, and under anyio every later `await` in a cancelled scope fails at once,
   so the cleanup itself was cancelled. Now the endpoint only checks `streams_full`, the generator
   takes the slot inside the `try` that gives it back, the cleanup runs shielded
   (`anyio.CancelScope(shield=True)`), and `SseResponse` always closes its generator when the
   response ends. Tests: a cancelled stream and a never-started stream give their slot back (both
   fail on the old code), and the response closes its stream on disconnect.
3. **Touch targets (§13.14):** the Kanban column tabs and "Show more" (36 px), the drag handle (32
   px), the mention-remove button (24 px), the shared `Switch` (its label was one 20 px line) and
   Phase 9's other small buttons now give 44 px below laptop width. The board shows four columns
   side by side from `xl` (1280 px); below that the columns scroll, as on phones, because four
   columns beside the sidebar squeezed each card's title to 18 px at 768 px. The design system's
   `sm` button size is unchanged, so Phase 1–8 screens keep their layout.
4. **The Phase 9 E2E itself:** it navigated away before the keyboard move's response arrived
   (the navigation cancelled the request), pressed keys without waiting for the board to pick the
   card up, asserted the comment text before the optimistic copy and the comment box could be told
   apart, and uploaded a damaged PNG that the server rightly refused (422). It now waits for the
   move's response, for `aria-pressed` and dnd-kit's "over In progress" announcement, for the box
   to empty, and uploads a valid image. No timeout was raised and no check was removed.
5. **Visual baselines:** 21 re-created and reviewed by eye, all intended: developer home (active
   projects first), settings (the notification preferences card, D153), the plan page (the
   List/Gantt/Table switch; phones open on the list, D158; the finish chip now shows the inclusive
   last day, a fix the old 23 October baseline predated) and the workspace Team tab (real tab
   links). The plan test waits for the list on phones. Each matched twice in a row on fresh data.
   **Open for Phase 10:** the nine Phase 9 workspace tabs are `randomContent` (no pixel baseline;
   their dates follow the run's start day). Axe, the viewport matrix and the E2E cover them, but
   §16.5 step 15 asks for screenshots of built screens: give them stand-ins for every date (the
   `[data-volatile]` pattern) and baselines.

**D179 · A number or text in a boolean-only field is a 422 (2026-11-29).** The gate's API contract
step found `PUT /api/v1/notification-preferences` accepting `{"email": 0}` as `false`: pydantic's
lax mode turns `0`, `1`, `"no"`, `"true"` and the like into booleans. `wrong_json_type` (the
`StrictRequest` guard) already refused the other direction (a boolean where a number or text is
expected) and a number in a date field; it now also refuses any non-boolean value in a field whose
only types are `bool` (or `bool | None`). Fields that also accept numbers or text are untouched,
and form fields don't use `StrictRequest`. It applies to every JSON request body, which fails
closed, and is covered by unit cases for both the guard and a model.

## Phase 10 — deliverables, escrow, payments

D180–D199 were decided by Taeen (team leader) and Sara (owner of Phases 9–11) before Phase 10
started. They are binding requirements. Where one turns out to be unworkable, the closest
workable option is a new entry that names the decision it adjusts. Sara's own decisions start at
D200.

**D180 · Phase 10's scope (2026-11-29).**
- **Built now:**
  - the ledger (accounts, transactions, entries, balances) and `post_transaction()`;
  - the simulated wallet and deposits;
  - escrow funding with the platform fee and the optional bonus pool;
  - submission; approval with a rating; request changes; auto-approval;
  - contribution splits (proposal, suggestion, agree, object);
  - payouts through the [PCS] policy, with its details stored;
  - earnings, the client's payments overview and the formula-safe CSV;
  - `ledger.verify` and `make ledger-report`;
  - the dispute *hold* (D189) and the project's move to `REVIEW_WINDOW`.
- **Screens:** Milestones tab (32) completed; Payments tab (37); client Payments (26); Earnings
  (17); the money parts of the dashboards (9, 20) and the Overview (29, the budget donut).
- **Service functions only, tested with §9.12.1's paisa, no endpoints:** `DISPUTE_PARTIAL` (row 5;
  Phase 12's admin decision), `REFUND` of un-started escrows (Phase 12's in-progress
  cancellation) and `BONUS_RETURN` (row 7; D185 says when).
- **Later phases:**
  - Phase 12: the dispute workflow (statements, evidence snapshots, the 72 h window, withdraw,
    the admin decision with step-up, unfreezing), `IN_PROGRESS` cancellation (still refused,
    D135) and the admin Payments page (screen 51, whose nav marker moves from `phase: 10` to
    `phase: 12`; until then the manual check is `make ledger-report`);
  - Phase 11: reviews, `milestone_ratings`, reputation updates and project completion;
  - Phase 13: GitHub PRs in the split suggestion (task hours only until then, as §9.13 allows);
  - plan change requests stay deferred (D141).
- **Simulated money only (§0.2 rule 17):** no payment provider and no bank withdrawals. Earnings
  stay in the wallet, and the Earnings page says so in one line.
- FR-INV-5 "payments recalculated" is met by D187's split membership. D178 item 5 is closed in
  this phase (D197).

**D181 · Who sees and changes money (2026-11-29).**
- **Wallets and wallet transactions:** own only. Admins read project money through the project
  routes; the per-user support view is Phase 12, and until then an admin gets 404 on another
  user's wallet.
- **Project money** (escrows, submissions, splits, payouts, the payments overview): participants
  (`is_participant()`, D142) and admins. Former members keep reading their own payouts and
  earnings.
- **Role-shaped responses (the D130 pattern: separate `…ForClient` / `…ForMember` models):**
  - the client and admins see everything;
  - a member sees their own payout in full, including q, the case, u, ε, their own V and c;
    everyone's split shares; each teammate's base amount and the milestone's case;
  - a member never sees a teammate's reward, V or claimed cost c (they derive from sealed bid
    prices, D130);
  - escrow, fee and bonus-pool amounts are visible to every participant.
- **Writes:**
  - deposits: the client, own wallet;
  - fund, approve, request changes: the project's client;
  - submit, propose a split: the lead;
  - agree or object: members of the split (the lead's proposal counts as their agreement);
  - the dispute hold: the client, a member or the lead.
  - Everything else is 403. Project money writes need `IN_PROGRESS` (409 `INVALID_STATE`), except
    the start (from `TEAM_PENDING`, D184) and deposits. Admins never write money in Phase 10.
- **RLS (§14.15 money row):**
  - ledger tables (`accounts`, `account_balances`, `ledger_entries`, `ledger_transactions`): the
    account owner; the project's client for that project's ESCROW and BONUS accounts; admins;
    SYSTEM. Members never read raw escrow or bonus entries, because a release's entries would
    show teammates' amounts;
  - `escrows`, `milestone_submissions`, `contribution_splits`, `payouts`: participants and
    admins. Payouts' column privacy is enforced by the response models and a test that scans a
    member's responses;
  - writes only through the services in SYSTEM sessions or the definer.

**D182 · The ledger (2026-11-29).**
- **Accounts:** `owner_type` is `USER`, `PLATFORM`, `ESCROW`, `BONUS` and **`EXTERNAL`**, an
  addition to §7.6's enum that §9.12.1 invariant 5 needs. One `USER` account per user, created
  on first use; one `PLATFORM`; one `EXTERNAL`; one `ESCROW` per milestone; one `BONUS` per
  project. Uniqueness is enforced by partial unique indexes.
- **`post_transaction()`** (`SECURITY DEFINER`, pinned `search_path`) is the only writer of
  `ledger_transactions`, `ledger_entries` and `account_balances`. `devsync_app` and
  `devsync_worker` get EXECUTE only.
  - It takes the kind, the reference, the idempotency key, the entries and a note.
  - It locks the balance rows `FOR UPDATE` in account-id order, inserts, and updates the
    balances in the same transaction.
  - A repeated key returns the existing transaction (§9.12.1 row 6); a repeated key with
    different entries is refused.
- **Who may post what (enforced by the definer):**
  - a web session may post only `DEPOSIT` to its own account, and `ESCROW_FUND` / `BONUS_FUND`
    from its own account as that project's client;
  - every other kind is SYSTEM-only (the services authorize, then post through `_system()`,
    D149);
  - per kind, the accounts and signs must match the posting table (e.g. `ESCROW_FUND` is exactly
    client −G, platform +F, escrow +A).
- **Database guarantees:**
  - a deferred constraint trigger checks Σ = 0 per transaction;
  - `amount_paisa <> 0`;
  - `CHECK (balance_paisa >= 0)` except for `EXTERNAL`;
  - transactions and entries append-only through `reject_mutation()`;
  - balances changed only by the definer;
  - `idempotency_key UNIQUE`.
- **Keys:** `fund:{milestone}`, `release:{milestone}:r{round}`, `reward:{milestone}:{member}`,
  `bonus-fund:{project}`, `bonus-return:{project}`, `dispute:{dispute_id}`,
  `deposit:{user}:{Idempotency-Key}`, `refund:{milestone}`.
- **`FEE`** stays in the enum but is never posted on its own (§9.12.1 posts the fee inside
  `ESCROW_FUND`).
- **Zero amounts:** an entry of 0 is never written. A member whose amount floors to 0 gets a 0
  payout row and no entry. A transaction with fewer than two non-zero entries isn't posted, and
  the service records why.
- **`created_by`:** the user whose action caused the posting; `NULL`, with the job's name in
  `note`, for SYSTEM jobs.
- **Settings:** every payout stores the `platform_settings` version whose `pay.*` values it used.
- **New error codes:** `INSUFFICIENT_FUNDS` 409, `AMOUNT_CHANGED` 409, `ESCROW_NOT_FUNDED` 409,
  `ESCROW_FROZEN` 409, `SPLIT_INVALID` 422 and `DEPOSIT_LIMIT` 429. A reused key with another
  body keeps the existing `IDEMPOTENCY_CONFLICT` 409 (`core/idempotency.py`). Refused transitions
  are `INVALID_STATE` with `allowed_actions`.
- **Sizes:** amounts are BIGINT. The largest (2·10¹⁰) is a safe JS integer; OpenAPI declares
  `integer`/`int64`.
- Every money change is audit-logged; every API amount ends in `_paisa`.
- **HTTP:** deposit, fund, approve and start require an `Idempotency-Key` (UUID); the same key
  returns the stored response, and the same key with another body is 409.
- **A fresh key is not a fresh payment:** funding a funded milestone or approving an approved
  submission with a new key is 409 `INVALID_STATE`. The service checks the state before relying
  on the ledger's natural key.

**D183 · Wallet and deposits (2026-11-29).**
- **Routes:** `GET /wallet` (developers and clients); `GET /wallet/transactions` (cursor, own
  entries, total order by (`at`, id), D140); `POST /wallet/deposit` (client only).
- A deposit posts `DEPOSIT`: EXTERNAL −x, client +x. The UI says "Simulated deposit: no real
  money moves."
- **Named constants (D63):**
  - one deposit is 10,000–100,000,000 paisa;
  - at most 20 deposits per user per day, counted under a per-user lock;
  - a wallet may not exceed 20,000,000,000 paisa.
- A developer's deposit is 403; an admin has no wallet (404).

**D184 · Funding and the start (2026-11-29).**
- **Amounts:** G = `floor(budget × share_bp / 10000)` from the current budget (D127); F =
  `floor(G × pay.platform_fee_bp / 10000)`; A = G − F, all through `money.apply_basis_points`.
  The few paisa by which Σ G may fall short of the budget are never charged.
- **Escrow rows:** at the start every milestone gets an `UNFUNDED` escrow row, and the migration
  backfills them for existing `IN_PROGRESS` projects.
- **"Start project" funds the first milestones in its one transaction** (D118 now requires
  `FUNDED`, and §8 says there is no escrow before `IN_PROGRESS`):
  - each milestone without predecessors goes `PLANNED → FUNDED → ACTIVE` (escrow `FUNDED`);
  - optionally the bonus pool: off by default, amount `floor(budget × pay.bonus_pool_bp /
    10000)`, posted as `BONUS_FUND`, and never later (§9.12.1 "funded once at project start");
  - then the project becomes `IN_PROGRESS`.
- **The start request** carries `expected_total_paisa`, `bonus_pool`, `If-Match` and an
  `Idempotency-Key`.
  - A different total is 409 `AMOUNT_CHANGED`.
  - A short wallet is 409 `INSUFFICIENT_FUNDS`, naming the shortfall and offering "Add money"
    prefilled with it.
  - Nothing is half-applied.
- **Later milestones:** the client funds any `PLANNED` milestone while `IN_PROGRESS` (`POST
  /milestones/{id}/escrow/fund`, `expected_gross_paisa`, `Idempotency-Key`), and it becomes
  `FUNDED`.
- **Activation (§8):** `milestone_may_activate()` becomes "`FUNDED` and every predecessor `PAID`
  or `APPROVED`".
  - It runs whichever comes last, funding or the last predecessor's approval.
  - `actual_start` is that day in Asia/Dhaka.
  - A ready but unfunded milestone stays `PLANNED`, shows "Waiting for funding", and the client
    is notified once (in-app).
- **Legacy:** a milestone `ACTIVE` without funding (projects started before Phase 10) may be
  funded while `ACTIVE`. Submission requires the escrow `FUNDED`.
- **Funded amounts are fixed:** a later budget raise (D127, repair) changes only unfunded
  milestones.
- **Share 0:** the milestone is "funded" without a posting, and its release pays nothing.
- Funding is audited and drops the dashboard cache (§15.1).
- **Every caller of the start route changes with it:** test fixtures, `workspace_world.py`, the
  seed, `startedProject()` and the Start dialog. They get a deposit first and send the new
  fields. Every existing start assertion is kept, and no start test is deleted.

**D185 · Submission and review (2026-11-29).**
- **Submit** (lead): `POST /milestones/{id}/submissions`, `description` 1–4000, `evidence_ids`
  0–50 (this project's task evidence or project files, D173).
  - The milestone must be `ACTIVE` or `CHANGES_REQUESTED` and the escrow `FUNDED`.
  - `round` = previous + 1.
  - The milestone becomes `SUBMITTED`; `auto_approve_at` = `submitted_at` +
    `pay.auto_approve_days`.
  - At most one `PENDING` submission per milestone (partial unique index).
  - Unfinished tasks don't block it; both sides are told how many aren't done.
- **Approve** (client): `rating` 1–5, optional `comment` ≤ 2000, `Idempotency-Key`. In one
  transaction:
  - submission `APPROVED`;
  - milestone `APPROVED`, `approved_at`, and `actual_finish` = the Asia/Dhaka date of this
    round's `submitted_at` (review time never makes the team late);
  - the release (D188) → `PAID`;
  - the successors' activation check.
- **Request changes** (client): `reason` ∈ {`MISUNDERSTOOD_REQUIREMENTS`, `BUGS`, `INCOMPLETE`,
  `DESIGN_QUALITY`, `OTHER`}, `comment` 1–2000.
  - Submission `CHANGES`; milestone `CHANGES_REQUESTED`; `revision_count += 1`;
    `auto_approve_at` cleared.
- **Concurrency:** milestone, escrow and submission are locked `FOR UPDATE` and re-checked. Racing
  approvals, auto-approval or a request for changes leave one outcome; the loser gets 409 (or the
  stored response for the same key).
- **For Phase 11:** the rating lives on `milestone_submissions.rating`; Phase 11 creates
  `milestone_ratings`. `decided_at` and whether the decision was automatic are stored.
  `actual_start` / `actual_finish` are right for every milestone (§9.1.1's t).
- **End of the project:** when every milestone is `PAID`, the project moves `IN_PROGRESS →
  REVIEW_WINDOW` in the same transaction (audited).
  - The remaining bonus pool is returned then (`BONUS_RETURN`; §9.12.1's "at project completion"
    read as the move to `REVIEW_WINDOW`, after which no reward can be paid).
  - Members stay `ACTIVE` and reservations `CONFIRMED` until Phase 11's completion.
  - Workspace writes stop (D142).

**D186 · Auto-approval (2026-11-29).**
- `lifecycle.expire` (every 5 min, §11) auto-approves each `SUBMITTED` milestone whose
  `auto_approve_at` has passed: submission and milestone `AUTO_APPROVED`, then `PAID` through
  the same release, with r̂ = 0.75 (4 stars).
  - It runs in a SYSTEM session, is idempotent per submission, and re-checks every row inside
    the transaction.
- **The warning:** at ≤ 2 days the client is warned once (in-app and email; natural key), and the
  risk engine's `AUTO_APPROVAL_SOON` gets real inputs.
- **The countdown** comes from the server's `auto_approve_at` and `server_time`, never the
  browser clock.
- **FrozenClock tests:**
  - one minute before → not approved; at the instant → approved;
  - a request for changes one second before wins;
  - a skipped run catches up;
  - two workers → one release.

**D187 · Contribution splits (2026-11-29).**
- **Members of a milestone's split:**
  - the union of `ACTIVE` members whose slot skill is among the milestone's skills (D129) and
    every team member with a `DONE` task in it (including members who left or were removed:
    FR-INV-5);
  - if the union is empty, every `ACTIVE` member;
  - a one-person split is `AGREED` at 10000 automatically.
- **Suggestion:** `algorithms/splits.py` (pure): each member's share of the milestone's `DONE`
  task estimate hours (from the D143 events), largest-remainder rounding, ties by member id,
  equal shares when nothing is done. It is property-tested to sum to exactly 10000.
- **Propose (lead):**
  - shares in bp for exactly the split's members (0–10000 each, Σ 10000);
  - only while the milestone is `ACTIVE`, `SUBMITTED` or `CHANGES_REQUESTED`;
  - `deadline_at` = now + `split.objection_hours`;
  - re-proposals while `PROPOSED`, at most 5 per milestone (a named constant), each resetting
    the agreements.
- **Agree / object** (members): object needs a reason of 20–1000 characters, sets the split
  `DISPUTED` and opens the hold (D189). **Silence is agreement:** at `deadline_at`,
  `lifecycle.expire` marks it `AGREED`.
- **At approval:**
  - `AGREED` → its shares;
  - none or `PROPOSED` → the suggestion, stored as `DEFAULT_APPLIED` (an addition to §7.6's enum
    that §9.13 names);
  - `DISPUTED` → no release; the milestone stays `APPROVED` with the escrow `FROZEN`.
- **Base amounts:** cᵢ = `floor(A × bpᵢ / 10000)`. The remainder goes to the lead if the lead is in
  the split, otherwise to the largest share (ties by member id).
- **Immutable** once `AGREED`, `DEFAULT_APPLIED` or used (trigger).
- **Team changes:** a `PROPOSED` split whose members leave or are replaced becomes `WITHDRAWN`, and
  the lead is told to propose again. An `AGREED` split stays.
- Re-proposals, agreements and objections send `If-Match` with the split's `version` (D66, D172).
- An objection freezes the money but not the work.

**D188 · The payment policy and the release (2026-11-29).**
- **`algorithms/payment_policy.py`** is pure: `Decimal` through `core/money.py`, `Decimal.exp()`,
  never a float, ≥ 95 % coverage.
  - Π̂ = 0.7·r̂ + 0.3·max(0, 1 − 0.25·revisions) (r̂ = (rating − 1)/4; 0.75 when auto-approved);
    q = 1 − Π̂;
  - `on_time` = `actual_finish` ≤ the baseline EF date (D9 item 4 stays open for the supervisor);
  - Eq. 21's three cases; u by Eq. 22 (0 if V ≤ c); ε by Eq. 23 with A11's sign.
- **The two c values (§9.12.1 row 3, D9 item 5):**
  - the payout base is the split share of A;
  - the reward's cᵣ = `floor(accepted price_paisa × share_bp / 10000)`;
  - V = `floor(median eligible bid for the slot at formation × share_bp / 10000)`, from the
    confirmed run's candidate snapshot. A replacement uses their own price and the same slot
    median.
- **Rounding:** `ROUND_FLOOR` once per amount.
- **Penalty:** each member gets `floor(ε × base)`. The rest of the escrow goes back to the client
  inside the same `RELEASE` (escrow `PARTIALLY_RELEASED`, otherwise `RELEASED`); the fee is never
  refunded.
- **Rewards:** separate `REWARD` postings from the bonus pool. If the pool can't cover them all,
  every reward is scaled by pool ÷ Σu (`ROUND_FLOOR` each), and the UI says so. No pool → no
  rewards.
- **`payouts` stores** `base_paisa`, `adjustment_paisa`, `policy` {q_i, case, u, epsilon, V_i,
  c_reward, on_time, rating, revisions, scaled} as decimal strings, and `transaction_id`. One plain
  "why" sentence per case; paper terms only in "Policy details".
- **Mandatory tests use §9.12.1's numbers:** `test_payout_normal`, `test_payout_reward`,
  `test_payout_penalty`, `test_dispute_partial`, `test_release_retry_is_idempotent`,
  `test_bonus_return_after_reward`, one per setup row, plus hand examples for each branch.
- Payout notifications carry the member's own amount only.

**D189 · The dispute hold (2026-11-29).**
- Phase 10 creates the `disputes` table with §7.8's columns, enums, RLS (parties and admins read;
  inserts through the service) and indexes.
- **One path to open a dispute:**
  - the client's "Open dispute" on a `SUBMITTED` milestone (`MILESTONE_QUALITY`, claim 20–4000,
    requested outcome);
  - a member's split objection (`PAYMENT_SPLIT`, the reason as the claim).
- **Opening:**
  - for `MILESTONE_QUALITY`: the milestone becomes `DISPUTED` (from `ACTIVE` or `SUBMITTED`), the
    pending submission becomes `DISPUTED`, and auto-approval stops;
  - for `PAYMENT_SPLIT`: only the split is `DISPUTED`, and review goes on;
  - in both: the escrow goes `FUNDED → FROZEN` with `frozen_reason`; audit; notifications to the
    parties (in-app and email) and to admins (in-app).
- `ratelimit.dispute` (5/day) applies. `POST /disputes` accepts only those two categories (others
  422, "arrives in Phase 12"); `GET /disputes/{id}` serves the parties and admins. Status stays
  `OPEN`.
- **Nothing ever releases from a `FROZEN` escrow,** tested on every release path.

**D190 · Verification, alerts and the ledger report (2026-11-29).**
- **`ledger.verify`** (in `TASKS`, 10 min timeout, 1 retry; daily at 03:30 Asia/Dhaka) checks all
  six §9.12.1 invariants for the whole ledger and records its result.
- **On a mismatch:** a CRITICAL `platform_alerts` row (the table is created in Phase 10;
  admin-only RLS, SYSTEM inserts; the viewer is Phase 12) and an in-app notification to admins.
  An `OPEN` alert for the same invariant and entity is updated, not duplicated; only an admin
  resolves it (Phase 12).
- **`make ledger-report [PROJECT=<id>]`** prints per project and milestone: G, F, A, payouts with
  their case, refunds, rewards, the bonus pool, escrow remaining and the verify result. It runs
  as the worker role, with names only. It is §17's manual check until screen 51.

**D191 · Earnings, the payments overview and CSV (2026-11-29).**
- **`GET /me/earnings`:** available; pending (an estimate from funded escrows on the member's
  milestones, by the agreed split or the suggestion); this Asia/Dhaka month's total; history
  with project and date filters (cursor).
- **`GET /me/earnings.csv`:** streamed and formula-safe. A text cell starting with `=`, `+`, `-`,
  `@`, tab or CR gets a `'` prefix; amounts are plain unsigned numbers with a separate Type
  column.
- **`GET /projects/{id}/payments`:** participants, role-shaped (D181); screens 37 and 26 read it.
- **`/client/payments` (26):** the client's projects with these overviews, the wallet card and the
  deposit.

**D192 · Notifications and evidence events (2026-11-29).**
- **Catalogue (D162), one type per §12 row:**
  - milestone submitted (client; in-app and email);
  - auto-approval in 2 days (client; in-app and email);
  - approved / changes requested (team; in-app and email);
  - auto-approved (team and client);
  - payment released / reward / penalty (the member; in-app and email);
  - split proposed (members; in-app) and split objection (lead; in-app);
  - dispute opened (parties in-app and email; admins in-app);
  - waiting for funding (client; in-app);
  - platform alert (admins; in-app);
  - and, for §1.6, one "payment released" to the client per release (total paid, penalty refund,
    reward).
- Preferences apply (D163). Templates are autoescaped, and a member's email shows only their own
  amounts.
- **Links:** submissions and countdowns → `/w/:id/milestones?milestone=…`; payments and splits →
  `/w/:id/payments`; earnings → `/dev/earnings`.
- **Activity events:** `milestone.submitted|approved|changes_requested|auto_approved` and
  `split.proposed|agreed|objected`, with their Phase 9 schemas (ids and round only; no amounts,
  shares, ratings or reasons). SYSTEM paths use the D149 route. Payments and deposits are not
  evidence events.

**D193 · Monitoring wiring (2026-11-29).**
- **The risk engine's money inputs come from the ledger:**
  - released = Σ released to members;
  - funded = Σ escrow currently `FUNDED`;
  - wallet = the client's balance;
  - next milestone amount = the G of the earliest unfunded milestone by baseline ES.
- `BUDGET` and `AUTO_APPROVAL_SOON` fire by §9.11 and stay client- and admin-only (D151).
- The Overview's donut shows real numbers.
- Money events trigger the debounced evaluation and drop the role-shaped cache (D151, D165).
- The Milestones tab reads its escrow state, submission and countdown from the plan response
  (D152).
- **Dashboards:** the client's "Awaiting your approval" (soonest countdown) and "Wallet"; the
  developer's "Earnings this month".

**D194 · The stage-2 seed's money (2026-11-29).**
- **The Inventory dashboard** keeps exactly its D154 history, now through the real Phase 10
  services under a `FrozenClock` per simulated day:
  - deposit; start (Requirements funded, bonus pool on);
  - Requirements submitted and approved → `PAID`;
  - UI design funded, submitted, changes requested (revision 1), resubmitted and approved →
    `PAID`;
  - Inventory API and Dashboard frontend funded and `ACTIVE`;
  - Integration and Testing unfunded.
- D154's SYSTEM milestone helper is removed, or shrunk to what the services can't do (recorded).
- **The monitoring result must not change:** forecast 25 (+2), exactly the D154 risks, "At risk".
  The free details (wallet, funding, split, ratings) are chosen so neither `BUDGET` rule fires.
- **The two paid milestones:** one agreed split, one `DEFAULT_APPLIED`, and at least one payout
  with a reward (asserted).
- §18.4's "open split dispute" waits for Phase 12; the Demo 2 walkthrough creates its objection
  live.
- **Wallets:** Rahim and the Clinic client can start their projects with the pool on.
- **Must not change:** the ordering project's bids and D116 team, the golden reputations, the
  Clinic repair, the homepage figures.
- **Timing and cleanup:**
  - `make demo-reset STAGE=2` stays < 30 s;
  - the seed ends with a passing `ledger.verify`;
  - `demo_reset.py` truncates every ledger table explicitly (PLATFORM and EXTERNAL belong to no
    user), and the new append-only tables join its list. `test_demo_reset.py` proves reset →
    seed → clean verify.

**D195 · Test-only routes (2026-11-29).** Only under `DEVSYNC_ENV=test` (`assert_no_test_routes`,
D133/D155):
- `/lifecycle/expire` takes an optional `as_of` as the job's "now";
- run `ledger.verify` now and return its result;
- deposit into a seeded user's wallet through `post_transaction()`.

No route changes stored timestamps or balances directly.

**D196 · Endpoints §10.2 doesn't list (2026-11-29).** Added with schemas, examples and errors, §10.2's
names kept for the rest:
- `GET /milestones/{id}/submissions`;
- `GET /milestones/{id}/split`;
- `GET /me/earnings.csv`;
- the funding fields on `POST /projects/{id}/start` (`expected_total_paisa`, `bonus_pool`,
  `Idempotency-Key`; it keeps `If-Match`);
- D195's test routes.

The final list is in `docs/plans/phase-10.md`.

**D197 · Screens, baselines and D178 item 5 (2026-11-29).**
- **Milestones tab (32):**
  - the payment stage, submission history and the countdown;
  - the lead's "Submit milestone" dialog (evidence from tasks and files, warnings for unfinished
    tasks or an unagreed split);
  - the client's review panel: keyboard-operable stars, "Approve and release payment" with the
    payouts after a success animation, "Request changes", "Open dispute" (`ConfirmDialog`).
- **Payments tab (37):**
  - EscrowTimeline from the server's `payment_stage`;
  - SplitEditor (percent to 2 decimals, parsed to bp by a tested helper, never a float; Σ must
    read 100.00 %);
  - role-shaped payouts with the policy explanation; the bonus pool usage.
- **Client Payments (26):** milestone states with icon and text, "Fund escrow" (`ConfirmDialog`),
  the bonus pool, payouts, and the wallet card with "Add money (simulated)".
- **Earnings (17):** available, pending (estimate), this month, filtered history, "Download CSV".
- **The Start dialog** gains the funding summary and the bonus pool switch.
- **Every view:** four states, light and dark, the five viewports; `formatMoney`, tabular
  numbers; one "why" sentence per amount; `motion.ts`; `min-h-11 lg:min-h-9` small buttons
  (D178); a Vitest file per new unit; bottom sheets and card lists on phones.
- **D178 item 5:** `[data-volatile]` stand-ins for every date on the nine workspace tabs,
  `randomContent` off, baselines created with `make visual-update --grep`, reviewed by eye, and
  matching twice on fresh data.

**D198 · Order of work (2026-11-29).**
1. Migration 0017 and its tests.
2. `payment_policy.py` / `splits.py`.
3. Wallet.
4. Funding and the start.
5. Submission, review and release.
6. Splits.
7. Auto-approval.
8. The dispute hold.
9. `ledger.verify`, alerts, the ledger report.
10. Monitoring and notifications.
11. The screens (Milestones and Payments tabs first).
12. The seed and `phase10_checks`.
13. D178 item 5 and the baselines.

D199 applies from item 1. Nothing in Phase 10 may move to Demo 3 (§17.0).

**D199 · One vocabulary and one source of truth (2026-11-29).**
- **One money format** on both sides (`core/money.py` `format_taka`, `lib/format.ts`
  `formatMoney`):
  - "৳12,500" when there are no paisa, otherwise "৳758.54";
  - Bangladeshi grouping; "−" (U+2212) for negatives;
  - integer arithmetic only;
  - shared vectors 0, 1, 99, 100, 75,854, 1,147,787, 12,000,000, −50, 20,000,000,000.
- **Labels:** one table per side (`features/payments/labels.ts` with an exhaustive `switch`,
  `app/core/money_labels.py`), tested against every enum value. The milestone, escrow,
  submission, split, payout-case and wallet-line words are in `docs/plans/phase-10.md`.
  - **Payout case vs Eq. 21:** `REWARD` = branch 1 with u > 0; `BASE` = branch 1 with u = 0, or
    branch 3; `PENALTY` = branch 2.
  - **Enum additions:** the split's `WITHDRAWN` and the submission's `DISPUTED`, alongside
    `EXTERNAL` and `DEFAULT_APPLIED`.
- **`payment_stage`:** derived on the server, with precedence Frozen > Refunded > Paid > In review
  > Funded > Not funded.
- **One server function per fact:** the stage, escrow amounts, released / committed / remaining,
  and awaiting approval come from one function used by the plan, payments, monitoring and
  dashboard responses. A test asserts that all four agree.
- **Flags from the server** (`can_fund`, `can_submit`, `can_review`, `can_open_dispute`,
  `can_propose_split`, `can_agree`, `can_object`, `can_deposit`, `can_start` with
  `start_blocked_reason`), computed by the same `authz.py` policies and guards as the writes,
  and tested against the writes.
- **Dialog amounts come from the server:** the `TEAM_PENDING` start quote and the fund quote. The
  dialog sends back what it showed; `AMOUNT_CHANGED` refetches; `INSUFFICIENT_FUNDS` shows the
  shortfall.
- **Countdowns** use `server_time` and the monotonic clock, and refetch at zero.
- **Request bodies, one name per field:** `amount_paisa` only on the deposit; anywhere else it is a
  mass-assignment 422. Splits are a typed list `{shares: [{member_id, share_bp}]}`.
- **One verb per action** (button → toast → notification → audit → activity), as listed in the
  plan.
- **The activity feed** has a sentence for each new event (no amounts), and a test checks that
  every type has one.
- **Risk actions:** `BUDGET` → "Review payments" (or "Add money"); `AUTO_APPROVAL_SOON` → "Review
  milestone".
- **Links:** the Milestones and Payments tabs open `?milestone=`; a foreign id shows the tab
  normally.
- **Generated API types only**, MSW handlers for every new endpoint, and Settings lists the new
  §12 rows by itself.

**D200 · `PENALTY_REFUND` stays in the enum but is never posted on its own (2026-11-29).** §7.6
lists `PENALTY_REFUND` as a transaction kind, but §9.12.1 row 4 posts the penalty refund as a
`client +…` entry inside the `RELEASE` ("the rest returns to the client"), so the escrow is 0 in
one transaction. This is the same treatment D182 gives `FEE`. `post_transaction()` refuses both
kinds as standalone postings, and a test proves it.
- *Rejected:* a separate `PENALTY_REFUND` transaction after the release (two transactions where
  §9.12.1 has one, and a window where the escrow is half-emptied); dropping the value from the
  enum (§7.6 lists it, and Phase 12 might use it for a manual correction).

**D201 · Phase 10's dispute hold doesn't move the project to `ON_HOLD` (2026-11-29).** §8 has
`IN_PROGRESS ↔ ON_HOLD` for "an open blocking dispute". D187 and D189 say an objection freezes
the money, not the work, and a `MILESTONE_QUALITY` hold freezes one milestone. Which disputes
block the whole project is part of Phase 12's dispute workflow, the admin's decision included.
So in Phase 10 the project stays `IN_PROGRESS` with a frozen escrow and the team keeps working.
- *Rejected:* `ON_HOLD` on every dispute. It would stop all workspace writes (D142) over one
  milestone's money, and Phase 10 has no admin path to leave `ON_HOLD`, so the project would
  stay stuck until Phase 12.

**D202 · Which session posts (2026-11-29).**
- **Deposits** run in the client's own web session (`devsync_app`), so `post_transaction()`'s web
  branch really enforces "DEPOSIT, own account, role CLIENT".
- **Every other money action** (start, fund, approve, request changes, auto-approve, release,
  splits, the dispute hold) runs in one SYSTEM transaction (`open_session(DbContext.system(),
  job=True)`, the D149 pattern), because it changes milestone, escrow and submission rows that
  only SYSTEM writes. The `idempotency_keys` row (its `own_rows` policy allows SYSTEM) is
  reserved and completed in that same transaction, so a crash leaves neither the key nor the
  posting.
- The definer takes the acting user (→ `created_by`) only from SYSTEM. On the web branch,
  `created_by` is always `app_uid()`.
- *Rejected:*
  - everything through the web session: it can't write the state tables;
  - deposits as SYSTEM: the web branch D182 describes would never be used.

**D203 · Ledger entries name their accounts by owner, and the definer resolves them
(2026-11-29).**
- `post_transaction(kind, reference_type, reference_id, key, entries jsonb, note, acting_for)`
  takes entries of the form `{"account": {"type": "USER", "user_id": …} | {"type": "ESCROW",
  "milestone_id": …} | {"type": "BONUS", "project_id": …} | {"type": "PLATFORM"} | {"type":
  "EXTERNAL"}, "amount_paisa": n}`.
- It resolves the accounts, creating USER, ESCROW and BONUS accounts on first use. PLATFORM and
  EXTERNAL are inserted once by the migration.
- The per-kind sign rules are checked on owner types, and no caller can point an entry at a raw
  account id.
- *Rejected:* callers passing account ids. That needs a second definer to create accounts, and the
  rules couldn't see who owns an account.

**D204 · The stage-2 seed's reward and its two kinds of split (2026-11-29).** D194 needs one
agreed split, one `DEFAULT_APPLIED` split and at least one reward on Inventory's two paid
milestones. But Requirements' only skill is React and only Arif finished its tasks, which would
give a one-person split. And every bid was ৳24,000, one per slot, so V = c and no reward is
possible. Therefore:
- **Requirements:** Nusrat finishes its second task ("Screens to build") on day 2. That is before
  her last activity on day 3, so `INACTIVE_MEMBER` stays at 8 days. Nobody proposes a split, so
  approval applies the suggestion (`DEFAULT_APPLIED`).
- **UI design:** Arif (lead) proposes and Nusrat agrees (`AGREED`).
- **The reward:** Arif's React bid becomes ৳20,000, and two more eligible React bids (existing
  seed developers) at ৳26,000 and ৳28,000 put the slot median at ৳26,000. Requirements is on time
  with 5 stars and no revisions, so Arif's u > 0.
- The seed asserts that formation still picks the D154 team; the D116 ordering project is
  untouched.
- *Fallback, if formation changes:* put the extra bids on the UI/UX slot instead.
- *Rejected:* changing D154's milestone skills or dates, which would change the documented risk
  set.

**D205 · The risk engine's money inputs are measured in escrow amounts (2026-11-29).** This refines
D193.
- `released_paisa` = Σ member base payouts after any penalty. Rewards come from the bonus pool,
  not the budget.
- `committed_paisa` = Σ escrow amounts (A) while `FUNDED` or `FROZEN`. Frozen money is still held.
- `next_milestone_paisa` = the G of the earliest unfunded milestone by baseline ES, because the
  wallet must cover G.
- On the Inventory seed at day 12 this is (2 paid + 2 funded milestones) × 0.95 ≈ 66.5 % against
  progress ≈ 49 % + 20 points, so `BUDGET` doesn't fire, as D194 requires.
- *Rejected:* gross amounts (70 % would fire `BUDGET` on the seed, and the fee is the platform's
  money, not spending on the work); leaving `FROZEN` out (frozen money would look unspent).

**D206 · Escrow rows keep G, F and A (2026-11-29).** §7.6 gives `escrows` only `amount_paisa`. D184
("a funded escrow keeps the amount it was funded with") and §9.12.1 invariant 3 (G = fee + payouts
+ refunds + remaining) need all three. So `escrows` has `gross_paisa`, `fee_paisa` and
`amount_paisa` (A), written at funding, with `CHECK (gross_paisa = fee_paisa + amount_paisa)`.
Nothing changes them after funding.
- *Rejected:* recomputing G from the current budget, which breaks after a D127 budget raise.

**D207 · The daily deposit cap and the wallet ceiling are checked under a per-user advisory lock
(2026-11-29).**
- The deposit service takes `pg_advisory_xact_lock` keyed on the user, then counts today's
  (Asia/Dhaka) `DEPOSIT` transactions and reads the balance.
- `devsync_app` has no UPDATE right on `account_balances`, so it can't lock the balance row
  `FOR UPDATE`.
- `post_transaction()` checks the bounds and the ceiling again as the second gate.
- *Rejected:* a Redis counter, which isn't transactional with the posting.

**D208 · The pure algorithms keep their own copy of the money arithmetic (2026-11-29).** This
refines D188's "only through `core/money.py`". `app/algorithms/` may import only
`app/algorithms/` (the PURE layer rule that `scripts/check_layers.py` enforces), so
`payment_policy.py` and `splits.py` can't import `core/money.py`. Instead,
`app/algorithms/decimal_money.py` repeats its arithmetic unchanged:
- the same fixed `Decimal` context (precision 28);
- `ROUND_FLOOR` once per amount;
- basis points in exact integers;
- floats refused.

`tests/algorithms/test_decimal_money.py` proves the two agree (the context, flooring on shared
values, and basis points under Hypothesis).
- *Rejected:*
  - loosening the layer rule for one module;
  - moving the policy into `services/`, where it would no longer be pure or unit-testable
    without a database.

**D209 · "On time" uses the forecast's day convention (2026-11-29).** §9.12's `on_time =
actual_finish ≤ baseline EF` is evaluated in project days: (`actual_finish` − start date) ≤ the
baseline EF of the milestone. This is exactly how the monitoring forecast compares a finished
milestone with its plan (`days_late = forecast_finish − planned_ef`), so a milestone finishing on
day EF is on time, and one day later is late. "On time" for pay and "days late" in monitoring can
never disagree.

D185 makes `actual_finish` the Asia/Dhaka date of the approved round's submission, so a client's
review time never makes a team late. D9 item 4 (Eq. 21's on-time condition) stays open for the
supervisor.
- *Rejected:* the inclusive "last day" of D178's finish chip (EF − 1). It's a display choice, and
  it would call every milestone that finishes on its planned day late.

**D210 · The reward's c and V use the milestone's share of the budget (2026-11-29).** This makes
D188 precise. For the reward:
- cᵣ = floor(accepted price × milestone share_bp / 10000);
- V = floor(slot median × milestone share_bp / 10000).

A bid prices the whole project, so its part for one milestone uses that milestone's share of the
budget. §9.12 says "V_i = median … × milestone share", and §9.12.1 row 3 multiplies both bids by
0.2, M2's share, while the split is 60/40. The member's split share sets only the payout base
(cᵢ = floor(A × split bp / 10000)), as D9 item 5's "two different c values" requires.
- *Rejected:* the member's split share, which would turn row 3's 720,000 / 840,000 into 432,000 /
  504,000 and break the mandatory 75,854.

**D211 · The slot median for V is exact, and V is floored once (2026-11-29).** §9.12's V is the
median eligible bid for the member's slot at formation × the milestone share (D210). With an
even number of eligible bids, the median is the mean of the middle two, which can end in half
a paisa. The release reads the eligible bids from the confirmed run's candidate snapshot and
passes the median as an exact `Decimal`. The payment policy then floors V = median × share /
10000 exactly once (§9.12.1: "conversion to paisa happens once per amount").
- *Rejected:*
  - flooring the median first: two roundings, and a 90 % milestone can lose a paisa;
  - the lower middle value: not the median.

**D212 · `POST /disputes` in Phase 10, and items 6 and 8 in one commit (2026-11-29).** D189 gives
the hold one opening path, used two ways.
- `POST /disputes` with `MILESTONE_QUALITY` is the project's client on a SUBMITTED milestone. A
  member asking for it is refused (403).
- `PAYMENT_SPLIT` through `POST /disputes` is a member of the milestone's split objecting to a
  PROPOSED split: exactly `/splits/{id}/object`, found by milestone, without `If-Match`. The lead
  proposes again instead of objecting (403).
- The other §7.8 categories are 422, "arrives in Phase 12". Admins never open one (403).
- Both routes count against `ratelimit.dispute` (5 a day).
- The split objection opens the dispute hold, so items 6 (splits) and 8 (the hold) are built and
  committed together.
- *Rejected:* letting any member open MILESTONE_QUALITY (§2.2 allows members to open disputes, but
  D189 names only these two paths for Phase 10; the rest is Phase 12's workflow).

**D213 · "Sent once" is stored, not inferred (2026-11-29).** D192 sends the 2-day auto-approval
warning once, and waiting-for-funding once.
- **The warning:** `milestone_submissions.warned_at` (a column added to `0017_money`, which is
  not merged yet) is stamped in the same SYSTEM transaction as the notification and its email.
  `lifecycle.expire` warns rounds that auto-approve within 48 h (§9.11's window, the same constant
  as the risk) and skips rows another worker holds (`SKIP LOCKED`). Once per round: a resubmission
  is a new round and is warned again.
- **Waiting for funding** (in-app only, D192) is sent after an approval leaves a successor ready
  but unfunded, through `notify_once` with the milestone's link and no time limit.
- *Rejected:* `notify_once` for the warning. It finds the earlier in-app row, so a client who
  switched the in-app notice off but kept the email would be emailed on every run of the job.

**D214 · Who hears about a dispute (2026-11-29).** D192 says "dispute opened (parties in-app and
email; admins in-app)" and "split objection (lead; in-app)".
- **A split objection:** the lead and the client get `SPLIT_OBJECTION` (in-app). The other
  parties (the remaining members) get `DISPUTE_OPENED`, in-app and by email. The objector gets
  nothing. Nobody is told twice.
- **A quality dispute** (the client's): every active member gets `DISPUTE_OPENED`, in-app and by
  email; the client, who opened it, gets nothing.
- **Admins** get `DISPUTE_OPENED` in-app for both, linking to `/admin/disputes/{id}` (Phase 12's
  page). A job does this (`dispute.notify_admins`, queued after the commit; 2 minutes, one
  retry, idempotent per admin and dispute), so a request never waits on the number of admins.
  The first full run timed out an objection with hundreds of test admins. If queueing fails,
  only the admins' notice is lost and the dispute stands.
- The client is added to the split objection's recipients (the plan's table already names "lead
  and client"): an objection freezes the client's escrow, so they need to know.

**D215 · The client's "Awaiting your approval" has its own read (2026-11-29).** D193 puts it on
the client's dashboard (screen 9), which spans projects, so the project dashboard can't carry it.
- `GET /me/awaiting-approval` (clients, `milestone.review`): the client's PENDING submissions on
  IN_PROGRESS projects, soonest `auto_approve_at` first (at most 50), with `server_time` for the
  countdowns (D199).
- The wallet card reads `GET /wallet`; the developer's "Earnings this month" reads
  `GET /me/earnings` `month_paisa`.
- *Rejected:* adding the list to `GET /projects/mine` (it would make every project list query
  the submissions).

**D216 · The earnings figures (2026-11-29).** D191 leaves the exact sums open.
- **available** = the developer's wallet balance.
- **pending** (`pending_is_estimate` always true) = Σ over FUNDED escrows of unpaid milestones on
  the developer's active IN_PROGRESS teams of ⌊A × share / 10000⌋. The share comes from the
  AGREED or OVERRIDDEN split, otherwise from the §9.13 suggestion. Rewards and reductions are left
  out because they aren't known until the review. FROZEN escrows are left out: a dispute decides
  them.
- **month** = Σ (payment + reward) of the developer's payouts dated in this Asia/Dhaka month.
- **history** = the developer's payouts, newest first (time, then id; D140), filtered by project
  and by Asia/Dhaka dates (inclusive). "from" after "to" is a 422.
- **The CSV** has the same filters and no cursor, at most 5,000 payouts. Columns are Date (Asia/
  Dhaka), Project, Milestone, Type (Payment or Reward) and Amount (BDT, "12500.00"). Every text
  cell is made formula-safe (`app/core/csv_safe.py`).
- Payouts are read through the developer's own web session (RLS `developer_id`), so a former
  member keeps their history. The names and the estimate are read as SYSTEM.

**D217 · The money screens read the payments overview (2026-11-29).** D193 says the Milestones
tab reads its escrow state, submission and countdown "from the plan response". Every fact comes
from `escrow.project_money` either way (D199), so the screens read them from
`GET /projects/{id}/payments` instead of a second copy in the plan.
- **Each milestone gains** `submission` (the pending round: id, round, submitted, auto-approves
  at), `frozen_reason`, `revision_count` and the caller's `can_submit`, `can_review` and
  `can_open_dispute`. These sit beside `can_fund` and are computed by `submissions.may_submit`,
  `may_review` and `may_dispute`, which are the write paths' own conditions. A test checks each
  flag against its write.
- **Payouts are role-shaped:** the client and admins get `PayoutForClient` (everything, with the
  policy); a member gets `PayoutForMember` (their own in full; a teammate's share, base and case
  only). Every payout carries its `milestone_id`.
- The plan keeps the dates and progress. The Milestones tab joins the two responses by milestone
  id.
- *Rejected:* `ForecastNode.money` (it would duplicate the payments overview, and the plan is
  cached for the forecast, not for flags).

**D218 · The money screens' smaller choices (2026-11-30).** Item 11 follows the plan, with these
choices:
- **Submit milestone** takes what was delivered. `evidence_ids` is sent empty: the milestone's
  task evidence is already on its tasks, and D173 makes evidence optional. A picker can come
  later without an API change.
- **Dialogs stay centred dialogs on phones** (full width less 16 px gutters, scrolling body).
  Bottom sheets are not used, because the shared `Dialog` already meets the 375 px checks and
  one pattern is simpler.
- **The approval's confirmation is the toast** ("Payment released", or "Approved" with the hold
  explained). There is no extra animation, which keeps reduced motion trivially right.
- **Rounds and splits load on demand:** a milestone's rounds when "Rounds" is opened, a split
  only for milestones still in play.
- **The Start dialog:** switching the bonus pool changes the amount, so it starts a new intent
  (a new Idempotency-Key). The server refuses a reused key with another body.
- **`can_fund` doesn't look at the wallet** (D217). The fund and start dialogs show the
  shortfall with "Add money" prefilled.
- **Dashboards:** the client gets a Wallet stat and "Awaiting your approval"; the developer gets
  "Earnings this month".

**D219 · The stage-2 seed's money history, as built (2026-11-30).** D204 holds, with three
changes found while building it.
- **The second React bid is Nadia's** (৳32,000), not two bids from experienced developers. No
  experienced seed developer besides Arif and Nusrat has React, and giving one React would
  change the golden reputations. Nadia is a newcomer, so she first passes the Inventory React
  slot's role assessment with a real attempt, exactly as a newcomer must before bidding. Her bid
  is then eligible, and the slot median is (৳20,000 + ৳32,000) / 2 = ৳26,000 > Arif's ৳20,000:
  the on-time, 5-star Requirements pays Arif a reward. The seed asserts that formation still
  picks D154's team.
- **The UI design split is agreed by silence:** Arif proposes 60/40 on day 5 and it becomes
  AGREED when the 72-hour window closes on day 8. Nusrat agreeing herself would be activity
  after day 3, and INACTIVE_MEMBER (8 days) would no longer hold.
- **The history runs through the money services**, and the D154 SYSTEM shortcut is gone:
  - Requirements is submitted and approved with 5 stars on day 3;
  - UI design is funded on day 3 and the Inventory API on day 4;
  - UI design is submitted on day 7 and changes requested (one revision), resubmitted on day 8,
    approved with 4 stars after the split is agreed;
  - the Dashboard frontend is funded on day 8.

  The day-12 risk set, the forecast 25 (+2) and the health are unchanged; `BUDGET` stays quiet
  (D205). The seed asserts one AGREED and one DEFAULT_APPLIED split, a reward, and a clean
  `ledger.verify`.
- **Timing:** on this laptop the stage-2 seed takes about 63 s inside the test container. That
  is mostly Phase 9's task history; the money adds about 7 s. This machine runs roughly twice as
  slow as the one where the 28 s figure was measured, so the 30 s target is measured on Taeen's
  machine at the gate. If it fails there, the fix is to speed up the task history, not to cut the
  money history.

**D220 · Members see the bonus pool's funded amount only (2026-11-30).** D181 says both "bonus-pool
amounts are visible to every participant" and "a member never sees a teammate's reward". The
money privacy scan found the two clash. When one teammate is rewarded, the pool's rewards total
is that teammate's reward, and so is what remains (funded − remaining). Spec intent and security
come first (sealed bid prices, D130), so:
- a member's `bonus_pool` has `funded_paisa` only; `rewards_paisa`, `returned_paisa` and
  `remaining_paisa` are null (the Payments tab shows "Bonus pool funded");
- the client and admins keep every figure;
- a member still sees their own reward on their own payout.
- *Rejected:* hiding the totals only when one member was rewarded. Whether a field is present
  would itself say something, and two rewards with a known split can still be worked out.

**D221 · A lock cycle between two money writes is a clean "try again" (2026-11-30).** The
concurrency tests found that two transactions posting to the same two new wallets in opposite
orders can deadlock.
- **Why it happens:** the definer creates an account on first use (D203), and an unfinished
  insert makes the other transaction wait outside the per-posting lock order.
- **Effect:** PostgreSQL aborts one, so money is never wrong, but that caller got a 500.
- **Exposure:** small. No service posts this pattern (deposits post once per transaction; a
  release pays one project's members); the nearest real case is two simultaneous first payouts
  to developers who are on both teams.
- **The fix:** `ledger.post` turns `40P01` (deadlock) and `40001` (serialization) into 503
  `DEPENDENCY_UNAVAILABLE`, "Another payment was being made at the same moment. Nothing was
  charged; please try again." Everything rolled back, the Idempotency-Key reservation too, so
  the client's retry with the same key is safe.
- **The tests:** opposite entry orders within one posting never deadlock; opposite orders across
  two transactions either both commit or one is refused cleanly and succeeds on retry, with
  exact balances.
- *Rejected:* pre-creating accounts in a separate committed transaction (a second definer
  function and a migration change for a rare case), and retrying inside the service (an aborted
  transaction can't continue, and replaying the whole write belongs to the caller with its key).

**D222 · Phase 10 gate preparation on the native Linux laptop (2026-11-30).** The Phase 10 E2E
had never run (the WSL laptop's Chromium is too slow, as in Phase 9). Run here, it found two real
UI bugs and four test faults. Each was fixed at its cause:
1. **Lost success messages (UI).** The payments hooks' `onSuccess` awaited the refetch of
   everything a money action changes. The fresh data removes the control that started the action
   (a funded milestone loses "Fund escrow"), and TanStack Query drops the callbacks passed to
   `mutate()` once that component unmounts. So "Escrow funded", "Milestone submitted" and the
   other toasts never showed, and the dialog's own cleanup never ran. `useRefresh` now starts the
   refetch without awaiting it: the mutation settles while the caller is still on screen, and the
   fresh data replaces the control a moment later. A second click before that is refused by the
   server (409), so money safety doesn't depend on it.
2. **"Reward u" showed a raw decimal (UI).** Policy details printed Eq. 22's exact paisa
   (`20136.5878…`). It now shows the amount floored to the paisa, as paid (৳201.36), and q and ε
   are cut to four decimals for display (the server keeps the full values). Both helpers read the
   digits as text, never through a float, and are unit-tested.
3. **Test faults:**
   - `startedProject()` deposits exactly the start quote, so the client's wallet was empty when
     the test funded two more milestones. The app rightly refused ("৳18,000 short"); the test now
     deposits the two milestones' quoted amounts first.
   - The layout checks measured a dialog while it scaled out (44 px buttons read 43 px). They now
     wait for finite animations to finish, as Phase 9's do before axe.
   - The test checked the visually hidden 5-star radio; a person clicks the star, its label, so
     the test does too.
   - Two locator fixes: the payout rows are found through the list's accessible name
     ("Payouts", added to `PayoutBreakdown`), not every `li` containing "% share".
4. **Layout check (`e2e/layout-checks.ts`):** the content of a closed `<details>` is laid out but
   not shown, so it read as text overflowing its card. Closed details are skipped, and the test
   opens "Policy details" and checks the layout with it open, so the open state is still checked.
5. **Dates without stand-ins:** the Check-ins tab printed the week start and the Tuesday deadline
   in the card descriptions, and the review panel printed when a round was submitted. They
   change with the day the test runs; each is now a `[data-volatile]` span, like every other date
   (D178 item 5).

`phase10.spec.ts` then passed on Chromium, Firefox and WebKit. The 84 new baselines (14 screens,
light and dark, 390, 768 and 1440 px) were created here and reviewed by eye. Creating a
baseline needs two identical captures within 5 s, and a few long pages took 2.5–3.6 s per capture
on this laptop, so those were created on a second try. Checking against a baseline takes one
capture, so the gate is unaffected.
6. **Two lists sorted on a random id (found by the full visual run):**
   - the contribution split and the payouts listed people by member id, so names came out in a
     different order on every run. They are now sorted by name, then id (D140);
   - the client's wallet lines: the start posts the bonus pool and the first escrow in one
     database transaction, so both share one `at`, and the entry id decided their order. The
     wallet now sorts by time, then ledger kind (the enum's order), then entry id; the cursor
     carries all three. A test checks the order and pages through the tie one line at a time.
7. **Baselines Phase 10 changed, reviewed by eye:** the developer home (the "Earnings this month"
   card), Settings (the new money notification rows), the assessment screens (the Gantt date
   axis is now masked), the payments screens (names in order, the wallet order). Five homepage
   section images moved by 1 px; Phase 10 touches no homepage or shared UI code, so those were
   not taken. All 42 changed images matched again on fresh data.
8. **Gate attempt p10a, step 9 (coverage):** every backend test passed, but
   `app/services/ledger_verify.py` (a security-critical module, ≥ 95 %) was at 88.8 %. The shared
   fixture posts to the ledger without `escrows` rows, so "G ≠ fee + paid + refunded + remaining"
   was never reached, and `verify()`'s alert path and `latest()`'s empty case were never run. Three
   tests now drive them, each inside a rolled-back transaction (the D222-style rule that no broken
   row may stay for the gate's later `ledger.verify`): an escrow whose money doesn't add up; a
   failed run that records itself, raises one alert per problem and tells admins once (not again
   while the alerts are open); `latest()` before any run. The module is at 100 %. The bar was not
   lowered.
9. **Gate attempt p10b, step 12 (frontend coverage):** from Phase 10 the frontend minimum is 75 %
   for every measure (`coverage_thresholds()`), and functions were at 73.7 % and branches at
   72.4 %. The least-tested code was Phase 10's own money UI and Phase 9's task panel. Real tests
   were added, not a lower bar: `features/payments/actions.test.tsx` (the review panel's approve
   with a note and a held payment, request changes and its validation, the dispute with its
   20-character claim, fund and submit refusals, the rounds list, the split panel's propose,
   propose again with the version, a stale version, the objection, a refused agreement, agreed
   and withdrawn splits), `features/workspace/taskDrawer.test.tsx` (loading and error states, the
   moves with reasons, dependencies, evidence as plain links and files, adding evidence with
   field and general errors, the lead's edit and delete) and `taskForm.test.tsx` (create with its
   validation, edit with `If-Match`, the server's errors). Frontend coverage: functions 77.1 %,
   branches 75.3 %, lines 82.7 %; 755 tests pass.
10. **Gate attempt p10c, step 11 (API contract):** schemathesis sent `display_name` = a tab + 80
    characters (81 as sent) to `PATCH /me`, whose contract says `maxLength` 80, and got 200.
    Every request body strips surrounding whitespace (`StrictRequest`'s `str_strip_whitespace`)
    before the length check, so any length-limited text field accepted more than its published
    contract allows. Phase 1 code; a random input found it only now. **Fixed in one place, the
    D179 way:** `StrictRequest`'s before-validator now refuses a string longer than the field's
    declared `max_length` as sent (`declared_max_length()` reads `Field(max_length=…)` and
    `StringConstraints`; list fields, where `max_length` counts items, are untouched). Unit tests
    cover both kinds of declaration, the boundary, and lists. 1,309 unit tests and the 93
    registration and profile security tests pass.
11. **Gate attempt p10d, step 11 (API contract):** for `POST /me/external-reviews` schemathesis
    made the `file` part a boolean and reported the 201 as "invalid data accepted". A multipart
    part is bytes: the "boolean" went out as a file part holding the text `False`, an ordinary
    5-byte text upload, so the server was right to accept it. No API change. **The contract test
    now skips only the "invalid data is rejected" check, and only when a multipart body is
    invalid solely through the type of a file part** (`_invalid_only_in_file_parts` re-checks the
    body against its published schema with each file part replaced by a placeholder file). A
    missing file part, any other field out of its rules, raw bytes in a non-file field, and every
    other check (no 5xx, documented statuses, response schemas) still apply in full. All 75
    contract cases of the four multipart endpoints pass.
12. **Gate attempt p10e, step 11 (API contract):** `GET /me/earnings?from=0001-01-01` gave a
    500: midnight of that day in Asia/Dhaka is still year 0 in UTC, which the database driver
    can't encode (`to=9999-12-31` would fail the same way, as the next midnight doesn't exist).
    `GET /admin/assessments?from=0001-01-01T00:00:00+05:00` had the same latent fault. Both are
    valid dates, so the answer is a 200, not an invented 422. **Fixed in one place:**
    `app/core/clock.utc_bound()` turns a query bound into UTC and clamps an instant outside years
    1–9999 to `EARLIEST`/`LATEST`. No stored time lies beyond either, so each filter returns
    exactly what it would if the bound could be sent. Earnings uses it for both day bounds (the
    end of 9999-12-31 is `LATEST`), and the admin attempts list for `from`/`to`. Unit tests cover
    the edges and naive times; the earnings and assessment API tests cover the widest range and
    the empty ones; the failing fuzz case passes.
13. **Gate attempt p10f, step 13 (E2E):** the Phase 8 flow (FR-INV-1..5) still confirmed the
    start in the Phase 8 `alertdialog` with "Start project". Phase 10 (D184) made the start a
    funding step: a `dialog` showing the quote with "Start and pay ৳…", paid from the client's
    wallet, which in this flow was empty. The spec was stale; the product is right. It now adds
    the quoted total through the real deposit route as setup (as `stateful-screens.ts` does) and
    confirms "Start and pay". It passes; no other spec used the old dialog.
14. **Late-step preflight p10g, step 15 (visual):** `workspace-checkins` drew 96 px shorter on a
    Tuesday than its Monday baseline. Under D145 a member is expected from the first Monday on or
    after joining, so a team formed on Monday owes check-ins that week and one formed on Tuesday
    doesn't. The screen depended on the weekday the run happened on. It also exposed a Phase 9
    copy bug: with nobody expected yet the card said "Everyone has checked in." under "No
    check-ins yet". **Fixes:** (a) `this_week.expected_count` (additive response field: members
    expected this week); the card says "Nobody is due yet. Members check in from the first Monday
    after they join." when it is 0, and "Everyone has checked in." only when every expected
    member posted. (b) Test-only route `POST /__test__/projects/{id}/team-joined` (like the
    invitation-expiry route) moves the active members' join time; the visual scenario sets it 8
    days back, so the screen shows "Still to check in" on any weekday, as the backend feed test
    already did by SQL. API test for the 0 case and the route's 404; two component tests.
15. **Phase 11 starts before Phase 10's gate passes (Taeen, 2026-12-01).** A recorded exception
    to strict phase order (§0.1), because of the Demo 2 date (7 December). Every gate step up to
    E2E had passed and the remaining failures were fixtures, not Phase 10 behaviour. Raisa
    branches `phase-11` from `origin/phase-10`, merges `origin/phase-10` at the start of every
    session, and sends Phase 10 problems back to `phase-10` instead of fixing them on her branch.
    Later Phase 10 gate fixes stay items of D222, so Phase 11's decisions start at D223 with no
    collision. **The Phase 11 gate still waits for Phase 10's:** it runs only after `phase-10` is
    merged into `main` and tagged, and `main` is merged into `phase-11`. Rejected: waiting about
    four hours for the pass (Demo 2 time), and branching from `main` (Phase 11 needs Phase 10's
    code).
16. **Late-step preflight p10h, step 18 (phase checks):** `ledger_check` reported one milestone
    (a backend-test project with a dispute decision) as "client paid ৳24,000 ≠ fee ৳1,200 +
    payments 0 + refunds ৳9,120". The missing ৳13,680 was the two members' shares of the dispute
    decision. `payouts.dispute_partial` pays members straight from escrow without a `payouts` row,
    by design, and `ledger.verify` already counts those entries as paid (0 mismatches). The
    checker summed member payments from `payouts` rows only. **Fixed in the checker, not the
    money:** `dispute_shares()` adds the members' DISPUTE_PARTIAL entries (any user but the
    client; the client's share stays a refund) to the payments. Every other comparison is as
    strict as before. Unit tests cover the dispute shape and the five postings that must not
    count; the check passes on the same database (every milestone and the totals reconcile).
17. **Gate attempt p10k, step 7 (dependency audit):** advisories published on 2026-12-01 made
    `npm audit` report 1 critical (`cross-spawn` 7.0.0–7.0.6, command injection on Windows), 1
    high (`react-router` ≤ 7.18.4: SSR route-manifest DoS and a prototype pollution in its
    vendored turbo-stream) and 9 moderate (`vite` 6.4.4 `server.fs.deny` bypass, `fast-uri`,
    `minimatch`, `typescript-eslint` ≤ 8.72.2). **Updated within the same majors, exact pins
    kept** (D15: npm 10): `react-router` 7.18.7, `vite` 6.4.6, `typescript-eslint` 8.74.0; the
    transitive `cross-spawn` and `fast-uri` through `npm audit fix` (lockfile only). `npm audit`
    reports 0 at every level. The newer `typescript-eslint` reports 12 deprecated calls under
    the existing `no-deprecated` rule; the code was changed, not the rule: Zod's `message`
    option → `error` (9 places), Framer Motion's `staggerChildren: x` → `delayChildren:
    stagger(x)` (3, same timing; the library's `stagger` imported as `staggerBy` beside the
    tokens' `stagger` object). Lint, types, 757 frontend tests and the build pass.

## Phase 11 — reviews, review integrity, reputation updates, post-mortem (Raisa)

Decisions D223–D243 were made by Taeen and Raisa before planning (the Phase 11 start prompt, Step
5, decisions 1–21, in order). D244 onward are Raisa's own choices while building, each open to
overrule. All dated 2026-12-01 unless noted.

**D223 · Phase 11's scope edges.** Built now: the review window, the three review kinds with
category scores, blind reveal, immutability, contests; `milestone_ratings`, `reviewer_trust`, the
§9.14 rules, R1–R4, B1–B3 and SELF_DEALING with `integrity_flags` and `integrity.scan`;
`reputation.update_project` (PLATFORM history from real evidence, then the engine) and
`client_reputation`; completion (`REVIEW_WINDOW → COMPLETED`, members COMPLETED, reservations
released); the post-mortem; client analytics (28, last); attack injection, the E4 smoke and the
reputation consistency script. Screens: Reviews (40), Post-mortem (41), the reputation page's
PLATFORM explanations (16), the client rating on project details (11) and on the client's public
card, client Analytics (28). Not again: Phase 10's `IN_PROGRESS → REVIEW_WINDOW` and the bonus
pool return (`payouts.finish_if_all_paid`, once). Phase 12: the flag queue screen 47 (its nav
marker moves from `phase: 11` to `phase: 12`), confirming/dismissing flags, deciding contests,
UNFAIR_REVIEW, "remove review", the recalculation endpoint (Phase 11 leaves service functions,
D235). Phase 13: GitHub code reviews and merged PRs count 0, said so ("GitHub evidence arrives
later"). Only client analytics may move to Demo 3 (§17.0).

**D224 · Who reviews whom, and when.** The window opens when the project enters REVIEW_WINDOW
(hooked into `finish_if_all_paid`'s transaction): `review_window_opens_at`, `closes_at = opens +
review.window_days`, "Review window opened" to participants, the expected review list.
Participants are the client and the members ACTIVE when the window opens (replacements included);
members who left or were removed neither review nor are reviewed and get no PLATFORM record for
the project (their payouts stand). Expected pairs: client → each developer (`CLIENT_TO_DEV`); each
developer → each teammate (`DEV_TO_DEV`) and → the client (`DEV_TO_CLIENT`); never oneself; a pair
off the list is refused. Categories, integers 1–5, all required, plus `overall` 1–5 and an
optional plain-text comment ≤ 2000: CLIENT_TO_DEV communication, quality, timeliness; DEV_TO_DEV
collaboration, reliability, help; DEV_TO_CLIENT clarity, fairness, timely_approvals. `scores` is a
typed object per kind in the API (never a free map); the service writes the jsonb. One review per
(project, reviewer, reviewee), a second is 409. Writes only while the window is open, by the
reviewer, `ratelimit.review`; after the close 409 `INVALID_STATE`. Completion (§8 "after reviews
or 7 days") when every expected review is in or `lifecycle.expire` finds the window closed, in
one transaction: project COMPLETED, team COMPLETED, ACTIVE members COMPLETED, their CONFIRMED
reservations RELEASED (§9.17), audit; `reputation.update_project` enqueued after commit. REVIEW_WINDOW
projects already in a database get window dates in the `0018` backfill (opened at migration time).
Workspace writes still stop at REVIEW_WINDOW (D142); reviews and contests are their own routes.

**D225 · Blind reveal and immutability.** Two fields as §7.7: `visibility` (HIDDEN, VISIBLE) and
`status` (ACTIVE, CONTESTED, INVALIDATED); every new review is HIDDEN and ACTIVE. **Reveal all at
once** when every expected review is in or the window closes (§17 Phase 11's rule, more specific
than §8's "both sides submitted"; it makes a revenge review impossible). Nobody sees a hidden
review, not its reviewee or the client: the reviewer sees their own, read-only, and "N of M
submitted"; RLS enforces it too. No Phase 11 route shows a hidden review to an admin (counts
only). Reveal and completion happen in the same transaction, so contests, the post-mortem and the
reputation update all follow COMPLETED. A trigger rejects UPDATE of `scores`, `overall`,
`comment`, `reviewer_id`, `reviewee_id`, `kind`, `project_id` even for the migrator; only SYSTEM
changes `visibility`, `weight`, `flags`, `status`; DELETE is refused (removal is INVALIDATED,
Phase 12). Reveal is idempotent and notifies "Reviews revealed" (participants, in-app).

**D226 · Contests.** The reviewee may contest a VISIBLE review about them within
`review.contest_days` (14) of the reveal: `POST /reviews/{id}/contest`, reason 20–2000, optional
evidence ids (this project's files or task evidence, ≤ 10), one per review. Status → CONTESTED,
weight 0 until decided (§9.14 rule 6), and `reputation.update_project` re-runs for the project.
Deciding (ACTIVE or INVALIDATED, each re-running the update) is Phase 12's: Phase 11 writes
`decide_contest(review_id, outcome, reason, admin)` with tests and no route. "Review contested"
goes to the reviewer and admins only (§12 lists "participants" for the three review events; only
these two need to act — a narrower reading). The reviewer never sees the evidence.

**D227 · `milestone_ratings`.** One append-only row per decided submission with a rating (APPROVED
or AUTO_APPROVED, the latter 4): `client_id`, `developer_ids` = the milestone's split members at
approval (D187), `rating`, `at = decided_at`. Written by Phase 10's approval path in the same
transaction from now on, plus a `0018` backfill. They are §9.1.1's internal slots in approval
order, followed by the project-end CLIENT_TO_DEV overall, each `(r − 1)/4`. RLS: never blind (the
team saw it at approval), so readable by the project's participants, the client and admins; SYSTEM
writes. This reads §14.15's "reviews" row as always-visible for milestone ratings.

**D228 · The §9.1.1 inputs from real evidence.** `services/reputation_inputs.project_record(project,
developer)` builds a `ProjectRecord` and upserts the PLATFORM `reputation_history` row, unique per
(developer, project) by a partial unique index on `project_id`. `domain` = the slot skill's
domain; `client_key` = the client's user id; `t_days` = first assigned milestone's `actual_start`
to last assigned milestone's `actual_finish` (assigned = in its split, D187), calendar days, ≥ 1;
`T_d` = `deadline_days` (A2 clips in the engine). Γⁿ (§9.1.4, pure, `algorithms/communication.py`):
`checkin_on_time_ratio` over D145's expected weeks (none expected → 1); `reply_score` from the
median `comment.replied` response time to comments that mention them (≤ 24 h → 1, linear to 0 at
72 h, none → 0.5); `claims_match` (DONE not reopened / DONE, with "work started on or before the
promised date" = first assigned milestone's `actual_start` + a 2-day grace constant, D63; the
combination is D244); `R_comm` = the trust-weighted, integrity-filtered CLIENT_TO_DEV communication
category; `Γⁿ = 0.6·E_comm + 0.4·R_comm`, or `E_comm` without a usable client review. Γₘⁿ
(§9.1.5, pure): `peer` = the trust-weighted mean of normalised DEV_TO_DEV overalls after §9.14;
`help = min(1, (blockers_answered + code_reviews_given)/8)`, code reviews 0 until Phase 13;
`Γₘⁿ = 0.8·peer + 0.2·help`, or `0.8·0.5 + 0.2·help` without peer reviews. Internal slots per D227,
weighted per D245; external slots = admin-verified external reviews dated inside the project
period (A8). Every number `Decimal`, 4 places.

**D229 · Reviewer trust and §9.14's rules, pure in `algorithms/`.** `reviewer_trust` from Phase 6's
`trust.py` with real inputs: account age, completed projects, verified (D246),
`consistency_history` (share of past reviews not INCONSISTENT; 1 for a first), × 0 confirmed
colluder, × 0.5 open flag; stored per user with components, refreshed by `integrity.scan` and
before each reputation update. Rules, each its own function with boundary tests: (1) participants
only (at write); (2) one client, one voice per developer over 12 months: that client's PLATFORM
CLIENT_TO_DEV overalls for the developer from projects completed in the prior 12 months collapse
to their mean (older history rows are not rewritten); (3) consistency: the client's normalised
timeliness and quality vs Eq. 11's `1 − min(t/T^d, 1)` and Π̂ (mean over the developer's payouts
of `1 − q`, D188); `|diff| > consistency.threshold` → × 0.5 and INCONSISTENT, `> 0.6` with a 1 or
5 rating → also a CONSISTENCY flag; (4) peer outlier: > 0.4 from the team median for the reviewee
with no comment → × 0.5 and OUTLIER; (5) trimmed weighted mean at ≥ 5 values (top and bottom 10 %,
at least one each); (6) open-flagged or contested → weight 0; (7) Bayesian smoothing
`(m·μ + Σw·r)/(m + Σw)`, `trust.bayes_m`, display only, never in the engine. Each review stores
its final `weight` and `flags`. Participants' explanations stay neutral about integrity flags:
rule 3/4 reductions say why plainly; a reduction from an open flag says only "counted at reduced
weight while it is being checked"; admins see everything (Phase 12). A test asserts no
participant response names an integrity rule.

**D230 · Integrity rules (§9.15) in `algorithms/integrity.py` with NetworkX.** NetworkX (spec §3,
"collusion graphs") is added to `requirements.in`, pinned exactly to a release ≥ 14 days old, via
`make lock`; the only new dependency. B1 and SELF_DEALING use `devices_seen.fingerprint_hash`
(`sha256(user agent[:256] | /24)`, comparable across users, coarse). New bids record a keyed
HMAC of the /24 (IPv4) or /48 (IPv6) prefix (never the raw IP; key from the environment, §14.12);
older bids have none and the rule says so. Payment methods are simulated (D39) with no fingerprint,
so SELF_DEALING uses device and phone pattern only (D248) and says so. R3: the directed graph u →
v when u's ratings of v average ≥ 4.5/5 over 12 months; SCCs of 3–8 accounts where ≥ 80 % of each
member's given ratings stay inside and the mean is ≥ 4.5. Flags are explanations, not verdicts:
rule, subject ids, `details` (counts, R3's edges), status OPEN; an open flag halves the reviewer's
trust; only Phase 12 confirms (× 0) or dismisses (restore). An open flag for the same rule and
subjects is refreshed, not duplicated (D190). `integrity.scan` (10 min, 1 retry; 02:00 Asia/Dhaka;
and on review submit, debounced the D165 way) runs every rule, refreshes `reviewer_trust`, and
notifies admins once per new flag. Each rule fires on its injected pattern and not on clean
simulator data (D237).

**D231 · Client reputation.** `avg_rating` = trust-weighted mean of normalised DEV_TO_CLIENT
overalls (shown as stars, Bayesian-smoothed for display); `on_time_approval_rate` = share of the
client's decided submissions the client decided within `pay.auto_approve_days` (an auto-approval
is not on time); `dispute_rate` = disputes against the client's milestones / milestones;
`completed_projects`. Recomputed in `reputation.update_project`. Shown on project details ("Client
rating 4.3 out of 5, from 3 completed projects", or "New client") and in the client's analytics;
plain words, no "A · B" strings (§13.10).

**D232 · `reputation.update_project` (§11).** Enqueued after commit on COMPLETED, on a contest
filed or (Phase 12) decided, and on a flag confirmed or dismissed for one of the project's
reviews. Per COMPLETED member: build the record (D228), upsert the PLATFORM row by (developer,
project), then `recalculate` with the engine (logged by the history/parameter/settings-version key
with the change cap). Idempotent and retry-safe: a second run with the same inputs changes and
logs nothing; a re-run after a contest changes only what the contest changed, with the reason.
The log's `reason` names the project and cause in plain words; `inputs` holds the record's
numbers. "Reputation updated" (in-app) once per run that changed a snapshot. Cached reputation,
profile or marketplace reads are invalidated after commit. Newcomer status follows from the
history rows (crossing `newcomer.threshold` tested). The Phase 6 golden values must not move:
PLATFORM rows only for developers who completed a real project.

**D233 · The post-mortem (`GET /projects/{id}/post-mortem`, screen 41).** COMPLETED projects only,
to participants and admins (404 otherwise; 409 `INVALID_STATE` "available when the project
completes" before). Planned vs actual duration and budget (Σ G funded vs paid to members + fees +
refunds, from the ledger via Phase 10's one-function-per-fact, D199); the milestones table
(planned/actual dates, revisions, rating); critical delays with causes from `forecast_snapshots`
(D151); team changes from `member.left`/`member.replaced` with dates and no reasons (D149); each
member's reputation change with reasons from `reputation_log`. Nothing derived from sealed prices
or another member's reward (D130, D181, D220). Role-shaped responses (`…ForClient`/`…ForMember`)
with a scanning test.

**D234 · Idempotency and order of jobs.** `reputation.update_project` is keyed per project with an
advisory lock per project; `integrity.scan` per run. A contest filed during an update is picked up
by a re-run (the D165 dirty flag), never lost. Tests under RQ's `SimpleWorker` in `tests/jobs`.

**D235 · What Phase 12 calls (service functions now, routes later).** `decide_contest(review_id,
outcome, reason, admin)`; `confirm_flag(flag_id, reason, admin, sanction?)` (trust × 0,
exclusions, re-runs of affected projects); `dismiss_flag(flag_id, reason, admin)` (restore);
`invalidate_review(review_id, reason, admin)`; `flag_effect(flag_id)` (each affected developer's
reputation before and after confirming, from the pure functions, writing nothing; §9.15's
"effect on reputation"). Each audited where it writes, tested, and leaves the ledger untouched.

**D236 · Notifications and evidence.** The D162 catalogue gains: review window opened; reviews
revealed; review contested (reviewer, admins); reputation updated (developer); integrity flag
(admins); "Reviews due in 2 days" only if a reminder is added (in-app). Links: reviews →
`/w/:id/reviews`, post-mortem → `/w/:id/post-mortem`, reputation → `/dev/reputation`. Every new
event type has an activity sentence; no scores or comments in event `data`; who reviewed whom is
not in the feed before reveal.

**D237 · Attack injection, the E4 smoke and the consistency script (the P11 gate checks).**
`algorithms/simulator.py` gains deterministic attack injection with ground-truth labels (fake
accounts, R3 rings, R1 repeat pairs, R2 reciprocal inflation, R4 bursts, B1 shill bids, B2 churn,
B3 captive bidding, self-dealing); ground truth never reaches the UI. `scripts/e4_smoke.py`: a
fixed-seed market with a ring; the attackers' gain with defences on must be < 30 % of their gain
with defences off (§17), with precision and recall per rule (§19 E4); fails loudly. A test per
rule: fires on its pattern, silent on the clean stage-2 simulator market.
`scripts/reputation_check.py`: every PLATFORM row's record recomputed from the database and its
snapshot from the pure functions equal what is stored (4 places), and a second update run adds no
log rows; prints one `reputation-check: …` line.

**D238 · The stage-2 seed (§18.2 items 3–4, §18.4).** "Company website" in REVIEW_WINDOW with
partial reviews, built through the real services under a `FrozenClock`, with a real delay (a late
critical milestone) for its post-mortem, and the last expected reviews left for the demo. One
COMPLETED project with a post-mortem. One R1 flag raised by the real rule over seeded data (Imran
Kabir only if the guards hold). Must not change: the ordering project's eligible bids and D116
team, the golden reputations (D93, D139), the Clinic repair, the homepage figures, Inventory's
risks and money (D154, D219), a clean `ledger.verify`; so the new projects use extra seeded
developers, recorded. Projects stay small; `make demo-reset STAGE=2` < 30 s, fixed at the slow
part, never by writing states directly. `demo_reset.py` clears the new tables (append-only ones in
`APPEND_ONLY`, the rest truncated explicitly if the user cascade misses them).

**D239 · Test-only routes** (D133/D155, `DEVSYNC_ENV=test` only, `assert_no_test_routes`):
`lifecycle.expire` with `as_of` (exists) closes windows and completes projects; run
`reputation.update_project` now; run `integrity.scan` now; move a project to REVIEW_WINDOW
through the real Phase 10 services (submit and approve every milestone). No route changes stored
timestamps or reputation directly.

**D240 · Endpoints §10.2 doesn't list.** Review status (D247), `GET /clients/{id}/reputation`
(signed-in users, safe fields only) and the D239 routes, each in the plan's endpoint table with
schemas, examples and errors; §10.2's names stay exact for the routes it lists.

**D241 · One vocabulary (the D199 rule, for reviews).** `app/core/review_labels.py` and
`features/reviews/labels.ts`, each tested against every enum value: visibility (HIDDEN "Hidden
until everyone has reviewed", VISIBLE "Revealed"), status (ACTIVE "Counts", CONTESTED "Contested:
not counted until decided", INVALIDATED "Removed"), contest status, review kind, the categories as
screen 40 names them, flag rules in plain words, completion states. `can_review`, `can_contest`,
`can_view_post_mortem` from the same `authz.py` policy as the routes, tested per role and state.
One server function per fact (reveal state, "N of M submitted", a member's reputation delta).
Stable human order: reviews by reviewee name then id; flags by rule, time, id; history by
completion then id. Dates stood in (`data-volatile`). Verbs: "Submit review" → "Review submitted";
"Contest review" → "Contest sent".

**D242 · Order of work (Demo 2 first).** (1) migration 0018 and its tests; (2) window, expected
pairs, submit, reveal, completion; (3) pure Γⁿ, Γₘⁿ, §9.14 rules, trust; (4)
`reputation.update_project`, client reputation, notifications; (5) Reviews tab, reputation page
PLATFORM explanations, client rating; (6) post-mortem; (7) contests and the Phase 12 functions;
(8) integrity rules, `integrity.scan`, flags; (9) attack injection, `e4_smoke.py`,
`reputation_check.py`, `phase11_checks`; (10) the stage-2 seed; (11) the Phase 11 E2E, screens,
baselines; (12) client analytics (the only Demo 3 candidate). The gate needs all but item 12's
Demo 3 option.

**D243 · What the gate laptop needs (the D222 lessons).** The E2E waits for each request's
response and for animations to settle, clicks star labels, finds rows by accessible names. New
security-critical modules (all of `app/algorithms/`; the review and integrity services that guard
trust or visibility, added to `CRITICAL_MODULES`) reach ≥ 95 % including failure and alert paths.
Deliberate corruption only inside rolled-back transactions. PROGRESS hands Taeen the exact E2E,
baseline `--grep`s and the `demo-reset` timing to run.

**D244 · `claims_match` combines its two parts as their mean.** `claims_match = 0.5·done_kept +
0.5·started_on_time`, where `done_kept` = tasks they moved to DONE and that were never reopened /
tasks they moved to DONE (none → 0.5, neutral like `reply_score`), and `started_on_time` = 1 if
their first `work.started` is on or before the promised date (D228), 0 if later or never while
they had assigned tasks, 0.5 if they had no assigned tasks. *Rejected:* the product (a single late
start would zero honest DONE claims, a double penalty for one fact) and the minimum (same
problem).

**D245 · How a real internal slot is "trust-weighted".** A milestone rating is one client's single
rating, so a weight cannot change its value without changing its meaning. The weight decides
whether it counts and how much it counts where ratings are combined: a slot whose client weight is
0 (confirmed colluder, open flag or contested, rule 6) is dropped; the project-end CLIENT_TO_DEV
overall enters as rule 2's trust-weighted 12-month mean for that client. Slot values go into Eq. 6
unchanged, as the simulator's slots do (D90). *Rejected:* multiplying a value by its weight (a
trusted 5★ would read as a 4★).

**D246 · "Verified" in reviewer trust.** `verified` = phone and email verified **and** one more
§9.1.3 item: a complete profile or a verified certificate for a developer; for a client, a
verified payment method (clients have no developer profile; the payment method is what Phase 4
already verifies). *Rejected:* a fraction of items (the formula's `0.15·verified` is a switch, and
`trust.Reviewer.verified` is a bool), and phone and email alone (every active account has them,
so it would weigh nothing).

**D247 · Review status folds into `GET /projects/{id}/reviews/pending`.** One response for the
screen: window dates, `submitted_count` / `expected_count` ("3 of 9 submitted"), `revealed`, and
the caller's pending pairs with `can_review`. *Rejected:* a separate `/reviews/status` (two calls
for one fact, and two places to keep consistent, D199).

**D248 · SELF_DEALING's "verified phone prefix pattern".** Two verified E.164 numbers that are
equal except for the last two digits (same country code and number block). False positives: two
people with neighbouring numbers on one family or company plan; acceptable because the flag only
goes to an admin with the evidence, and confirming is Phase 12's human decision.

**D249 · The Reviews tab is shown from REVIEW_WINDOW on.** §13.4 says "when completed", but the
window comes first and reviews are written during it; the tab shows the blind status and the
pending reviews during the window and the revealed reviews after completion.

**D250 · Expected reviews are stored.** `review_expectations(project_id, reviewer_id,
reviewee_id, kind)` is written when the window opens, from the frozen participant list. The
counts ("N of M"), the write guard and RLS all read one table. *Rejected:* recomputing from team
members, because a member who leaves after the window opens would change the list.

**D251 · Open integrity flags are de-duplicated by a key.** `integrity_flags.subject_key` = the
sorted subject ids joined; a partial unique index on `(rule, subject_key) WHERE status = 'OPEN'`;
the scan refreshes `details` and `last_seen_at` of an open flag (the D190 pattern).

**D252 · Bid network hash.** `bids.network_hash bytea NULL` = HMAC-SHA256 of the /24 (IPv4) or
/48 (IPv6) prefix, keyed by a key derived from `SECRET_KEY` with its own label
(`core/netutil.network_hash`). Never the raw address. *Changed while building:* the plan named a
separate `NETWORK_HASH_KEY`; deriving it from the existing, already-required secret gives the same
protection with no new environment variable to provision on every stack.

**D253 · No `If-Match` on review routes.** Reviews and contests are created once and never edited
(§14.11), so there is no version to match; a second create is 409.

**D254 · Reviews are written by SYSTEM after the service's checks.** §14.15 says the reviewer
writes once during the window. The service checks exactly that (reviewer, expected pair, window
open, rate limit) and then inserts through a SYSTEM session, as Phase 10's money writes do; RLS
lets only SYSTEM insert or update `reviews`, `review_contests`, `review_expectations` and the other
Phase 11 tables. The database also refuses a review whose kind isn't the expected pair's or that
isn't HIDDEN and ACTIVE on insert. *Rejected:* a reviewer-own INSERT policy with a "window open"
helper using `now()`: the database clock would disagree with `FrozenClock` in tests and the
seed, and the service's checks would still be needed.

**D255 · Rule 3's comparison, exactly.** Each of the client's two categories is compared with its
own evidence: normalised `timeliness` with Eq. 11's `1 − min(t/T^d, 1)` for this developer and
project, and normalised `quality` with Π̂ (the mean `1 − q` over the developer's payouts in the
project; without payouts only timeliness is compared). `diff` is the larger of the two absolute
differences. `diff > consistency.threshold` halves the weight and marks INCONSISTENT; `diff > 0.6`
also raises a CONSISTENCY flag when the category that differs most was rated 1 or 5 stars (the
"extreme rating"). *Rejected:* comparing the overall score (§9.14 names the categories) and the
mean of the two differences (a wildly wrong timeliness hidden by a matching quality).

**D256 · Rule 2's "12 months" and rule 6's "flagged".** Rule 2 counts the client's CLIENT_TO_DEV
overalls for the developer from PLATFORM projects completed within the 365 days before the
current project's completion (inclusive), collapsed to their trust-weighted mean; the current
project's history row stores that mean as its last internal slot, older rows are never rewritten.
Rule 6 (decision 7): a review weighs 0 while the review itself is contested or named by an OPEN
flag, or while its reviewer has an OPEN flag; the trust formula's × 0.5 for an open flag still
applies to the stored trust (and so to everything else the trust weighs).

**D257 · A PLATFORM row re-scored after a contest is logged as a new revision.** The log's unique
key was (history, parameter, settings version) (D88), so a re-run with *changed* inputs (a
contested review dropping out, D226, D232) would insert nothing and the change would go
unexplained. `reputation_history.inputs_revision` (1 for every existing and SIMULATED row) is
bumped by the upsert when a PLATFORM row's inputs change, and joins the log's key; "Why did this
change?" reads each project's newest settings version, then newest revision. A run with the same
inputs keeps the revision and still logs nothing (idempotent, §17). *Rejected:* deleting and
re-inserting the history row (log rows reference it and are append-only) and a free-text reason
column on the log (the sentences are built from `reason_code` and `inputs`, D95).

**D258 · NetworkX 3.7.** Pinned exactly (`networkx==3.7`, released 2026-09-21, more than 14 days
before it was added; requires Python ≥ 3.12) in `requirements.in` and re-locked with hashes; the
lock gained only NetworkX. Used for R3's strongly connected components (D230). The only new
dependency of Phase 11. It ships no type stubs, so it joins the existing `ignore_missing_imports`
override with rq, apscheduler and zxcvbn (our own code stays strictly typed; stubs would be a
second new dependency).

**D259 · Attack injection and the E4 measure.** `algorithms/simulator.review_market` is a small
review market (30 clients, 80 developers, 60 completed projects, their bids) with its own seed
stream, so the Phase 6 market and the golden values built from it don't change. Each §9.15
attack is injected by its own function with ground truth (`truth`). Detection counts a finding as
a true positive when it overlaps its own rule's injected set, and as a false positive only when it
touches no injected account (a bid churner who bids only on one client is also caught by B3: an
attacker, not a false accusation). **The E4 gain is measured on β**, the review-driven parameter a
rating ring attacks: with the defences on (flagged accounts' ratings weigh 0, §9.14 rule 6) the
ring keeps 0.6 % of the β gain it gets with them off (limit 30 %, seed 2026). P is printed too;
fake completed projects also move client diversity and timeliness, which no rating defence can
undo, and paying for those projects through escrow is the attacker's cost. *Rejected:* measuring
P (it would judge the rating defences by effects they can't reach) and a second simulator module
(the spec names `simulator.py`).

**D260 · Seeded accounts look established.** The stage-2 seed backdates every seeded account's
`created_at` by 420 days. The personas have years of (simulated) history, and without this R4
(< 14 days old with ≥ 3 reviews) would flag every demo account that reviews, and reviewer trust
would treat them all as brand new. Seed-only; nothing in the product changes account dates.
*Rejected:* exempting seeded accounts from R4 (a rule must not know about the demo).

**D261 · The stage-2 seed's Phase 11 part, as built.** New accounts only (D238): the client
Sohel (Sohel Traders) and four newcomer developers, Rina and Omar (Company website) and Kamal and
Lima (the R1 pattern). Each passes the slot's role assessment like Nadia (§4.4), so formation
picks them through the real services. **Company website** (Farzana): Site design is critical and
finishes 2 days late (two forecast evaluations record it), both milestones paid, REVIEW_WINDOW
opened yesterday, 5 of 6 reviews in; Farzana's review of Omar is the live demo step that reveals
everything and completes the project. **R1:** three one-milestone projects of Sohel's with Kamal
and Lima, completed 55, 40 and 25 days ago, Kamal rated 5 everywhere and with no other client;
Lima rates and is rated 4, so neither R1 nor R3 catches her. The first is the completed project
with a post-mortem. The seed asserts exactly one flag, R1 on {Sohel, Kamal}. *Rejected:* Imran
Kabir as the R1 developer (§18.1 suggests him, but he is a golden persona and on Inventory's
team).

**D262 · A scan tells each admin once, with the count.** D230 said "admins are notified once per
new flag". On a database where many accounts share one device fingerprint (the test stack, a demo
laptop: D230's coarseness), one scan can raise hundreds of flags, and a notification per flag per
admin made the scan write tens of thousands of rows. `integrity.scan` now raises every flag and
then sends one in-app notification per admin ("12 new integrity flags to review"), like
`alerts.tell_admins` for ledger alerts (D190). A single flag raised outside a scan (rule 3's
CONSISTENCY flag during a reputation update) still notifies at once. **Known demo effect:** every
account used on one laptop and browser shares a fingerprint, so a client and one of their
developers signed in there can be flagged SELF_DEALING by the next scan; the flag only reaches
the admin queue (Phase 12) and lowers weights until decided. Demo operators sign in as the
developers in another browser or on a second device (a private window keeps the same browser
and network, so the same fingerprint).

*D261, measured (2026-12-01, WSL laptop):* the Phase 11 part of the stage-2 seed takes 12.6 s here
(Inventory takes 11 s); this laptop runs the seed at about half the gate laptop's speed, so
expect about +6 s on `make demo-reset STAGE=2` there (26.6 s before Phase 11). The R1 projects are
completed by the window closing after the client's reviews (`lifecycle.expire`) instead of six
reviews each. If the gate laptop is over 30 s, the largest remaining lever is outside Phase 11:
`notification_prefs.switches` opens a new database session for every notification (~2 s across
the seed); it belongs to Phase 9's code.

**D263 · Admin notices about contests and new flags go out after the commit.** In the full test
suite (hundreds of admin accounts) a contest that told every admin inside the request ran past
the request timeout (504), and the integrity scan held its transaction open while it notified
admins one by one. So, like Phase 10's dispute notice (D214): a contest commits, then queues
`review.contest_admins` (2 minutes, one retry), which tells every active admin once per contest
(`notify_once` on the link `/admin/contests/{id}`; Phase 12 builds that page). The scan commits
its flags and trust first, then tells admins once with the count (D262) in a session of its own.
The reviewer is still told inside the contest's transaction. Failing to queue loses only the
admins' in-app notice; the contest stands and Phase 12 lists open contests. Phase 10's
`alerts.tell_admins` (`test_every_active_admin_is_told_once_per_call`) has the same pattern and
also fails in a full run; it is Phase 10 code, so it is reported to Taeen, not changed here.
The cause, found in testing: `notify` only adds the row, and `notification_prefs.switches` opens a
new connection per recipient (no pooling in the test environment), so a session that tells N
admins sits idle in its transaction until the commit and passes the 10 s idle limit once N is
large. Phase 11's admin loops therefore write each row as they go (a flush per admin, or
`notify_once`, which queries first). Phase 10's `alerts.tell_admins` needs the same flush.

**D264 · Phase 11 gate preparation on the native Linux laptop (2026-12-02, Taeen).** `main`
(Phase 10, PASS) was merged into `phase-11` first; the only conflicts were the logs
(`DECISIONS.md`, `PROGRESS.md`), resolved by keeping both sides. The Phase 11 E2E had not run on
the WSL laptop. Run here on Chromium, Firefox and WebKit, it found one server fault, one UI bug
and one test fault. Each was fixed at its cause; nothing was loosened:
1. **The review-window test route returned 500.** `seed.finish_milestones` read
   `mm.escrow.status` after the session that loaded it had committed (`DetachedInstanceError`),
   so every Phase 11 E2E and visual screen that needs the window failed. The status and the gross
   are now read inside the session. No backend test called the route, which is why the full
   suite stayed green: `test_reputation_update_api.py` now runs it to `REVIEW_WINDOW` from an
   unfunded second milestone (both milestones rated), refuses an unknown project (404) and a
   rating outside 1–5 (422). Lesson for later phases: every `__test__` route gets its own API test.
2. **The E2E clicked the star's hidden text.** `reviewOnScreen` clicked the `sr-only` "5 stars"
   span, which the icon covers, so the click never landed. It now clicks the radio's label, as a
   person does and as Phase 10's flow does, and asserts the radio is checked. (Playwright resolves
   `filter({ has })` inside each label, so the inner locator starts from the page.)
3. **"Contest review" was 36 px tall on touch sizes (UI).** The layout check at 768 px found it
   below the 44 px target (§13.14). The button uses the app's existing pattern for small buttons,
   `min-h-11 lg:min-h-9`.
4. **Phase 10's `alerts.tell_admins` writes each admin's notification as it goes (D263).** It
   held every row until the commit while `notify` checks each admin's preferences on another
   connection, so with many admins the transaction passed the 10 s idle limit
   (`test_every_active_admin_is_told_once_per_call` failed once on Raisa's laptop). A flush after
   each `notify`, as Phase 11's admin loops already do. Behaviour is unchanged: one notification
   per active admin, one commit.
5. **The new screens, reviewed by eye before their baselines were kept (UI).** Three faults:
   - the workspace header said "In progress." during the review window and after completion.
     `statusLine()` now words each state: waiting to start, in progress, "Every milestone is
     paid. Reviews are open until the window closes.", "Completed."; an unknown later state
     (Phase 12's `ON_HOLD`) reads "In progress." until its phase words it;
   - the post-mortem said "Finished in 1 days"; durations use one plural helper;
   - each reputation line repeated its label and numbers ("Performance 59 to 78: Performance
     59 → 78: …"). The line is now the explanation sentence alone, as on the reputation page.
6. **The post-mortem's planned bars were empty without a forecast snapshot.** Planned dates came
   only from the latest monitoring snapshot, so a project that completed before the nightly run
   (the visual test's project, or a very short real one) showed slivers at day 0. When no
   snapshot exists, `post_mortem._baseline_plan` computes them from the milestones and their
   dependencies with the same CPM the plan uses (a plan that no longer computes leaves them
   empty). API test: snapshots deleted → every milestone has planned dates, the first starts on
   the start date and ends after its duration.
7. **A date in two visual baselines moved with the calendar.** The role assessment's "counts for
   this role until" date (pass date + 180 days) was not marked volatile, so the bid sheet and
   assessment screenshots changed every day and passed only because the change stayed under the
   0.1 % pixel tolerance. The date is now `data-volatile`, and the bid-sheet capture applies the
   stand-in like every other screen. Phase 6's baselines are otherwise unchanged.
8. **Gate attempt p11a, step 7 (dependency audit):** an advisory published on 2026-12-02 made
   `npm audit` report 1 high: `ws` 7.0.0–7.5.13 and 8.0.0–8.22.2 (memory exhaustion through
   unbounded automatic pong replies, GHSA-37g9-w4hg-h9qr), reached only through dev tools
   (`jsdom` for Vitest, `lighthouse` and its `puppeteer-core`). **Updated, not ignored:**
   `npx npm@10 audit fix` moved it to 7.5.14 and 8.23.1 (lockfile only, no direct dependency
   changed). `npm audit` reports 0 at every level; pip-audit and Trivy stay clean.
9. **Gate attempt p11e, step 7 (dependency audit):** advisories published after 2026-12-02 made
   `pip-audit` report 30 known vulnerabilities in `filelock` 4.2.1 (fixed in 4.3.0), a
   development-only package that `cachecontrol` pulls in for the audit tooling; it is not in
   `requirements.lock`. **Updated, not ignored:** `uv pip compile … --upgrade-package filelock`
   moved it to 4.3.3 in `requirements-dev.lock` only (no other pin changed); the tests image
   was rebuilt and `pip-audit` reports no known vulnerabilities.
10. **Gate attempts p11c and p11d, step 10 (security suite): a time limit, not a failure.** Both
   stopped at exactly 1,800 s with every test passing. A timed run of the same command at full
   CPU speed (Brave closed, charger connected) took 1,809 s for 834 passed, 0 failed. The time is
   in per-test setup (7–9 s each for the review, contest and post-mortem tests, which build a
   whole project), not in the checks. Phase 10 took 1,499 s for 791 tests. The limit is not
   raised; the setup cost is a decision for the owner (shared setup, or the gate's step-10 scope).
11. **Gate attempt p11h, step 7:** two new HIGH OpenSSL advisories in the Debian base; the images
   were rebuilt with `--pull --no-cache` (D18) and trivy is clean; no file changed. **Attempt p11i,
   step 10:** the time limit again (step 9 passed in 3,594 s of 3,600). Fix, without raising a
   limit or dropping a case: three parametrized tests that rebuilt a whole project for every
   refused input now build it once and send every input in a loop, reporting each input that is
   not refused: `test_strict_review_bodies_and_mass_assignment` (18 bodies),
   `test_ratings_are_strict` (6 ratings) and
   `test_the_review_window_route_refuses_a_rating_outside_1_to_5` (4 ratings). A 422 changes
   nothing, and two of them now also prove it (the pair can still be reviewed, the submission can
   still be approved). This saves 25 project setups, about 180 s in step 9 and in step 10.
   `test_a_changed_total_applies_nothing` stays parametrized: each case deposits money and checks
   the wallet, so sharing its setup would change what it proves.
12. **Gate attempt p11j, step 7:** a new HIGH glibc advisory; images rebuilt with `--pull
   --no-cache` (D18), trivy clean. **Attempt p11k:** steps 1–11 PASS (step 9 3,347 s, step 10
   1,675 s, step 11 1,602 s), then step 12 FAIL: every Vitest test passed but branch coverage was
   74.98% (4,992 of 6,657) against 75%. The threshold is not lowered. Two tests were added for the
   Phase 11 post-mortem tab's untested paths (no delays, reputations still updating, the three
   kinds of team change, a milestone with no dates or rating, a one-day-late badge, the error
   state with Try again): branches 75.4% (5,020 of 6,657).
13. **Attempt p11l:** steps 1–12 PASS (step 9 3,216 s, step 10 1,677 s, step 11 1,620 s), then step 13
   FAIL on one check of 116: `client-payments` at 375×667 (light and dark) scrolled sideways,
   377 > 375. A real layout bug: the page's two grid columns lacked `min-w-0`, so on a phone the
   column grew to the min-content width of a wallet line meant to truncate (project name and
   time). Both columns now carry `min-w-0`, the pattern the other two-column screens use; the
   page is 375 px wide at 375, the viewport check passes, and its six visual baselines still match
   unchanged.
14. **Late-step preflight p11-late, step 18 (phase checks):** steps 13–17 PASS; the reputation
   check crashed with `OverflowError` because 8 COMPLETED projects in the shared test database had
   no `completed_at` (test helpers set the status directly; the real completion always sets the
   date), and `_internal_slots` fell back to `datetime.min`. Fail closed: the reputation update now
   skips a COMPLETED project without its date (logged, no rows written) and `_internal_slots`
   raises instead of inventing a date; a regression test proves the old code crashed. The two test
   helpers now set `completed_at` with the status. `reputation_check.py --rerun` runs the update
   twice and requires the second pass to add no log row: the first pass brings up to date any
   project completed without an update, so only a real double count fails.
15. **Attempt p11o, step 10:** 809 of 810 passed; `test_access_log_hashes_the_user_id` failed
   because the log redactor's phone pattern (any run of 10+ digits) masked 11 digits inside the
   16-hex `user_hash` of a random user id (`b[REDACTED]ea42`). A real redaction bug that hit only
   some ids. The phone pattern now must not sit inside a word (no letter or digit on either side),
   so phones in text (`+880…`, `phone=017…`, `017-1234-5678`) are still masked and hashes and
   ids are left whole; a unit test proves the old pattern broke such a hash. Attempts p11m (step 13,
   CPU held at 400 MHz by a charger fault, fixed by a reboot) and p11n (step 7, shadow-utils
   advisory, fixed by rebuilding with `--pull`, D18) needed no code change.
16. **Attempt p11r, step 15:** steps 1–14 PASS (step 10 1,706 s, step 11 1,601 s, step 13 1,274 s);
   244 of 245 visual checks passed. The other got a 502 on login: at that moment a Gunicorn worker
   reached `max_requests` (spec §15.3), accepted the connection and closed it while shutting down,
   and nginx correctly does not retry a POST (D54). A rare race in worker recycling (once in over
   10,000 requests this run), not a regression; nothing was changed and the gate was run again.
   Known limitation, to revisit before Phase 14 load testing: options are to retry only requests
   the worker provably never read, or to recycle workers by memory instead of by count.
   Attempts p11p and p11q failed at step 7 because pypi.org timed out (15 s) for pip-audit while
   other hosts answered quickly; the run started once pypi.org answered three times in under 5 s.
17. **Attempt p11s, step 13:** steps 1–12 PASS; 112 of 113 E2E passed. The Phase 9 flow uploaded
   `board.png` (the "Uploaded" toast showed) but its row never appeared. A real race: the Files
   page's first list load was still in flight when the upload finished, and TanStack Query's
   `invalidateQueries` joins an in-flight fetch of a query that has no data yet rather than
   starting a new one, so the list kept the answer read before the upload was saved (API log: the
   GET began 53 ms before the POST and ended 13 ms after it). The upload now cancels the in-flight
   list load before invalidating; a component test that holds the first load until just after
   the upload fails without the fix and passes with it.
18. **Attempt p11t, step 18:** steps 1–17 PASS (first full run past step 15; ZAP High 0 Medium 0).
   The reputation check failed: 5 developers' stored β and p differed from the recomputed ones and
   a second update pass added 32 log rows; a third pass made the data consistent. Cause: the
   per-project update and the check took β for developers without internal reviews from the mean
   of the *stored* snapshots, so each update moved it and left developers updated earlier stale
   (only snapshots mismatched, never history records). D98 already defines it from the histories
   alone (`reputation_engine.resolve_newcomer_review`, used by `recalculate_all`). The per-project
   update now resolves it that way and recalculates every developer with a history (members
   first, the others after; unchanged developers get no log row), and the check uses the same
   value, so one pass reaches the fixed point. 253 reputation, review and post-mortem tests pass;
   the gate's E2E data was not reproduced locally. Known cost: one update recomputes every
   developer twice (to resolve β, then to recalculate); revisit with Phase 14 load figures.
19. **Attempt p11u, step 18:** steps 1–17 PASS; the snapshot mismatches of item 18 are gone, but on
   the stage-2 seed (after the E4 smoke raised an R1 flag on the client) a second update pass
   still added 32 log rows. Reproduced (reset, stage-2 seed, E4 smoke, two passes): the client's
   one-voice overall over 12 months reads its reviews on *other* projects with their stored
   weights, which only change when that other project is updated, so after a new flag the result
   depended on update order and needed two passes. Those earlier reviews now weigh 0 when this run
   already weighs the client's reviews 0 (an open flag on the client or a confirmed colluder) or
   the review itself is under an open flag, the same rule `weigh_reviews` applies to the
   project's own reviews; otherwise their stored weight stands, as the check expects. The replay
   passes (0 mismatches, 0 rows on the second pass) and 290 reputation, review, integrity,
   contest and post-mortem tests pass.
20. **Attempt p11v, step 15 — dropped connections are retried once (Taeen's decision).** Steps 1–14
   PASS; 244 of 245 visual checks passed, the other got a 502 on login: the worker-recycling race
   of item 16 again (2 of the last 4 runs). Gunicorn recycles a worker after `max_requests`
   (spec §15.3); a worker that had just accepted a connection closes it while shutting down, and
   with a single API server nginx had no "next upstream" to try, so the 502 reached the user (in
   production too). Choice made: nginx's own 502 for an API request (the API dropped the
   connection without any answer) is sent once more on a fresh connection, POSTs included, via
   `error_page 502 = @api_retry` in proxy-api.conf; never on a timeout (504) and never for a 502
   the API itself returned; a second failure is answered as it is. Accepted risk: if a worker
   crashed after saving but before answering, that one request runs twice; money endpoints
   (escrow, wallet, submissions, team, formation) carry idempotency keys, bids, reviews and
   comments do not. Proven in isolation (an upstream that resets the first connection: the same
   POST body arrives twice and the client gets 200; one that always resets: 2 attempts then 502;
   one that times out: 1 attempt, 504). Rejected: only rerunning (about one run in two failed at
   step 15), and turning recycling off in the test stack (hides a real production bug).
21. **Cross-browser pass before the merge (after PHASE 11 GATE: PASS, run p11w).** The Phase 9–11
   E2E specs on Firefox, WebKit and mobile: Firefox logged a CSP-blocked `eval` from Zod on the
   workspace (`workspace/schemas.ts`, `DiscussionTab.tsx` and `CheckinsTab.tsx` built schemas
   without importing `@/features/auth/schemas`, which applies `z.config({ jitless: true })`, so a
   page that never loaded the auth schemas let Zod probe `new Function`). Present since Phase 9/10;
   Chromium doesn't log it, so the gate's Chromium E2E never saw it. The three files now import it
   like every other schema module. Rerun: the three specs on Chromium, Firefox, WebKit and mobile,
   12 passed; 73 workspace Vitest tests pass. (A Phase 11 failure in the first rerun was a 429 from
   running two workers against the login rate limit; one worker, as the gate uses, passes.)

**D265 · Phase 12's scope (2026-12-04, Taeen and Sara; decision 1 of the Phase 12 start prompt).**
Built now (§17 Phase 12): the dispute workflow (all five §7.8 categories, the automatic evidence
snapshot, the 72 h statement window, statements, withdraw, the admin's decision with every outcome
in one transaction, reason ≥ 20, step-up); the admin console screens 43–55 (dashboard, users,
projects with `IN_PROGRESS` cancellation, formation runs, integrity flags and contests, platform
alerts, disputes, reputation tools, payments, fairness analytics, content, settings, audit log);
client Disputes (27), the workspace Disputes tab (42), the Settings danger zone (export, deletion);
Algorithm 1's self-dealing exclusion; external review verification (A8); the stage-2 seed's open
split dispute, `e2e/demos/demo-2.spec.ts` and `phase12_checks`. **Not again:** Phase 10's dispute
hold (D189) and Phase 11's service functions are called, not rewritten (a fault is fixed at its
cause with its own entry). **Phase 13:** the GitHub evidence tab ("arrives in Phase 13") and
running coding challenges. Nothing here is on §17.0's movable list; if time runs out it is
reported to Taeen, never dropped. *Rejected:* moving any admin screen to Demo 3 on our own.

**D266 · The dispute states (decision 2).** `0019` renames `DECIDED` to `RESOLVED` and adds
`EVIDENCE` and `UNDER_REVIEW` (`ADD VALUE IF NOT EXISTS` in an autocommit block, D38, before the
backfill uses them; the downgrade maps the new states back, drops the default, indexes and
policies that name the column, rebuilds the type and restores them). Opening writes `OPEN`, takes
the snapshot and moves to `EVIDENCE` in the same transaction (`evidence_deadline = opened_at +
DISPUTE_EVIDENCE_HOURS`, a named constant of 72, D63). `EVIDENCE → UNDER_REVIEW` when
`lifecycle.expire` finds the deadline passed or when every party (opener, current respondent,
subject if any) has posted a statement; no admin decision before `UNDER_REVIEW` (409 with
`allowed_actions`; the window is the parties' right to be heard). **Withdraw:** the opener only,
in `OPEN|EVIDENCE`, never a `CANCELLATION`-origin dispute (`disputes.origin`); it unfreezes and
restores exactly: a submission back to `PENDING` with `decided_at`/`decided_by` NULL and both
auto-approval clocks resumed (`auto_approve_at + (now − decided_at)`), or the split back to
`PROPOSED` with a fresh objection window (`now + objection_hours`: the members spent the old window
on the dispute, and a past deadline would apply the default split at once); if the team changed,
the split becomes `WITHDRAWN`; if the milestone was approved while the split was disputed, the
split becomes `WITHDRAWN`, the escrow unfreezes and `payouts.release` runs at once with the
approval's rating and D187's default split (`DEFAULT_APPLIED`; `released=False` rolls back).
`0019` replaces `submission_guard` to allow exactly `DISPUTED → PENDING` and `DISPUTED → CHANGES`.
Existing `OPEN` rows are backfilled to `EVIDENCE` with a snapshot "as of the migration"; `0019`
refuses (naming them, "reseed this database") if two open disputes share a milestone. **Parties**
(computed from the dispute row, never from current membership; `0019` adds `respondent_id` and
`subject_user_id`, and a lead change re-points open disputes' respondent with an audit entry):
`MILESTONE_QUALITY` client ↔ lead; `PAYMENT_SPLIT` objecting member ↔ lead; `UNFAIR_REVIEW`
reviewee ↔ reviewer; `MEMBER_LEFT` opener ↔ the member who left (the subject); `OTHER` member
opener ↔ client, client opener ↔ lead (plus a named `ACTIVE` subject). Other project participants
see that a dispute exists, its category, state and the outcome with the reason; admins see
everything. **Openers:** `MILESTONE_QUALITY` the client on a `SUBMITTED` milestone; `PAYMENT_SPLIT`
an objecting member; `UNFAIR_REVIEW` the reviewee (D269); `MEMBER_LEFT` client or lead on an
`IN_PROGRESS` project with a `LEFT`/`REMOVED` member; `OTHER` the client or an `ACTIVE` member of an
`IN_PROGRESS` project, with or without a milestone. `MEMBER_LEFT`/`OTHER` naming a milestone with a
`FUNDED` escrow freeze it through an extended `open_hold` and set the milestone (and a pending
submission) `DISPUTED`; any other milestone state is 409. At most one open dispute per milestone
and per review (partial unique indexes; 409 linking the open one); no money dispute opens while
`ON_HOLD`. Phase 10's tests that pinned `OPEN`, the 422 for the other categories and
`PHASE10_DISPUTES` are rewritten to assert the real behaviour, never deleted. **`ON_HOLD`:** only a
`MEMBER_LEFT` dispute pauses the project (`projects.on_hold_since`), after its own `open_hold`;
resolving or withdrawing the last blocking one returns it to `IN_PROGRESS` before
`finish_if_all_paid`, moving every `PENDING` submission's auto-approval and every `PROPOSED`
split's deadline later by the time on hold (a withdrawal during the hold moves its own clock only by
`max(0, on_hold_since − decided_at)`). `splits.agree_by_silence` skips paused projects. Work stops;
the dispute and team repair go on. Every `IN_PROGRESS` check is sorted as work / team repair / read
in the plan. *Reason:* real escrow platforms freeze only the money in dispute; stopping a project
for one milestone's quality would punish members who aren't part of it. *Rejected:* an admin
"triage" step choosing which disputes block; an early-close path for admins.

**D267 · The evidence snapshot (decision 3).** `dispute_evidence(dispute_id, kind, snapshot)`,
written by SYSTEM at opening, append-only (trigger refuses UPDATE/DELETE, tested as the migrator).
Kinds: `REQUIREMENTS`, `SUBMISSIONS`, `REVISIONS`, `DISCUSSION` (with deleted and edited items and
their history, admin only, D146), `APPROVALS`, `TASK_BOARD`, `CHECKINS`, `SPLIT`, `REVIEW`,
`GITHUB` (empty, "arrives in Phase 13"). Parties get a role-shaped reduced view (`…ForParty` /
`…ForAdmin`, D130): never another member's reward, `V` or `c`, a flag, a rule or a review's weight;
phones, emails and session data never enter a snapshot. Files by id through the signed-URL route;
`0019` replaces `file_access()` to add an admin branch (a file referenced by a dispute's snapshot or
statement, deleted or not, D147) and a party branch (a file referenced by a dispute the caller is a
party of; live files only). Statement `file_ids` must be live `PROJECT_FILE`s of the project (a
files-only check, unlike `submissions.check_evidence`); in `UNFAIR_REVIEW` the reviewer doesn't see
the reviewee's `file_ids` (D226). Each snapshot ≤ 256 KB; longer lists are truncated with a count.
*Rejected:* a new file kind or upload path for statements.

**D268 · Outcomes and their effects (decision 4).** Every outcome runs in one SYSTEM transaction
(D202) after the authorization and step-up checks, with an `Idempotency-Key`, locking project →
milestones → escrows → submission → split → review → contest → dispute (the existing order), and
re-checking state inside. Money outcomes write no `payouts` rows. Phase 11's `invalidate_review`,
`decide_contest` (and `contest`) are split into inner functions that take a session, with thin
wrappers. **Fixed first:** `escrow.project_money` joined `DISPUTE_PARTIAL` to a milestone id and so
never counted a decision; it now joins through `disputes.milestone_id`, and members' totals
(post-mortem, Earnings) add their `DISPUTE_PARTIAL` entries ("Dispute decision"). **Release full**
= unfreeze + `dispute_partial` at 10 000 bp (escrow `RELEASED`; `dispute_partial` now sets
`RELEASED` at 10 000 and `REFUNDED` at 0), milestone `PAID`, no reward and no `milestone_ratings`
row (the payment policy isn't for admin decisions; a rating is the client's, §9.1.1); a `DISPUTED`
submission is excluded from the client's on-time approval rate. **Partial %** (1–9 999 bp, agreed
split or D187's default): `PAID`, `PARTIALLY_RELEASED`. **Refund** = `dispute_partial` at 0 bp:
`REFUNDED`/`REFUNDED`, fee kept (D182). **Request revision** (a `DISPUTED` submission only):
unfreeze, milestone `ACTIVE` with `revision_count + 1`, submission `CHANGES` (reason `OTHER`,
comment = the admin's reason), labelled "Revision requested by an admin". `finish_if_all_paid`:
all `PAID`/`REFUNDED` with ≥ 1 `PAID` → `REVIEW_WINDOW`; all `REFUNDED` → `CANCELLED` (bonus
returned, team released, no reputation record). `REFUNDED` joins `PREDECESSOR_DONE`, `repair.DONE`
and `team.DONE_MILESTONE`; `escrow.activate_ready` runs after every resolve and withdrawal.
**`PAYMENT_SPLIT` new split** (shares for the current members, Σ 10 000): split `OVERRIDDEN`,
unfreeze, an already-approved milestone releases now with its own rating. **`UNFAIR_REVIEW`:**
remove review (`invalidate_review`) or keep it (`decide_contest(REJECTED)`). **`MEMBER_LEFT`:**
partial % for the named milestone, optionally with a new split (only as an add-on to a release when
money was frozen; alone only for a never-funded milestone; insert or update to `OVERRIDDEN`, never
on a settled split). **Removal after a dispute** (D121): `RemovalBasis.DISPUTE` carries a
`dispute_id` naming a `RESOLVED` `OTHER` dispute whose subject is that still-`ACTIVE` member;
allowed while `IN_PROGRESS` or `ON_HOLD`. **`OTHER`:** any outcome valid for its milestone, or no
action. **Claim rejected:** an `ACTIVE` milestone with no submission goes back to `ACTIVE`; a
`SUBMITTED` one is restored as a withdrawal does; neither for a `CANCELLATION` dispute (release
full, partial % or refund only). `MEMBER_LEFT` without a milestone: no action. **Preview** (`POST
/admin/disputes/{id}/preview`) runs the same function in a rolled-back transaction; confirm sends
its hash, 409 with the new preview if anything changed. **Reputation:** a decision on a `COMPLETED`
project re-runs `reputation.update_project`; during `IN_PROGRESS` only money changes.

**D269 · `UNFAIR_REVIEW` and contests are one case (decision 5).** Opened only by the reviewee on a
`VISIBLE`, not `INVALIDATED` review within `review.contest_days` of the reveal; it files the contest
in the same transaction if there is none (claim ≤ 2000 as `ContestIn`), links an `OPEN` one, and is
refused (409) if the contest was already decided. Withdrawing a dispute that filed the contest
rejects the contest ("withdrawn by the reviewee", actor = the reviewee); a pre-existing contest
stays `OPEN`. Deciding either decides both in one transaction; a contest whose dispute is in
`EVIDENCE` can't be decided from the queue. Every dispute, flag and contest decision reason is
20–2000 characters; suspend/restore 20–500; settings, cancellation and alert resolution 20–2000.
*Reason:* one review gets one outcome; two cases could disagree and the reviewee would argue twice.

**D270 · Admin authorization (decision 6).** Every `/api/v1/admin/*` route: role `ADMIN` with TOTP;
non-admins and anonymous callers get 404 (every policy named `admin.<area>.<verb>`). Admin services
check authorization and step-up in the request's context, then write in a SYSTEM session (D202);
reads use the `is_admin()` policies, or SYSTEM for sessions (only the fields shown). Step-up for
§14.4's list (settings, dispute decisions, suspension and restore, project cancellation, reputation
recalculation, creating admins) **plus confirming a flag and deciding a contest** (both lower a
reputation). One helper `require_step_up(ctx)` replaces the three inline copies (own commit, tests
unchanged); the check stays in the service (in the `admin_flags` wrapper for Phase 11's functions).
A test lists every admin write route and whether it needs step-up. An admin never decides a case
they are part of (403); the last active admin can't be suspended or deleted (checked under a lock);
every admin write is audited, rate-limited (`ratelimit.admin`) and in the authz matrix.

**D271 · Hidden reviews stay hidden from admin screens (decision 7).** The `reviews` RLS policy
keeps `is_admin()` (§14.15), but admin services filter `visibility = 'VISIBLE'` explicitly and show
counts for hidden ones; a test over every admin response schema that can carry a review asserts a
hidden one never appears.

**D272 · Integrity flags (47) and contests (decision 8).** Queue grouped by rule, oldest first, with
subjects, the admin rule label, details and an R3 ring view (custom SVG with a table alternative);
detail with visible affected reviews, `flag_effect`'s before/after and the decision form. Confirm
(step-up, reason) with an optional "sanction" that suspends every subject through D275's service,
after checking up front that every suspension is allowed (refuse the whole request otherwise);
dismiss (reason, no step-up). Contests: `/admin/contests` and `/admin/contests/:contestId` as a tab
of the flags area; Uphold/Reject with step-up and reason.

**D273 · Self-dealing excluded in Algorithm 1 (decision 9).** A bid is ineligible when a
`CONFIRMED` `SELF_DEALING` flag's subjects include both the project's client and the bidder. The
two async callers of `_bid_input` read a boolean through a SYSTEM helper (flags are admin-only);
open or dismissed flags don't exclude. The reason shown stays "Conflict of interest with this
client". Stage-1 golden counts unchanged.

**D274 · Platform alerts (48) (decision 10).** List (open first, by severity), detail, Resolve
(reason, no step-up; `0019` adds `resolved_by`, `resolved_at`, `resolution_reason`; written as
SYSTEM), filters, dates through `utc_bound()`. Types, de-duplicated per (type, entity): the ledger
family; `dispute.unresolved` (open > 7 days) and `approvals.spike` (more than
`alerts.auto_approval_spike` auto-approvals in 24 h; new setting, default 10, 1–1000, in settings
v7 loaded by `0019`) from `admin.housekeeping`; `auth.failed_logins` (a lock or 429 burst, raised in
its own SYSTEM session after the login's work, never changing its answer or timing); `job.failed`
(an RQ `on_failure` callback in `enqueue` and the scheduler that alerts only when `not
job.retries_left`, also reached by abandoned jobs). "Suspicious bidding" links to the B1–B3 flags
instead of being a second alert. `alerts.tell_admins`' body and link are generalised
(`/admin/alerts`). *Reason:* an operator tunes thresholds to volume; a constant needs a release.

**D275 · Users (44) (decision 11).** Search (name, email, phone for admins), filters, cursor-paged
table; detail with profile, reputation summary, projects, sessions (device, IP, last seen) and the
audit trail. Suspend (step-up, reason 20–500): sessions revoked and read in a SYSTEM session (RLS
makes `sessions` own-rows only, so an admin's session would silently revoke nothing),
`refresh_status` at once, D136's rules; Restore (step-up, reason) undoes nothing automatically.
Certificates and external reviews: Verify/Reject with a reason (no step-up), files through the
signed-URL route, "Certificate verified/rejected" notification. Create admin (`POST /admin/admins`,
step-up; §10.2 names no path): a SYSTEM-session user creation as `scripts/create_admin.py`, a
`RESET` email token as the setup link, TOTP enforced at first sign-in, the registration's uniform
answer for an existing email. An admin may suspend another admin (never themselves; last-admin
rule).

**D276 · Projects (45) and cancellation during `IN_PROGRESS` (decision 12).** Table and read-only
detail. Cancel (step-up for admins, reason ≥ 20): before `IN_PROGRESS` as D135; during it, refused
while a milestone is `SUBMITTED`, `CHANGES_REQUESTED` or `DISPUTED` or a dispute is open. A new
SYSTEM-session service in `lock_project_money`'s order: un-started funded escrows refunded
(`refund_unstarted`); each `ACTIVE` milestone with a funded escrow frozen through `open_hold` and an
automatic `OTHER` dispute (`origin = CANCELLATION`, opened by the client, the cancelling admin is
not a party); the project `CANCELLED` at once; the bonus pool returned; repair proposals closed;
members notified. The team is released (members `COMPLETED`, reservations freed, one release
function shared with Phase 11's completion) only when the last cancellation dispute is decided, or
at once if none; the same release runs when an all-`REFUNDED` project becomes `CANCELLED`. The
client's own cancel during `IN_PROGRESS` uses the same service without step-up.

**D277 · Settings (54) (decision 13).** Grouped forms for every §6.2 key; `PUT /admin/settings`
with step-up, `If-Match`, a reason 20–2000, `validate_settings()` with per-field errors, a new
version via `create_version`, which gains `expected_version` compared after its advisory lock (two
concurrent saves → one 409). `create_version`'s own audit entry is the one entry; the diff comes
from `platform_settings` rows, never the audit (which redacts). The screen says "applies within a
minute" (60 s cache) and marks keys that act at the next recalculation.

**D278 · Audit log (55) (decision 14).** Filterable, cursor-paged, newest first, dates through
`utc_bound()`; `GET /admin/audit/verify` runs `verify_chain` plus a `count(*)` ("Chain intact, N
rows" or the first broken row); before/after re-redacted on output; CSV export neutralised. Every
Phase 12 audit entry keeps ids in `entity_id` or short values and keeps dates out of before/after
(the write-time redaction masks 32+ character tokens, UUIDs, ISO dates and long digit runs); a test
reads one entry per new action back intact.

**D279 · Reputation (50), Payments (51), Formation runs (46) (decision 15).** Reputation: breakdown
(Eq. 1–12 with paper terms, admin only), log, recalculate one and all (step-up; the route creates
the `jobs` row first with `requested_by`, the worker updates it; `reputation.recalculate_all` is
registered in `TASKS`). Payments: totals, ledger search, a transaction's entries, the per-user
wallet support view, the latest `ledger.verify` and "Run now". Formation runs: the existing list
and verify get their screen (table and run detail).

**D280 · Dashboard (43) and Fairness analytics (52) (decision 16).** Dashboard stat cards, worker
distribution, fairness snapshot (newcomer share, Gini), recent alerts. Fairness: date range,
newcomer share vs baseline, Gini, selection and cost-of-fairness distributions from real formation
runs; "Run simulation" queues `analytics.simulate` (10 min, no retries; results in
`simulation_runs`): §19 E3, DevSync against a top-rated greedy baseline on simulated jobs. The Gini
coefficient and the E3 comparison are new pure, seeded, typed functions in `app/algorithms/` (≥ 95 %
coverage, property tests). Custom SVG charts with "View as table" (D95); real numbers only.

**D281 · Content (53) (decision 17).** Skills: create, rename, deactivate (never delete one in use)
through admin-checked `SECURITY DEFINER` functions in `0019` (the table stays without app-role
grants). Question bank: list, approve, CSV import with row-level validation (the rules move from
`scripts/build_question_bank.py` into an `app/` module both use; imported questions inactive until
approved; a preview; all or nothing) and neutralised CSV export. Coding challenges: `0019` adds
`coding_challenges` (§7.2) with metadata CRUD, `active` false by default, "Running challenges
arrives in Phase 13". The stale `phase: 3` marker on Content goes.

**D282 · Data export and account deletion (decision 18).** Export: `POST /me/export` starts
`export.user_data` (5 min, 1 retry, 2/day) and `GET /me/export` returns the latest status and a
fresh 5-minute signed link (an adjustment of §10.2's `GET /me/export (job)`: a GET must not start
work). A ZIP with `data.json` (own data only) and own files up to a size cap; a new `DATA_EXPORT`
file kind, `application/zip` in `SERVABLE_TYPES` only (never an upload's `ALLOWED`), written by the
job through a small `files` function (the upload pipeline rejects ZIPs by design), `attached_at`
set, id in `jobs.result_ref`, deleted after 24 h by `admin.housekeeping`; `file_access()` limits
`DATA_EXPORT` to its owner. Deletion (`POST /me/delete`: password, typed confirmation, step-up for
admins): refused while `ACTIVE` in an `IN_PROGRESS`/`ON_HOLD` project, with escrow funds as a client,
or with an open dispute or contest; a positive wallet balance is forfeited (stated, typed, audited;
it stays on the pseudonymous account); then anonymisation (email `deleted+<id>@invalid`, phone null,
"Deleted user", profile, portfolio and own files deleted; project files and dispute statements stay
under the pseudonym), sessions revoked, never the last admin; `ledger.verify` and `verify_chain`
pass after it. The danger zone's dialogs keep a refusal visible (an extended `ConfirmDialog` or one
on `Dialog`, recorded in `references/components.md`).

**D283 · Notifications, activity and admin loops (decision 19).** §12's dispute opened / statement
added / resolved (parties and admins; admins in-app through the after-commit job, D214),
certificate verified/rejected (developer, in-app) join the D162 catalogue; the `disputes`
category's label widens. "Account suspended/restored" are account emails (`ACCOUNT_TEMPLATES`,
always sent). Activity sentences for every new event, without other members' money or statement
text. Every admin loop flushes after each `notify` (D263, D264 item 4). Notifications are written
by SYSTEM only.

**D284 · One vocabulary (decision 20).** `app/core/dispute_labels.py`, `features/disputes/labels.ts`
and an admin labels module: one label per dispute state, category, outcome, alert type and user
status, checked against each other by a test; payment entries keep their one owner ("Dispute
decision"). `can_*` flags are computed by the same `authz.py` policy that guards the route.

**D285 · The stage-2 seed's open split dispute (decision 21).** In Inventory dashboard the next
milestone to be released becomes a two-member split the real way (a second member is the one who
finished one of its already-done tasks, so no figure moves), the lead proposes, the other member
objects through `splits.object_split`: `EVIDENCE` with its snapshot, deadline 72 h after seeding.
`_assert_inventory_money` is updated on purpose. Every other asserted figure stays; reset the stage
before each rehearsal (`docs/DEMO_TOOLS.md`). The walkthrough's own objection and decision are made
live on a project the spec creates.

**D286 · The Demo 2 walkthrough and the demo gate (decision 22).** `e2e/demos/demo-2.spec.ts` in
`demo-1.spec.ts`'s format: §17.0's walkthrough ending "admin resolves with step-up 2FA → project
completes → blind reviews → reputation changes and post-mortem", repeatable twelve times on one seed
(it only reads seeded data and makes its own project, admin and dispute). `/__test__/projects/{id}/
review-window` skips settled milestones and refuses (409) a `DISPUTED` one, with API tests. Both
parties post a statement to reach `UNDER_REVIEW`. The Phase 12 gate is a demo gate (four browsers ×
three repeats); Taeen tags `v0.2.0`.

**D287 · Order of work, Demo 2 first (decision 23).** 1 `0019`; 2 the dispute backend; 3 the three
dispute screens and the shared step-up; 4 the seed's dispute and `demo-2.spec.ts` → push; 5 flags,
contests, self-dealing; 6 dashboard, users, projects with cancellation; 7 alerts, settings, audit;
8 reputation, payments, formation runs; 9 export and deletion; 10 fairness, content; 11
`phase12_checks`, docs, security review → push. Items 1–4 plus the shared table, filter, pagination
and step-up pieces by Saturday 5 December; the rest by Sunday 6 December noon (no "coming soon" left
in the admin nav). If item 9 or 10 won't fit, Taeen and the supervisor decide.

**D288 · What the gate laptop needs (decision 24).** Every test-only route has an API test; TOTP
replay handled by a `GET /__test__/totp?offset=` and polling for the next step, never a sleep; the
E2E waits for responses, settles animations, clicks labels, finds rows by accessible name, never
depends on today's date; no test over about 5 s without `perf`, new tests timed with
`--durations=25` and reported; new security-critical modules ≥ 95 % in `CRITICAL_MODULES`;
corruption only inside rolled-back transactions; baselines of every changed screen regenerated with
`--update-snapshots=all` and looked at; an exact list for Taeen in `PROGRESS.md`.

**D289 · No new dispute opens while a project is `ON_HOLD` (own decision, 2026-12-04).** D266 says
no *money* dispute opens while `ON_HOLD`, and `MEMBER_LEFT`/`OTHER` need `IN_PROGRESS`, which
leaves a second departure during the hold undefined. Every category is refused while `ON_HOLD`
(409: "This project is paused for a dispute; open this once it is decided"); a further departure
is raised as a statement in the open case or as its own dispute once the project resumes.
*Reason:* one blocking case at a time is the simplest rule that keeps the hold's clocks
(`on_hold_since`) single, and the parties lose nothing because statements stay open. *Rejected:*
allowing a milestone-less `MEMBER_LEFT` during the hold (several blockers, overlapping clocks).

**D290 · At most 20 statements per party per dispute (own decision).** §14.8 limits openings
(5/day) but not statements; a named constant `DISPUTE_STATEMENTS_PER_PARTY = 20` (D63) bounds
storage and keeps the thread readable within 72 h (409 beyond it). *Rejected:* unbounded
(abuse, unbounded snapshot of the thread); a per-day rate limit (the window is only three days).

**D291 · The preview's hash (own decision).** `POST /admin/disputes/{id}/preview` returns
`preview_hash` = SHA-256 (hex) of the canonical JSON (sorted keys, no spaces) of the outcome's
parameters, the postings (account, paisa) and the state changes. Resolve recomputes it inside its
transaction and answers 409 `PREVIEW_STALE` with the new preview when it differs. *Reason:* the
admin confirms exactly the money they saw. *Rejected:* a row version only (it misses a change in a
split or a member's status that moves the postings).

**D292 · Party lists of disputes (own decision, plan approval 2026-12-04).** §10.2 has no list
route for parties: `GET /me/disputes` (client Disputes, screen 27; any party's own cases) and `GET
/projects/{id}/disputes` (the workspace tab; parties get the party view, other participants the
observer view of D266). *Rejected:* letting non-admins filter `GET /admin/disputes` (it would mix
the hidden admin area, §14.17, with party routes).

**D293 · Evidence is read one kind at a time.** `GET /disputes/{id}/evidence` lists the kinds with
counts and truncation; `GET /disputes/{id}/evidence/{kind}` returns the party view and `GET
/admin/disputes/{id}/evidence/{kind}` the admin view of one snapshot, so a case of ten 256 KB
snapshots is never one response. *Rejected:* all snapshots inside `GET /disputes/{id}`.

**D294 · An admin verification queue.** `GET /admin/verifications?kind=CERTIFICATE|EXTERNAL_REVIEW`
(pending first) feeds the Users screen's "Verifications" tab; §10.2 names only the verify/reject
routes. *Rejected:* finding pending items user by user.

**D295 · Withdrawing a dispute takes an `Idempotency-Key`.** A withdrawal unfreezes and can release
money (D266), so it follows D182's rule for money routes, like resolve and the admin cancel.

**D296 · The migration's snapshot of an open Phase 10 dispute (adjusts D266, own decision).** `0019`
can't call the application's snapshot builder (a migration never imports services), so it writes
the four kinds SQL can read honestly at that moment: REQUIREMENTS, SUBMISSIONS, SPLIT and an empty
GITHUB, each marked `"source": "MIGRATION"`. The other kinds are absent and the screen says "not
captured" for them. Only test and development databases hold such rows; the gate's database is
empty. *Rejected:* empty snapshots for every kind (they would claim evidence was captured).

**D297 · Snapshots list the files they reference (own decision).** `dispute_evidence.file_ids`
(GIN-indexed, like `dispute_statements.file_ids`) holds the stored files a snapshot references,
so `file_access()` checks an array instead of scanning snapshot JSON for a UUID. *Rejected:*
searching `snapshot::text` (a full scan on every download, and a UUID inside unrelated text would
match).

**D298 · Coding challenges don't reference users (own decision).** `coding_challenges` has no
`created_by`: a foreign key to `users` would make the demo reset's `TRUNCATE users … CASCADE`
empty the content catalogue. Who created or changed a challenge is in the audit log. *Rejected:*
listing it in `USER_SCOPED` (content would vanish on every reset).

**D299 · Who hears that a dispute opened (adjusts D214 for D266's parties, own decision).** D266
narrows the *parties* (who write statements and read the evidence) to the opener, the other side
and the subject, but a dispute that freezes a milestone holds everyone's money on it. So the
opening notice goes to the other parties ("add your statement within 72 hours") and, when a
milestone is named, to the client and every active member ("the money is on hold"), each once,
never the opener, all linking to the case at `/disputes/{id}` (observers open its observer view).
A split objection's own notice doesn't stop the parties' prompt. Phase 10's test of who is told
keeps its audience; its link assertion now matches the case. *Rejected:* parties only (members
would learn of frozen money from the Payments tab); Phase 10's payments link (no way to the case).

**D300 · When the workspace shows the Disputes tab (adjusts §13.4's "+ Disputes when any", own
decision).** The tab shows when the project has any dispute, and also while it is `IN_PROGRESS` or
`ON_HOLD`, because the tab holds the "Open a dispute" form for "a member left" and "something else"
(D266); hiding it until a dispute exists would leave those two with no way in. Its label carries
the number of open cases. A quality dispute still opens from the milestone in review and a split
objection from Payments. *Rejected:* a second "Open a dispute" button on the Overview (two entry
points for one action); hiding the tab until the first dispute (no entry point).

**D301 · The review-window test route moves at most `milestones` per call (adjusts D239/D286,
own decision).** `POST /__test__/projects/{id}/review-window` takes an optional `milestones`
(strict integer 1–20). Each milestone runs a deposit, funding, a submission and an approval
through the real services (about 2–3 s each on a long-used test database), so finishing a
six-milestone project in one call outlasted the 10 s route timeout (504). The E2E helper
`finishProject` calls it one milestone at a time until `REVIEW_WINDOW`; without the field the
route behaves as before (Phase 11's E2E is unchanged). An API test covers the cap and its
boundaries. *Rejected:* a longer timeout for test routes (weakens a security default); a
background job (the walkthrough would have to poll a job instead of a status).

**D302 · Flag and contest queues: no `status` means every status (adjusts D272, own decision).**
`GET /admin/flags` and `GET /admin/contests` list every status when `status` is left out. The
screen keeps open ones first: a status control (Open, Confirmed, Dismissed, All; Waiting, Upheld,
Not upheld, All for contests) in the URL, absent meaning Open, sends `status=OPEN`, and "All"
sends nothing. The shared `FilterBar` treats its first option as "All" by removing the
parameter, so an API that read a missing `status` as OPEN could never show everything. Integrity
rule names stay in the admin chunk (`features/admin/labels.ts`, D229). *Rejected:* a fake `ALL`
status value in the API; a default of OPEN in the API (the "All" choice would silently show
Open only).

**D303 · The client's own cancel during IN_PROGRESS takes no Idempotency-Key (adjusts D276/D295,
own decision).** `POST /projects/{id}/cancel` keeps its Phase 4 contract (no key header), and a
project whose work is on now goes through D276's service (`project_cancel.cancel_in_progress`)
after the client's session lets go of its lock. A repeat can't move money twice: the service
refuses anything but IN_PROGRESS (409), and every posting has its own unique ledger key
(`refund:{milestone}`, `bonus-return:{project}`, the dispute's). Cancelling while the work is on
needs a reason of 20–500 characters (the case's claim quotes it); before it starts the Phase 4
limit (1–500) stays. The admin route (`POST /admin/projects/{id}/cancel`) needs a step-up and an
`Idempotency-Key`; a repeat returns the first answer whichever path it took (before or during the
work). *Rejected:* a required key on the client route (breaks the existing client and its tests
for no extra safety); refusing ON_HOLD silently (it says to decide the dispute first).

**D304 · The settings editor is built from the server's schema; admin date filters are Dhaka
days (adjusts D277/D278, own decision).** `GET /admin/settings` also returns `fields_schema`, the
JSON Schema of `PlatformSettingsValues`, so screen 54 renders all 124 keys from the same types,
limits and descriptions the server validates with (no second copy of 124 limits in the
frontend to drift). Decimals stay text (the stored document keeps them as strings), lists are
edited as JSON. A missing `If-Match` is a new `PRECONDITION_REQUIRED` (428) as the plan's table
says. Admin `from`/`to` filters (alerts, audit) are calendar days in Asia/Dhaka, `to` included
(`dhaka_day_start`); `utc_bound` stays for instants. Alert sources: `job.failed` is an RQ
`on_failure` callback on every queued task (scheduler and `task_queue`) that alerts only with no
retries left; `auth.failed_logins` is queued after the sign-in's own commit, so the answer and its
timing never change. *Rejected:* hand-written forms per group (124 fields, double maintenance);
an in-request alert write at lockout (changes the timing of a failed sign-in).

**D305 · §11's long jobs have their own registry (adjusts D279, own decision).** D279 asked for
`reputation.recalculate_all` in `task_queue.TASKS`, but every task there is capped at 10
minutes by an existing test, and §11 gives this job 30. The cap stays; `LONG_TASKS` holds §11's
long jobs (low queue, no automatic retry, at most 30 minutes, its own test), `enqueue` takes a
name from either list. The admin route creates the `jobs` row first (QUEUED, `requested_by`) and
the worker resumes that row (`run_recorded(..., job_id)`). "Everyone" again is 409 while one
from the last hour is queued or running; an older one belongs to a dead worker and doesn't
block. *Rejected:* raising the TASKS cap (weakens a limit); a 10-minute everyone-recalculation
(too short for a full platform, §11).

**D306 · Content details (adjusts D281, own decision).** The question-bank CSV (≤ 1 MB, ≤ 500
rows) is a multipart upload, so `admin/question-bank/import(/preview)` join `UPLOAD_PATHS` and
the Nginx upload location (a JSON body is capped at 256 KB); the service still caps the file at
1 MB. The content rules a question meets now live in `app/core/question_rules.py`, used by both
the bank build (its `--check` passes with the seed unchanged) and the import. Coding challenges
have no delete route: 0019 grants no DELETE on the table, and widening a grant to add one isn't
worth it before Phase 13 runs challenges; a challenge is edited and stays inactive. *Rejected:* a
JSON import (too small for 1 MB); a DELETE grant.

**D307 · Phase 12 gate fixes (own decisions).** Attempt **p12a** passed steps 1–8, then step 9
ran out of time (pytest finished 3,139 tests in 3,860 s, over the 3,600 s limit) with 7 failures.
1. *Time.* Profiling showed about a quarter of a security test's time in asyncpg's
   SCRAM-SHA-256 login (4,096 PBKDF2 rounds in pure Python): the test environment used NullPool,
   so every session logged in again. Now an app's lifespan registers its event loop
   (`pool_this_loop`) and, in the test environment only, that loop gets its own pooled engines,
   disposed at shutdown; code outside an app keeps the shared NullPool engine. Production is
   unchanged (one shared pooled engine). The RLS context is transaction-local, as in production.
   The three heaviest files went from 581 s to 243 s. `test_money_reads_perf` now counts
   statements on every engine and asserts it saw some (it would otherwise compare 0 with 0).
   *Rejected:* raising the limit; fewer SCRAM iterations or another auth method for the test
   database (weakens a security setting); dropping tests.
2. *Stale tests from earlier phases.* Phase 12 changed rules that older tests still asserted:
   admins read a case only through `/admin/disputes` (the party route is 404 for them, as
   `test_disputes_api` already checks), so `test_splits_api` now asserts that; in-progress
   projects are cancellable under §8 with a 20+ character reason (D276), so `test_team_api`
   expects the short reason's 422 instead of D135's 409; `respondent_id` is required (D266), so
   `test_ledger_db` sets it; the wired `data_export` limit moves from pending to tested, pointing
   at the existing 429 check in `test_me_data_api`.
3. *Order.* `test_disputes_db` stores project files, and 0016's downgrade (rightly) refuses while
   any exist, so the migration round-trip failed and left earlier tests' data for later ones
   (the taxonomy count 9 ≠ 8). The round-trip test now empties `files` before going to base,
   which drops every table anyway; the guard is unchanged.
4. **Attempt p12b:** steps 1–8 PASS; step 9 now finishes in 3,106 s (was 3,860 s), coverage
   93.6%, with 2 failures. `test_admin_audit_api` needed at least 50 audit rows in the whole
   database to test the cursor, which leaked data from other tests used to supply; it now writes
   51 rows of its own first. `test_wallet_api` hit a single Redis read timeout (1 s, one retry)
   while a session was touched; the first in any gate run, the host wasn't throttled, and the
   file passes on rerun, so the timeout stays as it is.
5. **Attempt p12c:** steps 1–10 PASS (step 9 3,069 s, step 10 1,403 s), then step 11 (now
   900 s, was about 1,600 s) found 11 cases on three Phase 12 admin routes. (a) The audit
   `entity_id` filter let a NUL through to Postgres (500); it now rejects control characters
   (422) on the page and the CSV. (b) `PATCH /admin/question-bank/{question_id}` (Phase 7) took
   `import` for an id, so a PATCH there met the CSRF check (403) instead of 405; (c)
   `GET /admin/reputation/{user_id}` did the same to `recalculate`, so `Allow` advertised GET.
   Both id routes now match UUIDs only (`{…:uuid}`, as the project routes already do); a
   non-UUID there is 404 rather than 422, and the OpenAPI document only gains the two patterns.
   `test_admin_route_edges` covers all three.
6. **Attempt p12d:** steps 1–11 PASS (step 9 3,226 s, step 10 1,623 s, step 11 1,018 s; Brave
   and the crash reporter were busy on the host), then step 12: all 847 frontend tests passed but
   branch coverage was 71.73 % (minimum 75 %). Phase 12's admin and dispute screens had arrived
   with few tests. New tests, no threshold change: the dispute labels, the shared case parts
   (every evidence kind, statements, the decision card), the admin dispute queue and case
   (partial amounts, preview, stale preview, step-up, a new split), content (skills, the CSV
   check and import, challenges), reputation, payments, fairness, and every settings field kind.
   Branches now 75.17 %, 884 tests.
7. **Attempt p12e:** steps 1–10 PASS (step 9 3,292 s, step 10 1,580 s), then step 11 found
   `POST /client-errors` (Phase 2) accepting a 501-character message with a leading space:
   `ClientErrorReport` stripped whitespace before checking the length, the gap D222 closed for
   every `StrictRequest`. It now derives from `StrictRequest`; `test_public` covers the case.
8. **Attempt p12f:** steps 1–12 PASS (step 9 3,038 s, step 10 1,401 s, step 11 830 s, step 12
   884 tests, branches above 75 %), then step 13 timed out at 3,600 s while failing tests were
   retried. Three causes:
   (a) step 11 fuzzes `POST /admin/skills` (Phase 12) and left skills named `0000…` and `)` in
   the shared test database, so the find-work and project-wizard skill chips overflowed 375 px.
   Skills are never deleted (D281), so `test_schemathesis` now turns off, when it ends, every
   skill it added; pickers list active skills only.
   (b) the Phase 12 step-up tests expected Chromium's exact console text for the 403
   challenge; WebKit words it `403 (Forbidden)` and Firefox logs nothing. The tests now allow
   at most that one challenge message in either wording, and fail on anything else.
   (c) a real layout bug: a skill name of up to 60 characters with no spaces did not wrap in
   its field label on `/admin/content` (577 px at 375 px). `Field` labels now wrap anywhere,
   as the dispute case text already does.
9. **Attempt p12h:** steps 1–12 PASS (step 9 3,046 s, step 10 1,405 s, step 11 837 s; the fuzz
   cleanup left 8 of 24 skills active, as intended). Step 13 then showed it could not finish on
   time: Phase 12 is a demo phase, so it ran 480 tests (Chromium, Firefox, WebKit, mobile) in one
   Playwright call with one worker, at about 10.7 s a test, about 85 minutes against the
   3,600 s limit, with 101 passed and none failed when stopped. **User decision (18 Dec 2026):**
   Phase 12's E2E runs in Chromium only, still three passes, with the limit unchanged
   (`CHROMIUM_ONLY_DEMO_PHASES` in `phase_gate.py`). Firefox, WebKit and the mobile profile are
   no longer checked by the Phase 12 gate; Phases 5 and 15 keep all four.
10. **Attempt p12i:** steps 1–10 PASS (step 9 3,039 s, step 10 1,404 s), then step 11 found
   `GET /admin/audit` answering 500 to `cursor=2**63`: the page cursor had a minimum but no
   maximum, so Postgres refused it as a BIGINT. The cursor is now capped at 2**63 − 1 (422
   beyond), the only unbounded integer query parameter in the API; `test_admin_route_edges`
   covers it and `openapi.json` gains only the maximum.
11. **Attempt p12j:** steps 1–12 PASS (step 11 now 1,312 passed), step 13 (Chromium) passed its
   first pass, then failed the second on `phase9` "the client watches progress" (the same test
   that failed on WebKit in p12f): the lead's new task was sent with an empty title. A real
   race: `TaskFormDialog` gives react-hook-form `values`, which resets the whole form whenever
   that object changes, so milestones arriving or refetching after the dialog opened wiped what
   had been typed. The form now keeps edited fields (`resetOptions.keepDirtyValues`);
   `taskForm.test` changes the milestones under an open, filled form and fails without the fix.
12. **Attempt p12k:** steps 1–17 PASS (step 13 Chromium 117/117 three times; a11y 53; visual
   245; Lighthouse desktop 100/100/96/100, mobile 94/100/96/100; ZAP 0 high/medium/low), then
   step 18's reputation check found 4 of 128 PLATFORM records stale. Confirming a flag or
   deciding a contest queues `reputation.update_project`, and the test stack runs no worker, so
   records the tests and the E2E left keep the ratings those decisions hold back. Phase 12's
   check now runs with `--rerun`, as Phase 11's does (D264): the first pass does the queued
   work, and the second must add no log row. On p12k's database: 188 rows, 0 mismatches, rerun
   adds 0.
13. **Steps 18–19 alone, on p12k's database:** the Phase 5 role-assessment check
   `test_pool_and_count_functions_return_no_question_content` took "the first skill by name"
   and got a switched-off fuzz skill (`00`, item 8) with no competencies. It and
   `workspace_world` now take the first active skill.

## 2026-12-19 — Phase 13 (GitHub evidence, coding challenges, email; Salwa with Claude Code)

D308–D331 were decided by Taeen and Salwa in the Phase 13 start prompt (decisions 1–24), each as
the option a real platform would ship, that fits the spec and is easy to defend. D332 onward are
choices made while studying and building. The plan is `docs/plans/phase-13.md`.

**D308 · Scope.** Built: GitHub linking, sync, matching, the Evidence section, the split with
merged PRs, the dispute `GITHUB` kind; Judge0, practice challenges, scored sessions, assessment
integrity, verified content; email hardening, the webhook verifier, export allow-lists, the seed
and the P13 gate check. Not built: a webhook route (D324), GitHub OAuth, private repositories, more
than three languages, AI-written-code detection and any camera, microphone or screen proctoring
(D331), notifications for results or syncs (§12 has no row; they show live). Phase 14: load and
chaos tests of Judge0 and the sync.

**D309 · Starting point.** `phase-13` starts from `origin/phase-12` before Phase 12's gate
(Taeen's decision, to save time). `origin/phase-12` is merged at each session start until it is
tagged, then `origin/main`. Phase 13's gate runs only after that. On a conflict Phase 12's version
wins unless ours is the fix.

**D310 · Judge0's deployment.** Judge0 CE 1.13.1 (§3) with its own Postgres and Redis, pinned by
digest, on the internal `sandbox` network only, under the compose profile `sandbox`; only `worker`
reaches it. `judge0/judge0:1.13.1@sha256:6b5d6a66aa19a8e878a52ea3c6a560afc1086734d96e2885b561fd5c6018f082`;
Postgres and Redis use the app's pinned digests with separate containers and passwords. Limits are
§14.12's, with the `MAX_*` values equal, so no submission can raise one. The workers are
`privileged` (`isolate` needs it, §14.12 allows it) with 2 CPUs and 1 GB, no Docker socket and no
host path but the read-only configuration. Judge0 needs cgroup v1: Taeen sets the boot option on
the gate laptop; on this WSL 2 laptop every program fails ("Failed to create control group",
2026-12-19), so the build uses the fake. The gate check never skips.

**D311 · Client and languages.** Called only from jobs. One batch request, then polling with
backoff inside 25 s. Every limit is also sent, the smaller of the challenge's and §14.12's. Python
(71), JavaScript (63) and C++ (54), confirmed with `GET /languages` on 1.13.1. Results are
validated before storage; anything malformed is `ERROR`.

**D312 · Practice and assessment are separate.** A problem that can be practised measures memory.
Practice challenges are open and never scored. A scored session draws a random unseen challenge for
a skill and takes one final submission. Runs and sessions are rows judged by `coding.judge`, never
inside a request. One run at a time and one open session of any kind per developer. Adjusts §10.2's
"runs (practice)".

**D313 · Hidden tests never reach a participant.** Admin-only tables; developers read samples and
an open session's content through definers only. 4–10 tests, 1–3 samples, at least 3 hidden and more
hidden than samples, so hard-coding the visible outputs can't pass.

**D314 · Statuses, time, score.** The server owns the clock (5 s grace, accommodations). A
per-test limit is a real result; `ERROR` is ours, isn't scored and frees the slot at most twice in
30 days. Score = passed / total to 0.001. One session per skill per 30 days from the earlier start.
One `CODING` evidence row per judged session, feeding what `TEST` feeds; no formula changes.

**D315 · Fakes.** `fake://judge0` never executes code (directive comments choose the answer) and
GitHub answers come from recorded fixtures. Startup refuses both outside test and development.

**D316 · Linking a repository.** One per project, by the lead or the client while IN_PROGRESS or
ON_HOLD; only `https://github.com/<owner>/<repo>`, normalised; the URL is never fetched. A change
deletes the old repository's data in the same transaction and is audited.

**D317 · The GitHub client** calls `https://api.github.com` only, follows no redirect, stops at
page limits, uses ETags, waits out the rate limit and never stores code, messages or titles.

**D318 · Stored GitHub data:** `github_stats`, `github_events`, `github_syncs`, written by SYSTEM,
read by participants and admins.

**D319 · Sync and breaker.** Every 6 h and manually once per 10 minutes per project. One Redis
circuit breaker for both clients: 5 failures open it for 60 s, then one trial.

**D320 · Matching** is by the profile's GitHub username only, ignoring case. Other logins are shown
as not linked and count for nobody.

**D321 · The split with merged PRs** is §9.13 exactly: 0.7 task share + 0.3 merged-PR share in the
milestone period, otherwise task share alone.

**D322 · Dispute evidence** gets the period's commits and PRs; older snapshots keep their note.

**D323 · Email.** Permanent failures (a refused header or address, SMTP 5xx) fail at once;
temporary ones keep the backoff.

**D324 · Webhooks.** The verifier of §14.23 with tests, but no route: DevSync pulls from GitHub.

**D325 · The data export** uses per-table column allow-lists; a test fails when a column is neither
allowed nor excluded.

**D326 · The coding screen** uses CodeMirror 6 (§13.5), lazily loaded, with the CSP nonce.
Statements are plain text with fenced code blocks; no Markdown library.

**D327 · Content.** Reference solutions, verification before activation, six seeded challenges and
recorded GitHub data for the Inventory dashboard.

**D328 · One vocabulary** for coding and sync states, on both sides.

**D329 · Build order** as in the plan. **D330 · Gate and lessons:** `phase13_checks` starts the real
Judge0 and fails without it; Phase 12's lessons (D307) apply.

**D331 · Assessment integrity.** Server guarantees decide, browser signals only feed a human
review, and only the announced leave limit acts by itself. Consent, window token, three leaves,
no outside paste, snapshots, similarity (MOSS's winnowing), pools of at least two. No AI-code
detector: they accuse people wrongly. `CODE_SIMILARITY` never touches reputation. Scored sessions
need a computer (an exception to §13.14).

**D332 · GitHub reviews count as help.** §9.1.5 and D228 expect reviews on teammates' PRs in the
teamwork rating from Phase 13; the start prompt doesn't mention them. `help_score` already takes
the number. *Rejected:* leaving it at 0, which contradicts the spec.

**D333 · Voided evidence never counts.** `best_evidence_by_developer` counted voided rows; harmless
until now, because only role assessments could be voided and it skips them.

**D334 · `make demo-up SANDBOX=1`** adds Judge0 to the demo stack, which Demo 3 needs.

**D335 · Judge0 extras.** Its own Redis password; telemetry, compiler options, command-line
arguments and additional files off. The real 1.13.1 setting names are `AUTHN_HEADER`, `AUTHN_TOKEN`
and `COUNT` (workers).

**D336 · `make env` adds only missing Judge0 secrets** to an existing `.env`; nothing else changes.

**D337 · Similarity flags are keyed by the pair of attempts.** Keys were the subject ids only, so a
second match would have overwritten the first.

**D338 · Seeded challenges** use FastAPI (Python) and Node.js (JavaScript): §18.1 has no language
skills.

**D339 · Stuck attempts end.** The expiry job ends RUNNING after 2 minutes and QUEUED after 10 as
`ERROR`; otherwise a dead worker would block a developer for good.

**D340 · The milestone period** starts at the latest approval among the milestones it depends on,
else the project's start (adjusts D321: milestones run in parallel, so "previous" is ambiguous).
**D341 ·** Dispute evidence uses the same period, or 30 days back without a milestone.

**D342 · The seed updates challenges** by skill, purpose and title: a demo reset keeps content.

**D343 · Coding screens name the language version** (Python 3.8, Node.js 12, GCC 9): newer syntax
fails there.

**D344 · GitHub activity stays in `github_events`**, which also records the reviewed PR's author.
*Rejected:* copying it to `activity_events`, which is append-only and would keep a replaced
repository's data.

**D345 · What a score means can't change.** Tests, solution, language, limits, starter code,
statement and purpose are locked while the challenge is active or a session on it is open or being
judged; changing one clears the verification.

**D346 · `judge-pending` also runs queued verifications** in the test stack, which has no worker.

**D347 · Split edges.** No finished hours: equal task shares. The PR total counts the split's
members only; if it is 0, task share alone. Otherwise shares couldn't add up to 100 %.

**D348 · No output from hidden tests is stored**, only verdict, time and memory: code can print its
input.

**D349 · CodeMirror's languages are separate lazy chunks**, to stay inside 150 KB per route chunk.

**D350 · `JUDGE0_AUTH_TOKEN` may be empty in compose**, and Judge0 then refuses to start; a required
variable would break `make up` for everyone with an older `.env`.

**D351 · "One open session" is a trigger** on `test_attempts` (adjusts D312 and the plan, which
said `start_role_attempt` would be replaced). Both start functions already hold the per-developer
lock when they insert, so one trigger covers role assessments and timed tests without copying 80
lines of Phase 5 SQL, and a coding session blocks timed tests too. `coding_attempts` also stores
the skill at the start, so the 30-day rule and the evidence can't move if content is edited.
Challenges activated in Phase 12 go back to inactive: they have no verified solution (D327).

**D352 · What running Judge0 showed (item 2).** Read from its 1.13.1 source and confirmed against
the running image on 19 Dec 2026:
1. With no `AUTHN_TOKEN` Judge0 accepts everyone, so the server container refuses to start.
2. It prints its whole environment at start (token and passwords) and logs every submission. Both
   containers filter those lines (`declare -x`, `DEBUG --`, `Parameters:`) out of the Docker log.
3. Judge0 compiles under `MAX_MAX_FILE_SIZE` and runs under `MAX_FILE_SIZE`. The second is §14.12's
   64 KB, sent with every submission; the first stays at 4 MB, or no C++ program could be linked.
   This settles the plan's `MAX_FILE_SIZE` risk. Output beyond 64 KB ends as a crash (SIGXFSZ) with
   the first 64 KB kept.
4. `judge0-db` keeps its data in memory. Judge0 never deletes submissions, and DevSync needs none
   of them after judging. Restarting `judge0-db` therefore needs a restart of `judge0` too.
5. Only `worker` gets `JUDGE0_AUTH_TOKEN`, not the shared backend environment as the plan said: no
   other service calls Judge0.
6. The server runs read-only, without capabilities; only the workers are privileged.
7. `devsync-fake: fail N` means the last N tests fail.

**D353 · Challenges have their own admin module (item 3).** The code moved from `admin_content` to
`admin_challenges` (routes, schemas, service), because tests, solutions, verification and the locks
of D345 made it the larger half. The paths are unchanged.
1. `challenge_solutions.last_check` keeps the verdict per test of the last verification, so the
   admin sees which expected output is wrong. It holds no program output (D348).
2. A verification counts only if the tests, the solution and the challenge are the same when it
   ends as when it started.
3. `challenge_id` paths use `{id:uuid}`; a language outside `CODING_LANGUAGES` is 422 at once;
   limits above §14.12 can be saved but not activated.

**D354 · The editor's parts and the practice screen (item 4).**
1. `@lezer/highlight` is a direct dependency next to the packages D326 names. It is already part
   of `@codemirror/language`; the highlight colours need its tags to use DevSync's tokens.
2. The screen polls `GET /coding-attempts/{id}` every second until the result is final, instead of
   following the job and then reading the result: one request kind, and a lost connection just
   waits.
3. Every sample output wraps instead of scrolling sideways, so phones and keyboard users reach it.
4. A run whose worker breaks goes back to the queue for the one retry; a claim is taken over after
   30 s. Runs that nobody finishes end as ERROR (D339).
5. `npm audit fix` moved `semver` (a build tool's dependency) past GHSA-rfgr-cjwv-66j6.

**D355 · Scored sessions as built (item 5).**
1. A missing, wrong or retired window token is always 403 (`ATTEMPT_TOKEN_REQUIRED`,
   `ATTEMPT_TOKEN_INVALID`, `ATTEMPT_MOVED`), as the phase's tests demand. Role assessments keep
   their own statuses for the same codes.
2. A silence longer than 60 s is one connection gap; its length minus the expected 15 s heartbeat
   counts as offline. More than 120 s in total flags the session, exactly 120 s doesn't.
3. Starter code handed in unchanged scores 0.000 without going to the judge.
4. Autosaves are limited to 6 a minute per developer (`AUTOSAVES_PER_MINUTE`), outside §14.8's
   table, which names no such limit. A run inside a session also saves the code.
5. Starting needs a verified email **and** phone at that moment, also for an account that was
   active before.
6. Voided evidence counts nowhere (widens D333): not in the newcomer rule, and not in the public
   profile, whose function read every non-role row. Migration 0020 replaces that function.
7. Making the window narrower than 1024 px doesn't close a session that is running in it, because
   unsaved code would be lost. Only starting and resuming need the width.

**D356 · Similarity and review as built (item 6).**
1. A session gets at most one flag: for the solution it resembles most, another developer's or the
   reference. The later submission is the subject, also when it was judged first. A pair that had a
   flag, open or decided, never gets a second one.
2. Sessions that handed in the starter code unchanged, or that ended as ERROR, aren't compared.
3. `GET /admin/coding-attempts/{id}/snapshots/{seq}` is added to the plan's endpoints. The detail
   lists the saved versions without their code: 180 versions of 64 KB would be 11 MB in one
   response.
4. Voiding by hand lets the developer start again at once. Confirming a flag voids too, but also
   pauses new sessions for 180 days, and the notice gives that date. Neither notice quotes the
   admin's reason.
5. A voided session no longer counts as waiting for review, so its saved versions follow the
   180-day rule.
6. Both kinds share `/admin/assessments` (`?kind=coding`); the navigation entry is now
   "Assessments".

**D357 · The sandbox checks as built (item 7).**
1. `scripts/judge0_isolation_check.py` and `tests/sandbox/` run the same programs. An ordinary
   program must pass before and after every attack, so "nothing connected" can't mean "nothing ran".
2. The network check tries DevSync's and Judge0's services by name **and by address**, and a port
   this check really opens on the `sandbox` network. `worker` listens on nothing, so failing to
   reach it would prove nothing. It also looks for secrets inside the sandbox.
3. The tests skip when Judge0 isn't reachable. With `JUDGE0_REQUIRED=1`, as in the gate, they fail.
   The normal suite leaves them out (`not sandbox`).
4. On the WSL 2 build laptop (cgroup v2) the check was run against the real Judge0 on 19 Dec 2026:
   the token check passed and the first program ended with status 13, so it failed, as it should.
   No attack has run on a working Judge0 yet; that needs the gate laptop.

**D358 · GitHub evidence as built (item 8).**
1. `reviews_given` counts the pull requests a member reviewed, once each, and never their own.
   GitHub stores every reply in a review thread as another review, so counting rows would reward
   chatter. The teamwork rating (D332) counts the same way, only on teammates' pull requests.
2. A GitHub username that two members give counts for neither, so nobody can collect a teammate's
   work by typing their login. Both are told on the Evidence tab.
3. Everybody who worked in the team is matched, also members who left. Every stored event is
   matched again at each sync, because usernames change.
4. A review is stored as `<pull request>#<review>` in `external_id`, which keeps the pull request's
   number without another column.
5. The client retries a 5xx or a timeout up to three times with growing, uneven pauses, and each
   try counts towards the breaker. The job's own three retries are for a crash of ours: RQ's delayed
   retries need a scheduler in the worker, which DevSync doesn't run (adjusts D319).
6. `PARTIAL` also means that more than 50 pull requests changed since the start, because only the
   50 latest have their reviews read. After a complete list of commits, stored commits that no
   longer exist are removed (a rewritten history).
7. The ten-minute limit belongs to the project, so linking another repository doesn't reset it.
   While GitHub's own limit lasts, pressing Sync is 429 as well.
8. `GET /projects/{id}/github` is its own endpoint; the Evidence summary keeps its shape (the plan
   said a section would be added to it).

**D359 · Split and dispute evidence as built (item 9).**
1. `services/github_evidence.py` is the one place that knows a milestone's period, so the split and
   a dispute always count the same pull requests. Both ends of the period are included.
2. The evidence lists commits made, and pull requests opened **or** merged, in the period; reviews
   aren't listed (decision 15 names commits and pull requests).
3. A repository that was linked but never synced gets its own note, "The GitHub repository was
   linked but hadn't been synced.", because "No GitHub repository was linked" would be untrue.
4. The split's answer says whether pull requests are in the suggestion (`suggestion_uses_prs`), and
   the Payments tab explains the 70/30 rule when they are.

**D360 · Email and webhooks as built (item 10).**
1. A refused sign-in, greeting or connection (`SMTPAuthenticationError`, `SMTPHeloError`,
   `SMTPConnectError`) is retried even with a 5xx code (adjusts D323). Those are about the mail
   server's settings; failing at once would throw away every queued email after one wrong password.
2. A subject with a line break of any kind is refused, not repaired; one longer than 200 characters
   is cut with "…". `%0d%0a` stays plain text in a subject and is refused in an address.
3. The webhook verifier refuses everything while its secret is empty, and refuses a signed time
   more than 5 minutes ahead as well as behind.

**D361 · The data export as built (item 11).**
1. `services/export_fields.py` lists every column of every exported table as allowed or left out
   with a reason. A test fails on a new column that is in neither list.
2. New in the export: coding attempts and runs, their autosaves, and the GitHub counts.
3. No longer in it: integrity fields of timed tests (focus events, gaps, flags, the question ids and
   the seed), review weights and flags, the raw list of a bid's ineligibility reasons (the bid page
   shows only some of them on purpose), admins' ids and void notes, and sign-in protection counters.

**D362 · The Phase 13 demo seed (item 12).**
1. `scripts/seed_integrations.py` writes the six challenges and Inventory's GitHub data. A challenge
   is matched by skill, purpose and title, so a second `make demo-reset` adds nothing (D342).
2. The GitHub data is stored just before Imran's objection, not last (adjusts the plan): the demo's
   open dispute then has GitHub evidence. The splits, the golden values and the risks don't change,
   and the seed's own assertions still pass.
3. The four members' GitHub usernames are `devsync-demo-<name>`: nobody's real account.

**D363 · E2E, screens and the gate as built (item 12).**
1. The public profile's card "Practice results" is now "Skill scores": it also lists scored coding
   assessments, which aren't practice. Its visual baseline changes.
2. `e2e/phase13.spec.ts` has three journeys: practice and a scored session, the admin's review after
   three leaves, linking a repository. `e2e/screen-problems.ts` holds the layout, axe and theme check
   that Phase 12's and Phase 13's journeys share.
3. `phase13_checks` runs all of Phase 12's checks, then the real Judge0 with the isolation check and
   the `sandbox` tests. It fails, never skips, where Judge0 can't run.
4. On the coding screen only the inside of the Task card scrolls, so the card's padding stays.

**D364 · GitHub usernames aren't proven (found in the security review; for Taeen).** D320 matches by
the username a member typed. A milestone without an agreed split is paid by the suggestion (§9.13,
D187), and D321 takes 30 % of it from merged pull requests. So a member can gain by entering an
outsider's login, or make a teammate's work count for nobody by entering theirs. Nothing is changed
now: both rules are binding decisions. Until a username can be proven, the Evidence tab shows every
username and marks shared ones, and an agreed split always wins. Options for Taeen: leave it;
use pull requests only in splits the team agreed; or add GitHub sign-in in a later phase.

**D365 · The demo reset tries again after a deadlock.** `make demo-up` failed once here because the
nightly integrity scan read a table while `demo_reset.py` emptied it. The reset is one transaction, so
a cancelled one changes nothing: it is tried up to five times, for a deadlock only. The risk existed
before Phase 13 and could have hit a demo.

## 2026-12-21 — Phase 14 (fair work and client trust; designed by Taeen with Claude Code, built by Salwa)

These decisions were made by Taeen (team leader) before Phase 14 starts. They are binding for the
builder; `DEVSYNC_BUILD_SPEC.md` §25 holds the full detail. Sources: Taeen's two briefs, kept word
for word in `docs/policy/briefs/`. Salwa's own decisions follow from D396.

**D366 · A new Phase 14, and the old Phases 14–15 become 15–16.** Phase 14 is now "Fair work and
client trust" (§25): Taeen's Client Trust & Review System and the Worker & Client Rights,
Responsibilities and Dispute Resolution Policy, both in full, in one phase. The old Phase 14
(performance, scaling, hardening) is Phase 15 and the old Phase 15 (experiments, documents,
deployment, demo) is Phase 16, with their contents unchanged. Demo phases become {5, 12, 16}
(`DEMO_PHASES` in `phase_gate.py`), §14.13's rows move with their phases, and Demo 3 covers
phases 13–16. The demos were moved later by the course (Demo 2 in January, Demo 3 after it; dates
go into `PROGRESS.md` when confirmed), so nothing is cut for time. Entries before D366 and older
plans, reviews and logs keep the old numbers: they are history; live documents use the new ones.
Rejected: dropping the performance phase (the demo and §22 need its evidence); splitting the new
feature across two phases (Taeen wants it whole).

**D367 · The legal boundary is part of the product.** Administrators make platform decisions under
the platform's rules, not court judgments; nothing waives a statutory right or stops anyone going to
a court or competent authority; the law of Bangladesh prevails. The sentence of §25.0 item 8 appears
in the policy, on every decision and appeal notice and in the user guides. The policy carries
`legal_review = PENDING` and a visible "Proposed policy" banner until an admin records that a
qualified Bangladeshi lawyer reviewed it (worker classification, payments and refunds, IP,
termination, liability, privacy, dispute resolution, retention, lawful requests; §23 item 14).
Payments stay simulated and the policy says so. Rejected: presenting the draft as final (the brief
itself says it needs legal review first).

**D368 · Policies are structured sections, not Markdown.** A policy is a list of sections with ids
(`5.3`) and plain-text blocks (paragraph, list, table, note), validated by a schema and rendered by
one React component. Section ids are what decision records cite. Downloads are plain-text files
with version, dates and sha256 in the header. Rejected: Markdown (it needs a new renderer dependency
and a sanitiser under the strict CSP); HTML (never rendered from data).

**D369 · Acceptance is recorded, role-specific, and versioned.** `policy_acceptances` stores user,
document, version, role, time, the hash of the checkbox text and the acknowledgement keys; the IP
and user agent go to the audit entry written with it (the audit log already stores them, so no
second copy). Registration replaces `accept_terms` with the policy's own checkbox sentence and the
role acknowledgement (both unchecked), and sends the versions shown: an outdated one is 409.
Existing users accept at their next sign-in (none has a stored acceptance today, and the policy's
success criteria need everyone). Material changes give at least 14 days' notice and need
re-acceptance from `effective_at`; minor ones only notify (a user satisfies a kind with an
acceptance at least as high as its latest material version in force). Tests never publish a
version that becomes current on the real clock (it would force every user in the shared test
database to re-accept): they schedule versions ten years ahead and use a frozen clock. One helper gates the actions listed in
§25.4.5 and never the rights listed there (reading, export, deletion, sign-out, withdrawing,
taking part in an open case, and filing an appeal of a decision or sanction about the user).
The policy box is enabled only after the policy was opened in the form (policy 13.1 "open … read";
no forced scrolling). Rejected: gating every route (would block data rights); one combined
checkbox for every document (policy 13.2 asks for role-specific acknowledgements); requiring a
scroll to the end (inaccessible and proves nothing).

**D370 · The project agreement.** Every policy 5.1/6.1/7.1/7.2 field maps to project data, a new
project or milestone column, or fixed policy text (§25.5.1). Versions are immutable and hashed;
the client accepts at publish; accepting an invitation accepts the version shown; "Start project"
needs the client and every active member (409 naming who hasn't). After the start the agreement
changes only through an approved plan change or a dispute outcome. Projects that started earlier
get a legacy version built from their data with no invented acceptances and are never re-blocked.
IP defaults to "the client owns each milestone's work once it is paid"; pre-existing developer
tools stay the developer's; portfolio use is the client's choice of three. `notice_days` is the
notice a member is asked to give; leaving stays immediate (nobody can be made to keep working) and
a leave without notice is a fact a Member left case may cite, never an automatic penalty. Rejected: a free-text
contract (can't be enforced or cited); asking old projects to re-accept (would stop live work).

**D371 · Acceptance criteria and the revision limit.** Every milestone has 1–10 deliverables and 1–10
numbered acceptance criteria and 0–5 included revisions (default 2). "Request changes" must name
the unmet criteria with an explanation each. At the limit the API refuses more change requests
(409) and the client chooses: approve, open a Deliverable dispute, or propose a plan change. That
enforces "no unlimited revisions" without trapping a client with defective work. Revisions ordered
by a dispute decision don't count. Rejected: an override button for the client (it would make the
limit meaningless).

**D372 · Scope changes build on `plan_change_requests`.** §7.3's plan change agreement was deferred
in Phase 9 (D141) and never built; it becomes the scope-change record (policy 5.2): EXTEND_MILESTONE
(more work and days) or CHANGE_ORDER (a new milestone with a fixed price), approved by the other
side within 3 working days. A change-order milestone has `fixed_gross_paisa`, `share_bp = 0` and
sits outside the 10 000 bp sum, so no agreed amount moves; the budget grows by its price; one
function gives every milestone's gross for every money path; ledger verify must pass. Extra days
extend the deadline the [PCS] timeliness input uses, so developers aren't scored late for agreed
extra work. Rejected: re-dividing shares (it would change amounts both sides already agreed).

**D373 · Questions for the client.** A discussion thread can be a "Question for the client" (or, from
the client, for the lead), due within the agreement's response time. Answer times are shown to both
sides and are evidence; they feed no score automatically (communication is rated by people). This
gives developer right 3.1.6 and client duty 4.2.5 a record without a new messaging system.

**D374 · Developer → client reviews, version 2.** Payment reliability, communication, requirement
clarity, fairness (1–5 each), overall experience (1–5), "would you work with this client again?"
(yes/no), comment. Old reviews are immutable, so they are mapped when read (`clarity →
requirement_clarity`, `timely_approvals → payment_reliability`, `fairness → fairness`) and only
count where they have a category. "Would work again" is shown only as a percentage from 3 answers,
never per review, to protect developers from retaliation. Blind reveal, the window and contests
don't change.

**D375 · Payment reliability comes from records.** A pure function classifies a funding record per
milestone that became ready after the start (due `funding_days` after it became ready) and a
release record per decided submission (due `review_days` after submission): On time, Late
(including auto-approval and overdue), Pending, Disputed (excluded while open) and Resolved dispute
(neutral). A disputed payment counts late only if the decision found the client responsible and
released money to the developers (brief A, policy 12.3). The percentage shows from 3 records; no
amounts are ever shown. D231's `on_time_approval_rate` now uses this function. Rejected: rating
payment only by reviews (the brief asks for records); counting every dispute against the client
(an allegation is not a finding).

**D376 · The client trust summary, history and profile.** `client_reputation` gains category
averages (trust-weighted as D231), would-work-again counts, payment counts, unresolved payment
disputes and the stored star display; it is recomputed after each relevant event and nightly. A
history row is written only when a displayed value changes, with a reason from fixed templates (no
personal data). A new client profile page (screen 56) shows all of it with "How these numbers are
made". It stays outside the [PCS] model: no worker equation, golden value or test changes.

**D377 · Clients respond to reviews; content rules.** One public, immutable response per
developer-to-client review, within 30 days of the reveal. It can't hide or delete the review. Reviews
and responses are checked for credentials and private information before saving. An admin can hide
a comment or response only from a report, with step-up and a reason; the stars stay. A negative
review is never removed for being negative; removal stays the contest decision. Developers don't
get responses: their public profile shows no review texts, and they already have contests.

**D378 · Client filters in search.** Minimum stars, minimum completed projects, no unresolved payment
disputes, and include new clients (on by default, so new clients aren't shut out). Saved as the
developer's defaults if they wish. They only narrow one developer's results; no client is blocked
from receiving bids.

**D379 · Dispute categories.** The policy's ten map onto DevSync: Deliverable (today's
MILESTONE_QUALITY, relabelled), Payment (new: the lead against an unfair change request, a client
who doesn't decide in time, or a ready milestone left unfunded past its funding period; a funding
record stays a plain fact and is not marked disputed), Scope, Deadline, Communication, Abandonment (both directions, with an
inactivity rule), Intellectual property, Confidentiality, Misconduct (new; between participants
of a shared project, or opened by an admin from a report or another case, with the respondent as
the only party so a reporter stays anonymous), plus the existing team
split, unfair review, member left and other. "Account-related" disputes are appeals of sanctions.
Only Deliverable, Payment and the existing money categories freeze money, and only the disputed
milestone's (policy 6.3–6.4). Every case has a person as respondent: approval and release are one
ledger transaction, so "approved but unpaid" can't arise; payout shares go through the split
dispute.

**D380 · Five stages and working days.** Direct resolution (3 working days, skipped for abandonment,
IP, confidentiality, misconduct, member left, unfair review, or when the opener reports threats,
fraud or a security risk), formal case (3 working days, replacing the 72 h constant for new cases),
investigation, decision, appeal (7 calendar days). Either party may escalate from direct
resolution early (policy 9.3). After an appeal returns a case, the next decision goes straight to
RESOLVED and its held parts run at once. Working days are Sunday–Thursday in Asia/Dhaka
minus an admin-edited holiday list, computed by a pure function. Every period is shown as a service
target, not a legal deadline. Old cases keep their path.

**D381 · Settlement offers.** In direct resolution either party may offer an outcome the category
allows, with a preview; acceptance applies it through the same engine as an admin decision in one
transaction, ends the case as SETTLED and has no appeal (it was agreed). One open offer at a time;
offers lapse when the stage ends.

**D382 · Investigation.** An admin claims a case (or a senior admin assigns it) and declares no
conflict (relationship, money, participation, other); a pure function also refuses parties,
participants, the opener or reporter and, for appeals, the decider and investigator. The
investigator can request information, keep private notes, refer for senior review and escalate a
suspected fabrication to a linked misconduct case. The nine checks of policy 9.4 must all be ticked
before a decision. Rejected: auto-assignment (we have two admins; claiming with a declaration is
clearer and auditable).

**D383 · Decision records and templates.** A decision is a hashed, append-only record with every
part policy 9.5 lists (summary, terms cited, evidence, policy sections, findings and against whom,
the outcome, explanation, appeal instructions). Templates for each row of policy 10.2 and the two
examples of 14.4 only prefill text. Outcomes cover all of policy 9.5, including extensions, a
required revised scope, handover and termination, and sanctions on the same form; at most one money
outcome.

**D384 · Money waits for the appeal window.** For cases opened from Phase 14, money outcomes, review
removal and bans run when the 7-day window ends, when every party accepts the decision, or when the
appeal is decided; the escrow stays frozen meanwhile. Directions that keep work moving, warnings,
restrictions and protective measures apply at once. This supersedes D268's "applied at once" for new
cases. Rejected: paying out and clawing back after an appeal (money already in a developer's wallet
can't be taken back without breaking the ledger's rules).

**D385 · Appeals and senior admins.** `users.admin_senior`; the first admin is senior; seniors grant
it with step-up; the last senior can't lose it. Appeals go to an eligible senior admin who is neither
the decider nor the investigator; if none exists the appeal waits and a critical alert is raised
(fail closed). Confirm, modify, reverse, or return once for a new investigation whose decision is
final; its notice repeats that external remedies remain open. The seeds have two admins.

**D386 · Proportional sanctions and restricted mode.** Informal warning, formal warning, restriction
(bidding, publishing, messaging, reviewing, opening cases; ≤ 90 days), suspension (≤ 90 days), ban
(senior only). Each records the six proportionality factors, the reason and the policy sections,
and is explained to the user. D275's suspend/restore and D272's flag sanction go through this one
service. A suspended user can sign in to a restricted mode (sanctions, appeals, policies, export,
deletion, sign-out, and taking part in a dispute already open about them) so they can appeal,
answer a case and use their data rights; this changes D275's "refused at sign-in". OPENING_CASES
never blocks a threat or harassment report. A sanction issued in a decision is appealed with the
decision, never separately. Rejected: suspension without sign-in (the user couldn't appeal or
export); locking a suspended respondent out of their case (one-sided decisions).

**D387 · Bans and banned identities.** A ban acts as a suspension until its appeal window or appeal
ends, then becomes final and the verified email and phone are stored as keyed HMAC digests; new
registrations with them are refused with a neutral message. No raw identifiers are kept.

**D388 · Reports.** Anyone signed in can report a user or content they can see, in one category per
policy Part 8 item. The reporter is acknowledged at once and told the outcome in general terms. The
reported person never learns who reported (tested across every response). Threat reports come
first and raise an alert. Admins act by hiding content, sanctioning, opening a misconduct case or
no action, with a note.

**D389 · Evidence integrity, access, retention and lawful requests.** Canonical-JSON sha256 on every
case record, agreement and policy; a per-case manifest with "Verify"; append-only tables; evidence
views audited once per admin per case per day. Case data is kept 5 years after closing (a setting,
for the lawyer to confirm), then bodies are replaced with a note and hashes and decisions stay. A
senior admin can export one case for a lawful request with step-up and a reason; the link lasts an
hour.

**D390 · The payment timeline.** A read-only timeline per project from the ledger and milestones
(commitments, funding, submissions, approvals, releases, refunds, freezes, decisions, with
transaction references), shown to the client and lead by milestone and to each member for their
own payouts, and added to dispute evidence. No new money table.

**D391 · The dispute dashboard.** Overview cards (total, open, awaiting a response, under
investigation, awaiting an appeal decision, resolved in 30 days, median and mean time to
resolution), queue filters (stage, category, mine, unassigned, senior review, overdue) and a case
view with everything policy 14.2 lists (defined in §25.6.7, including the amount involved, shown to
admins only).

**D392 · Defaults.** Review period 5 days, funding period 3 days, response time 48 h, revisions 2,
notice 2 days, review responses within 30 days, percentages from 3 records or answers, 3 working
days per stage, appeals 7 days, abandonment after 7 days, IP and confidentiality cases up to 180
days after the end, sanctions up to 90 days, 14 days' notice for policy changes, retention 5 years,
an empty holiday list. All are §6.2 settings (§25.14).

**D393 · Notifications and jobs.** One catalogue (D162) gains the rows of §25.15; jobs
`client_trust.refresh`/`refresh_all`, `disputes.advance` (15 min), `sanctions.expire` (15 min),
`retention.purge` (nightly), `case.export` (long-job registry, D305), `policy.notify`.

**D394 · Migration 0021.** One migration `0021_fair_work` after `0020_integrations`: new tables with
forced RLS, append-only triggers, enum values in an autocommit block (D38), the policy v1 documents,
legacy agreements, `ready_at` backfill, `scores_version` default; a downgrade that refuses to drop
tables holding rows.

**D395 · Order of work and the gate.** (1) renumbering, migration, calendar, hashing; (2) policies and
acceptance; (3) agreement, criteria, revisions, questions, plan changes; (4) client trust and the
payment timeline; (5) disputes v2 and appeals; (6) sanctions and restricted mode; (7) reports and
content rules; (8) evidence integrity, retention, export; (9) notifications, seeds, E2E, baselines,
`phase14_checks`, security review, documents. The E2E is `e2e/phase14.spec.ts` on Chromium, once
(Phase 14 isn't a demo phase). `phase14_checks` runs Phase 13's checks, then §25.16's list,
including the ten policy scenarios.

Decisions D396 onward were made by Claude Code with Salwa, by Salwa's instruction for this phase
("decide, record, report"; it overrides CLAUDE.md's "ask, don't guess" for Phase 14 only).

**D396 · A milestone's share is taken from the agreed base, not from the grown budget (adjusts
D372).** §25.5.4 lets a change order raise `budget_paisa` and also says no other milestone's amount
changes. Both hold only if shares are taken from `budget_paisa` minus the sum of
`fixed_gross_paisa`. `milestone_gross` does that and every money path calls it. Rejected: shares of
the grown budget (every unfunded milestone would silently cost more); a second stored budget column
(two numbers that can disagree).

**D397 · A change order in the reward and in progress.** The [PCS] reward compares a price with the
market value of a share of the project. A change order has share 0, so it earns no reward and
carries no penalty: its price was agreed separately. For progress and the budget risk the service
passes weights in proportion to each milestone's gross (whole basis points, summing to 10 000);
without a change order they equal the shares. No formula of §9 changes. Rejected: weight 0 in
progress (a project would read 100 % with paid work still open).

**D398 · `review_guard()` is replaced, not left alone (adjusts §25.1).** The trigger names the
columns it protects, so new columns would be editable. It now also protects `scores_version` and
`would_work_again`, and lets the four `comment_hidden*` columns change once, false to true.
Rejected: a second trigger (two places to keep in step).

**D399 · The user agent of an acceptance goes into the audit entry's `after`.** The audit log has an
IP column and none for the user agent. Rejected: a new column on a hash-chained table (it would
change what the chain covers).

**D400 · The new settings are version 8, in `platform_settings_v8.json`.** The start prompt names the
v2 file, but seven versions exist and published versions are history. Rejected: editing v2.

**D401 · A refunded predecessor also makes the next milestone ready (adjusts D375).** §25.3.2 lists
APPROVED, AUTO_APPROVED and PAID. The money code already treats REFUNDED as done, so the client can
fund the next milestone then. Without `ready_at` that milestone would have no funding record and no
Payment dispute could be opened about it. Rejected: two meanings of "ready".

**D402 · One canonical hash for records; the preview hash stays as it is.** `core/canonical.py` hashes
agreements, policies and case records. D291's preview hash uses another form, is never stored as
evidence and has a pinned test, so it is not moved.

**D403 · `ACCOUNT_SUSPENDED` is 403, and one allow-list in one place.** It was 401, which signs the
browser out. A suspended session now loads, and the session middleware refuses every method and
path that is not on the restricted-mode list, before any route runs. Rejected: a check per service
(one forgotten call would open a route); a check per router (new routers would start open).

**D404 · Policy documents survive `make demo-reset` without their author.** `created_by` refers to
`users`, whose TRUNCATE cascades. The table joins `PRESERVED`, as `question_bank` did. Rejected:
reloading the texts on every reset (published documents must not be rewritten).

**D405 · A budget raise in team repair creates an agreement version.** Team repair can raise the
budget (D127), which changes amounts in the agreement. The raise writes a new version with
the client's acceptance and its reason. After the start it is ACCEPTED at once, because it only adds
money for the team, and the members are told; before the start it is PROPOSED and the members
accept it. An edit that changes no agreement term creates no version. Rejected: refusing the raise
(repair would stop); leaving the agreement with an old amount.

**D406 · A termination decision ignores its own case and pauses the project until it runs.**
Cancelling is refused while any dispute is open, and the deciding case is open. The termination
outcome leaves out its own case only; other open cases and milestones waiting for the client still
refuse it at preview, by name. From the decision until it runs the project is ON_HOLD, so nothing is
funded or submitted during the appeal window. Rejected: cancelling at once (D384 holds money).

**D407 · A held outcome that can't run is never dropped.** It is checked again when it is due. If the
facts no longer allow it, the case keeps its state, the escrow stays frozen, a critical alert
`OUTCOME_NOT_EXECUTED` is raised once and the job tries again. Rejected: marking it done; running a
part of it.

**D408 · The stored stars are what everyone sees.** The Bayesian display depends on the platform mean,
which moves when others are reviewed. Pages, cards and filters all read `display_stars`, refreshed on
events and every night, so a filter never disagrees with the card. A change caused only by the mean
writes a history row "Platform average updated" (adds one template to §25.3.3). Rejected: computing
it on read (one more query per card, and filters could disagree).

**D409 · The old decision route is for old cases only.** `POST /admin/disputes/{id}/resolve` answers
only `process_version = 1`; `/decision` answers only version 2; each refuses the other with 409.
Rejected: one route for both (a new case could skip the checklist and the appeal window).

**D410 · Deleting the account doesn't escape a ban.** Digests are stored when a ban becomes FINAL, but
deletion clears the email and phone first. If a ban is active at deletion, its digests are stored in
the same transaction and removed if the ban is lifted or overturned. An appeal already filed is
still decided. Rejected: refusing deletion during a ban (deletion is never gated); no digests (a
banned person could delete and register again).

**D411 · What "overdue" means.** §25.6.7 counts overdue cases but gives an investigation no deadline. A
case is overdue when its stage deadline has passed in NEGOTIATION, EVIDENCE or APPEAL_WINDOW, or when
it has been UNDER_REVIEW for more than 7 days (D274's number). Rejected: leaving investigations out
(the slowest cases would never show).

**D412 · A paused project resumes when the decision is made.** A Member left case pauses the project.
With D384 the pause would last through the appeal window too. The project now resumes at the
decision; only the disputed money stays frozen. A termination is the exception (D406). Rejected:
waiting for RESOLVED (the whole team would stand still for 7 more days).

**D413 · An offer can't lower a third member's share.** In a payment split case the opener and the
lead may move shares between themselves; every other member keeps at least the share proposed when
the case opened (422 otherwise). Rejected: any split the two agree on (two people would settle a
third person's pay).

**D414 · Who may take a returned case.** Any eligible admin except the first investigator and decider,
including the senior who returned it. Rejected: excluding that senior too (with two admins the case
would wait for ever).

**D415 · Every write route is GATED or FREE.** §25.4.5's two lists don't cover every route. One table
lists each write route as one or the other, and a test fails for a route that isn't listed. Work
actions the spec doesn't name (splits and objections, lead and removal requests, formation, project
files) are gated; leaving, declining, wallet deposits, profile and skill tests are free. Rejected:
free by default (a new write could slip past the gate).

**D416 · Notices that can't be switched off.** Policy, sanction, decision and appeal notices ignore the
notification preferences, like the account emails of D163. A person must learn about a sanction and
the deadline for appealing it.

**D417 · New cases reuse `claim` and `requested_outcome`.** `claim` holds the description (50 to 4000
characters) and `requested_outcome` the outcome's key; free text goes to `requested_text`. Rejected:
new columns beside NOT NULL ones that say the same.

**D418 · A table for "Accept the decision" (adds to §25.1).** Money runs early when every party accepts,
and the spec has nowhere to record it. `decision_acceptances` (decision, user, time) is append-only
with one row per person and decision. Rejected: a column on `dispute_decisions` (append-only) or a
flag on `disputes` (no proof of who and when).

**D419 · A Payment case about a change request.** The submission stays CHANGES, because that state is
final (D266). The milestone goes to DISPUTED with its escrow frozen; a release pays it, and
upholding the request makes it ACTIVE again without counting a revision. Rejected: reopening the
submission (it would rewrite a recorded decision).

**D420 · Small schema additions §25.9 needs and §25.1 doesn't list (adds to §25.1).** `sha256` on
`dispute_evidence` and `settlement_offers` (§25.9 hashes snapshots and offers); `purged_at` on
statements, notes and snapshots (the retention purge must show what it did, once); `file_ids` on
`disputes` (the opening form takes up to 10 files, §25.6.3); two file kinds, REPORT_FILE (opened by
its uploader and admins only, so a report about a person outside any project can carry evidence)
and CASE_EXPORT (opened only by the senior admin who asked for it); dispute origin ADMIN (§25.6.6).
Rows older than Phase 14 keep an empty hash and are shown as "not hashed": inventing one now would
claim a check that never happened. An information request is readable by the person asked and
admins, not by the other party (stricter than the plan's table).
A person's own acceptance row is inserted in their own database session, so registration writes it
in the transaction that creates the account; the row policy allows only their own id and role and a
PUBLISHED document whose kind and version match. Every other new table is written by SYSTEM.

**D421 · Item 1's small choices.** (1) A person's data export leaves out that a comment was hidden, who
hid it and why: the export's guard refuses any column named "hidden", and it isn't loosened; the
notice tells them instead. `would_work_again` is left out too (§25.3: shown only as a percentage).
(2) Until D395's item 5, a dispute opened through the old form is `process_version = 1`, because the
database default is already 2. (3) The three tests that migrate the shared test database back to an
older version first run the demo reset, since 0021 refuses to go back while its records exist.
(4) The gate's Phase 14 step calls `scripts/phase14_check.py`, which item 9 writes: until then the
Phase 14 gate fails, on purpose. Rejected: a step that passes with nothing behind it.

**D422 · How the policy item was built (D415's gate and small choices).** (1) The gate runs in one
place: `acting()`, which every write outside sign-in uses, checks the acceptance after the
authorization and looks the route up in `core/policy_gate.py`. The plan put a call in each service.
Reason: a forgotten call can't open a hole, and a write in neither table is gated. (2) Free beyond
§25.4.5's list, because they protect the person, cost nothing or only undo: previews, bid
eligibility, contesting a flagged review, deleting one's own comments, posts and files, verifying a payment method,
wallet deposits, declining, leaving, profile and skill tests. (3) The server sends the words beside
the boxes and hashes the same constants, so the stored hash always matches what was on the screen.
(4) Version 1 is always in force, and a published later version may be accepted before its date, so
nobody is stopped on the day it starts. (5) Publishing needs a changed text, a summary of changes
and a date not before the previous version's; one draft per document at a time. (6) One extra
route, `GET /admin/policies/{id}`, and the edited version's time in the save, so two admins can't
overwrite each other (409). (7) `/me` says whether the policies are accepted; the app then opens the
acceptance screen first, or a sheet over the current page when an action is refused, and sends that
action once more. (8) "Policies" is in the account menu, because the app has no help menu. Rejected:
checks in the browser only (the server refuses either way) and a banner instead of the screen
(people would meet the refusal in the middle of their work).

**D423 · How the agreement item was built (D370–D373, D390, D396's details).** (1) Two routes beyond
the plan: `PATCH /projects/{id}/agreement` for edits while bidding (a reason is required and every
bidder is told), and `GET /projects/{id}/questions` for the unanswered questions, most urgent first.
(2) Accepting an invitation accepts the agreement, so the request carries the version on the screen;
an older one is a 409 `VERSION_CONFLICT`. (3) An agreement is ACCEPTED only when every place in the
team is filled and everyone accepted: a new member has to accept too. (4) Publishing and the
bidding-terms changes run as SYSTEM acting for the client, so the project and its agreement are
written in one transaction. (5) Each agreement keeps the platform fee and the automatic-approval days
it was made with, and names its version of the standard terms, which are pinned by hash. (6) No
AGREEMENT_PROPOSED notice: at publication there is nobody to tell yet. (7) A plan change always moves
the deadline by its days, and the members' reserved hours follow it. A change order pays exactly its
price: no reward, penalty or refund from a payment policy (shown as "Fixed price"); team repair
counts only the original budget; without a change order the progress weights stay the exact shares.
(8) A submitted, finished or disputed milestone can't be extended; a change order can follow it.
(9) The limit of five plan changes per project and day is counted from the records in the service
(409 `LIMIT_REACHED`), because the rate limiter counts per person. (10) Migration 0021 lets SYSTEM
insert milestones, dependencies and plan baselines: an approved change is written for both sides, and
until now only the client could insert them. (11) The last milestone's submission lists third-party
components and licences; "None" is an answer. (12) Any member's post answers a client's question, and
the client's post answers the team's; a trigger records the time. (13) The lead's payment timeline
leaves out refunds and rewards that a payment policy caused, because they would show a teammate's
rating result (D220). (14) The Agreement tab opens before the start, Plan changes with it. (15) A
wizard draft may keep short requirements; the Agreement step asks for 50 characters before Review.
Rejected: accepting without a version (people could accept terms they never saw), and a change order
as a share of the budget (it would change every other milestone's price).

**D424 · How client trust was built (D374–D378, D408's details).** (1) A dispute the client opened and
then withdrew, or one between developers, doesn't change a payment record after it ends. Otherwise a
client could hide a late payment by opening a case and withdrawing it. (2) One more route,
`GET /me/search-preferences`: the page has to read the defaults it saves. They only fill the filter
form, once per visit, so a shared link wins and cleared filters stay cleared. (3)
`include_new_clients=false` leaves new clients out even without a minimum: §25.3.7 defines it only
beside the two minimums, but a switch that did nothing on its own would mislead. (4) Three more
history reasons, because §25.3.3's seven don't cover every change: "Payment made on time",
"Records recalculated", and D408's "Platform average updated". The reason is worked out from the old
and new values, so a delayed or repeated job still names the right one, and a change in stars is
recorded only when the shown decimal changes. (5) Payment records are listed for completed projects
only: a running project's milestone names stay with its team; the counts include running projects.
(6) The number of counted reviews is stored inside `category_avgs` under `overall`, so 0021 needs no
further column. (7) Guests see nothing about the client on a card, as on the project page (D50). (8) A
review card in the workspace links the client to their profile, the one place to respond. Rejected:
computing the trust block when a page is read (cards and filters could disagree, D408).

**D425 · What waits for the appeal, exactly (D384's detail), and a release percentage's companion.**
(1) §25.6.3 holds money outcomes, review removal and bans. Four more wait too, because after them an
appeal could change nothing: a new split and a termination (both pay people), a rejected claim (it
restarts the automatic approval, so the money could leave during the appeal) and a kept review (its
contest is decided once). Directions that keep work moving still apply at once. (2) A revision and an
upheld change request may carry extra days, because the milestone needs new dates to be redone; that
is one outcome, not two. (3) "No action" and "Claim rejected" are never offered together: the second
is for a case that holds money. Rejected: holding only what the spec names (an appeal against a
rejected claim would come too late).

**D426 · What a dispute may hold and ask for (D379, D380's details).** (1) Only Deliverable, Payment,
Payment split, A member left and Something else can hold a milestone's money, and one such case can
be open per milestone. The other categories hold nothing, so they never stop a claim on the money. (2)
A person who reports conduct asks for "clear directions" or "a warning or another measure", never for
a named sanction: that choice is the admin's (§25.7). (3) The review dispute opens from the review and
the split dispute from Payments, so the general form doesn't offer them. (4) The form offers no task
picker; the API accepts `task_id`. (5) The team view gains `client_id`, because a member has to name
the client. (6) The Disputes tab stays after the project ends, because three categories are open for
180 days more. (7) A case about a cancelled project starts in direct resolution and can't be
withdrawn: its money has to be decided. Rejected: asking for a ban by name (it would read like a
charge, and every allegation would name a punishment).

**D427 · What offers and decisions do, exactly (D381–D384's details).** (1) "Agree the new scope
first" and "Pay by a set date" are directions: the record is binding on both sides, and nothing in
DevSync blocks work on its own. (2) An arranged handover applies at once, as an approved removal does.
(3) Ending a project carries the part paid for the disputed milestone, 0 to 100 %. (4) The two sides
can't settle on removing or keeping a review, rejecting a claim or a handover: those need an admin or
touch a third person. (5) An offer of "No action" says in at least 20 characters what was agreed. (6)
Time in a paused project doesn't count as absence. (7) An admin who stepped back can't take the case
again. (8) Cases can be taken from the formal stage on, so an admin can read along early; questions
start with the investigation. (9) A party sees other members' pay only as a sum (D220). Rejected:
blocking submissions until a scope is agreed (it would let one side stop the whole project).

**D428 · Who sees what of a case, and small process rules (D382, D383, D385's details).** (1) In a
conduct case an observer sees "A participant" instead of names and no reason; in every case, no
result until the case is over. (2) The parties read "an admin", not the investigator's name. (3) Each
person has 20 statements per stage. (4) A cited term is written `m<n>.<id>`, and a decision cites the
policy version in force when the case opened. (5) A party who accepted the decision can't appeal it.
(6) An offer's preview goes stale when anything it shows changed, a person's name included: what is
accepted is what was read. (7) The appeal has its own preview route,
`/admin/appeals/{id}/decision/preview`. (8) The code that opens cases the old way lives in a test-only
module, so nothing in production can create one. (9) The words for offers, findings and appeals have
one owner, `fair_work_labels.py`; a frontend test reads the Python files and compares every word.
Rejected: showing the investigator's name (an admin should not be approached privately).

**D429 · How a sanction is issued and what it closes (D386's details).** (1) The length is sent as
`days`, 1 to 90, and the server works out the end, so a wrong clock can't lengthen it. (2) The older
suspend action and an integrity flag's suspension now carry the full basis (reason, policy sections,
six factors) and create the same record; the flag's yes/no field is replaced. (3) Restrictions are
enforced from one table of routes. Approving, paying, handing in work and check-ins have no scope:
a restriction must not hurt the other side of a running project. (4) Restricted mode runs in its own
middleware and is closed by default: a route that isn't listed answers `ACCOUNT_SUSPENDED`, a new one
included. (5) After a final ban the account summary and `GET /me/sanctions` stay open, because the
page that offers export and deletion needs them. (6) Public pages other than the policies are closed
to a suspended session. (7) A suspended admin can still sign in with the second step, and reaches
only the same few pages. (8) The audit action is `user.sanction` (before: `user.suspend`), with the
kind in the entry. Rejected: a new end date typed by the admin (a time zone slip changes a
penalty).

**D430 · What a suspended person can do in their own case (D386, §25.7.4's details).** (1) They may
answer, make and accept offers, move the case on, withdraw what they opened and appeal. (2) They may
upload a file to the project only while they are in an open case there; the project's Files list stays
closed, so the upload is offered inside the case. (3) They can't leave a team, because that moves
other people's money. (4) They still get emails about their case and their sanctions. (5) A reminder
goes out 24 hours before a suspension or restriction ends. (6) The demo's one-click sign-in still
refuses suspended accounts. Rejected: closing the case routes (nobody loses their own defence).

**D431 · Appeals of a sanction (D385, D386's details).** (1) They have their own admin routes under
`/admin/sanction-appeals` and their own list under Users → Appeals, because they have no dispute. The
person can take the appeal back at `/me/sanctions/{id}/appeal/withdraw`. (2) A senior admin can keep,
end or soften the sanction, never harden it, and the milder one can't be appealed again. (3) Lifting a
sanction closes its open appeal as "Reversed". (4) A final ban can't be lifted; an open appeal keeps
it from becoming final. Rejected: one queue for both kinds (the case view would need a case).

**D432 · Sanctions inside a case (D383, D384's details).** (1) Only the case's investigator can set a
protective measure, a restriction or a suspension. It can be appealed directly and ends with the
decision, but not when the case is withdrawn. (2) A decision can sanction only the people its finding
names; a ban needs a senior admin. (3) A sanction from a decision is appealed with the decision. An
appeal that is reversed or sent back ends all of the decision's sanctions; a changed one ends those it
names, and may change only the sanctions. (4) The decision record keeps its sanctions, and each party
sees only their own. Rejected: showing them to the other side (a sanction is between the person and
the platform).

**D433 · Digests of banned identities can be deleted, by SYSTEM only (completes D387, D410).** When a
ban is lifted or overturned its digests go, so 0021 has a delete policy and grant for the worker and a
trigger that refuses changes instead of one that refuses deletes. No other Phase 14 table can lose a
row. Rejected: keeping the digest with a "lifted" mark (it would keep personal data without a
reason).

**D434 · Where restricted mode lives on the screen (screen 61).** `/sanctions` is the one page of a
suspended account: the sanction, its reason and dates, the appeal, their open cases, the policies,
data export and deletion. `/settings` is closed there. The sign-in page no longer says "account
suspended", because signing in works now. E2E for it is part of `phase14.spec.ts` in item 9, as the
plan lists.

**D435 · What a person may report, and who sees the report (D388's details).** (1) "Can see" follows
each item's own rules: a revealed review and its response, a comment or post in a workspace the
reporter belongs to, a statement of a case the reporter is a party to, any active or suspended
account. Anything else answers 404, so a report reveals nothing about an item the reporter couldn't
read. Nobody can report themselves. (2) Attached files must be the reporter's own. (3) A restriction
on opening cases stops reports too, except reports of harassment or threats. A suspended person can't
report; their open case and their appeal stay open to them. (4) An admin can report, can't handle
their own report, and never sees a report about themselves: the queue leaves it out and the page
answers 404. Rejected: letting the reported admin read it (the reporter's name is on it).

**D436 · How a report is handled (D388's details).** (1) The first eligible admin to open a report
moves it to "Under review"; nothing else is claimed. (2) One action ends it, always with a note of
20–1000 characters that only admins read. (3) Only a review's comment or a response can be hidden
(§25.3.5); other content is dealt with by a sanction or a case. The two hide routes do the same as
the report's action and need the report. (4) A sanction from a report has `source = REPORT`. (5) A
misconduct case opens in the reported item's project, or, for a report about a person, in a project
they took part in, chosen by the admin; without one, the case can't be opened. (6) Rating
manipulation isn't sent anywhere automatically. The report shows the person's open integrity flags,
and the admin acts there. Rejected: a new flag rule for reports (it would need a schema change and
would double-count what the nightly check finds).

**D437 · The words around a hidden text and a report's outcome (§25.3.5, §25.8).** (1) Four content
rules: threats or harassment, private information, discrimination, abuse. The public reason stored on
the review or response is the rule's label, at least 20 characters as the column requires, and
readers see "Hidden by an administrator: <rule>". The admin's own reason goes in the report and the
audit log. (2) The reporter reads "took action" or "no breach", never which action. (3) The reported
person gets no notice of the report. A sanction or case tells them what they need to know, without
the reporter. (4) Report notices have their own category, which can be switched off: they concern only
the reporter's own reports. Rejected: showing the admin's reason to readers (it would often describe
the report).

**D438 · Where reporting lives on the screen (screen 59).** "Report" is a small flag button on
profiles, reviews, responses, task comments, discussion posts and dispute statements, never on your
own and never for admins, who act through the console. Your reports are at `/reports`, linked from
Settings. The admin queue is "Reports" in the admin menu. Its E2E is part of `phase14.spec.ts` in item
9, as the plan lists.

**D439 · One place for every case-record hash, and what the manifest covers (§25.9, D402's
follow-up).** (1) `app/services/case_records.py` holds one content recipe per record kind (opening,
snapshot, statement, offer, note, decision, appeal), built from the stored row, and every writer
seals with it. Verification uses the same recipe, so a writer and a checker can't disagree. A
consequence: rows written on `phase-14` before this commit (development data only) may not match, and
snapshots made before it have no hash at all and are counted as "skipped". (2) The manifest lists the
case's records, every version of the project's agreement (hash of its terms, D402), and the files
named by the case, its statements and appeals (their stored SHA-256, recomputed from the bytes when
checked). (3) A mismatch raises one CRITICAL `evidence.mismatch` alert listing the records, and every
check is audited. (4) Reading a case or its manifest writes `dispute.evidence_viewed` once per admin,
case and Dhaka day; every read would flood the audit log. (5) New snapshots gain two kinds, AGREEMENT
(every version, hash and acceptances) and PAYMENTS (the payment timeline as the client sees it,
milestone amounts, never one member's own payout); an unfair-review case gets the agreement only.
Rejected: hashing an API response (its shape changes between releases); recording every read.

**D440 · The lawful-request export (§25.9, policy 11.3).** (1) Senior admins only, after a step-up,
with an `Idempotency-Key` and a reason of 50–1000 characters naming the request. The service checks
the step-up before it looks anything up, so a non-senior gets 403 `ROLE_NOT_ALLOWED` only after the
step-up. (2) A `case.export` job (low queue, 10 minutes, 1 retry) writes a ZIP: `case.json` with every
record of the case including admin notes, assignments and acceptances, `manifest.json`, the attached
files up to 200 MB in all (the rest is named as left out in `README.txt`). (3) The ZIP is a file owned
by the admin who asked, stored as a DATA_EXPORT file, so the existing 24-hour purge removes it. The
`case_exports` row's `expires_at` is one hour, and after it `GET …/export` gives no link. (4) Each
admin sees only their own latest export. Rejected: a link for the whole admin team (a disclosure
should have one owner); emailing the ZIP.

**D441 · Retention (§25.9; `retention.case_years`, default 5).** (1) `retention.purge` runs nightly at
03:40 (low queue, 10 minutes, 1 retry). For each case CLOSED more than the period ago, statement and
note bodies become "Removed after the retention period", snapshots become `{"removed": …}`,
`purged_at` is set, and the bytes of the files the case, its statements and appeals name are deleted
(their rows marked deleted). One transaction per case, at most 50 cases a night, so a failure stops at
one case and the next run continues. (2) Hashes, opening forms, decisions, appeals, offers and the
audit log stay, so the manifest still proves what existed; a removed record is "skipped" by the check.
(3) A year is a calendar year; 29 February counts to 28 February. (4) `GET /admin/retention/upcoming`
lists the cases due in the next 30 days. The disputes page shows it only when something is due.
Rejected: deleting the rows (decisions and the audit trail must outlive the texts).

**D442 · What the personal data export adds for Phase 14 (§14.12, D325).** New sections: policy,
agreement and decision acceptances, plan changes you proposed, settlement offers you made, your
appeals, sanctions given to you, your responses to reviews, and reports you made (with their target,
which you chose). Left out with a reason: the admin who decided or handled anything and their notes,
internal hashes and references (a sanction's source id, an appeal's resulting decision), and a hidden
response's hiding details. A review comment an admin hid is exported without its text in "reviews
about you". The checkbox text's hash is left out because the export test refuses any `sha256` column;
the version accepted identifies the text. Rejected: exporting reports about you (§25.8: the reporter
stays anonymous).

**D443 · Items 7 and 8 share one commit (2026-12-22, a deviation from the plan's "each item ≥ 1
commit").** The two items touch the same shared files: the router list in `main.py`, the authz
actions, the policy gate's route table, the authz matrix, the step-up list, the OpenAPI document and
its generated types. Neither item alone builds or passes the route-listing tests without the other's
lines in those files. So they are committed together, and the commit message names both items.
Rejected: splitting the shared files line by line (each half-commit would fail the route-table test
and could not be checked).

**D444 · jsdom's parse5 is overridden to 8.1.1 (2026-12-22).** `npm audit --audit-level=high`
(the gate's dependency step) found GHSA-wp8c-jm64-5g84 in `parse5` 7.x, which `jsdom` 25.0.1 (a
test-only dependency of Vitest) requires. The fixed `parse5` is 8.1.1, and the first `jsdom`
accepting it is 31. An override in `package.json` (`"jsdom": {"parse5": "8.1.1"}`) gives jsdom 25
the fixed parser: Node 24 loads the ES module through `require`, the audit reports 0
vulnerabilities and all 1,170 Vitest tests pass. No package is added; nothing reaches the
production bundle. Rejected: upgrading to `jsdom` 31.3.0 (its `File` and `FormData` break six
upload tests under msw, which would mean changing the test set-up); `npm audit fix --force`
(the same upgrade); lowering the audit level (never weakened). Revisit when Vitest's environment
moves to jsdom 31 cleanly.

**D445 · The stage-3 seed and the Phase 14 gate check (2026-12-22).** §18.4's STAGE=3 is stage 2
plus a Phase 14 part in `seed_demo.py` (it reuses stage 2's helpers, so it isn't a module of its
own). Acceptances and agreements already come with every seeded account and project (item 2,
item 3), so the part adds: a new client, Sabbir, whose "Pharmacy stock app" (Rina and Omar, built
by `_p11_team`) has one milestone approved on time, one funded late, and six cases built through
the real services: settled by an offer, in direct resolution with an open offer, in the formal
stage, under investigation, decided and in its appeal window, and appealed; a new client, Nabila,
with a project open for bids; a second, non-senior admin who decides the cases, with the first
admin made senior (so the senior can decide the appeal live, D385); a 30-day restriction on
reviews for Kamal (the subject of stage 2's R1 flag); one report (Rina about Sabbir); and every
client's trust summary. Deadlines are counted from the real clock, so a running scheduler leaves
the cases where they are. The seed asserts each promise. `scripts/phase14_check.py` has two modes,
as Phase 12's check does: `--tested` runs first in `phase14_checks`, on what the tests and the E2E
left (before the Phase 13 chain reloads the database), and needs a decision and a decided appeal;
`--seeded` runs after `demo_reset` + `seed_demo.py --stage 3`, followed by the ledger check on the
seed. Both verify the audit chain, every decision and appeal against its sealed hash, an audit
entry by the admin for each decision, sanction, policy draft and handled report, that no notice to
a report's target names or identifies the reporter, that the policy pages answer signed out, and
that exactly one published version of each policy is in effect. `--seeded` adds: every active
user has accepted, every project that started (running, finished, or cancelled with escrow
money) has an ACCEPTED agreement, each client's stored payment counts and on-time rate equal the
pure function's for the stored computation time, and a case in each of the five stages. A project
has no start column, so a cancelled one counts as started when it has an escrow. Rejected: a
third, separate seed module (circular imports with `seed_demo.py`); checking the E2E's records
after the Phase 13 chain (they would be gone); checking the one-version rule by publishing a
version in a test (forbidden on the shared database, §25.16).

**D446 · `demo-reset STAGE=3` against its 30 s target can only be measured on the gate laptop
(2026-12-22).** Spec §17.0 and the Phase 14 prompt ask for `make demo-reset STAGE=N` under 30 s.
Measured here (WSL laptop, inside the test container, a throwaway database): the whole stage-3
seed takes 58 s, of which the Phase 14 part is 11.7 s (six cases about 6.5 s, the team 2.1 s,
three accounts 1.2 s); stage 2's Inventory and Phase 11 parts take about 19 s each. Earlier
measurements (D219, D261, PROGRESS) put this laptop at about 2.3 times slower than the gate
laptop, so stage 3 there should be stage 2 plus about 5 s. Stage 2 there was already close to 30 s
after Phase 11, so the target may be missed with or without Phase 14; Taeen measures it at the
Phase 14 gate. It is no gate step and no limit was changed. Running stage 2 for the first time
since item 3 also showed that "Restaurant website refresh" had too short a scope for its agreement
(`MIN_SCOPE`, 50 characters): its seeded requirements text was lengthened; the rule is unchanged.
Rejected: trimming the Phase 14 part below §18.4's list (a case in each stage, both clients, both
admins); speeding up earlier phases' seed parts in this phase (their assertions guard Demo 2).

**D447 · Requirement IDs for Phase 14, and two Phase 13 backlog rows moved to Phase 15
(2026-12-22).** Spec §25 defines no proposal FR-IDs, but `BACKLOG.md` and `FR_MAPPING.md` track
every phase by them. Phase 14 adds FR-TRUST-1..4 (client trust, §25.3–§25.4) and FR-FAIR-1..8
(policies, agreement, plan changes, disputes, appeals, sanctions, reports, evidence; §25.2,
§25.5–§25.9), each pointing at its binding decisions. P13-5 (GitHub push webhook) and P13-7 (proving
a GitHub username) said Phase 14, written before D366 renumbered the phases; neither is in §25, so
they now say 15. New rows P14-1..4: the legal review (§23 item 14), the stage-3 timing (D446), load
tests, and public holidays in the working-day calendar.
*Rejected:* leaving Phase 14 out of the requirement tables (they would no longer cover every
phase); inventing IDs inside the proposal's existing families (FR-DIS-5…), which would read as the
proposal's own; building P13-5 or P13-7 now (not in the approved plan).

**D448 · Fixes made on the gate laptop before Phase 14's gate (Taeen, 2026-12-23).** A check of the
build against §25 found every route, error, setting and job in place, and these three faults:
1. A sanction from an appeal's decision, or from the final decision of a returned case, can't be
   appealed (§25.6.3), but its notice said it could, and "My sanctions" kept saying so after any case
   had ended. `sanctions.issue` is told when no appeal can follow; `appeal_with_case` is true only
   while the case can be appealed.
2. The two new workspace tabs pushed the last ones out of view, so on "Reviews" or "Disputes" (and
   most tabs on phones) the open tab wasn't visible. The bar now scrolls to the open tab.
3. The payment timeline listed the agreed amounts by name; it now keeps the plan's order.
*Rejected:* fewer tabs or a "More" menu (§13.4 fixes the tabs).

## 2026-12-24 — Phase 15 (performance, scaling and hardening; Sara with Claude Code)

D449–D466 were decided before Phase 15 started, in Sara's start prompt (Taeen's tests of PgBouncer,
Nginx and k6 on 24 December are quoted in them); they are recorded here word for word, in order.
Sara's own decisions follow from D467. Plan: `docs/plans/phase-15.md` (approved 2026-12-24).

**D449 · Scope edges.**
- **In:** everything in §17 Phase 15; **a line-by-line check of §15.1–15.7 against the code**, as a
  table in the plan (built, built differently with its decision, or missing), fixing what is
  missing; backlog P14-3 (load and query checks for client trust and disputes); the retention fix
  in D465.
- **Out, unless Taeen says otherwise:** the GitHub push webhook (P13-5, a stretch item); proving
  GitHub usernames (P13-7, waits for Taeen's decision on D364); Judge0's workers on their own
  machine (P13-6, a deployment matter for Phase 16); public holidays (P14-4, needs an official
  list); backups, the restore drill, the `www` → apex redirect and the deployment guide (Phase 16).
- §14.19's private-bucket check applies only if object storage is used. Files are on a local
  volume, so record it as not applicable, with the reason.

**D450 · The load stack is its own Compose project.** `docker-compose.load.yml` goes on top of
`docker-compose.yml` and `docker-compose.prod.yml`, run as `-p devsync-load` with its own database
and volumes and **no published ports**. Settings are production settings with full startup
validation; mail and text messages stay in a local Mailpit through the existing `DEMO_STACK` rule
with a localhost origin. `DEMO_STACK` also opens the page that shows one-time codes, which is one
more reason to publish no port. The CSRF check compares the `Origin` with `PUBLIC_ORIGIN`, and
Nginx answers only to the host `localhost`, so k6 must use that name and port, mapped to the Nginx
container, or every write fails with 403. `api ×3`, `worker ×2`, one scheduler, §15.4's memory
limits. Set `GUNICORN_WORKERS` explicitly: the default is 2×CPU+1, which is 33 per replica on the
gate laptop and can't fit in 512 MB. As a guide, the test stack's API with 2 workers used 374 MiB
after the Phase 14 gate, so 2 per replica fits with little to spare. Without a pooler, 3 replicas × 2
workers × 15 connections is already 90 of Postgres's default 100. `make load` and `make chaos` start it, run, and remove **only
this project** with its volumes, also after a failure. No command may touch the development, demo
or test stack.

**D451 · PgBouncer in transaction mode, in the production overlay** (and so in demo and load), from
a pinned image and digest.
- The API, the workers and the scheduler use it. **Migrations connect to Postgres directly**, and so
  does `demo_reset.py`, which runs in the migrate container. The demo uses another database name
  (`devsync_demo`): `make demo-up`, `seed-demo`, `demo-reset`, `demo-preflight` and
  `ledger-report DEMO=1` must all still work. `demo-preflight` also checks that PgBouncer and
  `redis-cache` are healthy and that their images are already on the laptop: the demo runs offline.
- Row-level security depends on `set_config(…, true)`, which lasts for one transaction, so it is
  safe (§14.15). Prove it: many concurrent requests by different users over few server connections,
  each seeing only their own rows, and an empty context on a fresh transaction. Check that nothing
  uses session-level state (the advisory locks I saw are all transaction-scoped).
- **Tested by Taeen's Claude Code on 24 December** (PgBouncer 1.26.2, transaction mode, 3 server
  connections, our backend image, 600 concurrent transactions; `edoburu/pgbouncer` at
  `sha256:60da975e9d47dd4785df5f855ee803dd54a185cc9509a6c81497b18756cabc08`):

  | Setup | Result |
  |---|---|
  | our `server_settings` as they are | every connection refused: "unsupported startup parameter: statement_timeout" |
  | those parameters ignored, driver defaults, `max_prepared_statements = 0` | 512 of 600 failed: "prepared statement … does not exist" |
  | ignored, `statement_cache_size=0` | 0 failed |
  | ignored, driver defaults, `max_prepared_statements = 200` | 0 failed |

  The transaction-local `set_config` never leaked in the setups that passed. Choose one of the last
  two, record why, and repeat the test on the real stack.
- **Timeouts:** ignoring the startup parameters (`ignore_startup_parameters`) means the values from
  `ALTER ROLE` in `01-roles.sh` apply: the client asked for 4 s and got the role's 5 s. So changing
  `DB_STATEMENT_TIMEOUT_MS` no longer has any effect behind the pooler. Test that `SHOW` returns
  §15.3's values for both roles and that a slow query is cut, and make a different environment value
  fail at startup or document it.
- **The test stack needs a pooler too,** or the RLS and timeout tests can't run in step 9. Add the
  service to `docker-compose.test.yml` for those tests only; everything else there stays direct.
- Passwords come from the environment when the container starts (SCRAM), never in an image, the
  repository or a log. The container is hardened like the others.

**D452 · Two Redis instances in production.** The existing `redis` keeps sessions, rate limits,
queues, locks and pub/sub with AOF and `noeviction`. A new `redis-cache` holds only cache-aside
entries, with `allkeys-lru` and no persistence, on a new `REDIS_CACHE_URL` that defaults to
`REDIS_URL`, so development and tests don't change. Production validation requires a password on
both. Nothing security-relevant may live in the cache instance: add a test that lists what uses
which client. Don't change the command, AOF setting or volume of the existing `redis`.

**D453 · Load balancing.** Keep `least_conn` and passive health checks. Make Nginx follow replicas
that come and go. Tested on our Nginx image (1.30.4): with today's `server api:8000`, replacing the
replicas gave 502s and timeouts, because Nginx kept the old addresses. With `resolver 127.0.0.11
valid=2s ipv6=off;` in `http`, and `zone api 64k;` and `server api:8000 … resolve;` in the
upstream, every request succeeded. **Upstream keep-alive stays off:** §15.2 asks for it, but D54
removed it after real 502s; record that D54 wins. The single 502 retry (D264 item 20) stays.

That retry has a known price: if a replica dies after saving and before answering, Nginx sends the
request again, POSTs included (tested: the API carried out the same POST twice). D264 accepts this.
Routes with an `Idempotency-Key` are protected, and a second bid is refused by its unique index;
comments, for example, have no such protection. So: **a write with a key must never happen twice,
and money never.** For the others, count duplicates in the chaos run and report them; don't change
the retry. Closing the gap (keys for those routes too) is Taeen's decision.

**D454 · Caching, exactly §15.1's list** plus the client profile: public project cards, public
stats, the skills list, public reputation snapshots, recommended projects, the CPM result per plan
version, and the client profile's public part. All go through `core/cache.py`.
- **"Public" in §15.1 doesn't mean "the same for everyone".** Four reads differ by caller today:
  `/public/projects/{id}` names the client only for signed-in callers; a developer's reputation
  shows more to that developer; the client profile carries `is_you`; recommendations are personal.
  Cache the shared part and add the caller's part afterwards, or put the difference in the key.
- **Authorisation and visibility run on every request, before the cache is read.** The skills list,
  reputation and client profiles need a signed-in user, and a hidden profile is a 404. Never cache
  an error.
- `/public/projects?q=…` takes free text: cache only the plain first page, or anyone can fill the
  cache with junk keys. Keep `_fresh_trust` for recommendations: client trust is never stale there.
- Before caching a read, list who sees what in it. **Bids, money, disputes, reports, sanctions,
  notes and anything only an admin sees are never cached.**
- Invalidate after the commit, from the service that writes. TTLs stay within 30 s to 10 min.
- After a user's own write, their next read shows it. Hiding or suspending something (Phase 14)
  must take effect at once and never wait for a TTL.
- **Fix the generation keys before moving the cache to `redis-cache`.** `_generation()` reads a
  missing `cache:gen:{scope}` as "0". With `allkeys-lru`, Redis may evict that key, and then old
  entries written under "0" are served again although they were invalidated (reproduced). Make a missing
  generation a new unique value, never one used before, and test it by deleting the key. This also
  covers the dashboard cache.
- Redis down: read from the database. A loader that fails must not hold the lock for the others.
- Cache nothing outside the list without a measurement that shows the need.

**D455 · ETags only on the anonymous `/public/*` GETs**: stats, projects, one project, developers. A
strong `ETag` over the response body, `If-None-Match` → 304, and `Cache-Control: private, no-cache`.
Because `/public/projects/{id}` changes with sign-in, add `Vary: Cookie`, and test that signing out
never leaves the signed-in version on screen. Routes that need a signed-in user, the skills list
included, keep `no-store` and send no `ETag` (the version `ETag` of the admin settings stays). A 304
carries the security headers. When Nginx compresses an answer it turns the `ETag` into a weak one
(`W/"…"`, tested with gzip and brotli), so compare weakly, or a browser never gets a 304. Test it
through Nginx, not only against the API.

**D456 · Query audits.** One small helper counts SQL statements (reuse the pattern in
`tests/security/test_money_reads_perf.py`). For every list endpoint, assert that the count is the
same for 2 rows and for 20. Mark these tests `perf`, as that file does: they then run in gate step
16 and cost nothing in steps 9 and 10. Also check project search with client filters, the client
profile, the workspace dashboard and the admin case view (P14-3). Fix with `selectinload` or one
better query. Add an index only after `EXPLAIN` on the load data shows it is needed; put before and
after in the plan. Results must not change.

**D457 · Failure behaviour.**

| Failure | Required behaviour |
|---|---|
| One API replica killed | under 1 % errors during the load, no confirmed write lost, no write with an idempotency key done twice (others: D453), SSE clients reconnect |
| `redis` restarted, with its data and also with its data lost | sessions still work from the database; nobody is signed out; queued jobs that were lost are found and handled |
| `redis` unreachable | auth routes refuse (503); reads still work for a signed-in user; revoked, expired or suspended sessions are still refused; writes that need idempotency or a lock fail closed |
| `redis-cache` down | the app works, slower |
| Worker killed during a formation | the run is retried or shown as failed within 2 minutes, never stuck, and there is never a second team |
| Worker killed during a money job | the effect happens exactly once |
| Worker killed while sending email | no email is lost; the one being sent may arrive twice |
| A slow or dead outside service (GitHub, Judge0, mail) | its timeout and circuit breaker cut it off; other pages stay fast; the job retries |
| Postgres or PgBouncer down | a fast 503 with the standard error body, no hanging; recovery without a restart |

**Formation after a killed worker is probably broken today:** `formation.run` has no retries; RQ looks
for abandoned jobs only every 10 minutes; DevSync closes stale job rows after an hour, and I found
nothing that closes the `FormationRun` itself. After 5 minutes a new run may start, but the old one
can still show as running. Prove it with a test first.

With Redis unreachable, one request may make several Redis calls, each waiting up to 1 s and trying
again. Reads must still answer within the 10 s route limit, and quickly enough to be usable, so
measure it; if you need a short "Redis is down" memory, keep it in the process, because
`core/circuit_breaker.py` stores its state in Redis itself. A 503 body never contains a connection
string, SQL or a stack trace.

**D458 · Metrics (§15.7).** Add job durations and failures, queue depth, cache hits and misses, DB
pool use and rate-limit rejections. Make `/metrics` correct with several Gunicorn processes
(`prometheus_client`'s multiprocess mode, its directory on `tmpfs`, dead workers cleaned up). Labels
never hold ids, emails or raw paths. `/metrics` stays unreachable through Nginx, with a test. No
Grafana or Prometheus server: the spec doesn't ask for one. `scripts/metrics_report.py` reads every
replica during a load run and writes a small table.

**D459 · The load data.** `scripts/seed_load.py` fills only the load database, and refuses any
other, with a fixed seed: enough clients, developers, open and running projects, tasks, bids and
reputations for D460. Use the services and existing helpers so that rows are valid, including
policy acceptance and agreements (Phase 14's policy gate refuses writes without them). It creates
real server-side sessions for the virtual users, because 400 sign-ins would measure Argon2 and the
CAPTCHA instead of the app. The session file has mode 0600, stays in `runs/load/`, is deleted after
the run and is never printed. No test-only route may exist in this production-mode stack. After a
run, `ledger_check` and the audit-chain check must pass on this database.

**D460 · k6, exactly §16.8.** The pinned `grafana/k6` image, scripts in `infra/k6/`, traffic through
Nginx over HTTPS:

| Scenario | Load | Must hold |
|---|---|---|
| Mixed | 200 virtual users, 10 min: 60 % search, 20 % dashboards, 15 % task moves and comments, 5 % bids | p95 < 400 ms, p99 < 1 s, errors < 0.5 %, no 5xx |
| Formation | runs started during the mixed load | end-to-end p95 < 8 s |
| Spike | 0 → 400 users in 30 s | no crash; back to normal within 60 s |
| Soak | 100 users, 30 min | API memory grows < 100 MB; the connection pool is never exhausted |
| Limits | one client over its limits | 429 with `Retry-After`; other users unaffected |

- **The real rate limits stay on.** Nginx allows 20 requests/s and 50 connections per address; the
  app allows 120 requests/min per user, 20 bids/h and 60 comments/h. From one address, 200 users
  would only measure 429s. Give the virtual users different source addresses on the load network,
  and enough accounts that no user passes a limit. This works (tested with k6 2.4.0 and Nginx's 20
  r/s limit: 1,768 of 2,000 requests got a 429 from one address, none from 200 addresses): run the
  k6 container as root with only `NET_ADMIN` added, on a network with a fixed subnet, add the
  addresses with `ip addr add … dev eth0`, then `k6 run --local-ips <first>-<last>`. Pin k6 by
  digest. Check that the API sees the different addresses too. Show the arithmetic in the plan, the
  soak's bids included.
- **Keep every load network inside `172.16.0.0/12`.** The API believes `X-Forwarded-For` only from
  `TRUSTED_PROXY_IPS`. With Nginx on a `10.x` or `192.168.x` address, the API saw every user as
  Nginx itself (tested), so all of them would share one limit. Choose the subnets explicitly and
  check that they are free: other projects on the machine use this range too. Don't widen the
  trusted range.
- **Sessions change during the run.** The server replaces a session's token after 15 minutes, and
  the old one works for 30 more seconds. k6 clears its cookies before every iteration unless
  `noCookiesReset: true` is set (tested), so without it the 30-minute soak ends in 401s. Give each
  scenario its own accounts, with sessions created just before it starts. Skip certificate checks in
  k6 only (`insecureSkipTLSVerify`), never in the app.
- Real users keep a notification stream open (at most 3 per user, §14.8). k6 doesn't handle
  server-sent events well, so hold some streams open with a small script during the mixed run and
  the soak, and use the same script to prove that they reconnect in the chaos run.
- A developer can have only one standing bid per project (a unique index), so the bid share needs
  enough open projects, or withdraws first. A refused bid isn't a successful one.
- Unexpected 429s count as errors. Checks look at the content of an answer, not only its status.
- Thresholds live in the k6 scripts, so k6 itself fails the run. Save the summary as JSON for E9 in
  `runs/load/<UTC time>/`, with the machine, commit and settings.
- A `smoke` profile (a few users, about one minute) is for our laptops and for finding script
  errors. **It never counts as the result.**
- k6 shares the laptop with the stack. Record k6's and the containers' CPU and memory, so that a
  slow result can be explained.

**D461 · Chaos.** One host script, `scripts/chaos.py`, plays each row of D457's table in the load
stack only, under a light k6 load. §16.1 names `e2e/chaos` and a pytest marker; a script on the
host is needed because it has to stop containers, so record the difference. Measure errors and
recovery time from k6's output. The report goes to `runs/chaos/<UTC time>/report.md` with a JSON
next to it. Afterwards the ledger, the audit chain and "one team per project" are checked. No
Docker socket is mounted into any container.

GitHub and Judge0 aren't in this stack, and production settings refuse the fakes, so prove their
rows with integration tests (the circuit breaker's exist) and stop only the mail service here.

Demo 3 shows "the k6 load test while killing an API
replica" live: give `make chaos` an option for that one scenario, about two minutes long, that
works offline on a team laptop, and write its steps in the hand-over.

**D462 · Frontend performance.** Prefetch a route's code when its link gets hover or focus;
`width` and `height` on every image; memoise the heavy charts; use the existing `VirtualList` for
lists over 50 rows, keeping keyboard and screen-reader use. Profile first and change only what is
slow. Extend `lighthouse.mjs` to a signed-in developer and client dashboard: desktop performance ≥
90, mobile ≥ 85 (§13.14), accessibility and best practices ≥ 95 on both. SEO isn't measured there,
because signed-in pages are `noindex` on purpose. The homepage targets and bundle budgets stay as
they are. No visible change is expected, so baselines should still match.

**D463 · ZAP and fuzzing.** §16.5 asks for the full DAST step now, and §16.1 for the baseline "+ API
scan with OpenAPI". The API part is missing today: give ZAP our `docs/api/openapi.json` and let it
request the read (GET) operations for each role, with real ids; writes stay with schemathesis. The
scan stays passive (D157) and runs signed in as
developer, client and admin, with the public pages and the main Phase 13–14 screens and reads. Keep
the exclusions for sign-out, money writes and streams, and add Phase 14's irreversible actions. No
new entry in `infra/zap/ignore.json` without its decision and proof. Step 17's limit stays 2,400 s
(one role took 138 s in Phase 14's gate).

**D464 · The gate.** `phase15_checks` in `phase_gate.py`:
1. first `phase14_checks` (it needs the test database that the tests and E2E left);
2. **only then** stop the test stack, Judge0's `sandbox` profile included, to free memory. Its
   Postgres is in memory, so this loses its data: nothing after this point may need it;
3. start and seed the load stack, run the k6 scenarios, then chaos, then the ledger and audit
   checks;
4. remove the load stack in a `finally`, and check that the documents exist.

Load and chaos run in step 18, not in step 16 where §16 puts k6, for the reason in item 2. Each new
command gets its own time limit from a measurement; no existing limit changes. Lighthouse stays in
step 16 and ZAP in step 17. `DEMO_PHASES` doesn't change, so the E2E runs once on Chromium.
Phase 16's gate will chain these checks, so say in the hand-over that its own checks which need the
test stack must run first or start it again. CI's
`gate` job stops after 90 minutes while the gate now takes over 3.5 hours: don't change that; write
in the hand-over that Taeen must decide what CI runs, and add §16.9's nightly k6 smoke as its own
job.

**D465 · Documents and small fixes.**
- The final OWASP Top 10 checklist in `docs/SECURITY.md`: each item, the control, the file, the
  test and the evidence. Say honestly what remains (§14.14).
- Old phase numbers in `docs/SECURITY.md` ("Later phases") and `docs/ARCHITECTURE.md` (its phase
  table) still say 14 and 15 for this work and Phase 16's: correct them. So does row A12 in
  `docs/PAPER_ALIGNMENT.md` (experiments are Phase 16); rerun `check_paper_alignment.py` after it.
- `docs/BACKLOG.md` still lists FR-PROJ-5, FR-POST-1 and FR-POST-2 as planned. Check them against
  Phases 11 and 14 and correct the rows with evidence.
- `services/retention.py::_purge_one` deletes a case's files after the retention period even if
  another case still refers to the same file (`_check_files` lets any case of a project attach any
  of its files). Write the failing test first, then keep a file while any case that isn't purged
  uses it. Check every table with a `file_ids` column (`models/money.py`, `models/fair_work.py`).
- `make demo-reset STAGE=3` took 58 s on Salwa's laptop against a 30 s target (D446). Taeen measures
  it on the gate laptop. If it is over, speed up the seed without dropping any of its checks.

**D466 · Build order.** Each item is at least one commit, with its tests:
1. the plan, the decisions, stubs for `docs/security-reviews/phase-15.md` and the gate check;
2. failure behaviour in the app (D457) and metrics (D458);
3. PgBouncer, the two Redis instances, load balancing, the load stack (D450–D453) → **push**;
4. the load data and the k6 scripts; a first baseline run **before** optimising (D459, D460);
5. query audits and fixes (D456);
6. caching and ETags (D454, D455) → **push**;
7. frontend performance and Lighthouse (D462);
8. chaos (D461), then ZAP and fuzzing (D463);
9. the small fixes, gate integration, security review and documents (D464, D465) → **push**.

**D467 · How the query baseline is measured (2026-12-24).** In-process (the ASGI app through
httpx, no Nginx), warm (the first call is discarded, the median of 5 is kept), with production
settings, counting statements on every engine. Latency at the edge comes from k6 instead. Stage-3
numbers are in `docs/plans/phase-15.md` §6; the file is `runs/load/baseline-step3-<UTC>.json`.
*Rejected:* timing through Nginx on a laptop that also runs the whole stack (the stack's own CPU
use hides the app's cost).

**D468 · Prepared statements behind PgBouncer (2026-12-24).** `max_prepared_statements = 200` in
PgBouncer and asyncpg's statement cache left on, chosen from the two setups that passed Taeen's
test in D451: it keeps prepared plans and so saves round trips. The test is repeated on the real
stack (600 concurrent transactions over 3 server connections); `statement_cache_size=0` is the
recorded fallback if it fails there. *Rejected:* turning the driver cache off by default (one more
parse per statement for no measured gain).

**D469 · Database timeouts behind the pooler (2026-12-24).** PgBouncer gets
`ignore_startup_parameters = statement_timeout,lock_timeout,idle_in_transaction_session_timeout,
application_name,extra_float_digits`, so the roles' `ALTER ROLE` values from `01-roles.sh` apply.
When `DB_POOLER=pgbouncer`, production validation refuses `DB_STATEMENT_TIMEOUT_MS ≠ 5000` and
`DB_JOB_STATEMENT_TIMEOUT_MS ≠ 30000`, because those values would be silently ignored. asyncpg's
`command_timeout` stays as the client-side bound. A test runs `SHOW` for both roles and cuts a
`pg_sleep(6)`. *Rejected:* a `SET LOCAL` in every transaction (one more round trip per request).

**D470 · A dependency outage is an ordinary error (2026-12-24).** A Redis or database connection
failure becomes 503 `DEPENDENCY_UNAVAILABLE` with the standard error body and the request id, also
when it is raised inside middleware: an outermost guard inside `RequestIdMiddleware` catches it.
The body never holds a connection string, SQL or a trace. Found in Step 3: today the middleware
answers 500 with `request_id: null`. *Rejected:* letting the outage stay a 500 (the client can't
tell "try again" from a bug).

**D471 · Public stats under D455 (2026-12-24).** `/public/stats` keeps its TTL-only cache
(aggregate counts, 5 minutes, no invalidation: a count a few minutes old misleads nobody) and
moves from `Cache-Control: public, max-age=300` to D455's `private, no-cache` with an ETag.
*Rejected:* keeping `public, max-age` (D455 is the rule for every anonymous public GET).

**D472 · The plan cache holds only the CPM computation (2026-12-24).** The key is the project and
the plan version. The plan response carries per-caller money flags and is never shared.
*Rejected:* caching the whole plan response (one role's flags could reach another).

**D473 · The one host-venv unit failure is a setup difference (2026-12-24).**
`test_db_session_pools::test_only_a_registered_loop_gets_pooled_engines` fails on the host because
`DEVSYNC_ENV` is unset there, and passes with `DEVSYNC_ENV=test`; the same commit passed the gate.
No code changes; `docs/TESTING.md` says to run host unit tests with `DEVSYNC_ENV=test`.

**D474 · The full load profile on Sara's laptop (2026-12-24).** It runs there only with the dev and
test stacks stopped, and its numbers are labelled "Sara's WSL laptop, not the result". The smoke
profile is the normal check there. The phase's numbers come from the gate laptop.

**D475 · k6 accounts (2026-12-24).** Each scenario gets its own account pool, with sessions created
just before it starts. Think times and pool sizes follow the arithmetic in the plan's §9, so no
user passes an app limit and no address passes Nginx's.

**D476 · Load networks (2026-12-24).** `load_edge` 172.28.0.0/22 (Nginx 172.28.0.2, k6 172.28.0.3,
k6's extra addresses 172.28.1.1–172.28.2.144) and `load_app` 172.28.4.0/24, both inside the
trusted `172.16.0.0/12`, which is unchanged. `make load` refuses to start if either overlaps an
existing Docker network (Sara's laptop already uses 172.17–172.23).

**D477 · A formation run whose worker died (2026-12-24).** A scheduler job `formation.recover` runs
every minute and marks a QUEUED or RUNNING run FAILED (`WORKER_LOST`) once it is older than its RQ
timeout plus 30 s (90 s) and RQ no longer runs it. The client sees "failed, start again" within
2 minutes. No automatic retry; a team is still created only by `confirm`, which allows one per
project. *Rejected:* RQ retries for formation (a half-finished run could write twice).

**D478 · "Redis is down", remembered in the process (2026-12-24).** `core/redis_health.py`: after a
connection error, Redis is skipped for 5 s, then one call tries again. While it is down, sessions
load from the database (`auth_session_restore` checks revoked, expired and the user's status, so
revoked, expired and suspended sessions stay refused); rotation waits (it needs the Redis lock; the
token stays valid); `touch` writes `last_seen_at` to the database. A revoke during the outage writes
the database and remembers when the outage began; on recovery the process deletes the cached copies
of every session revoked since then. As a backstop, `touch`'s minute write becomes
`… WHERE revoked_at IS NULL`, and 0 rows ends the session. *Rejected:* `core/circuit_breaker.py`
(its state is in Redis itself).

**D479 · PgBouncer's configuration (2026-12-24).** `infra/pgbouncer/entrypoint.sh` writes
`pgbouncer.ini` and `userlist.txt` from environment variables into the container's tmpfs (mode
0600) when it starts, with `auth_type = scram-sha-256`. Nothing is in the image, the repository or a
log; an empty password stops the container.

**D480 · Worker metrics (2026-12-24).** Each worker container serves `prometheus_client` on port
9100 on the internal network only, in multiprocess mode because RQ forks a work-horse per job.
Queue depth is read from Redis by a collector at scrape time. Nginx proxies neither.

**D481 · Signed-in Lighthouse (2026-12-24).** `lighthouse.mjs` takes a session cookie from a helper
like `zap_session.py` (the test router, test stack only) and audits the `/dev` and `/client`
dashboards, desktop and mobile, against D462's targets. SEO isn't scored there (signed-in pages are
`noindex`).

**D482 · Cache scope names (2026-12-24).** `public-projects`, `project:{id}`, `skills`,
`developer:{id}`, `client:{id}`, `recommended:{developer}`, `plan:{project}`. One module,
`core/cache_scopes.py`, lists every scope with the writes that bump it, and a unit test checks the
services for each write named there: one table to review for leaks.

**D483 · A pooler in the test stack (2026-12-24).** `docker-compose.test.yml` gets a `pgbouncer`
service; only tests marked `pooler` use it (`POOLER_DATABASE_URL`). Everything else stays direct.

**D484 · `make load` and `make chaos` (2026-12-24).** `make load [PROFILE=smoke|full]
[SCENARIO=…]` and `make chaos [PROFILE=smoke|full] [SCENARIO=api-kill]`. Both create
`-p devsync-load`, run, and remove only that project with its volumes in a `trap`, also after a
failure.

**D485 · The demo stack gets the pooler and the cache (2026-12-24).** `make demo-up` gets PgBouncer
and `redis-cache` through the production overlay; `demo-preflight` checks that both are healthy and
that their images are on the laptop (the demo runs offline). Migrations and `demo_reset.py` connect
to Postgres directly.

**D486 · After a Redis outage every cached session is dropped, not only the revoked ones
(2026-12-24, changes D478's recovery step).** D478 planned to remember when an outage began and,
on recovery, delete the cached copies of sessions revoked since then. Building it showed two more
writes that skip the cache while Redis is down and matter as much: a suspension (`refresh_status`)
and the end of a step-up window (`end_step_up`). So on the first successful Redis command after an
outage this process saw, the session middleware deletes every `sess:`, `sesstok:` and `usersess:`
key (`SessionStore.purge_cached`, a `SCAN` in batches of 500). Nobody is signed out: each session
is restored from the database on its next request, where revocations, suspensions and step-up ends
made during the outage were written. The middleware sends one `PING` when the 5 s pause is over
and an outage is still open, so it learns of the recovery before it trusts any cached copy. A
token still in its 30 s rotation grace at that moment loses its cached copy and gets a 401 (only
the current token is in the database); rotation pauses while Redis is down, so this needs a
rotation in the last 30 s before the outage. The backstop stays: the minute write of activity
matches only a live row (`revoked_at IS NULL`), and 0 rows ends the session, for a process that
saw no outage. *Rejected:* tracking each skipped write (three kinds now, more later; one missed
kind would leave a suspended user signed in); a scheduler sweep of recently revoked sessions
(misses suspensions and step-up ends too).

**D487 · Formation recovery: 70 s after the start, swept every 30 s (2026-12-24, changes D477's
timing).** D477 planned "older than the RQ timeout plus 30 s (90 s)", checked every minute. A
worker killed just after it began a run would then be noticed up to 150 s later, past D457's
2 minutes. Now a RUNNING run is lost 70 s after its start (RQ's 60 s job timeout plus 10 s, in
which RQ's own timeout closes a live run as FAILED), and `formation.recover` runs every 30 s on
the high queue, so the run fails within 100 s of its start. A QUEUED run is lost only when RQ no
longer holds its job: the run is queued under a predictable RQ id (`formation_run-<run id>`,
`task_queue.rq_job_id`); a job still waiting in a queue keeps its run waiting however long (a
busy queue is no reason to fail it), and a job RQ doesn't know (Redis lost its data) or one
started more than 70 s ago (its worker died) closes the run. The `jobs` row gets the same
`WORKER_LOST` and a `done` event goes to a page still watching. Runs queued before this change
have no such id and close 70 s after they were queued if still QUEUED (they could never run).
*Rejected:* RQ's own abandoned-job sweep (every 10 minutes); retrying the run (D477).

**D488 · Item 3's stack details, as built (2026-12-24, refines D451, D452, D483, D485).**
1. **PgBouncer** is the pinned `edoburu/pgbouncer` 1.26.2 image with our own entrypoint mounted
   read-only (`infra/pgbouncer/entrypoint.sh`), not the image's: it writes `pgbouncer.ini` and
   `userlist.txt` to `/tmp/pgbouncer` (tmpfs, 0600) and refuses an empty password or a pool size
   that isn't a whole number. The user list holds the roles' passwords, because PgBouncer needs
   them to log in to Postgres with SCRAM; it lives only in the container's memory. Its
   healthcheck is `nc -z` on 6432: `pg_isready` logged "no such user: postgres" every 2 s.
   `application_name` is not in `ignore_startup_parameters` (PgBouncer tracks it per client).
2. **The cache Redis** starts as the image's `redis` user (999:1000) with no capabilities: the
   image's entrypoint otherwise needs `chown` and `setuid`. It persists nothing.
3. **Nginx's upstream zone** is `api_upstream`: `api` is already the name of the `limit_req` zone.
4. **The test stack's pooler** is in the `tools` profile and the `tests` service waits for it:
   `devsync_app` gets 3 server connections there. The concurrency tests first open 12 client
   connections one by one, as an API worker keeps them open, and then run 50 concurrent
   transactions over them. 50 fresh connections at once measured the laptop instead: connecting
   took 8–12 s both directly and through the pooler while the full suite ran.
5. **What the test container can't see:** it mounts only `backend/`, so the checks that the load
   networks in `scripts/load_networks.py` match `docker-compose.load.yml`, and that the load stack
   publishes no port, move to `phase15_checks` on the host (item 9).
6. **`make load-stack-up` / `load-stack-down`** are the stack's own targets. `make load` and
   `make chaos` (D484) build on them in items 4 and 8. `make test-stack-down` now also removes the
   `tools` profile (the pooler).
7. **Which code uses the cache Redis** is pinned by `tests/unit/test_redis_clients.py`
   (`CACHE_USERS`): the workspace dashboard, recommended projects and `/public/stats`. Monitoring's
   work queue (`DIRTY_KEY`) stays on the main Redis, because losing it would lose work.
8. **Verified on the load stack (Sara's WSL laptop, `2b850e0`):** all 12 containers healthy;
   60 requests through Nginx went 17/18/17 to the three replicas; readiness OK through PgBouncer;
   production validation accepted the pooled settings. Scaling to 4 replicas, Nginx sent traffic
   to the new one with no reload (D453 works), but 9 of 80 requests timed out (5 s client limit)
   while that replica's Gunicorn workers were still booting: Docker's DNS lists a container when
   it starts, not when it is healthy, and Gunicorn accepts connections before its workers are
   ready (about a minute on this loaded laptop). This is the risk for `api-kill` in item 8,
   which measures it and fixes it at the cause if the error budget is missed.

**D489 · Item 4's load tooling, as built (2026-12-25, refines D459, D460, D475, D476, D484).**
1. **k6 runs in two containers.** A small container from the k6 image is root with only
   `NET_ADMIN`, adds the 400 source addresses and then sleeps; k6 itself runs as the host user
   with no capabilities inside that container's network namespace. Root without capabilities
   couldn't read the 0600 sessions file, and giving k6 `DAC_OVERRIDE` would have been a wider
   grant than this split.
2. **The addresses are 172.28.1.1–172.28.2.146** (400 in `load_edge` 172.28.0.0/22), not the plan's
   `.2.144`, which counted 398. The SSE holders use the last 100 of them.
3. **The formation scenario runs inside `mixed.js`** (a second scenario, one VU, one run every 20 s),
   so "runs started during the mixed load" is one k6 process with one summary, not two to line up.
4. **The spike is reads only:** its 400 accounts (320 developers, 80 clients) belong to no team,
   so they search, read recommendations and notifications (clients the public list). The plan's
   moves and comments would need 400 more team members. §16.8 asks the spike for "no crash;
   recovers within 60 s", which reads test: requests sent 60 s or more after the peak ends must meet
   the mixed thresholds with no 5xx, and no container may restart or be OOM-killed.
5. **The soak's bids come from a second k6 scenario** (`bidders`: 300 accounts, 10 bids each, one
   every 180 s). The soak developers' mix is search 60 %, dashboard 17 %, task move 15 %, comment
   8 %, which keeps each under the 60 comments/h limit over 30 minutes (≤ 48).
6. **Clients use the public project list** where developers use the marketplace search: the search
   route is for developers (403 `ROLE_NOT_ALLOWED` for clients, found by the first smoke run).
7. **What a pass means (`scripts/load_run.py`).** k6's thresholds, plus: the bids, comments, task
   moves and formation runs written to the database since the scenario started equal k6's passed
   checks (more rows than successes would be a duplicate write); the ledger reconciles, the audit
   chain holds and no project has two teams (`seed_load.py check`); every SSE stream opened and got
   heartbeats; no container restarted or was OOM-killed; for the soak, no API replica grew by
   100 MiB or more after the first minute (`docker stats`) and the pool never timed out (metrics).
8. **The load ledger rule.** The load data funds escrows and pays nothing, so `ledger_check`'s
   Phase 10 rule "a milestone was paid" is replaced, for the load database only, by "funded
   milestones exist". Every other reconciliation and all of `ledger.verify`'s invariants still
   apply (`seed_load.load_ledger_problems`, tested).
9. **Writes are in the latency thresholds.** `responseCallback: undefined` made k6 drop the
   `expected_response` tag, so bids, comments and moves were missing from p95 and p99 (found while
   reading the first run's raw output). The helper sets the callback only when one is given.
10. **One-off commands on production-style stacks** (`seed_load`, `ledger_report`, `seed_demo`)
    crashed creating metrics: `PROMETHEUS_MULTIPROC_DIR` exists only after Gunicorn's start hook.
    `core/metrics.py` creates it at import.
11. **The backend image precompiles its Python** (`compileall` in the runtime stage): a cold
    `import app.main` took 7.0 s of CPU, now 5.1 s, which shortens each worker's start.
12. **This laptop runs load only with the dev and test stacks stopped** (D474): with all three up,
    the load average reached 77–244 and the API went unhealthy, without restarts or OOM kills.
13. **Settling before each scenario.** After the bulk seed `load_run` runs `ANALYZE` as the owner
    (queries otherwise plan without statistics until autoanalyze runs), then waits until no job is
    queued and every worker and Postgres is under 25 % CPU twice in a row, and waits the same way
    between scenarios. The wait is in the report. The first smoke run started mixed 20 s after the
    seed, while the workers were still working through the jobs the seed created.
14. **One address container for the whole run.** A new one per scenario reused the 400 addresses
    with a new MAC; Nginx's ARP cache still pointed at the old one, and the soak's SSE streams timed
    out connecting for their first 10 s.
15. **The Windows host counts.** On Sara's WSL laptop, mixed passed in five runs (p95 104–218 ms)
    and failed in three (p95 412 ms–1.11 s). Nothing inside WSL was busy during the failures; in
    the last one WSL itself stopped answering (`Wsl/Service/0x8007274c`) while Windows was at
    39–69 % CPU with Chrome, Edge, Roblox, Discord and Grammarly open. The smoke baseline here is
    taken with those closed, and the gate's numbers come from Taeen's native Linux laptop.

**D490 · Workers open their connections before the first request (2026-12-25).** A fresh worker
opened its database and Redis connections lazily, so the first requests after a start each paid
for a TCP connect, a SCRAM sign-in and a new PgBouncer server connection. In the mixed smoke on a
fresh stack, all 20 requests over 600 ms came in the first second, 1.0–1.8 s each, and p99 was
1.29 s against the 1 s threshold (the same run on a warm stack: p99 0.15 s). The app now warms up
in its lifespan (`core/warmup.py`): it opens `DB_WARM_CONNECTIONS` (default 4, never past the
pool's bound) web connections at once, runs `SELECT 1` on each, and pings both Redis instances,
within 5 s. A failure is logged as `warmup_failed` and the worker starts anyway, because readiness
reports a dependency that is down. It is off in the test environment. Measured on Sara's WSL
laptop, smoke profile, fresh stack: p99 1.29 s → 0.80 s, p95 177 → 218 ms (noise at this size);
10 requests over 600 ms remain in the first second, each query's first compile. Rejected: a
staggered k6 start (it would hide what real users see after a deploy).

**D491 · The load stack migrates before its app starts (2026-12-25).** The clean smoke baseline
(`runs/load/20261225T074005Z`, Sara's WSL laptop with the other programs closed, commit
`48bcaf6`) passed every scenario, but its metrics showed two failed jobs, one of them
`formation.recover` with a `ProgrammingError`, and the job engine's checked-out gauge at −1.
`make load-stack-up` started the scheduler and workers with `up --wait` and only then ran the
migrations; the load database's volume is new every time, so jobs fired in that gap met an empty
schema. The same job on a migrated stack succeeds, and a SQL error on a migrated database leaves
the gauge at 0. `load-stack-up` now builds, starts only Postgres, both Redis instances and
PgBouncer, migrates, then starts everything else. The demo stack is not affected (`demo-reset`
runs on a database that already exists). The next run's metrics must show no failed job and the
gauge at 0. If the gauge drifts again, the metric itself gets fixed.

**D492 · Query audit: flat statement counts and one indexed lookup (2026-12-25).** Item 5
measured every read in two ways. First, the Step 3 statement counter on the load stack with the
smoke and the full seed (90 → 1,351 users, 148 → 7,500 bids, 48 → 480 tasks): no read's
statement count grew with the data. Second, statement timings on the full data: one statement
stood out. The workspace's name lookup (`workspace.people`, behind the task board and the
activity feed) was `users.id = client OR users.id IN (members)`. The OR stopped Postgres from
using `pk_users`, so it read every user and ran the users RLS policy on each one: 33 ms with
1,351 users, growing with the table. As one id list (`IN (members UNION ALL client)`) it takes
0.5 ms on the same data and returns the same rows. On the full data the client's task board went
from 63 to 29 ms median and the activity feed from 53 to 24 ms. `reports._people_projects` had
the same shape and is rewritten the same way.

`tests/perf/test_query_counts.py` reads each list endpoint with 2 and then 20 rows behind it and
fails if the statement count grows, naming the statements that repeat. It covers the task board,
milestone tasks, activity, plan changes, dashboard and risks (as client and as lead), the public
list, search with and without client filters, recommended, own bids, the client's bids view,
notifications, and the admin flag, user and audit lists. It found four real N+1 reads, now each
fixed with a constant number of statements:
1. **The client's bids view:** 26 → 116 statements for 2 → 20 bids. A bidder without a
   reputation snapshot (every new developer until the reputation job first runs for them) cost
   five statements: the platform β (the same for everyone), evidence domains, user, profile,
   certificate. `reputation_read.read_many` now computes β once and uses the new
   `verified_items_many` and `evidence_domains_many`; the single-developer functions call them,
   so there is one rule.
2. **Plan changes:** one milestone `get` per request. The session's identity map holds rows
   weakly, so a preload that nobody keeps a reference to doesn't help; the list now passes the
   milestones (and the names) to `_out`.
3. **Admin flags:** one subject lookup per flag; now two statements for the page.
4. **Admin contests:** four statements per contest; now four for the page.
The admin question list (a `get` per question for skill and competency) and the admin case view
(`eligible_admins`, one `get` per admin) are batched the same way. Every test fails on the code
before these fixes and passes after (the notifications list was already flat).

Also found, not changed: every RLS helper (`app_uid()`, `is_admin()`, …) carries
`SET search_path`, which stops Postgres from inlining it, so a policy costs about 25 µs per row
it filters. With the app's indexed reads this is a few rows per request (no statement over
10 ms remained after the fix above). A policy rewrite (`(SELECT app_uid())` init plans, cheap
checks first) would touch every table's security and has no measured need yet. It is recorded
for Phase 16 if a larger data set shows one. No index was added: no plan showed a missing one.

**D493 · Caches are invalidated by the writes themselves (2026-12-25).** D454 asks for
invalidation "after the commit, from the service that writes"; D482 planned explicit calls per
service plus a test that greps for them. Counting the write paths changed that: `projects` alone
is written by publishing, cancelling, the deadline job, formation, team repair, admin actions and
seeds. A missed call is a stale cache, and a grep can't tell whether a call happens after the
commit. So the write itself drives the invalidation (`core/cache_tracking.py`):
- Every statement is scanned for the tables it writes (`INSERT INTO`, `UPDATE`, `DELETE FROM`, in
  CTEs too), plus calls of SQL functions that write inside the database
  (`cache_scopes.FUNCTION_WRITES`; a unit test keeps that list equal to the migrations).
- `core/cache_scopes.py` lists every shared scope and the tables its value is built from. After
  an ORM session commits, the scopes depending on the written tables get new generations
  **inside `commit()`** (SQLAlchemy's async bridge), so the caller's next read, and anything
  hidden or suspended, never waits for a TTL. Never before the commit, which would let a reader
  cache the old rows under the new generation. Raw connections (test helpers, seeds; the app
  only reads that way) bump when the connection returns to its pool, which is after the commit.
- Row scopes: a developer's bids feed only their own recommendations, so a changed `Bid` row
  (seen at ORM flush) bumps `recommended:{developer}` only, not every developer's entry. A unit
  test checks the application never writes `bids` with SQL text.
- A guard test (`tests/api/test_cache_scope_reads.py`) runs each cached read cold and then warm,
  parses the statements only the cold read ran, expands SQL functions to the tables their bodies
  read, and fails if a loader reads a table its scope doesn't list. It found four gaps while
  item 6 was built: the client profile reads platform settings; recommendations read free hours
  (`availability_reservations`); recommendations read the developer's bids (now a row scope);
  and `users.updated_at`, which the ORM sets on every update, made each sign-in look like a
  profile change and would have emptied every profile cache on each sign-in. `updated_at` joined
  the sign-in bookkeeping columns that don't count as a change to `users`.
- Generations (D454): a missing generation is a new random token (`SET NX GET`), never "0",
  tested by deleting the key. Invalidating sets a new token. The single-flight lock is released
  in `finally` (only our own lock), and errors are never stored.
- Outages: a bump that fails while the cache instance is unreachable is lost, and a network
  split keeps the instance's entries. The first time a process reaches the instance again it
  bumps every shared scope once. Visibility checks that decide 404s (developer profiles,
  reputation, client profiles) run live on every request anyway, so hiding never depends on a
  bump.
- Rejected: Postgres triggers bumping a generation row (every writer of a table would lock the
  same row until its commit) and `NOTIFY`/listeners (a listener per process, and messages lost
  while one reconnects).

**D494 · What each cache shares (2026-12-25).** Per D454: authorise and check visibility first,
cache only what is the same for every caller who passes, add the caller's part afterwards.
| Read | Shared entry | Caller's part / not cached | TTL |
|---|---|---|---|
| `/public/projects`, no `q`, no cursor | the anonymous page per `limit` | search text and cursors aren't cached | 60 s, or until the next bidding deadline or reopened-slot expiry on the page |
| `/public/projects/{id}` | the project without the client | the client's name for signed-in callers (`Vary: Cookie`) | as above |
| `/public/stats` | unchanged (TTL only, D471) | — | 300 s |
| `/skills` | the active list | sign-in checked first | 600 s |
| `/public/developers/{id}` | PUBLIC profiles only, anonymous and signed-in entries apart (reputation summary) | visibility checked live first; clients-only profiles never cached | 300 s |
| `/developers/{id}/reputation` | another user's view | visibility live first; the developer's own view (newcomer basis) never cached | 300 s |
| `/clients/{id}/profile` | everything but `is_you` | "is a client" checked live first; `is_you` added after | 300 s |
| `/projects/recommended` | per developer, also stale on any project change | client stars re-read on every request (D408) | 300 s |
| CPM inside `/plan` | the computation, keyed by a hash of every input | the plan response (per-caller money flags, D472) | 600 s |
ETags (D455) on the four anonymous `/public/*` reads only: a strong tag of the body, weak
comparison (Nginx weakens tags when it compresses), `Cache-Control: private, no-cache`, a 304
keeps the security headers. Signed-in routes keep `no-store` and no ETag, checked by tests and at
the edge.
Measured on Sara's WSL laptop, test stack, small data, in-process, median of 5 after one warm-up
(a miss forced by bumping the scope; statements on every engine; not the result):
| Read | Hit ms (statements) | Miss ms (statements) |
|---|---|---|
| public projects | 4.7 (0) | 31.1 (5) |
| one public project | 4.2 (0) | 24.7 (7) |
| skills | 7.9 (0) | 20.4 (2) |
| public developer | 10.9 (2: live visibility) | 20.8 (3) |
| developer reputation | 12.8 (2) | 22.3 (4) |
| client profile | 13.2 (2: live "is a client") | 26.4 (6) |
| recommended | 13.1 (2: live client stars) | 52.3 (11) |
`tests/perf/test_query_counts.py` now makes every Redis cache cold before the measured read, so
it counts the loader's statements (a hit runs none and would hide an N+1).

**D495 · Frontend performance, measured first (2026-12-25).** Lighthouse on the test stack (Sara's
WSL laptop; a freshly seeded developer and client, so empty dashboards; not the result).
- **Signed-in pages in `lighthouse.mjs` (D481):** `LH_SIGNED_IN=1` (gate step 16 from Phase 15)
  seeds a verified developer and a client through the test-only router, signs in through Nginx
  and audits `/dev` and `/client`, desktop and mobile. Targets as D462: performance ≥ 90 desktop,
  ≥ 85 mobile, accessibility and best practices ≥ 95, no SEO. A redirect (sign-in, onboarding,
  policies) fails the check. The cookie stays in the process: never printed, never written.
  `LH_FULL=1` keeps each full report for diagnosis.
- **First profile:** every page met its targets (developer dashboard 100/91, client 100/94
  desktop/mobile performance; homepage 97–100/87–90), but the developer dashboard's desktop CLS
  reached 0.056 once.
- **Tried and reverted (no gain):** starting the shell chunk together with the page chunk (router
  `lazy`), and loading the policy acceptance form only when its sheet opens. Mobile LCP stayed at
  2.9–3.1 s (simulated throttling is dominated by the 195 KB entry chunk) and the developer
  dashboard's desktop CLS rose to 0.068 in both runs.
- **Kept, with before/after:**
  - The "active projects" skeleton is now as tall as the empty card (342 px, measured at four
    widths), instead of 128 px: developer dashboard desktop CLS 0.056/0.068 → 0.004–0.006.
  - The homepage stats strip holds the research line's place while the numbers load (it jumped
    from left to right once numbers existed): homepage desktop CLS 0.008 → 0.
  - `width` and `height` on every `<img>` (16:10 screenshots, square thumbnails, upload
    previews); the CSS aspect ratio still decides the shown size. `src/design/images.test.ts`
    keeps it so.
- **After (two runs):** homepage 100/89 performance, CLS 0/0; developer dashboard 100/90–91, CLS
  ≤ 0.007; client dashboard 100/91–92; accessibility 100 and best practices 96–100 everywhere.
- **Already in place, not changed:** route prefetch on hover, focus and touch for the main
  navigation (`app/prefetch.ts`); `VirtualList` on the lists that can pass 50 rows
  (notifications, comments, files, evidence, check-ins). The other lists are capped by the rules
  (30 open bids) or by the data (one reputation history row per finished project); no chart was
  slow (dashboard TBT ≤ 165 ms mobile), so nothing was memoised.
- **Left as they are:** the homepage's console 401 (anonymous `/auth/me`; best practices 96 ≥ 95;
  the session cookie is HttpOnly on purpose, so the page can't know it is signed out without
  asking); Lighthouse's experimental label-content-name-mismatch on the account menu (its visible
  text is the avatar's initials; accessibility scores 100).

**D496 · Chaos as built, and the three faults it found (2026-12-25).** `scripts/chaos.py` plays
the 11 scenarios of the plan (§10) on the load stack only (`-p devsync-load`, D450): a light k6
load (`infra/k6/chaos.js`, 20 users of the mixed accounts) → 30 s steady → inject → 45 s (smoke) or
90 s (full) → restore and wait for health → judge from k6's per-request JSON (deleted after
judging). Rules per scenario: 5xx or no answer is an error everywhere; with Redis gone a 503 on a
write is right (D457); with the database or PgBouncer gone a 503 is right and must be fast (p95
< 4 s, max < 10 s); any 401 is a failure (nobody may be signed out); the error budget is 1 % of the
window. Then the ledger, the audit chain and one-team checks. Report in
`runs/chaos/<UTC>/report.md` + `report.json`; `make chaos [PROFILE=smoke|full] [SCENARIO=a,b]`
removes the stack in a `finally` unless `KEEP=1`; `REUSE=1` reuses a kept stack's accounts. The
helpers it calls (`seed_load chaos …`) refuse any database but `devsync_load` (D459). Never on the
dev or demo stack.

- **Demo 3** (two minutes, offline once the images exist): `make chaos SCENARIO=api-kill KEEP=1`
  the first time, then `make chaos SCENARIO=api-kill REUSE=1 KEEP=1`; `make load-stack-down` at
  the end. It kills one API replica under load, restarts it and prints the errors and the time
  until Nginx uses it again. The plan's "on the demo stack" wording is replaced by this: the demo
  stack has one API replica and chaos never touches it.
- **Fault 1, the cache tracker turned a database outage into 500s** (my item-6 code). During a
  Postgres restart 920 of 924 requests were 500: SQLAlchemy's engine events in
  `core/cache_tracking.py` read `conn.info` on a connection the outage had invalidated, which
  raises `PendingRollbackError` and hides the driver error that D470 turns into a 503. The hooks
  now skip an invalidated connection (`_info()`). Test written failing first:
  `test_a_connection_lost_mid_transaction_is_an_outage_not_a_500` ends the session's own backend
  mid-transaction (fails on the old code with `PendingRollbackError`, passes now).
- **Fault 2, Nginx counted the API's 503 as a dead replica** (since Phase 0:
  `proxy_next_upstream … http_503`). With the database down every replica rightly answers 503;
  three of them within 10 s marked all three down, and Nginx answered its own 502 "no live
  upstreams" (1,537 502s against 32 503s). The API answers 503 only when something all replicas
  share is down, so another replica can't help: `http_503` is removed (`error timeout http_502`
  stay, so a dead replica is still skipped and the one retry of D264 stays). §15.2's passive
  checks (`max_fails=3 fail_timeout=10s`) are unchanged.
- **Fault 3, PgBouncer waited 15 s between login retries.** After Postgres was healthy (5.2 s)
  the API stayed on 503 until 30 s, because PgBouncer's `server_login_retry` (15 s) refuses
  clients until it tries again. Now `server_login_retry = 1`, `server_connect_timeout = 3` (the
  API's own connect bound): back after 6.5–7.7 s.
- **Seen in the logs on the way: Gunicorn's control socket.** Gunicorn 26 opens a runtime
  control socket by default (`gunicornc`: worker counts, reload); on the read-only root it
  failed with an ERROR line at every start. Nothing uses it, so `control_socket_disable = True`
  in `gunicorn.conf.py` (one management interface fewer), with a unit test.
- **Money after a killed worker.** The plan's failure table said "RQ retry"; `lifecycle.expire`
  has no RQ retry. Recovery is the scheduler's next run (every 5 min), and the release is once
  only through the money lock and the ledger key: D457 asks "the effect happens exactly once",
  with no time bound. The scenario re-queues the job at once, as before, and now waits one
  interval + the job's 60 s + 60 s (420 s, was 180 s) and reports the last expiry runs. In 1 of 4
  runs the immediate re-run didn't pay out and the 180 s wait ran out first (nothing paid twice,
  ledger ok); its logs went with that stack, so the cause isn't proven. In the passing runs the
  kill landed before the run wrote its `jobs` row: the scenario mostly kills at job start, and a
  kill in the middle of a payout is covered by `tests/security/test_killed_workers.py`.
- **Results** (smoke, this laptop, not the result, D474), `runs/chaos/20261225T143020Z` plus the
  reruns: api-kill 1 error of 981 (0.1 %), replica healthy after 16.2 s, 89 requests to it after;
  redis-restart 0/399; redis-wipe 0/406; redis-down 0/935, p95 1,024 ms; cache-down 0/934;
  worker-kill-formation FAILED with `WORKER_LOST` 82.5 s after the kill, no team; worker-kill-email
  and mail-down 60 of 60 emails, none pending; postgres-restart 975 fast 503s (p95 56 ms), 1 504
  (a request in flight when Postgres stopped, cut by the 10 s route guard), back 6.5–7.7 s after
  the restore; pgbouncer-restart 0 errors, 503s at 3.0 s (the 3 s connect timeout), back 0.5–1.9 s;
  money 3 milestones, each released once in 3 of 4 runs (alone, after formation, run 2); the
  fourth is the 180 s case above.
  Ledger, audit chain and one team per project ok after every run.

**D497 · ZAP as three roles plus the API's reads (2026-12-25).** `make zap` now signs in as a
developer, a client and an admin (`zap_session.py --role`; the admin through the test router's
TOTP code, test stack only) and runs the passive scan once per role into
`runs/zap/<UTC>/<role>/`. Each scan crawls the role's own pages (D157's list plus the client's and
17 admin routes) and requests every GET operation in `docs/api/openapi.json` (150): path and
required query parameters are filled with the signed-in user's real ids (user, developer, client,
the first public project, a slot) where the parameter names one, otherwise with a fixed made-up
UUID, so an operation answers 200 for the role's own data and 403/404 for anyone else's, and both
answers are scanned. Event streams, signed file links and the test router are skipped. Every Phase 14
action that can't be undone (account deletion, policy acceptance, sanctions, suspensions,
dispute and appeal decisions, report and alert actions, cancellations, offers, invitations,
withdrawals) is excluded from the crawl by pattern; a unit test checks 14 such URLs are
excluded and that ordinary reads stay in scope. The rule is
unchanged: any High or Medium fails unless `infra/zap/ignore.json` lists it (nothing was added).

- **Found:** the two internal endpoints Nginx blocks (`/metrics`, `/api/v1/health/ready`)
  answered a bare `return 404` with no CSP and no HSTS (Medium 10038, Low 10035) — the first time
  ZAP asked for them, because the API part requests every documented GET. They now go to the same
  internal location as the hidden admin API: the API's own JSON 404 with every security header,
  `no-store` and the request id. `test_internal_endpoints_are_not_reachable` checks the body and
  the headers, not only the status.
- **Lows accepted, as before:** the CSRF cookie isn't HttpOnly (double-submit: the page has to read
  it, D-phase 1); "private IP" in `/auth/sessions` is the signed-in user's own session list, which
  shows where each session signed in (here the Docker address); "timestamp disclosure" is the
  captcha challenge's expiry.
- **Result** (`runs/zap/20261225T165454Z`, this laptop): developer and client High 0, Medium 0,
  Low 3; admin High 0, Medium 0, Low 2; 150 API reads per role. **Time:** 730 s for the three
  roles (1,308 s on the first run, developer's cold crawl about 13 min), inside step 17's
  2,400 s.
- **Also run:** `make fuzz` 1,869 passed in 58.6 min. That run used a stale tests image (D499); the
  re-run on `6571e7f` with the image rebuilt also gave 1,869 passed, in 74.7 min (26 Dec).

**D498 · Retention keeps shared files; the Phase 15 gate as built (2026-12-25).**
- **Retention (D465).** `retention._purge_one` deleted every file a closed case referred to, but a
  case may attach any live file of its project (`disputes._check_files`), so two cases, or a case
  and a report, can share one. Now a file is deleted only when nothing else still refers to it,
  checked across every table with a `file_ids` column: other disputes, their statements and
  evidence snapshots while that case isn't purged (open, or closed with any text not yet
  removed); appeals while their case isn't purged, and always for an appeal against a sanction
  (no case); reports always (they are never purged). The last case to be purged deletes the
  file. Test written failing first:
  `test_a_file_another_case_still_uses_survives_the_retention_period` (the old code deleted the
  file the open second case still used; now it stays, and goes with the second case's purge).
  A project file attached to a case is still deleted with the last case that uses it, as §25.9
  says; the project itself finished years earlier by then.
- **`phase15_checks` (D464), in order:** `phase14_checks`; the test stack stops (`--profile sandbox
  --profile tools down`, no `-v`); `load_run.py --profile full` (fresh load stack, seed, mixed with
  formation, spike, soak, limits, database counts against k6, ledger, audit chain, one team, stack
  removed); `chaos.py --profile full --scenario all` (fresh stack again, same checks); a
  `make load-stack-down` in a `finally`, because a timeout kills a script before its own
  `finally`; both reports must have been written during this step (an older run never counts);
  the plan, the security review and `docs/SECURITY.md` with its `## OWASP Top 10 checklist`
  section must exist. Unit tests cover the order, the cleanup after a failed run, an old report
  and a missing checklist.
- **Time limits, 5,400 s each** for the full load run and the full chaos run: 1.5 × the expected
  3,600–3,700 s, from the smoke runs on Sara's laptop (chaos smoke 2,080 s of scenarios; load
  smoke 700 s) plus the full profile's fixed lengths (soak 30 min, mixed 10 min, 90 s chaos
  windows, money up to 420 s). Taeen's first full gate run measures them; where a measurement is
  far from the estimate, that limit is set again to 1.5 × the measurement (no other limit
  changes). Step 18 grows by about 2 h.

**D499 · `make test-backend` and `make fuzz` rebuild the tests image; admin search text refuses
control characters (2026-12-26).** The first full backend run before the item 9 push reported 13
failures, and they turned out to come from a stale image: the `tests` service runs
`devsync/backend-dev:local`, `test-stack-up` rebuilt only `api` and `nginx`, and `compose run`
never builds. The run, and item 8's `make fuzz` (1,869 passed, D497), had used the image of 24
Dec, which held item 2's outage tests written before their fix. The per-item runs mounted the
source and were not affected, and the gate was never affected (step 2 builds the `tools` profile).
- `test-stack-up` now also runs `--profile tools build tests`. The full suite and `make fuzz`
  were run again on the current code; their results replace the stale ones in D497 and PROGRESS.
- The stale run still found one real bug, present since Phase 12: `GET /admin/users`,
  `/admin/projects` and `/admin/disputes` with `q` holding a NUL ended in a 500, because Postgres
  rejects a NUL in the ILIKE pattern. The three `q` parameters take the audit filter's rule (no
  control characters, 422), which the OpenAPI file now documents; a control character can never
  match a name, email, phone or title. A test covers NUL, an embedded NUL, a newline and DEL on all
  three routes; it failed on the old code.
- **Re-run on `6571e7f`, image rebuilt (26 Dec, Sara's WSL laptop):** full backend suite 6,472
  passed, 1 failed, 67 deselected (7,290 s); `make fuzz` 1,869 passed (4,484 s). The earlier
  timeouts and the dispute test did not recur. The failure was test isolation, not the code:
  `test_money_job_killed_before_its_commit_then_rerun_pays_once` runs `auto_approve_due`, which
  approves every due submission in the database, and earlier tests leave pending ones behind (the
  retry approved 3, and the simulated kill could hit another test's row). Both killed-money tests
  now move other pending submissions out of the window first, as the email test empties the
  outbox; `== 1` is kept. It failed on that database before the change and passes after it,
  together with `test_auto_approval.py` (9 passed).
