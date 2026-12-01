# PAPER ALIGNMENT

Maps every [PCS] equation/algorithm to its DevSync function and test, labelled *exact*, *exact
with a documented resolution (A#, §9.0)* or *DevSync extension*. Filled as each phase builds it.

## Phase 5

| Paper element | Status | Function | Tests |
|---|---|---|---|
| Algorithm 1 — worker filtering ([PCS] §4.2) | exact, with the newcomer rule, relaxation and advancement as **DevSync extensions** (off in `pcs_replication`) | `app/algorithms/filtering.py::filter_bids` | `tests/algorithms/test_filtering.py` |
| Newcomer starting values (ours; A4, A9) | DevSync extension | `app/algorithms/reputation.py::newcomer_snapshot` | `tests/algorithms/test_reputation_newcomer.py` |
| Availability reservations (ours, §9.17) | DevSync extension | `app/algorithms/availability.py` | `tests/algorithms/test_availability.py` |

## Phase 6 — reputation (Eq. 1–12, [PCS] §4.1)

All in `backend/app/algorithms/reputation.py`; arithmetic in `Decimal`, stored to 3 places (D85).
`scripts/check_paper_alignment.py` (gate, phase 6 checks) verifies that every row names an
existing function and that a test name contains the equation id (`eqNN`).

| Paper element | Status | Function | Tests |
|---|---|---|---|
| Eq. 1 ω, Simpson diversity over domains | exact with documented resolution (A9: N < 2 uses ω⁰ from skill evidence, D88) | `eq01_omega` | `test_eq01_omega_spec_example_2_1_1`, `test_eq01_omega_single_domain_is_zero_and_all_distinct_is_one`, `test_eq01_omega_refuses_fewer_than_two_projects_and_negative_counts`, `test_A9_omega_and_mu_below_two_projects` |
| Eq. 2 X, communication EWMA | exact with documented resolution (A4: X⁰ = Γ⁰ from verification; change cap is a DevSync extension, D86) | `eq02_communication` | `test_eq02_communication_ewma_sequence`, `test_eq02_communication_boundaries_and_invalid_input`, `test_A4_initial_communication_from_verification` |
| Eq. 3 X_m, teamwork EWMA | exact (change cap is a DevSync extension, D86) | `eq03_teamwork` | `test_eq03_teamwork_ewma_sequence`, `test_eq03_teamwork_refuses_out_of_range` |
| Eq. 4 C = f·ω + (1 − f)·X | exact with documented resolution (A5: f and 1 − f sum to 1) | `eq04_competency` | `test_eq04_competency_weights`, `test_A5_competency_weights_sum_to_one` |
| Eq. 5 E, external reviews within a project | exact | `eq05_external_within` | `test_eq05_external_within_project_slots`, `test_eq05_external_within_needs_a_rating` |
| Eq. 6 I, internal reviews within a project | exact | `eq06_internal_within` | `test_eq06_internal_within_project_slots`, `test_eq06_internal_within_recent_slot_dominates` |
| Eq. 7 λ, internal reviews across projects | exact with documented resolution (A6: α_x < 0.5, older projects weigh more) | `eq07_internal_across` | `test_eq07_internal_across_projects`, `test_eq07_older_projects_weigh_more_with_alpha_x_below_half`, `test_A6_older_projects_weigh_more` |
| Eq. 8 ε, external reviews across projects | exact with documented resolution (A6; projects without externals skipped, D87) | `eq08_external_across` | `test_eq08_external_across_projects`, `test_eq08_external_across_refuses_out_of_range` |
| Eq. 9 β = w_y·λ + w_x·ε | exact with documented resolution (A8: no verified externals → β = λ) | `eq09_beta` | `test_eq09_beta_weights_internal_over_external`, `test_eq09_beta_without_external_reviews_is_lambda`, `test_A8_beta_uses_internal_reviews_only_without_verified_externals` |
| Eq. 10 μ, re-employment diversity | exact with documented resolution (A9: N^r < 2 → neutral 0.5) | `eq10_mu` | `test_eq10_mu_four_different_clients_is_one`, `test_eq10_mu_same_client_four_times_is_zero`, `test_eq10_mu_mixed_and_invalid` |
| Eq. 11 T, timeliness | exact with documented resolution (A1: as written, faster = higher; A2: each ratio clipped to 1) | `eq11_timeliness` | `test_eq11_timeliness_two_projects`, `test_eq11_timeliness_clip_late_work_contributes_zero`, `test_eq11_timeliness_invalid_input`, `test_A1_timeliness_direction`, `test_A2_late_work_is_clipped` |
| Eq. 12 P = g1·β + g2·μ + g3·T | exact | `eq12_performance` | `test_eq12_performance_default_weights`, `test_eq12_performance_other_weights_and_invalid` |
| Whole model over a history | exact composition of Eq. 1–12 | `compute_snapshot` | `tests/algorithms/test_reputation_snapshot.py` (worked example, replication), `tests/property/test_reputation_properties.py` |
| Change cap ±0.15 per project on X, X_m, β | DevSync extension (off in `pcs_replication`) | `apply_change_cap` | `test_change_cap_clamps_both_ways`, `test_replication_switches_off_the_change_cap`, property `test_change_cap_holds_for_x_xm_beta_and_never_touches_omega_mu_t` |
| Per-skill competency C_{i,s} (§9.1.7) | DevSync extension (off in `pcs_replication`; D97) | `skill_competency` | `test_worked_example_skill_competency`, `test_skill_competency_evidence_floor_only_for_newcomers`, `test_replication_switches_off_skill_competency` |
| Reviewer trust and weighted means (§9.14 formula) | DevSync extension (all weights 1 in `pcs_replication`; D90) | `app/algorithms/trust.py::reviewer_trust`, `weighted_mean` | `tests/algorithms/test_trust.py` |
| Plain-language explanations | DevSync extension | `app/algorithms/reputation_explain.py::explain_change` | `tests/algorithms/test_reputation_explain.py` |

### `pcs_replication` in reputation (D89)

Off: the change cap, the §9.1.3 newcomer starting values (the paper's "set to zero": Γ⁰ = Γ_m⁰ = 0;
ω, μ below two projects, T with no projects and β with no reviews are 0), trust weighting and
per-skill competency. Kept: A2 (the clip). Tests: `test_replication_*` in
`tests/algorithms/test_reputation_snapshot.py`, `test_weighted_mean_replication_ignores_trust`.

### Ambiguities A1–A13 (spec §9.0) and where each is tested (D91)

| # | Topic | Default | Phase | Test |
|---|---|---|---|---|
| A1 | Timeliness direction | Eq. 11 as written (faster = higher) | 6 | `test_A1_timeliness_direction` |
| A2 | Late work in Eq. 11 | ratio clipped to 1 | 6 | `test_A2_late_work_is_clipped` |
| A3 | Wrong team size in Eq. 17 | −∞ (paper prints −1, D9, D111) | 7 | `test_A3_infeasible_fitness` |
| A4 | Initial communication | Γ⁰ from verification | 6 | `test_A4_initial_communication_from_verification` |
| A5 | "ω + X = 1" | weights f, 1 − f sum to 1 | 6 | `test_A5_competency_weights_sum_to_one` |
| A6 | Older projects weigh more | α_x, α_e = 0.3 (< 0.5) | 6 | `test_A6_older_projects_weigh_more` |
| A7 | P in Eq. 17 | off (`fitness.include_performance`; C5 = C1, D114) | 7 | `test_A7_performance_term_only_behind_its_setting` |
| A8 | External reviews | admin-verified only; none → β = λ | 6 | `test_A8_beta_uses_internal_reviews_only_without_verified_externals` |
| A9 | ω, μ for < 2 projects | ω⁰ from evidence; μ = 0.5 | 6 | `test_A9_omega_and_mu_below_two_projects` |
| A10 | Eq. 18 normaliser C | budget after fee | 7 | `test_A10_cost_normaliser_is_the_budget_after_fee` |
| A11 | Sign in Eq. 23 | ε = e^{−(q − q_max)θ2} | 10 | with the payment policy |
| A12 | Utility Eq. 24 | as written and U′ | 15 | with the experiments |
| A13 | Inertia in Eq. 14 | 1.0 with v_max clamp | 7 | `test_A13_inertia` |

## Phase 7 — team formation (Eq. 13–19, Algorithm 2, [PCS] §4.3)

Binary PSO in `backend/app/algorithms/bpso.py`, fitness in `backend/app/algorithms/fitness.py`
(float64 with integer-paisa prices, D105). The same alignment script checks these rows (function
named in backticks exists in one of the two modules; a test name contains `eqNN`).

| Paper element | Status | Function | Tests |
|---|---|---|---|
| Eq. 13 Σ x_i = N (team size) | exact; in `devsync` mode also slot counts, distinct developers, budget after fee, skill coverage and the newcomer minimum (DevSync extensions, D114) | `infeasibility`, `run_bpso` | `test_eq13_result_has_exactly_n_members`, `test_replication_checks_only_eq13`, one test per feasibility rule in `tests/algorithms/test_fitness.py` |
| Eq. 14 velocity v ← w·v + z1·r1·(pbest − x) + z2·r2·(gbest − x) | exact with documented resolution (A13: inertia 1.0; the v_max clamp is a DevSync extension, off in `pcs_replication`) | `velocity_update` | `test_eq14_velocity_update_by_hand`, `test_eq14_clamp_is_ours_and_off_in_replication`, `test_A13_inertia` |
| Eq. 15 sigmoid s(v) = 1 / (1 + e^{−v}) | exact | `position_update` | `test_eq15_eq16_sigmoid_position_update` |
| Eq. 16 x = 1 if rand < s(v) else 0 | exact | `position_update` | `test_eq15_eq16_sigmoid_position_update` |
| Initialisation (Algorithm 2 line 1) | exact with documented resolution (positions Bernoulli(N/k), velocities U(b_l, b_u); paper: positions U(b_l, b_u), D111) | `initialise` | `test_initialisation_resolution` |
| Eq. 17 F = Σ (C1·C + C2·X_m − C3·t̄ − C4·c̄) | exact with documented resolution (A3: infeasible = −∞; A7: optional C5·P, off) | `fitness`, `member_terms` | `test_eq17_two_member_team_by_hand`, `test_eq17_three_member_team_and_breakdown`, `test_A3_infeasible_fitness`, `test_A7_performance_term_only_behind_its_setting` |
| Eq. 18 c̄ = c / C | exact with documented resolution (A10: C = budget after the platform fee) | `member_terms` | `test_eq18_cost_is_normalised_by_the_budget_after_fee`, `test_A10_cost_normaliser_is_the_budget_after_fee` |
| Eq. 19 t̄ = t / T^d | exact | `member_terms` | `test_eq19_time_is_normalised_by_the_deadline` |
| Repair operator (§9.3 steps 1–5) | DevSync extension (off in `pcs_replication`) | `repair` | repair tests and the Hypothesis invariants in `tests/algorithms/test_bpso.py` |
| Exact solver (§9.4) | DevSync extension | `app/algorithms/exact_solver.py::solve_exact` | `tests/algorithms/test_bpso.py` (brute force, top 3, limits), `tests/perf/test_formation_perf.py` |
| Fairness dial and cost of fairness (§9.5) | DevSync extension (dial forced to 0 in `pcs_replication`) | `app/algorithms/fairness.py::apply_fairness` | fairness tests in `tests/algorithms/test_bpso.py` |
| Why this team, risks, comparison, why not selected (§9.6–§9.8) | DevSync extension | `app/algorithms/explain.py` | `tests/algorithms/test_explain.py` (risk boundaries, counterfactual property) |
| Presets (§9.2 advancement choice) | DevSync extension (weights D115) | `preset_weights` | `test_presets_are_never_worse_than_balanced_on_their_own_term`, `test_budget_versus_quality_on_random_instances` |
| A run end to end | composition | `app/algorithms/formation.py::run_formation` | `tests/security/test_formation_api.py`, `backend/scripts/formation_check.py` (gate) |

### `pcs_replication` in formation (D114)

Off: repair, the v_max clamp, the newcomer minimum and fairness dial, slot/budget/coverage
feasibility (only Eq. 13 and distinct developers remain); presets only choose the weights C1–C4.
Kept: A3 (−∞), A13 (inertia 1.0), the D111 initialisation.
Tests: `test_replication_checks_only_eq13`, `test_replication_switches_off_repair_and_clamp`.

## Phase 10 — the payment policy (Eq. 20–23, [PCS] §4.4; spec §9.12, §9.12.1)

All four are computed in `app/algorithms/payment_policy.py` with `Decimal` in one money context
and floored to paisa once per amount. §9.12.1's worked rows reproduce to the paisa in
`tests/algorithms/test_payment_policy.py` (row 3's reward 75,854; row 4's ε 0.4965853037… and
the refund 1,147,787).

| Equation | Status | Function | Tests |
|---|---|---|---|
| Eq. 20 q = Π − Π̂, Π̂ = 0.7·r̂ + 0.3·max(0, 1 − 0.25·revisions) | exact with documented resolution (assigned quality Π = 1; auto-approval rates 4 stars, r̂ = 0.75, D186) | `quality` | `test_eq20_quality_gap_is_one_minus_the_assessed_quality`, `test_quality_for_zero_to_five_revisions`, `test_auto_approval_counts_as_four_stars` |
| Eq. 21 the three branches: reward, penalty, claimed price | exact with documented resolution (on time = actual finish ≤ the baseline EF in the forecast's convention, D209; q = q_max is branch 1) | `evaluate` | `test_eq21_three_branches`, `test_late_is_one_day_after_the_baseline_EF_FR_PAY_3`, `test_payout_normal` |
| Eq. 22 u = (V − c)·(1 − e^{(q − q_max)·θ1}) | exact with documented resolution (V and the reward's c are the slot median and the bid price × the milestone's share, D210; the median is exact, V floored once, D211; rewards come from the bonus pool, scaled when it runs short, D188) | `evaluate` | `test_eq22_reward_is_the_price_gap_times_one_minus_e`, `test_payout_reward`, `test_rewards_are_scaled_when_the_pool_runs_short`, `test_an_even_median_is_exact_and_v_is_floored_once` |
| Eq. 23 ε = e^{−(q − q_max)·θ2} | exact with documented resolution (A11's sign; the rest of the escrow is refunded to the client inside the same release, D188, D200) | `evaluate` | `test_eq23_penalty_factor_follows_A11`, `test_payout_penalty`, `test_penalty_epsilon_follows_A11` |

## Phase 11 — real inputs for Eq. 1–12 (spec §9.1.1, §9.1.4–9.1.5, §9.14–9.15)

The equations don't change: Phase 11 replaces the simulated history with PLATFORM rows built from
real evidence (D228), then runs the same `compute_snapshot`. Where each §9.1.1 input comes from:

| Input | Source in the database | Rule | Function | Tests |
|---|---|---|---|---|
| `domain` l | the member's slot skill | `Skill.domain` | `reputation_update.project_record` | `test_FR_REP_2_the_update_builds_platform_history_from_real_evidence` |
| `client_key` (μ, Eq. 10) | `projects.client_id` | the client's id | `project_record` | same |
| `t_ni`, `T_d` (Eq. 11, A2) | `milestones.actual_start/actual_finish` of the milestones in the member's split, `deadline_days` | first start to last finish, ≥ 1 day | `reputation_update.member_timing` | same; `reputation_check.py` |
| Γⁿ (Eq. 2) | check-ins (`on_time`, D145's expected weeks), `comment.replied`, `task.done`/`task.reopened`/`work.started`, the client's "communication" category | §9.1.4 (D244 for claims) | `app/algorithms/communication.py` | `tests/algorithms/test_communication.py` |
| Γₘⁿ (Eq. 3) | teammates' DEV_TO_DEV overalls after §9.14, `blocker.answered` | §9.1.5 (code reviews 0 until Phase 13) | `app/algorithms/teamwork.py` | same |
| internal slots (Eq. 6) | `milestone_ratings` in approval order, then the client's one-voice project-end overall | (r − 1)/4; dropped at weight 0 (D245, D256) | `reputation_update._internal_slots` | `test_FR_REV_2_an_open_flag_…`, `test_FR_REP_2_…` |
| external slots (Eq. 5, A8) | `external_reviews` VERIFIED and dated in the project | as stored | `reputation_update._external_slots` | covered by `reputation_check.py` |
| Review weights (rules 2–7) | the reviews, reviewer trust, measured T and Π̂ | DevSync extension (§9.14; none in `pcs_replication`) | `app/algorithms/review_rules.py` | `tests/algorithms/test_review_rules.py` |
| Integrity rules R1–R4, B1–B3, SELF_DEALING | reviews, completed projects, bids, devices, phones | DevSync extension (§9.15) | `app/algorithms/integrity.py` | `tests/algorithms/test_integrity.py`, `tests/algorithms/test_simulator_attacks.py` |

A1, A2, A4, A8 and A9 apply unchanged. The A-resolutions' tests stay as in Phase 6.
