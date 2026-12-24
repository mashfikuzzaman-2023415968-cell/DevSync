# Phase 14: fair work and client trust (plan)

Repository `~/FairCrew/DevSync`, branch `phase-14` (head `7371fd4`, contains `phase-13` up to `570f4cc`). On approval this file is copied to `docs/plans/phase-14.md` (spec §0.1) in the first commit.

## Context

- **Why:** developers can't judge a client before bidding, and neither side has agreed rules, a recorded agreement, or a fair way to challenge a decision. Spec §25 adds both features: **A. Client Trust** and **B. Fair Work**.
- **Outcome:** every judgement rests on records. An allegation is never a finding, money waits for the appeal, and nobody loses export, deletion or their own defence to a policy gate.
- **Starting point (21 Dec 2026):** 1,953 backend unit and 1,005 Vitest tests pass; the database is at `0020_integrations`; the stage 2 demo is correct. Not run here: the full backend suite and E2E.
- **No demo deadline:** correctness and completeness come first.
- **Skills:** `devsync-ui` and `frontend-design` read; both re-read before frontend work (`devsync-ui` wins).
- **No new dependency.** §9's equations and the [PCS] golden values don't change.

## 1. Decisions

**Binding, already recorded:** D366 renumbering · D367 legal boundary · D368 structured policy sections · D369 acceptance · D370 project agreement · D371 criteria and revision limit · D372 plan changes and change orders · D373 questions · D374 review v2 · D375 payment records · D376 summary, history, profile · D377 responses and content rules · D378 client filters · D379 dispute categories · D380 five stages, working days · D381 offers · D382 investigation · D383 decision records, templates · D384 held money · D385 appeals, senior admins · D386 sanctions, restricted mode · D387 bans, banned identities · D388 reports · D389 evidence, retention, lawful requests · D390 payment timeline · D391 dispute dashboard · D392 defaults · D393 notifications, jobs · D394 migration · D395 order and gate.

**Mine, already recorded:** D396 shares come from the budget without change orders · D397 change orders: no reward, progress weighted by price · D398 `review_guard()` extended · D399 user agent in the audit entry · D400 settings version 8 · D401 a refunded predecessor also makes a milestone ready · D402 one canonical hash, preview hash unchanged · D403 `ACCOUNT_SUSPENDED` is 403 with one allow-list · D404 policies survive `demo-reset` · D405 a budget raise creates an agreement version · D406 termination ignores its own case and pauses the project · D407 a held outcome that can't run stays frozen and alerts · D408 stored stars everywhere · D409 the old decision route serves only old cases · D410 deletion doesn't escape a ban.

**Mine, new; recorded in the first commit:**

