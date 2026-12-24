# ALGORITHMS

Plain-English explanations of DevSync's algorithms, written as each phase builds them. The pure
implementations live in `backend/app/algorithms/` (no database, network or clock; seeded RNG;
typed and tested). Formulas follow spec §9; the paper is Akter et al. 2023 [PCS].

## Critical Path Method (CPM) — Phase 4

**What it answers.** Given a project's milestones, how long each takes, and which must finish
before which, CPM computes the shortest possible project duration and shows which milestones have
no room to slip (the *critical path*). It is the engine behind the create-project plan preview and
the plan page (`app/algorithms/cpm.py`, spec §9.10).

**Inputs.** A list of milestones, each with a duration in days and a set of predecessors
(finish-to-start: a milestone can start only once all its predecessors have finished). Durations
are whole days; dependencies form a directed graph.

**Steps.**
1. **Reject cycles.** A depth-first search (three-colour: white/grey/black) looks for a back edge.
   If milestone A depends on B which depends back on A, there is no valid schedule, so the API
   returns `422` with the cycle spelled out (`A → B → A`) instead of a plan.
2. **Order the work.** A Kahn topological sort puts the milestones in an order where every
   milestone comes after all of its predecessors.
3. **Forward pass** (earliest times). Walking that order, each milestone's **earliest start (ES)**
   is the latest earliest-finish of its predecessors (0 if it has none); its **earliest finish
   (EF)** is `ES + duration`. The project **duration** is the largest EF.
4. **Backward pass** (latest times). Walking the order in reverse, each milestone's **latest
   finish (LF)** is the smallest latest-start of its successors (the project duration if it has
   none); its **latest start (LS)** is `LF − duration`.
5. **Slack and the critical path.** **Slack = LS − ES = LF − EF**. A milestone with zero slack is
   *critical*: any delay to it delays the whole project. The chain(s) of critical milestones from
   a start to the finish are the critical path(s); the algorithm returns **all** of them, not just
   one (ties are real and worth showing).
6. **Calendar dates** (optional). Given a start date, `schedule_dates` turns the day offsets into
   real dates for the Gantt chart. Times are day offsets; the UI renders them in Asia/Dhaka.

**Output.** For each milestone: ES, EF, LS, LF, slack and whether it is critical; plus the total
duration and every critical path. The result is deterministic — the same plan always produces the
same schedule — so it is safe to store as a baseline at publish time.

### Worked example (spec §18.2 — "Online ordering system")

Six milestones:

| Milestone | Days | Must finish after |
|---|---|---|
| Requirements | 4 | — |
| Database | 5 | Requirements |
| Backend API | 8 | Database |
| Frontend | 5 | Database |
| Integration | 3 | Backend API, Frontend |
| Testing | 4 | Integration |

CPM gives a **duration of 24 days**. The **critical path** is
`Requirements → Database → Backend API → Integration → Testing` (all slack 0). **Frontend has
4 days of slack**: it needs only 5 days but Backend API (its sibling before Integration) needs 8,
so Frontend can start or finish up to 4 days later without moving the deadline. This is the exact
case the plan preview draws — Frontend's bar in accent with a lighter 4-day slack tail, everything
else in rose — and it is asserted byte-for-byte in `tests/algorithms/test_cpm.py` and
`tests/security/test_projects.py`.

**Performance.** The passes are linear in milestones + dependencies; a 300-milestone plan computes
in under 50 ms (perf test), so the preview can run live as the client edits.

## Schedule forecast — Phase 4

`app/algorithms/forecast.py` (spec §9.10 step 5) projects a finish date for a project already under
way. Each milestone contributes progress by task state — TODO 0, IN_PROGRESS 0.5, REVIEW 0.85,
DONE 1 (`milestone_progress`) — and the forecast compares work done against the baseline schedule
to estimate the remaining duration and whether the project is ahead of or behind plan. Pure and
deterministic; it drives the workspace forecast chip in later phases.

## Worker filtering — Algorithm 1 + newcomer rule — Phase 5

**What it answers.** Of the sealed bids on a project, which developers are *eligible* to be on the
team, which are not and why, and which make each slot's shortlist for team formation. It is
[PCS] Algorithm 1 (§4.2) plus DevSync's newcomer rule, relaxation and advancement ordering
(`app/algorithms/filtering.py`, spec §9.2). Pure and deterministic; scores are on 0–1 (the UI shows
them ×100).

**Steps.**
1. **Paper constraints.** Keep bid *i* iff performance `P_i ≥ P0`, competency `C_i ≥ C0`, days
   `t_i ≤ T^d` (deadline), price `c_i ≤ C''_j` (budget after the platform fee). Comparisons use a
   tiny epsilon so a score **equal** to the threshold passes.
