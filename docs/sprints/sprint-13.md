# Sprint 13 (from Thu 24 Dec 2026) — planned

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

_(to be written at the end of the sprint)_

## Retrospective

_(to be written at the end of the sprint)_
