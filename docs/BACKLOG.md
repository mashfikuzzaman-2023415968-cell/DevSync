# Product backlog

One line per item: id · title · phase · priority · status · owner. Spec feature IDs are the
authority; proposal IDs are mapped in `FR_MAPPING.md`.

| ID | Title | Phase | Priority | Status | Owner |
|---|---|---|---|---|---|
| P0-1 | Repository, CLAUDE.md, PROGRESS, DECISIONS, docs stubs | 0 | Core | done | Taeen |
| P0-2 | Config with production validation, logging redaction, safe errors | 0 | Core | done | Taeen |
| P0-3 | Migration 0001: settings, hash-chained append-only audit log, jobs, idempotency | 0 | Core | done | Taeen |
| P0-4 | Nginx TLS/headers/limits/timeouts; Compose with hardening; DB roles | 0 | Core | done | Taeen |
| P0-5 | Phase gate, forbidden-pattern scanner, layer checker, OpenAPI linter, RLS checker | 0 | Core | done | Taeen |
| P0-6 | Frontend scaffold, tokens, contrast test, CSP-safe build, Playwright smoke | 0 | Core | done | Taeen |
| P0-7 | CI workflow, pre-commit, Dependabot | 0 | Core | done | Taeen |
| P0-8 | Design skills installed and reviewed (§0.4) | 0 | Core | done | Taeen |
| P0-9 | Full gate PASS | 0 | Core | done | Taeen |
| P1-* | Accounts, authentication, sessions, security core | 1 | Core | done | Taeen |
| P2-1 | Tokens, theme and motion providers, motion lint rule | 2 | Core | done | Taeen |
| P2-2 | Component library (generic §13.3 components) + UI kit | 2 | Core | done | Taeen |
| P2-3 | App shell: role sidebars, tab bar, command palette, toasts, error/offline states | 2 | Core | done | Taeen |
| P2-4 | Homepage (§13.11) with 3D hero, stills, social preview | 2 | Core | done | Taeen |
| P2-5 | Auth screens restyled; password rules shown up front | 2 | Core | done | Taeen |
| P2-6 | `/public/stats`, `/client-errors` | 2 | Core | done | Taeen |
| P2-7 | devsync-ui skill | 2 | Core | done | Taeen |
| P3-1 | Migration 0004: profiles, skills, files, portfolio, certificates, external reviews, question bank, attempts, evidence (RLS, guard triggers, definers) | 3 | Core | done | Taeen |
| P3-2 | Upload pipeline (signatures, polyglot/PDF checks, re-encode, signed URLs, X-Accel downloads) | 3 | Core | done | Taeen |
| P3-3 | Profile & portfolio, certificates, external reviews, public profile `/d/:id`, client organisation | 3 | Core | done | Taeen |
| P3-4 | Timed skill tests (8 skills, 128 questions), evidence, expiry and cleanup jobs | 3 | Core | done | Taeen |
| P3-5 | Human review of the 128 drafted questions (D34) | 3 | Core | todo | team |
| P4-1 | Pure CPM + forecast algorithms (§9.10), 300 milestones < 50 ms | 4 | Core | done | Salwa |
| P4-2 | Migration 0005: projects, slots, milestones, dependencies, baselines (RLS, publish-guard and baseline triggers) | 4 | Core | done | Salwa |
| P4-3 | Project API: drafts, whole-set replaces, publish guards, If-Match, cancel, extend bidding, simulated payment verification (D39) | 4 | Core | done | Salwa |
| P4-4 | 6-step wizard with live CPM preview, plan page (Gantt, dependency graph, CPM table), My Projects | 4 | Core | done | Salwa (review fixes: Taeen, D43) |
| P4-5 | ERD generator (`make erd`) → `docs/design/erd.svg` | 4 | Core | done | Salwa |
| P4-6 | Gantt polish: date axis, dependency arrows, legend, zoom, today line, full names | 4 | Expected | done | Taeen |
| P5-1 | Migrations 0006/0007: bids, reservations, reputation snapshots, project search, bidding terms; sealed-bid RLS | 5 | Core | done | Salwa / Taeen |
| P5-2 | Pure Algorithm 1 filtering + newcomer rule + relaxation + shortlist, availability, explanations | 5 | Core | done | Salwa / Taeen |
| P5-3 | Marketplace: search with filters and keyset paging, public list, recommendations (§9.16) | 5 | Core | done | Salwa / Taeen (D54) |
| P5-4 | Sealed bids: place/edit/withdraw, live eligibility preview, My Bids, client Bids view with reasons | 5 | Core | done | Salwa |
| P5-5 | Too-few-bids handling: banner, extend, cancel, change terms with preview, reminder + auto-close (§9.19, D54) | 5 | Core | done | Taeen |
| P5-6 | Demo-1 tooling: stage-1 seed, demo reset/up/preflight/check, walkthrough E2E | 5 | Core | done | Taeen |
| P5-7 | Cross-browser E2E (chromium, firefox, webkit, mobile) ×3 | 5 | Core | done | Taeen |
| D1-1 | Demo 1 rehearsal on the demo laptop; mkcert certificate (D3); `make demo-preflight` | 5 | Core | todo | team |
| D1-2 | Tester's human check of security reviews 00–05 | 5 | Core | todo | Sara |
| D1-3 | Release tag `v0.1.0` at Demo 1 (§17.1) | 5 | Core | todo | Taeen |
| P6-0 | Move laptops and the Nginx build stage to Node 22 LTS (D15, D83) | 6 | Core | done | Raisa |
| P7-H | Homepage example figures from a real PSO run (`formation_check.py --homepage`, gate freshness check; D21, D113) | 7 | Core | done | Raisa |
| P8-1 | Migration 0015: lead-change requests, repair proposals (immutable inputs), removal requests, reopened slots; team visibility (D130) | 8 | Core | done | Raisa |
| P8-2 | Pure lead recommendation (§1.6) and team repair ranking + impact (§9.9, D138) | 8 | Core | done | Raisa |
| P8-3 | Invitations (send, 48 h, accept with availability re-check, decline, expire), lead flows, start, leave, removal, cancel | 8 | Core | done | Raisa |
| P8-4 | Repair job, choose replacement, reopen place, raise budget; notifications read API | 8 | Core | done | Raisa |
| P8-5 | Screens: client Team (#25), Teams list, dashboard invitations, workspace Team tab (#33), notifications (#18) + bell | 8 | Core | done | Raisa |
| P8-6 | Stage-2 repair demo seed, `repair_check.py`, Phase 8 E2E | 8 | Core | done | Raisa |
| P8-7 | Removal for inactivity needs Phase 9's activity signal (D121) | 9 | Expected | done | Sara (`member_inactive_days` from evidence events, D150) |
| P8-8 | Self-deletion / suspension during a team (D136) | 12 | Expected | built (gate pending) | Deletion refused while on a team in progress; suspension through the admin Users page (D275, D282) |
| P12-1 | Data export from per-table column allow-lists (own integrity flags and proctoring fields left out; Phase 12 security review) | 13 | Expected | built (gate pending) | Salwa |
| P12-2 | GitHub evidence in dispute snapshots (empty `GITHUB` kind until then) | 13 | Expected | built (gate pending) | Salwa |
| P12-3 | Running coding challenges (Judge0, hidden tests); Phase 12 stores the metadata only (D281) | 13 | Expected | built (gate pending) | Salwa |
| P13-1 | Judge0 on the isolated `sandbox` network, isolation check, sandbox tests (D310, D330) | 13 | Expected | built (gate pending) | Salwa |
| P13-2 | Coding practice, scored sessions, integrity review (D312, D331) | 13 | Expected | built (gate pending) | Salwa |
| P13-3 | GitHub evidence, also in splits and disputes (D316–D322) | 13 | Expected | built (gate pending) | Salwa |
| P13-4 | Email hardening; webhook verifier (D323, D324) | 13 | Expected | built (gate pending) | Salwa |
| P13-5 | GitHub push webhook route (§14.23; the verifier exists) | 15 | Stretch | todo | — (Phase 14 became fair work, D366) |
| P13-7 | Prove a GitHub username before it counts in a split (D364) | 15 | Expected | todo | Taeen decides (Phase 14 became fair work, D366) |
| P13-6 | Judge0's privileged workers on their own machine | 15 | Expected | todo | — |
| P14-1 | Legal review of the three policies by a qualified lawyer in Bangladesh (§23 item 14); then "Record the legal review" | — | Core | todo | Taeen |
| P14-2 | `make demo-reset STAGE=3` measured against the 30 s target on the gate laptop (D446) | 14 | Expected | todo | Taeen |
| P14-3 | Load test of `client_trust.refresh_all`, `disputes.advance`, the client profile and the case view | 15 | Expected | todo | — |
| P14-4 | Public holidays of Bangladesh in the working-day calendar (settings hold none yet) | 15 | Expected | todo | — |

## Functional requirements (proposal FR-IDs, see `FR_MAPPING.md`)

Status as of 24 Nov 2026 (Phase 8 built, waiting for its gate). *done* = built, tested and behind a passing gate;
*partial* = part built, the rest named in the notes; *planned* = not started.

| FR | Requirement (short) | Phase | Priority | Status | Notes |
|---|---|---|---|---|---|
| FR-AUTH-1 | Register as client or developer; admins created by admins | 1, 12 | Core | done | `make create-admin`; "Invite admin" on the Users page (D275) |
| FR-AUTH-2 | Phone OTP, one account per phone | 1 | Core | done | SMS simulated (console/noop) until Phase 16 |
| FR-AUTH-3 | Email verification link | 1 | Expected | done | |
| FR-AUTH-4 | Password reset by email | 1 | Expected | done | Reset revokes all sessions |
| FR-AUTH-5 | Admin two-factor login | 1 | Core | done | TOTP, recovery codes, step-up |
| FR-AUTH-6 | Settings: password, notification preferences, profile visibility | 1, 3, 9 | Expected | done | Notification switches per §12 row on Settings (Phase 9, D162) |
| FR-PROF-1 | Developer profile: bio, skills, availability, GitHub, portfolio | 3 | Core | done | Autosave, drag reorder, screenshots |
| FR-PROF-2 | Certificates with admin verification and badge | 3, 12 | Expected | built (gate pending) | Verifications tab on the Users page (D294) |
| FR-PROF-3 | Profile shows reputation, scores, history, portfolio, newcomer badge | 3, 6, 11 | Core | partial | Skill evidence, portfolio, certificates, newcomer badge done; reputation (C, P, newcomer, seeded note; D58) on profiles and in the bids view; full reputation model and project history in Phases 6/11 |
| FR-PROF-4 | Client profile with organisation and project history | 3, 11 | Core | partial | Organisation done; project history once projects complete |
| FR-PROF-5 | Skills from a fixed, admin-managed list | 3, 12 | Core | built (gate pending) | Content page: create, rename, deactivate (D281) |
| FR-CHAL-1 | Timed MCQ tests from a randomised, admin-managed bank | 3, 12 | Core | built (gate pending) | Content page: CSV check and import, approve, retire (D281); human review of the 128 drafts still pending (D34) |
| FR-CHAL-2 | Score becomes verified skill evidence | 3 | Core | done | |
| FR-CHAL-3 | Scores set a newcomer's expertise and let newcomers pass filtering | 3, 5 | Core | done | Newcomer rule in Algorithm 1 |
| FR-CHAL-4 | Admin portfolio review when the sandbox is unavailable | 13 | Expected | planned | |
| FR-MKT-1 | Public landing page | 2 | Core | done | 3D hero; no algorithm figures until Phase 7 (D21) |
| FR-MKT-2 | Search and filter (skill, budget, deadline, role, team size, availability) | 5 | Core | done | Text, skills, budget range, deadline, role, team size, hours a week (the §9.17 availability check) and sort; every filter kept in the address |
| FR-MKT-3 | Project cards with View project and Bid | 5 | Core | done | |
| FR-MKT-4 | Project details with milestone list and states | 5, 9 | Core | done | Description, client, budget, slots (own skills highlighted), milestone list with states and a mini Gantt on the developer's project page |
| FR-MKT-5 | Recommended projects | 5 | Expected | done | On Find Projects (§9.16, D54) |
| FR-PROJ-1 | Multi-step creation wizard | 4 | Core | done | 6 steps, live CPM preview |
| FR-PROJ-2 | Milestones with duration, skills, share (Σ 100 %) | 4 | Core | done | Enforced in service and DB |
| FR-PROJ-3 | CPM: ES/EF/LS/LF, slack, critical path | 4 | Core | done | Pure `cpm.py` |
| FR-PROJ-4 | Dependency graph + Gantt + table | 4 | Core | done | Gantt polished 23 Oct |
| FR-PROJ-5 | Plan changes need client + lead agreement, new baseline | after Demo 2 | Expected | planned | Deferred by D141 (not in §17 Phase 9); `plan_change_requests` table exists |
| FR-PROJ-6 | Baseline vs forecast | 9 | Expected | done | Plan page and Timeline: forecast bars beside the baseline (D161) |
| FR-BID-1 | One sealed bid per project with slot, price, days, proposal, portfolio, contribution | 5 | Core | done | Edit and withdraw included |
| FR-BID-2 | Algorithm 1 filtering with reasons | 5 | Core | done | "How the filter decided" |
| FR-BID-3 | Newcomer rule | 5 | Core | done | |
| FR-TEAM-1 | Formation dashboard | 7 | Core | done | |
| FR-TEAM-2 | Priority sliders / presets | 7 | Core | done | |
| FR-TEAM-3 | BPSO team selection | 7 | Core | done | |
| FR-TEAM-4 | "Why this team?" and team risks | 7 | Core | done | |
| FR-TEAM-5 | "Why not selected" | 7 | Expected | done | |
| FR-TEAM-6 | Saved runs + exact solver (≤ 18) | 7 | Core | done | |
| FR-TEAM-7 | Confirming sends invitations | 7, 8 | Core | done | Invitations sent on confirm (D123) |
| FR-INV-1 | 48-hour invitations | 8 | Core | done | Availability re-checked on accept (D124) |
| FR-INV-2 | Team lead recommendation, client decides | 8 | Core | done | |
| FR-INV-3 | Lead change / decline | 8 | Expected | done | |
| FR-INV-4 | Team repair with ranked candidates | 8 | Core | done | Reopen place and raise budget when nobody fits (D126, D127) |
| FR-INV-5 | Replacement inherits work; payments recalculated | 8, 10 | Expected | done | A team change withdraws a proposed split; shares follow finished work, including a departed member's DONE tasks (D187) |
| FR-MON-1 | Workspace tabs | 9, 10 | Core | done | All eleven, Payments since Phase 10; later tabs marked |
| FR-MON-2 | Kanban board | 9 | Core | done | Keyboard, touch, "Move to…" (D144, D158) |
| FR-MON-3 | Task fields | 9 | Core | done | Dependencies, evidence, comments (D143) |
| FR-MON-4 | Milestone progress from tasks | 9 | Core | done | Exact weights (§9.10) |
| FR-MON-5 | Weekly check-ins, inactivity warning | 9 | Core | done | Monday reminders, missed weeks (D145) |
| FR-MON-6 | Shared files area | 9 | Expected | done | §14.9 types, daily byte budget (D147, D175) |
| FR-MON-7 | GitHub evidence | 13 | Expected | built (gate pending) | Read-only, public repositories, evidence only (D316–D320) |
| FR-MON-8 | Monitoring dashboard | 9 | Core | done | Role-shaped, cached 30 s (D151) |
| FR-MON-9 | Risk dashboard | 9 | Core | done | §9.11 rules, team health (D151) |
| FR-MON-10 | Activity evidence events | 9 | Core | done | 22 schemas, append-only (D144) |
| FR-DEL-1 | Task evidence | 9 | Expected | done | Moved from Phase 10 by D141 |
| FR-DEL-2 | Milestone submission by the lead | 10 | Core | done | Funded milestones only; rounds kept (D185) |
| FR-DEL-3 | Approve with rating / request changes | 10 | Core | done | Auto-approval at 4 stars after 7 days (D186) |
| FR-DEL-4 | Dispute instead of approving | 10, 12 | Core | built (gate pending) | Hold (D189) and the full workflow (D266) |
| FR-PAY-1 | Simulated wallet and history | 10 | Core | done | Deposits, entries, earnings and CSV (D183, D191) |
| FR-PAY-2 | Payment dashboard with milestone states | 10 | Core | done | Payments tab, client Payments, dashboards (D197) |
| FR-PAY-3 | Escrow funding with platform fee | 10 | Core | done | At the start and per milestone (D184, D206) |
| FR-PAY-4 | Contribution splits with suggestion | 10 | Expected | done | Propose, agree, object, silence (D187) |
| FR-PAY-5 | Release with [PCS] payment policy | 10 | Core | done | Eq. 20–23 exact; §9.12.1 to the paisa (D188) |
| FR-REV-1 | Blind participant reviews | 11 | Core | built (gate pending) | Screen 40; reveal-all, immutability (D224–D225) |
| FR-REV-2 | Review weights and integrity flags | 11 | Core | built (gate pending) | §9.14 rules, R1–R4, B1–B3, self-dealing, contests (D226–D230) |
| FR-REP-1 | [PCS] reputation model | 6 | Core | built (gate pending) | Eq. 1–12, engine, log (D84–D89) |
| FR-REP-2 | Parameters from evidence after integrity checks | 6, 11 | Core | built (gate pending) | PLATFORM history from real evidence (D228) |
| FR-REP-3 | Updates after projects and disputes | 11, 12 | Core | built (gate pending) | Re-run after a decision on a completed project (D268) |
| FR-REP-4 | Reputation dashboard | 6 | Core | built (gate pending) | Screen 16 |
| FR-REP-5 | Weights as settings; switchable calculation | 6 | Core | built (gate pending) | `rep.*`, `algorithm.mode` (D89) |
| FR-REP-6 | Newcomer starting values | 5, 6 | Core | built (gate pending) | Certificate counted (D94); platform-mean β (D98) |
| FR-REP-7 | Admin recalculation | 6, 12 | Expected | built (gate pending) | Reputation page, one or everyone (D279, D305) |
| FR-DIS-1 | Open a dispute | 12 | Core | built (gate pending) | D266 |
| FR-DIS-2 | Dispute screen with automatic evidence | 12 | Core | built (gate pending) | Snapshot by kind (D267, D293); GitHub evidence since Phase 13 (D322) |
| FR-DIS-3 | Admin decisions with reasons | 12 | Core | built (gate pending) | Preview hash + step-up (D268, D291) |
| FR-DIS-4 | Payments and reputation wait for the decision | 12 | Core | built (gate pending) | Escrow frozen, ON_HOLD (D266) |
| FR-POST-1 | Post-mortem: planned vs actual | 11 | Expected | planned | |
| FR-POST-2 | Causes of delays from forecast history | 11 | Expected | planned | |
| FR-ADM-1 | Admin dashboard | 12 | Core | built (gate pending) | D280 |
| FR-ADM-2 | Users: search, history, verify certificates, suspend/restore | 12 | Core | built (gate pending) | D275 |
| FR-ADM-3 | Queues: disputes, flags, alerts | 11, 12 | Core | built (gate pending) | D272, D274 |
| FR-ADM-4 | Formation runs with exact check | 7, 12 | Expected | built (gate pending) | D279 |
| FR-ADM-5 | Fairness analytics | 12 | Expected | built (gate pending) | Real data + E3 simulation (D280) |
| FR-TRUST-1 | Client payment records from the agreement's periods, counted only when settled | 14 | Core | built (gate pending) | Spec §25.3; IDs new in Phase 14 (D447) |
| FR-TRUST-2 | Client profile: stars, four categories, payment record, would-work-again from 3 answers | 14 | Core | built (gate pending) | D374–D376, D408 |
| FR-TRUST-3 | One client response per review, with content checks | 14 | Expected | built (gate pending) | D377 |
| FR-TRUST-4 | Developer search filters on a client's record, saved as defaults | 14 | Expected | built (gate pending) | D378, D424 |
| FR-FAIR-1 | Versioned policies, acceptance at registration and on change, the policy gate | 14 | Core | built (gate pending) | D368, D369, D415 |
| FR-FAIR-2 | Project agreement: deliverables, acceptance criteria, periods, accepted by everyone before the start | 14 | Core | built (gate pending) | D370, D371 |
| FR-FAIR-3 | Plan changes and change orders; revision limits; questions with due times | 14 | Core | built (gate pending) | D372, D373, D396, D397 |
| FR-FAIR-4 | Five-stage disputes with offers, investigation by an eligible admin, decision records and templates | 14 | Core | built (gate pending) | D379–D384 |
| FR-FAIR-5 | Appeals to a senior admin; money held during the appeal window | 14 | Core | built (gate pending) | D384, D385 |
| FR-FAIR-6 | Sanctions with their basis and limits, restricted mode, sanction appeals, banned identities | 14 | Core | built (gate pending) | D386, D387, D429–D434 |
| FR-FAIR-7 | Reports with reporter anonymity and the admin report queue | 14 | Core | built (gate pending) | D388, D435–D438 |
| FR-FAIR-8 | Evidence integrity: hashed records, verify, retention, lawful-request export, payment timeline | 14 | Expected | built (gate pending) | D389, D390, D439–D442 |

Spec-only items not in the proposal (spec §1.4): data export and account deletion (Phase 12),
notification inbox and preferences (Phase 9; notifications are already written since Phase 5),
market simulator (Phase 6), experiments E1–E9 (Phase 16).
