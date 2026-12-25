# Sprint 13 (from Thu 24 Dec 2026)

**Goal:** Phase 15 (performance, scaling and hardening) built in D466's order and pushed for the
gate. It adds almost no features: every number is measured, and every fix follows a measurement.

## Items

| Item | Proposed owner | Notes |
|---|---|---|
| Phase 15 items 1–3: plan and decisions; failure behaviour and metrics; PgBouncer, two Redis instances, load balancing, the load stack → push | Sara with Claude Code | Taeen can measure on the gate laptop early |
| Phase 15 items 4–6: load data, k6 and a first baseline; query audits; caching and ETags → push | Sara with Claude Code | Baseline before any optimisation |
| Phase 15 items 7–9: frontend performance and Lighthouse; chaos; ZAP and fuzzing; small fixes, gate, security review, documents → push | Sara with Claude Code | |
| `make gate PHASE=15` on the native Linux laptop, merge and tag | Taeen | Full load profile and chaos run there |
| `make demo-reset STAGE=3` timed on the gate laptop (D446) | Taeen | 30 s target |

## Review

- **Built (items 1–9, 24–25 Dec):** outage behaviour and metrics; PgBouncer, the cache Redis and
  Nginx following replicas; the load stack, seed and k6; query audits (four N+1 reads fixed);
  caches with invalidation by tracked writes and ETags; Lighthouse on the signed-in dashboards;
  chaos (11 scenarios); ZAP as three roles plus the API's reads; the retention fix; the gate's
  Phase 15 checks; the OWASP Top 10 checklist.
- **Found by measuring, fixed:** jobs firing against an empty schema on a new load stack (D491);
  an `OR` that stopped the primary-key index (D492); four N+1 reads; four tables a cache's loader
  read but didn't track (D493); two layout shifts (D495); the cache tracker turning a database
  outage into 500s, Nginx marking every replica down on 503s, and PgBouncer's 15 s login retry
  (D496); the edge's internal 404 without security headers (D497); retention deleting a shared
  file (D498).
- **Numbers so far are smoke runs on Sara's WSL laptop** (labelled in every report). The full
  profile is the gate's, on Taeen's laptop.

## Retrospective

- **Worked:** measuring before changing; chaos found three faults no unit test had, each now
  pinned by a test or a scenario.
- **Hard:** a WSL laptop shared with other programs gave slow, noisy numbers until they were
  closed; one money chaos run failed once and its logs went with its stack (the report now keeps
  the job runs).
- **Next time:** keep a failed run's stack (`KEEP=1`) before looking at the cause.
