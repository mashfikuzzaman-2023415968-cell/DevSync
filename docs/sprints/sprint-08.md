# Sprint 8 (Mon 30 Nov – Sun 6 Dec 2026) — in progress

**Goal:** Phase 10 (deliverables, escrow, payments) built and gated, and Demo 2 (Mon 7 Dec)
rehearsed. Payments never move to a later demo (§17.0).

## Items

| Item | Proposed owner | Notes |
|---|---|---|
| ~~`make gate PHASE=9` on the native Linux laptop; merge and tag `phase-9`~~ | Taeen with Sara | Done 2026-11-29 (D178, D179) |
| ~~Phase 9 screenshot baselines~~ | Taeen | Done in D178 item 5; the workspace tabs' baselines move to Phase 10 (D197) |
| Tester's human check of `docs/security-reviews/phase-09.md` | Sara | |
| ~~Phase 10 plan (`docs/plans/phase-10.md`) and approval~~ | Sara | D180–D199 decided by Taeen and Sara; own decisions from D200 |
| ~~Phase 10 items 1–4~~: migration 0017 (ledger, `post_transaction()`, RLS), payment policy and splits, wallet, funding and the start | Sara with Claude Code | Demo path first (D198) |
| ~~Phase 10 items 5–10~~: submission and review, splits, auto-approval, dispute hold, `ledger.verify` and the ledger report, monitoring and notifications | Sara with Claude Code | Every §9.12.1 number as a test |
| ~~Phase 10 items 11–13~~: Milestones and Payments tabs, client Payments, Earnings, dashboards, the seed, `phase10_checks`, the workspace baselines | Sara with Claude Code | `demo-reset STAGE=2` was 28 s on 2026-11-29; the stage-2 seed takes about 63 s on Sara's laptop, so it is timed on the gate laptop (D219) |
| Tests (Step 7), `/security-review` (0 high), docs (Step 8); `phase-10` pushed | Sara with Claude Code | Done 2026-11-30 |
| `make gate PHASE=10` on the native Linux laptop, with the visual baselines, the Phase 10 E2E on three browsers and the `demo-reset` timing | Taeen | |
| Demo 2 rehearsal: `make demo-reset STAGE=2`, the walkthrough (submit → changes → resubmit → approve → payout with reward → split objection), a recorded fallback | team | §17.0 |

## Review

_(at sprint end: Demo 2 and the supervisor's feedback)_

## Retrospective

- **Went well:**
- **To improve:**
- **Actions:**
