# Sprint 12 (Mon 28 Dec 2026 – Sun 3 Jan 2027) — planned

**Goal:** Phase 14 (fair work and client trust) built in D395's order and pushed for the gate.
Work starts in sprint 11, as soon as the plan is approved. There is no demo deadline: correctness
and completeness come first.

## Items

| Item | Proposed owner | Notes |
|---|---|---|
| Phase 14 items 1–3: migration 0021, policies and acceptance, the agreement and scope changes → push | Salwa with Claude Code | Taeen can try it on the gate laptop |
| Phase 14 items 4–5: client trust, disputes in five stages, appeals → push | Salwa with Claude Code | The Demo 2 walkthrough must keep passing |
| Phase 14 items 6–8: sanctions and restricted mode, reports, evidence integrity | Salwa with Claude Code | |
| Phase 14 item 9: notifications, STAGE=3 seed, E2E, `phase14_checks`, security review, docs → push | Salwa with Claude Code | |
| Phase 13 gate, tag and merge to `main` | Taeen | Phase 14's gate can't run before this |
| Baselines, then `make gate PHASE=14` on the native Linux laptop | Taeen | After `main` is merged into `phase-14` |
| A lawyer in Bangladesh reviews the policy, terms and privacy texts | Taeen | §23 item 14; the texts stay "proposed" until then |

## Review

_(Phase 14 side, 2026-12-22; the gate items are Taeen's)_

- **Items 1–8** built, tested and pushed (`origin/phase-14` at `1c75e13`). **Item 9** built: the
  Phase 14 E2E (3 tests, 2.4 min), screens registered for axe, layout, CSP and baselines, the
  stage 3 seed and `phase14_check.py`, the security review (no high findings; one lower gap
  fixed), the documents. Its push follows the pre-push checks.
- **Not done here:** visual baselines, Firefox and WebKit, the stage 3 timing (D446) and the gate,
  all on the gate laptop; the legal review.

## Retrospective

- **Went well:** one table for gated routes, one for restricted mode and one for step-up, each
  checked against every route, found missing entries at once.
- **To improve:** the laptop slept during long runs three times; runs stalled and had to restart.
- **Actions:** turn off sleep before a full suite or E2E run; run the seed of every stage after a
  change to validation rules (stage 2 broke silently in item 3).