2. **Newcomer rule (ours).** A newcomer (fewer than `newcomer.threshold` completed projects) has
   the `P0` check replaced by "a passing skill test for the slot's skill" (evidence ≥
   `newcomer.pass_mark`); the `C0` check applies only if `filter.newcomer_competency_check` is on
   (their competency is built from starting values, so it's off by default).
3. **Other gates (ours).** Account active; the slot's skill is in the developer's skills;
   availability feasible (§9.17); no confirmed self-dealing flag with this client.
4. **Relaxation.** If there are fewer eligible bids than the team size, or a slot is short, relax
   `P0` and `C0` by 0.05 (up to 3 steps, never below 0), re-evaluating each time and reporting each
   step to the client ("Minimum performance relaxed from 45 to 40 to find enough candidates"). If
   still short → the too-few-bids flow (§9.19).
5. **Advancement + shortlist.** Order each slot's survivors by the client's choice — descending by
   P (Quality) or C (Balanced), ascending by days (Fast) or price (Budget) — and keep the top
   `K_s = max(3·count_s, 6)` as the shortlist for formation.
6. **Output.** `FilterResult(eligible, shortlisted, not_shortlisted, rejected_with_reasons,
   relaxations, too_few, shortfall)`. Reasons are stable codes — `LOW_PERFORMANCE`,
   `LOW_COMPETENCY`, `TOO_SLOW`, `OVER_BUDGET`, `NO_SKILL_EVIDENCE`, `SKILL_MISMATCH`, `UNAVAILABLE`,
   `SUSPENDED`, `SELF_DEALING`, `NOT_SHORTLISTED` — reported in a fixed precedence so a bid failing
   several gates always shows the same first reason.

`algorithm.mode = "pcs_replication"` switches off the newcomer rule and relaxation, leaving the
paper's filter, for the replication experiments.

### Worked example (the §18.4 Stage-1 seed — "Online ordering system")

Budget ৳120,000, deadline 30 days, four slots (React, FastAPI, PostgreSQL, Testing), **12 sealed
bids** with `P0 = 0.45`, `C0 = 0.40`. The filter returns **10 eligible and 2 ineligible**:

- **Shakib Hasan → `TOO_SLOW`** — bids 31 days, over the 30-day deadline.
- **Lamia Akter → `NO_SKILL_EVIDENCE`** — a newcomer bidding the FastAPI slot whose FastAPI role
  assessment was not passed ("Role assessment 50 — below the pass mark of 60").
- The other two newcomers pass the newcomer rule with a passed role assessment for their slot:
  **Nadia Rahman** (React) and **Mehjabin Chowdhury** (Testing). The seven experienced bidders
  clear `P0`/`C0`.

The seed asserts exactly these numbers and reasons, and the Phase 5 gate (`phase5_checks`) fails if
they drift.

## Role assessment — blueprint, selection, scoring (DevSync extension, not PCS)

The newcomer rule's evidence for a slot is a **role assessment** (`ROLE_ASSESSMENT_BUILD_SPEC.md`
§5; full description and a worked example in `docs/ROLE_ASSESSMENT.md`). Three pure modules:

- **Blueprint** (`algorithms/role_blueprint.py`):
  - **Competencies.** The slot skill's competencies (80 points) plus the core competencies of
    the two skills that share most milestones with it (20 points).
  - **Keyword boost.** Whole-word keyword hits in the project text add `min(hits, 5) × 4`.
  - **Choice and weights.** At most 6 competencies, at least 3 of them from the slot's skill.
    Weights are clamped to 10–40 % in 5 % steps and add up to exactly 100 %.
  - **Questions.** Allocated by largest remainder, with the 4/5/3 difficulty mix assigned to
    what the approved pool can supply.
  - **Fingerprint.** A SHA-256 of the canonical blueprint. Equal fingerprints mean a pass is
    reused.
- **Selection** (`algorithms/assessment_selection.py`): the exact allocation per competency
  and difficulty, preferring questions unseen for 180 days. It picks at random among the 5
  served least often (exposure control). The attempt opens on a medium question and alternates
  competencies.
- **Scoring** (`algorithms/assessment_scoring.py`, identical in SQL `role_score_core`):
  - **Weights.** Questions weigh easy 2, medium 3, hard 4.
  - **Per competency.** `floor(10000 × earned / possible)`.
  - **Overall.** `floor(Σ weight × score / 10000)`.
  - **Pass.** Overall ≥ 6000 bp and every competency of weight ≥ 2000 bp scores ≥ 4000 bp.
  - **Integer arithmetic only.** 35 shared vectors check Python against SQL.

Algorithm 1 takes the result as `BidInput.assessment_passed`: a newcomer passes the evidence
check only with `score ≥ newcomer.pass_mark` **and** a role assessment that wasn't failed.
Relaxation never relaxes it; `pcs_replication` has no newcomer rule.

## Reputation — [PCS] Eq. 1–12 — Phase 6

Code: `backend/app/algorithms/reputation.py` (one function per equation, `compute_snapshot()`
for a whole history), explanations in `reputation_explain.py`, review weights in `trust.py`.
Spec §9.1; mapping to the paper in `docs/PAPER_ALIGNMENT.md`.