| No. | Decision | Why |
|---|---|---|
| D411 | "Overdue" = stage deadline passed in NEGOTIATION, EVIDENCE or APPEAL_WINDOW, or UNDER_REVIEW for more than 7 days (D274's number) | §25.6.7 counts overdue cases, but investigation has no deadline |
| D412 | A project paused by a Member left case resumes when the decision is made; only the disputed money stays frozen (termination pauses, D406) | otherwise D384 would stop the whole team for 7 more days |
| D413 | An offer in a split case may lower only the shares of the two parties; another member's proposed share can't fall | two people can't settle a third person's pay |
| D414 | A returned case may go to any eligible admin except the first investigator and decider, including the senior who returned it | with two admins it would otherwise wait for ever |
| D415 | Every write route is listed as GATED or FREE in one table; an unlisted route fails a test. Work actions §25.4.5 doesn't name (splits and objections, lead and removal requests, formation, project files) are gated. Leaving, declining, wallet deposits, profile and skill tests are free | the spec's two lists don't cover every route |
| D416 | Policy, sanction, decision and appeal notices can't be switched off | a person must learn about a sanction and its deadline |
| D417 | For new cases `claim` holds the description (50–4000) and `requested_outcome` the outcome key | reuses NOT NULL columns; no duplicates |
| D418 | One more append-only table, `decision_acceptances` | §25.1 has nowhere to store who accepted a decision |
| D419 | A Payment case about a change request leaves that submission as CHANGES. The milestone goes to DISPUTED, then PAID on release or ACTIVE when the request is upheld (not counted as a revision) | a CHANGES submission is final (D266 trigger) |
| D420–D422 | Recorded while building items 1 and 2: small schema additions, export and gate details, how the policy gate is built | see `DECISIONS.md` |
| D423 | Item 3's details: `PATCH …/agreement` and `GET …/questions` added; an invitation answer names the version; SYSTEM inserts an approved change's rows; a change order pays its exact price; five plan changes a day counted in the service | see `DECISIONS.md` |
| D424 | Item 4's details: a case the client opened and withdrew never hides a late payment; `GET /me/search-preferences` added; "include new clients" off excludes them by itself; three more history reasons; records listed for completed projects only | see `DECISIONS.md` |
| D425 | Outcomes that would make an appeal pointless wait for it too: a new split, a termination, a rejected claim, a kept review; a revision may carry extra days | an appeal must still be able to change something |
| D426 | What a dispute may hold and ask for: five categories can hold money, nobody asks for a named sanction, `client_id` in the team view | item 5's forms need them |
| D427 | What offers and decisions do: directions don't block work, a handover applies at once, four results can't be settled between the sides | §25.6.3 leaves them open |
| D428 | Who sees what of a case: no names in a conduct case, no result before the end, one owner per label | an allegation is not a finding |
| D429–D434 | Item 6's details: a sanction's length in days, one table for what a restriction closes, restricted mode closed by default, what a suspended person can do in their case, appeals can only soften, sanctions in decisions, deletable ban digests, screen 61 | see `DECISIONS.md` |
| D435–D438 | Item 7's details: what “can see” means per item, threats pass a restriction, an admin never sees a report about themselves, one action with a note ends a report, only review comments and responses can be hidden, the rule's label is the public reason, flags shown rather than created | see `DECISIONS.md` |
| D439–D442 | Item 8's details: one hash recipe per record kind, the manifest's scope, views logged once a day, agreement and payments snapshots, the senior export as the admin's own one-hour file, nightly retention per case keeping hashes and decisions, the data export's new sections | see `DECISIONS.md` |
| D443 | Items 7 and 8 committed together: they share the router, authz, policy-gate and OpenAPI files | see `DECISIONS.md` |
| D444 | `parse5` 8.1.1 forced under `jsdom` 25 for a high advisory; no new package, all Vitest tests pass | see `DECISIONS.md` |
| D445 | Stage 3 = stage 2 + Sabbir's project with a case in each stage, Nabila, two admins (one senior), a restriction, a report; `phase14_check.py --tested` before the Phase 13 chain, `--seeded` after loading stage 3 | see `DECISIONS.md` |
| D446 | `demo-reset STAGE=3` < 30 s is measured on the gate laptop (58 s here, Phase 14 part 11.7 s); a seeded scope text lengthened to meet `MIN_SCOPE` | see `DECISIONS.md` |
| D447 | Phase 14 requirement IDs FR-TRUST-1..4 and FR-FAIR-1..8; P13-5 and P13-7 move to Phase 15 | §25 defines none; those two rows predate D366 | see `DECISIONS.md` |

## 2. Data flow of untrusted and sensitive input (final)

Every body is a `StrictRequest` (unknown fields → 422), text is NFC-normalised without control characters, and every string has a `max_length`. IDs of someone else's object → 404.

| Input | Enters | Validated | Stored | Read by (RLS + service) | Proved by |
|---|---|---|---|---|---|
| Registration boxes, versions | `POST /auth/register` | both `true`; versions current | `policy_acceptances`; IP and user agent in audit | own, admins | `tests/security/test_policies_api.py` |
| Policy sections | admin draft | section schema, ≤ 200 sections, text ≤ 4000 | `policy_documents` | all when PUBLISHED, else admins | `test_admin_policies_api.py` |
| Agreement terms | wizard, bidding edits | enums, ranges, lengths; owner; DRAFT or BIDDING | `projects`, `project_agreements` | participants; developers while BIDDING (current version); admins | `test_agreements_api.py` |
| Deliverables, criteria | wizard, plan change | 1–10 each; 5–200 and 10–300 characters; server gives the ids | `milestones` | as the agreement | same |
| Unmet criteria | request changes | ≥ 1, id of this milestone, 20–500 characters | `milestone_submissions` | participants, admins | `test_revisions_api.py` |
| Plan change fields | `POST …/plan-changes` | client or lead; 20–2000 characters; 0–60 days; paisa > 0 for an order | `plan_change_requests` | participants, admins | `test_plan_changes_api.py` |
| Questions | discussion routes | participant; existing limits | discussion tables | participants, admins | `test_questions_api.py` |
| Review v2 | reviews route | 1–5 × 5, yes/no, comment ≤ 2000, content check | `reviews` | as today; `would_work_again` in no per-review response or export | `test_client_trust_api.py` |
| Client response | `POST /reviews/{id}/response` | reviewee, once, ≤ 30 days after reveal, 20–1000, content check | `review_responses` | as the review | same |
| Dispute form | `POST /disputes` | category rule table; 50–4000; 1–20 events ≤ 300; ≤ 10 files of the project | `disputes`, snapshot | parties, admins; others see state only | `test_disputes_v2_api.py` |
| Statements, answers | statements route | party, stage, length, ≤ 20 (answers 20/day) | `dispute_statements` | parties, admins | same |
| Offers | offers routes | allowed outcome, preview hash, one open | `settlement_offers` | parties, admins | `test_offers_api.py` |
| Decision record | admin decision | claimed, no conflict, nine checks, ≥ 1 evidence and section, one money outcome, step-up | `dispute_decisions` | parties, admins | `test_decisions_api.py` |
| Notes, assignments | admin routes | 1–4000; declaration | `dispute_notes`, `dispute_assignments` | **admins only** | `tests/integration/test_rls_fair_work.py` |
| Appeals | appeal routes | party or sanctioned user, once, 7 days, grounds 50–4000 | `appeals` | appellant, other party, admins | `test_appeals_api.py` |
| Sanctions | admin sanctions | reason 50–2000, six factors, ≤ 90 days, step-up | `user_sanctions` | the user, admins | `test_sanctions_api.py` |
| Reports, evidence | `POST /reports` | target visible to the reporter, 20–2000, ≤ 5 files | `reports` | reporter, admins, **never the target** | `test_reporter_anonymity.py` |
| Filters, preferences | search, `PUT /me/search-preferences` | 1.0–5.0 by 0.5; 0–50; booleans | `developer_profiles` | own | `test_client_filters.py` |
| Case export | admin export | senior, step-up, reason 50–1000 | `case_exports`, file | senior admins, 1 hour | `test_case_export.py` |

## 3. State tables

Every transition takes a row lock, writes an audit entry and notifies as in §10. A failed state guard is 409 `INVALID_STATE` with the current state unless another code is given.

**Policy document**

| From → to | Who, guard | Audit | Notice | Error |
|---|---|---|---|---|
| — → DRAFT | admin; copy of the current version | `policy.drafted` | — | — |
| DRAFT → PUBLISHED | admin, step-up; `effective_at ≥ now`, material ≥ 14 days | `policy.published` | POLICY_UPDATED | 422 dates, 403 step-up |
| PENDING → REVIEWED (legal review) | admin, step-up, once | `policy.legal_reviewed` | — | 409 |

**Project agreement**

| From → to | Who, guard | Audit | Notice |
|---|---|---|---|
| — → PROPOSED v1 | client publishes; terms valid (422 per field); client's acceptance recorded | `agreement.proposed` | — |
| PROPOSED → SUPERSEDED + new PROPOSED | client edits terms while BIDDING, or raises the budget before the start | `agreement.changed` | bidders or members |
| PROPOSED → ACCEPTED | last of the client and ACTIVE members accepts | `agreement.accepted` | everyone |
| ACCEPTED → SUPERSEDED + new ACCEPTED | approved plan change, dispute outcome, D405 raise | `agreement.changed` | members |
| — → ACCEPTED, `legacy` | migration only, no acceptances | — | — |

"Start project" without all acceptances: 409 `AGREEMENT_NOT_ACCEPTED` with the names.

**Plan change:** — → PENDING [client or lead; IN_PROGRESS; none pending, no open case holding that milestone] → APPROVED [the other side; before `respond_by`; writes the agreement version, both acceptances, plan and milestone in one transaction] | REJECTED [other side] | WITHDRAWN [proposer] | EXPIRED [`disputes.advance`]. Audit `plan_change.*`; notices PLAN_CHANGE_*.

**Dispute, `process_version = 1`** (opened before 0021): EVIDENCE → UNDER_REVIEW [72 h or all spoke] → RESOLVED [`/resolve`, at once] → CLOSED; EVIDENCE → WITHDRAWN → CLOSED. No appeal, no hold.

**Dispute, `process_version = 2`**

| From → to | Who | Guard | Notice | Error |
|---|---|---|---|---|
| — → NEGOTIATION | opener | category with Stage 1; no threat tick | DISPUTE_OPENED | 409 `NOT_INACTIVE`, one open case per milestone |
| — → EVIDENCE | opener, or admin (misconduct) | Stage 1 skipped; threat tick raises a HIGH alert | DISPUTE_OPENED | — |
| NEGOTIATION → SETTLED | party accepting an offer | offer OPEN, not own, preview hash still valid | DISPUTE_SETTLED | 409 `PREVIEW_STALE` |
| NEGOTIATION → EVIDENCE | either party, or job | always / 3 working days passed | DISPUTE_FORMAL_STAGE | — |
| EVIDENCE → UNDER_REVIEW | system, job | every party posted / 3 working days | DISPUTE_UNDER_REVIEW | — |
| NEGOTIATION, EVIDENCE → WITHDRAWN | opener | not admin-opened | DISPUTE_WITHDRAWN | 403 |
| UNDER_REVIEW → APPEAL_WINDOW | assigned investigator, step-up | record complete; senior if referred | DISPUTE_DECISION | 403 `CONFLICT_OF_INTEREST`, 422 |
| UNDER_REVIEW → RESOLVED | same | the decision after a return; held parts run at once | DISPUTE_DECISION | same |
| APPEAL_WINDOW → RESOLVED | job; last party's "Accept the decision" | 7 days with no appeal / all accepted; held outcome runs | DISPUTE_RESOLVED | D407 |
| APPEAL_WINDOW → APPEALED | party | `now ≤ deadline`, first appeal | APPEAL_FILED | 409 `APPEAL_WINDOW_CLOSED` |
| APPEALED → RESOLVED | eligible senior, step-up | confirmed, modified or reversed; every open appeal of the case decided together | APPEAL_DECIDED | 403 |
| APPEALED → UNDER_REVIEW | same | returned, once | APPEAL_DECIDED | 409 |
| APPEALED → APPEAL_WINDOW | appellant withdraws the only appeal | the original deadline stays | — | — |
| SETTLED, RESOLVED, WITHDRAWN → CLOSED | investigator or senior | nothing pending; a case with no investigator: any senior | DISPUTE_CLOSED | 409 naming what is pending |

**Other machines**

| Machine | Transitions |
|---|---|
| Settlement offer | OPEN → ACCEPTED (other party) · DECLINED (other party) · WITHDRAWN (offerer) · LAPSED (stage ends) |
| Information request | OPEN → ANSWERED (addressee's INFO_ANSWER) · LAPSED (job, 3 working days) |
| Appeal of a decision or sanction | FILED → UNDER_REVIEW (eligible senior claims) → DECIDED · FILED → WITHDRAWN (appellant). No eligible senior: stays FILED, one critical alert |
| Sanction | ACTIVE → EXPIRED (job at `ends_at`) · LIFTED (admin, step-up, reason) · OVERTURNED (appeal). BAN: ACTIVE → FINAL (window passed or appeal confirmed) |
| Report | RECEIVED → UNDER_REVIEW (admin opens it) → ACTIONED · NO_ACTION |
| User | ACTIVE → SUSPENDED (suspension or ban; sessions end) → ACTIVE (last such sanction ends) · restricted sign-in while SUSPENDED · after a final ban only export, deletion, policies, sign-out and an open case |

## 4. Endpoints

Conventions: `StrictRequest`; `ErrorResponse` for 401, 403, 404, 409, 422, 429; one OpenAPI example each; a row per role in `test_authz_matrix.py`. Non-admins get 404 on admin routes. **SU** = step-up, **G** = policy gate, **K** = `Idempotency-Key`. Public routes and all GETs are never gated.

| Method and path | Who | Marks, limit | Request → response, example | Own errors |
|---|---|---|---|---|
| GET `/policies`, `/policies/{kind}`, `…/versions/{n}` | public | | → `PolicyOut{kind, version, title, sections, sha256, effective_at, legal_review}` | |
| GET `…/versions/{n}/download` | public | | → `text/plain`, `devsync-rights-policy-v1.txt` | |
| GET `/me/policy-status` | session | | → `{satisfied, required:[{kind, version}], acceptances:[…]}` | |
| POST `/me/policy-acceptances` | session | 10/h | `{versions:{RIGHTS_POLICY:1,…}, accept_policy:true, accept_role:true}` → status | 409 `POLICY_VERSION_OUTDATED` |
| GET, POST `/admin/policies`; PATCH `/{id}` | admin | G | `{title, sections, summary_of_changes}` → `AdminPolicyOut` | 409 not a draft |
| POST `/admin/policies/{id}/publish`, `/legal-review` | admin | SU G | `{material:true, effective_at}`; `{note}` | 422 dates |
| GET `/projects/{id}/agreement`, `/versions`, `/versions/{n}` | participants, bidding developers, admin | | → `AgreementOut{version, terms, sha256, status, accepted_by, waiting_for}` | |
| POST `/projects/{id}/agreement/accept` | client, member | G | `{version:1}` → `AgreementOut` | 409 outdated |
| GET, POST `/projects/{id}/plan-changes` | read participants; write client, lead | G, 5/project/day | `{kind:"EXTEND_MILESTONE", milestone_id, description, extra_days:4}` → `PlanChangeOut` | 409 one pending |
| POST `/plan-changes/{id}/approve`, `/reject`, `/withdraw` | other side; proposer | G K | `{note?}` | 409 |
| GET `/projects/{id}/payments/timeline` | client, lead: milestones; member: own payouts | | → `{items:[{at, kind:"FUNDED", milestone, amount_paisa, transaction_ref}]}` | |
| GET `/clients/{id}/profile`, `/reviews`, `/payment-records`, `/reputation/history` | session | | → `ClientProfileOut{stars, categories, payments, would_work_again_percent}`; no amounts | |
| POST `/reviews/{id}/response` | the reviewed client | G, 10/day | `{body}` → `ReviewResponseOut` | 422 `CONTENT_REJECTED`, 409 |
| PUT `/me/search-preferences`; GET `/projects/search` + 4 filters | developer | | `{client_min_rating:4.0, include_new_clients:true}` | 422 |
| POST `/disputes` | participant | G, 5/day | `{category:"SCOPE", project_id, description, events:[{date, text}], requested_outcome, serious:false}` → `DisputeOut` | 409 `NOT_INACTIVE` |
| POST `/disputes/{id}/statements` | party | | `{kind:"NEGOTIATION", body, file_ids, refs, info_request_id?}` | 409 stage |
| POST `/disputes/{id}/escalate`, `/accept-decision` | party | K | → `DisputeView` | 409 |
| GET, POST `/disputes/{id}/offers`; POST `…/offers/preview` | party | 5/case/day | `{outcome:{kind:"PARTIAL", release_bp:6000}, message, preview_hash}` → `OfferOut` | 409, 422 |
| POST `/offers/{id}/accept`, `/decline`, `/withdraw` | other party; offerer | K | | 409 `PREVIEW_STALE` |
| GET, POST `/disputes/{id}/appeals`; POST `/appeals/{id}/withdraw` | party | 3/day | `{parts:["OUTCOME"], grounds, file_ids}` → `AppealOut` | 409 `APPEAL_WINDOW_CLOSED` |
| GET `/admin/disputes/overview`, `/admin/decision-templates`, `/admin/retention/upcoming`, `/admin/appeals` | admin | | → counts; templates; list; queue | |
| POST `/admin/disputes/{id}/claim`, `/assign`, `/recuse`, `/senior-review` | admin; assign: senior | G | `{no_conflict:true}`; `{admin_id}`; `{reason}` | 403 `CONFLICT_OF_INTEREST`, 409 `NO_ELIGIBLE_REVIEWER` |
| POST `/admin/disputes/{id}/info-requests`; GET, POST `…/notes` | investigator (notes read: admin) | G | `{addressed_to, question}`; `{body}` | 409 |
| POST `/admin/disputes/{id}/decision/preview`, `/decision` | investigator | G; decide SU K | `DecisionIn{template_key?, summary, terms_cited, evidence_considered, policy_sections, checklist, findings, finding_against, finding_subjects, outcome, sanctions, explanation, preview_hash}` → `DecisionOut` | 422, 409 stale |
| POST `/admin/disputes/{id}/escalate-misconduct`, `/close` | investigator, senior | G | `{respondent_id, item}`; `{note}` | 409 |
| GET `/admin/disputes/{id}/manifest`; POST `…/verify` | admin | G verify | → `{items:[{id, kind, sha256}]}`; `{ok, mismatches}` | |
| POST `/admin/disputes/{id}/export` | senior | SU G K | `{reason}` → 202 `{job_id}` | 403 |
| POST `/admin/appeals/{id}/claim`, `/decision/preview`, `/decision` | eligible senior | G; decide SU K | `{result:"CONFIRMED", …DecisionIn}` | 403 `CONFLICT_OF_INTEREST` |
| GET `/me/sanctions`; POST `/me/sanctions/{id}/appeal` | the user | 3/day | `{grounds}` → `AppealOut` | 409 from a decision, or window closed |
| GET, POST `/admin/users/{id}/sanctions`; POST `/admin/sanctions/{id}/lift`; POST `/admin/users/{id}/senior` | admin; ban, senior: senior | SU G | `{kind:"RESTRICTION", scopes:["BIDDING"], ends_at, reason, policy_sections, factors}` | 409 `LAST_ADMIN` |
| POST `/reports`; GET `/me/reports` | session | G, 5/day | `{target_type:"USER", target_id, category, description}` → `ReportOut` | 404 not visible |
| GET `/admin/reports`, `/{id}`; POST `/{id}/action` | admin | G; SU for hide and sanction | `{action:"NONE", note}` | 409 |
| POST `/admin/reviews/{id}/hide-comment`, `/admin/review-responses/{id}/hide` | admin | SU G | `{report_id, reason_category, reason}` | 409 |

**Changed:** `POST /auth/register` (`accept_policy`, `accept_role`, `policy_versions`) · login response (`restricted`) · request changes (`unmet_criteria`) · submit (`third_party_components`) · threads (`kind`, `due_at`, `answered_at`) · review bodies v2 · invitation answers (agreement version) · project and milestone schemas · suspend and restore (now create and lift a sanction, SU) · `/admin/disputes/{id}/resolve` (version 1 only).

**Test-only:** `seed/user` gains `accept_policies` (default true) and `senior`; new `POST /__test__/disputes/advance`, `/sanctions/expire`, `/client-trust/{user_id}/refresh`, `/disputes/{id}/stage-deadline`, `/projects/{id}/agreement/accept-all`. Each gets its own API test (D264).

**OpenAPI change note:** additive except `accept_terms`, the request-changes body, DEV_TO_CLIENT scores and `ACCOUNT_SUSPENDED` (401 → 403).

**OpenAPI change note (as built, `docs/api/openapi.json`):** the Phase 14 operations are listed in
`docs/API.md` under "Phase 14 endpoints". Breaking for an older client, each covered by a rewritten
test: `POST /auth/register` takes `accept_policy`, `accept_role` and `policy_versions` instead of
`accept_terms`; request changes requires `unmet_criteria`; DEV_TO_CLIENT reviews use the v2
categories and `would_work_again`; `ACCOUNT_SUSPENDED` is 403 (was 401); every gated write may
answer 403 `POLICY_ACCEPTANCE_REQUIRED`. Additive: the login answer's `restricted`, a submission's
`third_party_components`, threads' `kind`, `due_at` and `answered_at`, invitation answers'
agreement version, project and milestone agreement fields. `/admin/disputes/{id}/resolve` and
`/preview` now serve only cases opened before 0021 (D409).

## 5. Migration `0021_fair_work` (`down_revision = "0020_integrations"`)

- **Enum values (autocommit, D38):** `dispute_category` + 8; `dispute_status` + NEGOTIATION, SETTLED, APPEAL_WINDOW, APPEALED, CLOSED; `plan_change_status` + WITHDRAWN, EXPIRED. New kinds and statuses are text columns with CHECKs, except `policy_kind`, `sanction_kind`, `sanction_status` and `report_status`, which are enums.
- **New tables (17):** `policy_documents`, `policy_acceptances`, `project_agreements`, `agreement_acceptances`, `client_reputation_history`, `review_responses`, `settlement_offers`, `dispute_assignments`, `dispute_info_requests`, `dispute_notes`, `dispute_decisions`, `decision_acceptances` (D418: `decision_id`, `user_id`, `accepted_at`; unique pair), `appeals`, `user_sanctions`, `banned_identities`, `reports`, `case_exports`. Columns, lengths and ranges exactly as §25.1, each as a CHECK.
- **New columns:** `milestones`, `projects`, `milestone_submissions`, `plan_change_requests`, `discussion_threads`, `bids`, `developer_profiles`, `reviews`, `client_reputation`, `disputes`, `dispute_statements`, `users.admin_senior`, as §25.1.
- **Partial unique indexes:** one current agreement per project; one PENDING plan change per project; one OPEN offer per dispute; one appeal per appellant and decision or sanction. `uq_disputes_open_milestone` and `uq_disputes_open_review` are rebuilt with the three new open states. Also indexes on every foreign key, `(status, stage_deadline)`, `(status, held_until)`, `(display_stars, completed_projects)`, `(user_id, status)` for sanctions, `(status, category, created_at)` for reports.
- **Constraints replaced on `disputes`:** `has_deadline` accepts either deadline; `resolved_iff` stays strict for version 1. For version 2: RESOLVED needs outcome, decider, reason and time; SETTLED needs outcome and time; `held_outcome` only in APPEAL_WINDOW or APPEALED; CLOSED needs `closed_at` and a closer.
- **Append-only** (`reject_mutation()`): acceptances (3), `client_reputation_history`, `dispute_assignments`, `dispute_decisions`. `dispute_notes` and `dispute_statements` allow one change: SYSTEM replaces the body after the retention period, setting `purged_at`.
- **Change-once triggers:** `policy_documents` (after PUBLISHED only legal review), `project_agreements` (terms and hash fixed, status forward only), `review_responses` (hide columns), `appeals` and `user_sanctions` (status columns only), `review_guard()` replaced (D398).
- **RLS, ENABLE and FORCE on all; roles `devsync_app`, `devsync_worker`:**

| Tables | SELECT | Write |
|---|---|---|
| `policy_documents` | everyone when PUBLISHED; admin | SYSTEM |
| `policy_acceptances`, `user_sanctions` | own, admin | SYSTEM |
| `project_agreements`, `agreement_acceptances` | participants, admin; developers: the current version while BIDDING (no acceptance rows) | SYSTEM |
| `client_reputation_history` | signed in | SYSTEM |
| `review_responses` | as the review | SYSTEM |
| `settlement_offers`, `dispute_decisions`, `decision_acceptances`, `dispute_info_requests` | parties, admin | SYSTEM |
| `dispute_notes`, `dispute_assignments`, `banned_identities`, `case_exports` | admin | SYSTEM |
| `appeals` | appellant, the case's parties, admin | SYSTEM |
| `reports` | reporter, admin | SYSTEM |

  A definer helper `is_dispute_party(uuid)` with a pinned `search_path`; explicit GRANTs; no DELETE grant anywhere.
- **Backfills:** three PUBLISHED v1 policies from `docs/policy/*.json` (packed into the image as `alembic/seed/policies/`; a test compares the copies) · legacy ACCEPTED agreements for projects past TEAM_PENDING · PROPOSED v1 for BIDDING and TEAM_PENDING · `ready_at` from the latest predecessor approval · `process_version = 1` for existing disputes, then default 2 · `scores_version = 1` · criteria for old milestones from their description · the oldest admin becomes senior · settings version 8.
- **Downgrade:** raises if a table it drops holds rows other than the seeded policies and generated agreements, or if a dispute uses a new category or state; otherwise restores triggers, indexes, constraints and enum types.
- **`demo_reset.py`:** `policy_documents` joins `PRESERVED`; new append-only tables join `APPEND_ONLY`.

## 6. Pure functions

```python
# app/core/workdays.py
add_working_days(start: datetime, days: int, holidays: frozenset[date]) -> datetime   # days ≥ 1
# app/core/canonical.py
canonical_json(value) -> bytes;  sha256_hex(value) -> str      # sort_keys, compact, ensure_ascii=False
# app/core/content_checks.py
find_problems(text: str) -> list[ContentProblem]               # kind and the words to remove
# app/core/money.py
milestone_gross(budget_paisa, change_orders_paisa, share_bp, fixed_gross_paisa) -> int
gross_weights_bp(grosses: list[int]) -> list[int]              # sums to 10 000, largest remainder
# app/core/review_types.py
client_scores(scores_version, scores) -> dict[str, int]        # v1 → v2 categories
# app/algorithms/client_payments.py
payment_records(milestones: list[MilestoneFacts], now: datetime) -> list[Record]
counts(records) -> Counts;  reliability(counts, minimum) -> Fraction | None
# app/algorithms/case_eligibility.py
refusal(admin: AdminFacts, case: CaseFacts, role: "INVESTIGATE"|"DECIDE"|"APPEAL") -> Conflict | None
```

**Working days** (Asia/Dhaka, Sunday–Thursday):

| Start | Days, holidays | Result |
|---|---|---|
| Mon 21 Dec 2026 10:00 | 3 | Thu 24 Dec 10:00 |
| Wed 23 Dec 15:00 | 3 | Mon 28 Dec 15:00 (weekend skipped) |
| Fri 25 Dec 14:00 | 3 | counting starts Sun 27 Dec 00:00 → Wed 30 Dec 00:00 |
| Wed 30 Dec 11:00 | 3, holiday 31 Dec | Tue 5 Jan 2027 11:00 |

**Payment records** (funding 3 days, review 5 days):

| Rule | Facts | Record |
|---|---|---|
| Funding | ready 1 Dec 10:00, funded 4 Dec 10:00:00 | ON_TIME; one second later LATE |
| | ready 1 Dec, unfunded, now 3 Dec / 5 Dec | PENDING / LATE "Overdue" |
| | funded by "Start project"; or cancelled 2 Dec while unfunded | no record |
| Release | submitted 6 Dec 09:00, approved 11 Dec 09:00:00 | ON_TIME; one second later LATE |
| | auto-approved | LATE "Released automatically" |
| | changes with criteria on 9 Dec, resubmitted 12 Dec | first closes with no record; new due date 17 Dec |
| | changes asked on 12 Dec for the 6 Dec submission | LATE |
| Disputed | case open or escrow frozen | DISPUTED, not counted |
| | decided against CLIENT or BOTH, money released | LATE "Paid after a dispute decision" |
| | decided against DEVELOPER or NONE, or settled | RESOLVED_DISPUTE, not counted |

2 on time, 1 late → 66.7 %; 2 records in total → counts only.

**Money:** budget ৳1,20,000, a 25 % milestone = ৳30,000. A change order of ৳15,000 raises the budget to ৳1,35,000; the milestone stays 25 % × (1,35,000 − 15,000) = **৳30,000**; the order is ৳15,000.

**Eligibility:** a party, past member, opener or reporter → refused for every role; the decider or investigator → refused for the appeal and for a returned case; a non-senior → refused for appeals and referred cases.

**Review mapping:** `{clarity:4, fairness:5, timely_approvals:3}` → `{requirement_clarity:4, fairness:5, payment_reliability:3}`; no `communication`.

**Content checks refuse:** private key blocks, known token prefixes (`ghp_`, `sk-`, `AKIA`, `xox`), `password=` or `password:` with a value, email addresses, Bangladeshi and `+` phone numbers, 10, 13 or 17-digit ID-like numbers. **They must pass:** `v2.10.3`, `৳12,500`, `1,00,000`, `21 Dec 2026`, `https://example.com/a?page=2`, "the password screen", order numbers under 10 digits.

## 7. Vocabulary (backend `core/*_labels.py`, mirrored in `labels.ts`; a test compares them)

| Area | Labels |
|---|---|
| Categories | Deliverable · Payment · Payment split · Unfair review · A member left · Scope of work · Deadline · Communication · Abandoned project · Intellectual property · Confidentiality · Misconduct · Something else |
| Stages | Direct resolution · Formal case · Under investigation · Decided, can be appealed · Appeal in progress · Settled · Decided · Withdrawn · Closed |
| Offers | Waiting for an answer · Accepted · Declined · Withdrawn · Ended with the stage |
| Outcomes (added) | Uphold the change request · More time · Agree the new scope first · Pay by a set date · Arrange a handover · End the project · Warning · Restriction · Suspension · Ban · No action |
| Finding against | The client · The developer · Both sides · Nobody |
| Appeal parts and results | The findings, The outcome, The sanction, The procedure · Confirmed, Changed, Reversed, Sent back for a new investigation |
| Sanctions and scopes | Informal warning, Formal warning, Restriction, Suspension, Ban · Bidding, Publishing projects, Messages, Reviews, Opening disputes |
| Reports | Harassment or threats · Discrimination · False profile or history · Payment manipulation · Plagiarism · Unauthorised access · Shared credentials or confidential data · Retaliation or a false complaint · Rating manipulation · Payment outside DevSync · Malicious code · Impersonation · Interfering with an investigation · Review content · Something else |
| Report actions | Content hidden · Sanction issued · Misconduct case opened · No action |
| Payment records | On time · Late · Overdue · Released automatically · Waiting · Disputed · Resolved dispute · Paid after a dispute decision |
| Agreement | Pending your acceptance · Accepted by everyone · Replaced by version N · Created automatically for a project that started before agreements |

**Legal boundary** (`core/legal_text.py`, one constant used by the policy, decision and appeal notices, emails and guides): "DevSync's administrators make platform decisions under these rules. They are not courts and their decisions are not legal judgments. Nothing in this policy waives a right you have under the law of Bangladesh or stops you from seeking a remedy from a court or a competent authority."

## 8. Decision templates (`core/decision_templates.py`; they prefill text only)

The two 14.4 examples are word for word. A template never sets the outcome, the evidence or the checklist.

| Key | Finding | Decision | Reason |
|---|---|---|---|
| `payment_client_responsible` (14.4) | The milestone met the documented acceptance criteria. | Payment release is authorized through the applicable platform process. | No supported contractual basis for withholding the payment was established. |
| `scope_additional_work` (14.4) | The requested feature was not included in the original project scope. | Both parties must agree on additional compensation and revised deadlines before the additional work is required. | The original scope cannot be unilaterally expanded. |
| `approved_payment_refused` | The milestone was approved and no valid ground for refusing payment was shown. | The payment is released through the platform's payment process. | An approved milestone is payable under the agreement. |
| `work_fails_requirements` | The submitted work does not meet the acceptance criteria listed in this decision. | The developer makes the listed revisions, or the agreed rejection procedure applies. | The agreement makes acceptance depend on these criteria. |
| `new_requirements_added` | Substantial new requirements were added without an agreed change. | A plan change must be agreed before any of the added work is required. | Work outside the agreed scope needs both sides' approval. |
| `deadline_with_blocker` | The deadline was missed and the developer reported a reasonable blocker in time. | More time is allowed, as set out in this decision. | The delay was communicated and its cause was reasonable. |
| `repeated_missed_deadlines` | Deadlines were missed repeatedly without communication, as the project records show. | A warning is given, or the project is ended, as set out in this decision. | The agreement asks for timely work and early notice of delays. |
| `review_delayed` | The client delayed the review without a stated reason. | The agreed review procedure applies to the submitted work. | The agreement sets the review period. |
| `project_abandoned` | One party stopped taking part in the project for the period shown in the records. | Completed work, payments due and the agreement's termination terms are applied as set out in this decision. | The other party cannot be left waiting without a remedy. |
| `confidentiality_breach` | Confidential information was shared without authorization. | The sanction and directions set out in this decision apply. | The agreement and the policy protect confidential information. |
| `fabricated_evidence` | An item submitted as evidence appears not to be genuine. | The item is given no weight here and a separate misconduct case is opened. | Decisions must rest on genuine evidence, and the person concerned must be heard. |
| `harassment_or_threats` | The records show harassment or a credible threat. | Protective measures apply at once, and the sanction set out in this decision follows. | Everyone must be able to work without threats. |

## 9. Policy texts (`docs/policy/*.json`)

**Section schema:** `{id: "5.3", heading, blocks: [{type: "p"|"note", text} | {type: "ul"|"ol", items} | {type: "table", head, rows}]}`; ids unique; ≤ 200 sections; text ≤ 4000.

A checked-in script converts the draft once and `test_policy_texts.py` compares the result with the draft, so only §25.12's edits differ: (1) header "Proposed policy, pending review by a qualified lawyer in Bangladesh. Payments on DevSync are simulated for this course project." · (2) 1.3 and 9.7 gain the legal boundary · (3) suggested periods become 3 working days, 7 calendar days and the agreement's periods, each called a service target · (4) 6.4: "DevSync holds only the disputed milestone's money; it never freezes unrelated funds." · (5) 7.1 ownership and portfolio options, developer tools stay the developer's · (6) 9.1 account-related = an appeal of a sanction · (7) 10.4 sanction kinds and limits · (8) 11.3 retention, access logging, export · (9) 13.3 versions, 14 days, re-acceptance · (10) the policy does not decide anyone's employment status · (11) Parts 15 and 16 move to `docs/POLICY.md`.

- **Terms v1 and Privacy v1:** today's `LegalPage.tsx` texts. Privacy gains evidence use, who sees it, retention and lawful requests.
- **Test:** no text claims compliance with a law.

## 10. Notifications (one catalogue, D162)

New categories: `policies`, `agreement`, `questions`, `sanctions`, `reports`; dispute rows stay in `disputes`. 🔒 = can't be switched off (D416).

| Type | To | Email | Text |
|---|---|---|---|
| POLICY_UPDATED 🔒 | active users | material only | Updated policy: review and accept by {date} |
| AGREEMENT_PROPOSED, _CHANGED | members, bidders | ✓ | The agreement for “{project}” changed: read version {n} |
| AGREEMENT_ACCEPTED | client, lead | | Everyone accepted the agreement for “{project}” |
| QUESTION_ASKED | addressee | ✓ | A question for you in “{project}”, please answer by {time} |
| PLAN_CHANGE_PROPOSED, _APPROVED, _REJECTED, _EXPIRED | other side; proposer; members when approved | ✓ | A plan change for “{project}” was {result} |
| REVISION_LIMIT_REACHED | client, lead | | “{milestone}” has used all its included revisions |
| DISPUTE_OPENED (text changed), DISPUTE_FORMAL_STAGE | parties | ✓ | We aim to finish this stage by {date} |
| SETTLEMENT_OFFERED, _ACCEPTED, _DECLINED | other party | ✓ | An offer to settle the dispute about “{project}” |
| INFO_REQUESTED | addressee | ✓ | An admin asked you a question; please answer by {date} |
| DISPUTE_DECISION 🔒 | parties | ✓ | A decision was made. You can appeal until {date}. + legal boundary |
| DECISION_ACCEPTED | other party | | The other side accepted the decision |
| APPEAL_FILED, APPEAL_DECIDED 🔒 | parties; appellant | ✓ | result, reason, legal boundary |
| OUTCOME_EXECUTED, DISPUTE_CLOSED | parties | ✓ / — | The decision has been carried out |
| SANCTION_ISSUED, _LIFTED, _ENDING, _ENDED 🔒 | the user | ✓ | kind, limits, dates, reason, sections, how to appeal |
| REPORT_RECEIVED, REPORT_OUTCOME | reporter | ✓ | We reviewed your report and {took action / found no breach} |
| REVIEW_RESPONSE | the developer | | {client} responded to your review |

No text names a reporter, and history reasons and third-party notices hold no personal data.

## 11. Security controls (§14.13 row 14, §25.11) and their tests

| Control | Built as | Test |
|---|---|---|
| Policy gate | `require_current_policy(ctx)`, called once by `acting()` for every write (D422, was: in each service); route table (D415) | `test_policy_gate.py`: every GATED route refuses, every FREE route works, every route is listed |
| Restricted mode | allow-list in `core/restricted.py`, enforced in `SessionMiddleware` | `test_restricted_mode.py` enumerates every route; a suspended respondent answers and appeals |
| Restrictions | `require_not_restricted(ctx, scope)` | each scope on its routes; a threat report always passes |
| Step-up | existing `require_step_up` | `test_step_up_routes.py` over §25.10's list |
| Conflicts | `case_eligibility` in claim, assign, decide, appeal | each rule, API and unit |
| Exactly once | row locks, `dispute:{id}` ledger key, unique constraints, K | threads: double accept, job retry, accept at the deadline |
| Reporter anonymity | reports never joined into user-facing schemas | marker strings searched for in every response, export, notification and email of the target |
| Integrity | canonical hashes, manifest, verify | tamper as migrator → mismatch and one critical alert |
| Banned identities | HMAC, key from HKDF with label `devsync:banned-identity:v1`; neutral refusal | digest pinned; no raw value stored or logged |
| Mass assignment, IDOR | strict schemas; 404 | `status`, `sha256`, `decided_by`, `admin_senior`, `finding_against`, `held_outcome` → 422 |

## 12. Tests by layer and time budget

- **Unit, property:** §6's functions with boundaries of ±1 s; payment counts always add up; labels; templates cover every 10.2 row; policy texts.
- **Integration (database):** 0021 up, down refused with rows, up again; RLS for each new table as each role; triggers; backfills.
- **API and security:** the files named in §2 and §11; authz matrix rows; the ten policy scenarios in `tests/api/test_fair_work_scenarios.py`, one test each.
- **Money:** change order (fee, split, ledger verify), each held outcome, settlement, termination, partial release.
- **Jobs (`tests/jobs/test_phase14_jobs.py`):** idempotent, retry-safe and timed: `client_trust.refresh`, `refresh_all`, `disputes.advance`, `sanctions.expire`, `retention.purge`, `case.export`, `policy.notify`.
- **Fuzz:** new routes covered; made rows cleaned up; publishing a policy is unreachable (step-up).
- **Frontend (Vitest):** Step 7 item 10's list.
- **E2E, a11y, visual:** `e2e/phase14.spec.ts`, Chromium, under 4 minutes, own users; axe and layout checks on every new screen; baselines at 390, 768 and 1440, light and dark.
- **Rewritten, never deleted:** the tests in the Step 4 report, section 5. Old dispute behaviour stays covered with `process_version = 1` rows.
- **No policy version ever becomes current on the real clock:** scheduled ten years ahead, with a frozen clock.
- **Coverage:** backend ≥ 90 %, frontend ≥ 75 %; `app/algorithms/` and the four core modules ≥ 95 %.

**Time budget for gate step 9** (2,122 s now, limit 3,600 s, goal under 3,000 s): policies and gate 90 s · agreement and work 150 s · client trust 90 s · disputes and appeals 260 s · sanctions, reports, evidence 130 s · migration and RLS 60 s = **about 2,900 s**. Module-scoped worlds for read-only checks, no sleeps, `--durations=30` in each report. If it passes 3,000 s, I speed up fixtures; the limit is never raised.

## 13. Screens (four data states, five viewports, light and dark, keyboard, axe)

| Screen | States beyond loading, empty, error, success | Phone |
|---|---|---|
| Registration; policy acceptance | box disabled until opened; outdated version | sheet from below, sticky button |
| Public policy pages (`/policies/rights`, `/terms`, `/privacy`) | proposed banner, older version | contents list as a menu; tables scroll inside |
| 57 Policies (admin) | draft, scheduled, reviewed | editor full height |
| Wizard, Agreement step | field errors per milestone | one milestone per accordion |
| 58 Agreement | waiting for you, for others, accepted, legacy, version changes | sections as accordions, sticky "Accept agreement" |
| Milestone review; submission | "2 of 3 revisions used", limit reached; components required | criteria picker as cards |
| Plan changes | pending, expired, change order | form in a sheet |
| Questions; 63 payment timeline | due, overdue, answered; own payouts only | list with time first |
| 56 Client profile; trust block on 11, bid sheet and cards | new client, not enough answers, comment hidden, own profile | cards 2×2, chart with "View as table" |
| Search filters | saved defaults | filter sheet |
| Review form v2; response | content refused, already answered | full-height sheet |
| 27, 42 Disputes; 60 Appeal | each stage, offer open, question for you, decision, accepted, window closed | stage line on top, actions in a sticky bar |
| 43 dispute cards; 49 case | unassigned, conflict, checklist incomplete, preview, held, returned, appeals queue, manifest mismatch | cards; decision form in steps |
| 44 Users: sanctions, senior | active, ending, final | history as cards |
| 59 Reports | threats first, handled | cards |
| 61 My sanctions, restricted mode | suspended, final ban, appeal filed | single column |
| 62 Settings → Legal | update waiting | list |

**Design:** the one memorable element is the stage line of a case: five named steps with the current one, its target date and who acts next. Everything else stays quiet, using the existing kit. New shared components: `PolicyDocument`, `StageLine`, `CriteriaPicker`, `TrustBlock`, `ReportButton`, `LegalBoundary`.

## 14. Files, in D395's order (each item ≥ 1 commit `phase-14: …`, with its tests)

**Start:** this plan, D411–D419, stub `docs/security-reviews/phase-14.md` with `Unresolved high findings: 0`.

1. **Foundations:** `scripts/phase_gate.py` (`DEMO_PHASES = {5, 12, 16}`, `phase14_checks`, `CRITICAL_MODULES`); `alembic/versions/0021_fair_work.py`; models `policies.py`, `agreements.py`, `fair_work.py` and changes in `money.py`, `projects.py`, `reviews.py`, `identity.py`; `core/{workdays,canonical,legal_text}.py`; `schemas/platform_settings.py`, `platform_settings_v8.json`; `scripts/demo_reset.py`; `make ledger-report DEMO=1` for the demo database.
2. **Policies:** `docs/policy/*.json`; `services/policies.py`; `api/v1/{policies,admin_policies}.py`; register, login, `create_admin.py`; **seeded acceptances first (`tests/helpers.py`, `services/testing/seed.py`, `seed_demo.py`, `e2e/fixtures.ts`), then the gate, then one full suite run**; `features/policies/`, `features/admin/policies/`, footer, help menu, Settings.
3. **Agreement and work → push:** `services/{agreements,plan_changes,payment_timeline}.py`; changes in `projects.py`, `bidding_terms.py`, `team.py` (accept, start, leave text), `submissions.py`, `escrow.py`, `payouts.py`, `monitoring.py`, `repair.py`, `discussion.py`; `features/agreement/`, wizard step, workspace tabs.
4. **Client trust:** `algorithms/client_payments.py`, `core/content_checks.py`, `services/client_trust.py` (takes over `reputation_update.client_reputation` and `client_reputation.summary`), `services/review_responses.py`, `marketplace.py` filters joined in one query, `jobs/client_trust_jobs.py`; `features/clients/`.
5. **Disputes → push:** `core/money_types.py`, `dispute_labels.py`, `core/decision_templates.py`, `algorithms/case_eligibility.py`; `services/disputes.py` split into `dispute_opening.py`, `dispute_stages.py`, `dispute_offers.py`, `dispute_investigation.py`, `dispute_decisions.py`, `appeals.py`; `dispute_outcomes.apply` stays the only engine; every `OPEN_DISPUTES` caller checked; `jobs/dispute_jobs.py`; `features/disputes/`, `features/admin/disputes/`.
6. **Sanctions:** `services/sanctions.py`, `core/restricted.py`, `auth_middleware.py`, `login.py`, `errors.py`, `admin_users.py`, `admin_flags.py`, `account_deletion.py`; `features/sanctions/`.
7. **Reports:** `services/reports.py`, `api/v1/{reports,admin_reports}.py`, `ReportButton` on profiles, reviews, responses, comments, posts and statements; `features/admin/reports/`.
8. **Evidence:** `dispute_evidence.py` (`agreement()`, `payments()`), `services/{case_manifest,retention,case_export}.py`, `export_fields.py`.
9. **Finish → push:** `notification_types.py`, templates; `seed_demo.py --stage 3` (§18, under 30 s); `scripts/phase14_check.py`; `e2e/phase14.spec.ts`; screens registered; `/security-review`; Step 8's documents; `PROGRESS.md`.

**Reuse:** `write_audit`, `idempotency.begin`, `lock_project_money`, `open_hold`, `restore_milestone`, `resume_if_clear`, `payouts.dispute_partial`, `project_cancel`, `team._depart`, `member_inactive_days`, `bayes_display`, `run_recorded`, long-job registry (D305), `notify`, `EmailSpec`, `utc_bound`; `DataTable`, `FilterBar`, `Pagination`, `ReasonDialog`, `useStepUp`, `Stepper`, `Sheet`, `EvidenceTabs`, `SplitEditor`.

## 15. Gate and checks before each push

```bash
cd frontend && npx npm@10 audit && npx vitest run && npm run build
make openapi && (cd frontend && npm run api:types && npx prettier --write src/api/schema.d.ts)
docker compose -p devsync-test … run --rm -T tests pytest -q -m "not perf and not chaos and not fuzz and not sandbox"
make fuzz && make zap && make demo-reset STAGE=3
python3 backend/scripts/phase_gate.py --phase 14 --only lint,types,static-security
python3 backend/scripts/phase_gate.py --phase 14 --only forbidden
python3 backend/scripts/phase_gate.py --phase 14 --only migrations   # last: resets the test stack
```

- Independent light checks run side by side. The full backend suite, Vitest and E2E run one at a time (5.6 GB of memory).
- `phase14_checks`, after `phase13_checks`: summaries equal the pure function; the ten scenarios; decision hashes verify; every seeded user has accepted; every started project has an ACCEPTED or legacy agreement; admin writes are audited; policy pages answer signed out; ledger and audit verify after E2E; no reporter exposed.
- You give the token for each push. Only `refs/heads/phase-14`.
- **Taeen's laptop:** baselines, Firefox and WebKit for the Demo 2 walkthrough, then `make gate PHASE=14` after `phase-13` is tagged and `main` is merged in.

## 16. Risks

| Risk | Mitigation |
|---|---|
| The policy gate breaks thousands of tests | acceptances by default everywhere first, gate on second, whole suite once |
| A test publishes a current policy version | dates ten years ahead; a final check in the suite fails if a new current version exists |
| Step 9 over its time | the budget above, measured after items 3, 5 and 9 |
| Immediate execution becomes held outcomes | `apply` stays one function called at a new time; version 1 cases keep the old path; exactly-once tests |
| Restricted mode loosens sign-in | deny by default in middleware; route-by-route test |
| `OPEN_DISPUTES` and the unique indexes | each of the 8 callers reviewed; a test compares the index predicate with the constant |
| Change-order money | one `milestone_gross`; a test forbids other uses of `share_bp` with the budget; ledger verify |
| Facts change while money is held | rechecked when due (D407); termination pauses the project (D406) |
| Reporter identity leaks | separate schemas; marker search over all output |
| Fuzzing creates admin rows | cleanup fixture; step-up routes unreachable |
| Would-work-again can be guessed in a small team | shown from 3 answers only; recorded as a residual risk |
| Bundle size | each new area is a lazy chunk; budget checked in the build |
| Phase 13 changes while I build | merge `origin/phase-13` at every session start |

**Estimate:** 4–5 working days here, mostly test runs and fixes. Items 3 and 5 are the largest. Taeen's baselines and gate follow.

## 17. Verification (end to end)

1. Migration up, down refused with rows, up again; `alembic check`; `check_rls.py` reports 0.
2. `make up`: register with both boxes; sign in as a user without acceptance and accept.
3. Publish a project with criteria; bid from the client's profile; accept, start; request changes up to the limit; approve and fund a change order; `make ledger-report` balances.
4. Dispute: decline an offer, escalate, claim, decide with a template, appeal, confirm as senior; the held release runs once.
5. Suspend a user: only the allowed pages open, and export and appeal work. Report a comment and check that its author can't see who reported.
6. Repeat 2–5 at phone width and in dark mode. `make demo-up STAGE=3`; the Demo 2 walkthrough still passes.

## 18. Hand-over to Phase 15

Written for whoever builds Phase 15 (performance, scaling and hardening).

**Measured job times** (this laptop, stage 3 data: 4 clients, 7 cases; each run twice, the second
changed nothing):

| Job | Time | Notes for load tests |
|---|---|---|
| `client_trust.refresh_all` | 0.39–0.41 s | Recomputes every client from records; linear in clients × milestones. Its limit is 10 min; batch it by client if a k6 world with thousands of clients nears that |
| `disputes.advance` | 0.13 s | Indexed on `(status, stage_deadline)` and `(status, held_until)`; every 15 minutes, `max_instances=1` |
| `sanctions.expire` | 0.04 s | Indexed on `(user_id, status)` |
| `retention.purge` | 0.04 s | Nothing due in the seed; a large first run after 5 years should be checked |

**Load-test targets for §15 (not done here, BACKLOG P14-3):** the client profile
(`/clients/{id}/profile`, `/reviews`, `/payment-records`: read-heavy and a good fit for cache-aside,
invalidated by `client_trust.refresh`), the developer search with client filters (one joined
query; check its plan with many clients), and the admin case view (`/admin/disputes/{id}` with its
evidence kinds and manifest: several queries per request, worth a query-count test).

**Seed:** stage 3 takes 58 s here, 11.7 s of it Phase 14's part; the 30 s reset target is measured
on the gate laptop (D446, P14-2).

**Left over:** the legal review of the policies (P14-1); public holidays in the working-day
calendar (P14-4); P13-5 and P13-7 moved to Phase 15 (D447); the Phase 14 visual baselines,
Firefox and WebKit runs and `make gate PHASE=14` on the gate laptop after Phase 13 is tagged and
merged into `main`.
