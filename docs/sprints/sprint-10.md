# Sprint 10 (Mon 14 – Sun 20 Dec 2026) — in progress

**Goal:** Phase 13 (integrations) started: the repository studied, the starting point checked and
the plan approved.

## Items

| Item | Proposed owner | Notes |
|---|---|---|
| `make gate PHASE=12` on the native Linux laptop; merge and tag `phase-12` | Taeen | Phase 13's gate waits for it |
| Phase 13 start: `phase-13` from `origin/phase-12` (before Phase 12's gate, Taeen's decision), laptop checks, study | Salwa with Claude Code | 2026-12-19 |
| Judge0 smoke test on the WSL 2 laptop | Salwa with Claude Code | Done 2026-12-19: fails on cgroup v2 ("Failed to create control group"), so this laptop builds against the fake judge |
| cgroup v1 boot setting on the gate laptop, then a real Judge0 run | Taeen | Needed before the `sandbox` tests and the Phase 13 gate |
| Phase 13 plan (`docs/plans/phase-13.md`) and approval | Salwa | Decisions D308–D331 by Taeen and Salwa; own decisions from D332 |

## Review

_(at sprint end)_

## Retrospective

- **Went well:**
- **To improve:**
- **Actions:**