**What it is for.** A developer's reputation answers two questions a client has when choosing a
team: *can this person do the work?* (**competency C**) and *how did their past projects go?*
(**performance P**). Algorithm 1 filters bids on both (C ≥ C₀, P ≥ P₀), and team formation
(Phase 7) uses C and teamwork in the fitness function.

**The six parameters, in plain words** (screens show them 0–100):

| Shown as | Symbol | Measures | Computed by |
|---|---|---|---|
| Expertise | ω | how varied your completed projects are | Eq. 1, Simpson's diversity over the domains of your projects: 1 − Σ n(n − 1) / (N(N − 1)) |
| Communication | X | check-ins, replies, accurate updates | Eq. 2, an exponentially weighted average: new = α × this project + (1 − α) × before (α = 0.7) |
| Teamwork | X_m | peers' ratings and help with blockers | Eq. 3, the same kind of average |
| Quality | β | clients' ratings, plus verified outside reviews | Eq. 5–6 average the ratings *within* a project (recent milestones weigh 0.7), Eq. 7–8 average *across* projects (older ones weigh 0.7, A6), Eq. 9 mixes internal 0.8 and external 0.2 |
| Client diversity | μ | whether different clients hire you | Eq. 10, Simpson's diversity over clients |
| Punctuality | T | time left before deadlines | Eq. 11: 1 − average of (days taken / deadline), each ratio capped at 1 so late work counts 0 (A2) |

Then **C = f·ω + (1 − f)·X** (Eq. 4, f = 0.7) and **P = g₁·β + g₂·μ + g₃·T** (Eq. 12,
0.5 / 0.25 / 0.25). All weights are platform settings (`rep.*`); the settings refuse κ ≤ 0.5,
α_x or α_e ≥ 0.5 and weights that don't add up to 1.

**Our extensions** (switched off by `algorithm.mode = pcs_replication`):
- *Newcomer starting values* (§9.1.3): before any project, X starts at 0.40 + 0.05 per verified
  item (phone, email, complete profile, verified certificate; max 0.60), ω at 0.2 per domain with
  a passed skill check (max 0.5), quality at the platform's average β, and teamwork, client
  diversity and punctuality at a neutral 0.5. The paper sets them to zero.
- *Change cap*: one project moves communication, teamwork or quality by at most 0.15 (counts and
  ratios — ω, μ, T — are never capped). Both the raw and the capped value are logged.
- *Trust-weighted reviews* (§9.14): a review from a new, unverified or flagged account weighs less.
- *Per-skill competency* C_{i,s}: competency with ω replaced by the share of projects in the
  slot's domain (D97).

**How it runs.** The history of completed projects (`reputation_history`; simulated in Phase 6,
real from Phase 11, D84) goes through `compute_snapshot()` project by project, oldest first. After
each project every parameter gets a log row (old, raw, new, inputs, reason code), which the
Reputation page turns into a sentence ("Punctuality 50 → 33: finished in 20 of 30 days.").
Re-running with the same history and settings adds nothing (idempotent).

### Worked example (two projects; the same numbers are asserted in `test_worked_example_two_projects`)

A newcomer with 3 verified items (Γ⁰ = 0.55) and a passed skill check in one domain (ω⁰ = 0.2);
quality without reviews = 0.6.

**Project A** — front-end, client c1, 20 of 30 days; communication rated 0.8, teamwork 0.7;
milestone rating 0.75 then final review 1.0.
- X = 0.7 × 0.8 + 0.3 × 0.55 = 0.725, but the cap allows at most 0.55 + 0.15 → **0.700**.
- X_m = 0.7 × 0.7 + 0.3 × 0.5 = **0.640**.
- Within-project quality I = 0.7 × 1.0 + 0.3 × 0.75 = 0.925 = λ; β would be 0.925 → capped at
  0.6 + 0.15 = **0.750**.
- One project only: ω stays ω⁰ = **0.2**, μ stays **0.5** (A9); T = 1 − 20/30 = **0.333**.

**Project B** — back-end, client c2, 33 of 30 days (late); communication 0.6, teamwork 0.9;
rating 0.5; one verified outside review 1.0.
- X = 0.7 × 0.6 + 0.3 × 0.70 = **0.630** (inside the cap).
- X_m = 0.7 × 0.9 + 0.3 × 0.64 = 0.822 → capped at **0.790**.
- λ = 0.3 × 0.5 + 0.7 × 0.925 = 0.7975 (older project weighs more); ε = 1.0;
  β = 0.8 × 0.7975 + 0.2 × 1.0 = **0.838**.
- ω = 1 − 0/2 = **1** (two different domains); μ = **1** (two different clients);
  T = 1 − (0.667 + 1)/2 = **0.167** (33/30 clipped to 1).
- **C = 0.7 × 1 + 0.3 × 0.63 = 0.889**; **P = 0.5 × 0.838 + 0.25 × 1 + 0.25 × 0.167 = 0.711**.

