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
| Phase 11 start: `phase-11` from `origin/phase-10` (D222 item 15), study, D223–D249, plan `docs/plans/phase-11.md` and approval | Raisa with Claude Code | 2026-12-01 |
| Phase 11 items 1–6 (demo path): migration 0018, reviews (window, submit, blind reveal, completion), Γⁿ/Γₘⁿ and §9.14 rules, `reputation.update_project`, Reviews tab, reputation explanations, client rating, post-mortem | Raisa with Claude Code | D242 order |
| Phase 11 items 7–11: contests and Phase 12 functions, integrity rules (NetworkX), attack injection, `e4_smoke.py`, `reputation_check.py`, stage-2 seed, E2E | Raisa with Claude Code | |
| Phase 11 item 12: client Analytics (28) | Raisa with Claude Code | the only item that may move to Demo 3 (§17.0) |
| `make gate PHASE=11` on the native Linux laptop, after Phase 10 is merged and tagged | Taeen | |
| Phase 12 start: `phase-12` from `origin/phase-11` (before Phase 11's gate, Taeen's decision), study, D265–D288 recorded, plan `docs/plans/phase-12.md` and approval | Sara with Claude Code | 2026-12-04 |
| Phase 12 items 1–4 (demo path): migration 0019, the dispute workflow, admin Disputes (49), workspace Disputes tab (42), client Disputes (27), shared table/filter/pagination/step-up, the seed's open split dispute, `demo-2.spec.ts` → push | Sara with Claude Code | by Sat 5 Dec (D287) |
| Phase 12 items 5–11: flags and contests, self-dealing, dashboard, users, projects and cancellation, alerts, settings, audit log, reputation, payments, formation runs, export and deletion, fairness, content, `phase12_checks`, docs, security review → push | Sara with Claude Code | by Sun 6 Dec noon; disputes never move (§17.0) |
| `make gate PHASE=12` (demo gate: four browsers × three repeats) after `phase-11` is tagged and merged; `make demo-check DEMO=2` | Taeen | |
| Demo 2 rehearsal: `make demo-reset STAGE=2`, the walkthrough (submit → changes → resubmit → approve → payout with reward → split objection), a recorded fallback | team | §17.0 |

## Review

_(at sprint end: Demo 2 and the supervisor's feedback)_

## Retrospective

- **Went well:**
- **To improve:**
- **Actions:**