In `pcs_replication` the same history starts from zeros and has no cap: X = 0.588, X_m = 0.777,
β = 0.838, C = 0.876, P = 0.711 (`test_replication_full_example`).

### Does reputation track true ability? (E5, measured)

On simulated histories (seed 2026, 200 developers, 141 experienced), Spearman ρ between computed
P and latent quality is **0.797**, and between computed C and latent breadth + communication
**0.759** (test threshold 0.5; D96; details and the investigation note in `docs/SIMULATOR.md`).
Simulated data, not real users.

### Stage-2 demo values (computed, simulated histories; `stage2_reputation_golden.json`)

| Developer | Projects / clients | C | P | Story |
|---|---|---|---|---|
| Arif Hossain | 8 / 5 | 81 | 73 | strong, varied |
| Nusrat Jahan | 6 / 5 | 76 | 76 | strong |
| Imran Kabir | 7 / 1 | 76 | 53 | one client only: client diversity 0 |
| Shakib Hasan | 4 / 3 | 50 | 47 | often late: punctuality 9 |
| Rafsan Haque | 1 / 1 | 20 | 66 | newcomer, 1 of 3 projects |

Every bidder on the "Online ordering system" stays eligible, so the documented 10 eligible bids
hold in stage 2.

## Team formation — [PCS] Eq. 13–19, Algorithm 2 — Phase 7

Code: `backend/app/algorithms/fitness.py` (Eq. 17–19, feasibility, presets), `bpso.py`
(Algorithm 2 with repair, locks, archive, early stop, timeout), `exact_solver.py`, `fairness.py`,
`explain.py`, `formation.py` (one run end to end) and `baselines.py` (the greedy baseline). All
pure: no clock, I/O or database; randomness from a seeded `numpy.random.Generator`. Equation-level
mapping and the A3/A7/A10/A13 resolutions are in `PAPER_ALIGNMENT.md`.

### Fitness (Eq. 17–19)

For a team S: F(S) = Σ_{i∈S} (C1·C_i + C2·X_{m,i} − C3·t_i/T^d − C4·c_i/C), with the weights
normalised to sum 1, T^d the deadline in days and C the budget after the platform fee (A10). An
infeasible team scores −∞ (A3, D111). In `devsync` mode a team is feasible when it has exactly N
members, each slot exactly its count, no developer twice, Σ price ≤ C, every required skill held
and at least the dial's number of newcomers; in `pcs_replication` only Eq. 13 and distinct
developers apply (D114).

**Worked example** (`test_eq17_*`): weights 0.4/0.3/0.2/0.1, T^d = 30 days, C = ৳10,000.
A (C 0.8, X_m 0.6, 15 days, ৳3,000): 0.32 + 0.18 − 0.10 − 0.03 = 0.37. B (0.5, 0.9, 30 days,
৳5,000): 0.20 + 0.27 − 0.20 − 0.05 = 0.22. D (0.7, 0.4, 6 days, ৳1,000): 0.28 + 0.12 − 0.04 −
0.01 = 0.35. So F({A, B}) = 0.59 and F({A, B, D}) = 0.94.

### Binary PSO (Algorithm 2) and the repair operator

P = 30 particles, I = 200 iterations, z1 = z2 = 1.5, inertia 1.0 (A13), v_max = 4 (ours), bounds
[−1, 1], early stop after 40 iterations without improvement, a timeout (10 s by default, checked
once per iteration). Positions start Bernoulli(N/k), velocities U(b_l, b_u) (D111). Each new
position is repaired (ours; §9.3): fix slot counts by score, add newcomers to meet the dial,
drop the worst score per paisa until the budget fits, fill uncovered skills; locked members
(forced inclusion) are never removed. The archive keeps the best distinct feasible teams.

### Exact verification, fairness, explanations

When the problem has at most 18 candidates and 2,000,000 combinations, the exact solver
enumerates every team (per-slot combinations) and returns the best three; the result shows
"Optimal" or the gap. The fairness dial runs k = 0 and the requested k with the same seed; the
cost of fairness is (F0 − Fk)/|F0| (0 when the minimum isn't binding or F0 ≤ 0), falling back to
the largest feasible k. "Why this team?" lists coverage, budget and schedule shares, newcomers,
each member's contribution and the term that most separates it from the runner-up; the risk
chips are BUDGET_TIGHT (> 95 % of C), SCHEDULE_TIGHT (> 90 % of T^d), LOW_TEAMWORK (mean X_m <
0.5), SINGLE_POINT_SKILL and NEWCOMER_ON_CRITICAL_PATH. "Why not selected" gives the best team
with the bid forced in and its gap, the highest price (৳100 steps, 10-step binary search on
φ ∈ [0.5, 1]) at which the bid would be chosen — property-tested: applied and re-run, it is
chosen — and the main gap against the selected bid in its slot, with that bid's days and price
(never its owner).

### Measured (simulated data, 2026-11-22)

- **Optimality (E1, D112):** 298 solvable instances (8–18 candidates, teams of 3–6, three
  presets, both modes): PSO optimal in 98.3 %, mean gap 0.042 % (`scripts/e1_bpso_vs_exact.py`,
  `runs/experiments/e1.csv`). The unit test on 200 instances requires ≥ 95 % and ≤ 2 %.
- **Speed (`tests/perf/test_formation_perf.py`):** |S| = 200 candidates, N = 10: about 2.5 s per
  run on the development laptop (budget 5 s); the exact solver on 18 candidates: 0.04 s (budget
  3 s).
- **Greedy baseline (E3's, `baselines.greedy_team`: top C + P per slot within the budget):** on
  99 simulated jobs DevSync's best team scores higher than greedy's in 87 and ties in 12 (never
  lower), on average 12.7 % higher; it is also cheaper on average (৳2,646 less per team). With the
  dial at 1 DevSync's teams included 158 newcomers against greedy's 154.
- **Presets (D115):** each preset's team is never worse than Balanced's on its own term (tested on
  every instance); Budget is no dearer than Quality in 189 of 200 random instances and Quality at
  least as competent in 195.

### The seeded project (gate check, D116)

`backend/scripts/formation_check.py` builds the snapshot of the stage-2 "Online ordering system"
exactly as a client's run (Balanced, dial 1, seed 20261207) and checks the team against
`tests/fixtures/formation_expected_team.json`: it includes a newcomer, the exact solver confirms
it optimal, and the same inputs give the same team twice. The homepage's fairness figures
(`frontend/src/content/homepage-example.json`) come from the same run at dial 0, 1 and 2.

## Team lead and team repair — spec §1.6, §9.9 — Phase 8

Code: `backend/app/algorithms/lead.py` and `repair.py` (pure, typed; the services freeze their
inputs per proposal, D128). The repair job is `formation.repair` (`services/formation_runner.py
::execute_repair`); its result is stored on the proposal and never recomputed.

### Lead recommendation (§1.6 rule 1, D131)

Among the team's ACTIVE members, skipping anyone who declined the role and an outgoing lead of an
approved change request: highest teamwork capacity X_m, then more completed projects, then higher
competency C, then the earlier acceptance, then the developer id (so the pick is total and
reproducible). A newcomer without a reputation snapshot ranks on the starting values. The reason
is one sentence: "Highest teamwork capacity: 86; led 2 past teams" (the clause is left out at 0;
"of the members available" is added when someone was skipped). The client always decides
(`test_lead.py`, including a property test that the pick has maximal X_m).

### Ranking replacements

The remaining members are locked; the pool is the open slot's eligible bids that weren't
declined, aren't in the team, are available over the period and whose developer has fewer than
10 pending invitations (D125), checked with Algorithm 1 under the confirmed run's standards. The
pool is cut to the 10 with the best marginal score, each is completed into a full team with the
same solver as formation (exact for small inputs, PSO otherwise), and the three best teams by
fitness (Eq. 17–19, budget after fee A10) are returned. The newcomer minimum is kept when a
newcomer candidate exists and relaxed with the note `NEWCOMER_MINIMUM_RELAXED` otherwise. With
nobody: `NO_BIDS_FOR_SLOT`, `NONE_AVAILABLE` or `REMAINING_BUDGET_TOO_LOW` with the shortfall,
which the client can answer with "Reopen place" (48 h, at most twice) or "Raise budget".
Measured: 10 candidates for a 4-member team in about 1.4 s with PSO and 0.05 s exact
(`tests/perf/test_repair_perf.py`, budget 5 s).

### Impact (D138) — worked example

Every milestone that needs the departed member's skill (and, after the start, isn't done) has its
duration scaled by candidate days ÷ departed days, rounded up, at least 1; CPM is recomputed (the
forecast after the start); delay = new finish − baseline; budget delta = the team's price with
the candidate − the budget after fee C.

The plan of `test_impact_against_a_hand_computed_cpm`: Requirements 4 → Database 5 → Backend
API 8 → Integration 3 → Testing 4, with Frontend 9 after Requirements and before Integration.
Baseline: the critical path Requirements → Database → API → Integration → Testing = 4 + 5 + 8 +
3 + 4 = **24 days** (the Frontend path is 4 + 9 + 3 + 4 = 20).

The React developer (20 days) leaves; the candidate needs 30 days, a factor of 1.5. Frontend and
Integration need React: Frontend 9 × 1.5 = 13.5 → **14**, Integration 3 × 1.5 = 4.5 → **5**.

| Path | Before | After |
|---|---|---|
| Requirements → Database → API → Integration → Testing | 24 | 4 + 5 + 8 + 5 + 4 = 26 |
| Requirements → Frontend → Integration → Testing | 20 | 4 + 14 + 5 + 4 = **27** |

New finish 27 days, so the delay is **+3 days** and the Frontend path becomes critical. With the
candidate the team costs ৳99,000 against a budget after fee of ৳1,08,000: budget delta
**−৳9,000** (under budget). A faster candidate can shorten the plan only where the scaled
milestones are critical: a FastAPI replacement needing 10 days instead of 20 halves the API
(8 → 4) and Integration (3 → 2 after rounding 1.5 up): both paths now take 4 + 5 + 4 + 2 + 4 =
4 + 9 + 2 + 4 = 19 days, a finish 5 days sooner, and the Frontend path is critical too
(`test_a_faster_candidate_can_shorten_the_plan_only_off_the_critical_path`).

### The seeded repair (gate check)

`backend/scripts/repair_check.py` checks, on the stage-2 seed, that "Clinic appointment booking"
is TEAM_PENDING with one declined invitation and a READY repair, and runs a scripted run →
confirm → decline on the ordering project: the repair ranks at least one replacement, every one
on the open slot and none already in the team.


## Monitoring: progress, forecast, risks and team health — spec §9.10–9.11 — Phase 9

Everything here is pure (`algorithms/risks.py`, `forecast.py`, `positions.py`, `weeks.py`): plain
data in, results out. There is no clock, database or randomness. The service
(`services/monitoring.py`) loads a SYSTEM snapshot of one project, and every threshold comes
from the platform settings.

### Progress (§9.10)

- **A task's weight follows its column:** To do 0, In progress ½, Review 17⁄20, Done 1.
- **Milestone progress** is Σ(estimate × weight) / Σ estimate. It is computed exactly as a
  `Fraction`, from the `numeric(5,1)` estimates; a milestone with no tasks has progress 0.
- **Project progress** is Σ(share × milestone progress) / Σ share, with shares in basis points.
- **Schedule progress** pairs that number with the shares of the milestones planned to be done
  by today. For example, "41 % done, 48 % planned" means a little behind.

### Forecast (§9.10, D161)

A started milestone finishes at

`today + ceil(max(duration × (1 − p), elapsed × (1 − p) / p))`

Not-started milestones then follow the critical path from there, and done ones keep their
actual dates.
- The arithmetic is exact (`Fraction`) right up to `ceil`. In binary floating point, 4 × 0.6 /
  0.4 is 5.999…, and a less lucky value would add a day that doesn't exist.
- The finish is the latest forecast finish. The **deadline impact** is that finish minus the
  planned duration D.
- The plan screen shows the forecast bars next to the baseline (`PlanOut.forecast`).

### Risk rules (§9.11)

| Rule | When | Severity |
|---|---|---|
| CRITICAL_PATH_DELAY | a started critical milestone is forecast past its planned finish | CRITICAL |
| SLACK_EATEN | a started non-critical milestone has used more than half its slack | MEDIUM |
| DEADLINE_IMPACT | the project is forecast to finish ≥ 1 day late | CRITICAL above 10 % of D, else MEDIUM |
| STALLED_TASK | an In-progress task with no activity for `stalled_days` | LOW; MEDIUM from twice that |
| INACTIVE_MEMBER | no check-in and no task activity for `inactive_days` | MEDIUM; CRITICAL from `repair_days`, with a repair suggestion only |
| CAPACITY | a member's open task hours exceed weekly hours × weeks to those deadlines | MEDIUM |
| SKILL_DEPENDENCY | a critical milestone needs a skill only one active member holds, and that member is idle or overloaded | MEDIUM |
| BUDGET, AUTO_APPROVAL_SOON | money and submissions (Phase 10; zeros now) | client only |

Notes on the rules:
- Delays are reported where they start. CRITICAL_PATH_DELAY and SLACK_EATEN look only at
  milestones that have started; the knock-on effect on later milestones shows once, in
  DEADLINE_IMPACT.
- **Upserts:** each evaluation opens new risks, updates the ones still firing (by type and
  entity) and resolves the rest. A CRITICAL notice goes to the client and the lead once per
  opening.
- **Team health:** Healthy (no CRITICAL, at most one MEDIUM), At risk (two or more MEDIUM, or
  one CRITICAL), Critical (two or more CRITICAL).
- **Overall risk** is the highest open severity.

### Worked example: the seeded Inventory dashboard on day 12 (§18.2, D154, D174)

The plan:
- Requirements (3 days);
- then UI design (5) and Inventory API (7) in parallel;
- Dashboard frontend (8) after UI design;
- Integration (3) after both branches;
- Testing & handover (4).

D = 3 + 5 + 8 + 3 + 4 = **23** days. The critical path runs through UI design and Dashboard
frontend; Inventory API (planned to finish on day 10) has 6 days of slack before Integration
starts on day 16.

On day 12:
- **Dashboard frontend** started on day 8. It has p = 0.4 (4 of 10 tasks of 1.5 h done) and
  4 days elapsed:
  - remaining = ceil(max(8 × 0.6, 4 × 0.6 ⁄ 0.4)) = ceil(max(4.8, 6)) = **6**;
  - forecast finish 18 instead of 16;
  - so **CRITICAL_PATH_DELAY** (CRITICAL): "Dashboard frontend late pushes the deadline by
    2 days".
- **Inventory API** started on day 4. It has p = 0.7 (7 of 10 tasks of 2 h done) and 8 days
  elapsed:
  - remaining = ceil(max(7 × 0.3, 8 × 0.3 ⁄ 0.7)) = ceil(max(2.1, 3.43)) = **4**;
  - forecast finish 16, which uses all 6 days of slack (more than half);
  - so **SLACK_EATEN** (MEDIUM).
- **Integration** is forecast for 18–21 and **Testing** for 21–25. The forecast finish is
  **25**, so the impact is **+2**. That is 2 ⁄ 23 ≈ 8.7 % ≤ 10 %, so **DEADLINE_IMPACT** is
  MEDIUM.
- **Nusrat** has been inactive since day 3 at 22:30, which is 8 whole days, at least
  `inactive_days`. So **INACTIVE_MEMBER** (MEDIUM).
- Nothing else fires:
  - no task is left in progress (no STALLED_TASK);
  - the open hours fit within the weekly hours (no CAPACITY);
  - each skill on a critical milestone is held by an active, recently active member (no
    SKILL_DEPENDENCY).
- **Result:** team health is **At risk** (one CRITICAL), and the overall risk is CRITICAL.

`backend/scripts/monitoring_check.py` (gate step 19) asserts exactly this on the stage-2 seed:
forecast 25 (+2), the four risks, health At risk. A second evaluation changes nothing.

### Card positions on the board (D144)

Kanban order uses fractional keys (`positions.py`).
- **The keys:** base-62 strings over `0-9A-Za-z`, read as fractions in (0, 1). A key never ends
  in "0", so string order (the column is `COLLATE "C"`) equals numeric order, and there is
  always a key strictly between two different keys.
- **A move:** the client names the neighbours (`after_id`, `before_id`), and the server
  computes:
  - a key one step after the last card;
  - a key one step before the first card;
  - or a midpoint between two neighbours.
- **Re-keying:** keys rarely grow. When one passes 48 characters, the column is re-keyed evenly
  (`spread`).

### Check-in weeks (D145)

Weeks start on Monday in Asia/Dhaka.
- A check-in is on time until Tuesday 23:59:59.999999 Dhaka.
- A member's first expected week is the one starting on the first Monday on or after the day
  they became active.
- The Monday job records each finished week with no check-in once, as `checkin.missed`.

## Payment policy — [PCS] Eq. 20–23 — Phase 10

`app/algorithms/payment_policy.py` (pure, `Decimal`, floored to paisa once) decides each
member's payment when a milestone is approved. `app/algorithms/splits.py` decides the shares.

1. **Shares (§9.13, D187).** A split proposed by the lead and agreed by every member, or by
   silence after `split.objection_hours` (72 h). Otherwise the suggestion (next section). Shares are basis points summing to exactly 10,000; any remainder goes to the
   lead. Base cᵢ = ⌊A × bpᵢ / 10,000⌋, where A is the escrowed amount after the fee.
2. **Quality (Eq. 20).** r̂ = (rating − 1)/4; Π̂ = 0.7·r̂ + 0.3·max(0, 1 − 0.25·revisions);
   q = 1 − Π̂. An automatic approval rates 4 stars.
3. **Branch (Eq. 21).** It is 1 when q ≤ q_max and the milestone finished on time (the actual
   finish ≤ the baseline EF), 2 when q > q_max, and 3 otherwise (late).
4. **Branch 1: reward (Eq. 22).**
   - u = (V − cᵣ)·(1 − e^{(q − q_max)·θ1}) when V > cᵣ, where V = ⌊slot median × milestone
     share⌋ and cᵣ = ⌊bid price × milestone share⌋ (D210, D211).
   - The reward comes from the bonus pool. When the pool can't cover everyone, every reward is
     scaled by the same factor; with no pool there are no rewards.
5. **Branch 2: reduction (Eq. 23).** ε = e^{−(q − q_max)·θ2} (A11). The member is paid ⌊ε·cᵢ⌋,
   and the rest returns to the client inside the same release.
6. **Branch 3:** the base, with no reward.

§9.12.1's worked example is in `tests/algorithms/test_payment_policy.py`:
- **row 3:** u = 120,000 × 0.632… → ৳758.54;
- **row 4:** q 0.425, ε 0.4965853037…, refund ৳11,477.87.

### The suggested split — §9.13 (D321, D340, D347; Phase 13)

`suggest_shares` in `app/algorithms/splits.py`, exact fractions until the last step:

    task(m)  = m's finished task hours / everyone's         (no finished hours: equal shares)
    prs(m)   = m's merged pull requests / the members'      (only with a synced GitHub repository)
    share(m) = 0.7 · task(m) + 0.3 · prs(m)                 (no merged pull requests: task(m) alone)

- **Which pull requests:** merged from the latest approval among the milestones this one depends
  on (else the project's first day) until its latest submission. Only those by members of the
  split count, so the shares always add up.
- **Rounding:** largest remainder, ties to the smaller member id; the sum is exactly 10,000.
- **Examples:** hours 10 and 30, pull requests 3 and 1 → 0.175 + 0.225 = 40 % and 60 %. Hours
  1, 1, 1 and pull requests 1, 0, 0 → 5334, 2333, 2333.

Every posting is one balanced ledger transaction (`app/services/ledger.py`). The six invariants
are checked nightly by `ledger.verify` and at the gate by `scripts/ledger_check.py`.

## Reviews, reputation inputs and integrity — spec §9.1.1, §9.1.4–9.1.5, §9.14–9.15 — Phase 11

**Γⁿ** (`algorithms/communication.py`): E_comm = 0.5·(on-time check-ins / expected weeks; 1 with
none expected) + 0.3·reply score (median reply ≤ 24 h → 1, linear to 0 at 72 h, none → 0.5) +
0.2·claims match (mean of DONE-and-kept share and on-time start, D244); Γⁿ = 0.6·E_comm +
0.4·R_comm, or E_comm without a usable client review. **Γₘⁿ** (`teamwork.py`): 0.8·peer +
0.2·min(1, blockers answered / 8); peer 0.5 without peer reviews.

**Worked example** (also a unit test): 2 of 3 weeks on time (0.6667), median reply 36 h (0.75),
4 DONE with 1 reopened and an on-time start (0.875): E_comm = 0.7333; the client's communication
4★ (0.75): Γⁿ = 0.7400. Peers 5★ (trust 0.8) and 4★ (trust 0.6): peer 0.8929; 3 blockers
answered: Γₘⁿ = 0.7893.

**§9.14 rules** (`review_rules.py`): rule 2 one voice per client over 365 days (D256); rule 3
timeliness against Eq. 11's term and quality against Π̂, larger gap decides (D255), > 0.4 halves,
> 0.6 with a 1 or 5 also raises CONSISTENCY; rule 4 > 0.4 from the team median without a comment
halves; rule 5 trimming from 5 values; rule 6 contested or flagged → 0; rule 7 Bayesian smoothing
for display only. **Trust** from age, completed projects, verified (D246), consistency history.

**§9.15 rules** (`integrity.py`): R1–R4, B1–B3 and SELF_DEALING as listed in the module; R3 uses
NetworkX strongly connected components (D258). On the simulated market every rule fires on its
injected attack with precision and recall 1.0 and on nothing in the clean market; a ring keeps
0.6 % of its β gain with defences on (`scripts/e4_smoke.py`, D259).

## Client trust, working days and case eligibility — spec §25.3, §25.6 — Phase 14

None of these feed §9's equations or the [PCS] golden values; client trust is shown, never scored.

**Payment records** (`algorithms/client_payments.py`, pure). For each milestone, from stored facts:
- **Funding:** due `funding_days` (3) after the milestone became ready. Funded by then → ON_TIME,
  one second later → LATE; unfunded and past due → LATE "Overdue"; not yet due → PENDING. Funding
  by "Start project", or a milestone cancelled while unfunded, makes no record.
- **Release:** due `review_days` (5) after the submission. Approved by then → ON_TIME, later or
  auto-approved → LATE. A change request naming criteria in time closes the round with no record;
  the resubmission starts a new due date.
- **Disputes:** while a case is open or the escrow frozen → DISPUTED (not counted). Decided against
  the client or both and then paid → LATE "Paid after a dispute decision"; decided against the
  developer or nobody, or settled → RESOLVED_DISPUTE (not counted).
- `counts(records)` adds them up; `reliability(counts, 3)` = on time ÷ (on time + late) once at
  least 3 records count, else `None` (shown as counts only). Example: 2 on time, 1 late → 66.7 %.

**Display stars** reuse Bayesian smoothing for display (§9.14 rule 7, D408); "New client" with no
reviews. Would-work-again is a percentage from `min_answers_for_wwa` = 3 answers.

**Working days** (`core/workdays.add_working_days`): Sunday to Thursday, Asia/Dhaka, holidays from
settings. A start on Friday or Saturday counts from Sunday 00:00. Mon 21 Dec 2026 10:00 + 3 → Thu
24 Dec 10:00; Wed 23 Dec 15:00 + 3 → Mon 28 Dec 15:00; Fri 25 Dec 14:00 + 3 → Wed 30 Dec 00:00.

**Change-order money** (`core/money.milestone_gross`): a milestone's gross stays its share of the
budget *without* change orders; each order carries its own price. Budget ৳1,20,000 + an order of
৳15,000: a 25 % milestone stays ৳30,000. `gross_weights_bp` splits 10 000 basis points by the
largest remainder.

**Case eligibility** (`algorithms/case_eligibility.refusal`): a party, past member, opener or the
reporter of what became the case is refused for every role; the investigator or decider is refused
the appeal and a returned case; a non-senior is refused appeals and referred cases.
