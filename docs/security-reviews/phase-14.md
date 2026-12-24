# Security review: Phase 14 (fair work and client trust)

Reviewed 2026-12-22 with `/security-review` over `570f4cc..phase-14` (the Phase 14 code):
routes, services, the core rules, migration 0021 with its RLS policies and triggers, the case
eligibility rules, the export and the test-only routes. The reviewer read the code paths from the
route through the dependency and the service to the query and the RLS policy. It was the same
assistant that wrote the code; no second person has read it yet. Findings below 8/10 confidence
are not counted as findings.

Unresolved high findings: 0

## What was checked

- **Test routes:** `test_seed.router` is mounted only when `DEVSYNC_ENV` is `test`
  (`app/main.py`). `assert_no_test_routes` runs after mounting. Restricted mode's test prefix is
  empty outside the test environment.
- **Policy gate (D415):** `deps.acting` checks `is_gated` after `authorize`. A write route missing
  from the FREE list is gated, so it fails closed. Every new router takes its context through
  `acting(...)`, and `test_policy_gate.py` fails on an unlisted route. Appeals, export, deletion
  and an open case of one's own are never gated (policy 2.5).
- **Restricted mode and sanctions:**
  - `RestrictedModeMiddleware` runs after the session. A suspended account is refused everything
    except the routes in `ALLOWED` and `ALLOWED_FINAL`, matched segment by segment. No admin route
    is listed.
  - A suspended party may upload files only to a project where they have an open case.
  - Restrictions are enforced from one table (`SCOPE_OF` → `require_not_restricted`); reports
    check the same scope.
  - `check_target` refuses: sanctioning oneself, bans by an admin who isn't senior, and removing
    the last admin or the last senior.
- **Admin routes:** all use `admin.*` policies, so everyone else gets 404. A party's view of a case
  returns 404 to admins, who use their own route.
- **Who may handle a case (D385, D414):** claim, assign (senior only), decide and the appeal routes
  go through `cases.require` → `case_eligibility.refusal`. Refused: parties, past members, the
  opener, the decider and investigator of an appealed or returned case, a non-senior on appeals and
  referred cases, and (fixed in this review, below) whoever reported what became the case.
  Sanction appeals are refused to the subject and the issuer.
- **Step-up:** case decisions, appeal decisions, the lawful-request export, hiding content,
  sanctions (including suspension and restore) and making an admin senior all call
  `require_step_up`. `test_step_up_routes.py` covers §25.10's list.
- **Mass assignment:** request bodies are `StrictRequest`, so unknown fields get 422. `status`,
  `sha256`, `decided_by`, `admin_senior`, `finding_against` and `held_outcome` are set only by
  services, from server state. `ReportActionIn` checks exactly the fields each action needs.
- **Money moving once:**
  - Offers lock the case and the offer, need an OPEN offer from the other side during direct
    resolution, and compare the preview hash in constant time. A unique index allows one open
    offer per case.
  - Decisions and appeals take an idempotency key, lock the project's money and then the case,
    recompute the preview, and check the state.
  - Plan changes lock the project's money; only the other side may approve, while the change is
    PENDING and not expired.
- **Reporter anonymity (§25.8):**
  - Report notices go only to the reporter.
  - A misconduct case made from a report is opened by the admin, in the admin's own words, and
    its opener isn't shown as a party ("An admin").
  - Sanctions show their source kind, never the report's id.
  - RLS on `reports` is the reporter or an admin. The data export marks `action_ref` and
    `source_id` as internal.
  - An admin who is the target of a report never loads it.
  - `phase14_check.py` searches every notice to a report's target for the reporter's id, email and
    name.
- **Admin-only data:** RLS on `dispute_notes`, `dispute_assignments`, `banned_identities` and
  `case_exports` lets only admins and SYSTEM read, and every write is SYSTEM. A party's view
  leaves out notes and assignments, hides who decided, and shows only the questions addressed to
  the reader.
- **Case export:** senior only, with step-up and a reason of at least 50 characters. The ZIP is
  stored as a file owned by the admin who asked, and the download is filtered by that admin.
  Names inside it are `files/{uuid}-{sanitized name}`, and storage keys come from the database, so
  no path traversal is possible.
- **Integrity:** decisions, appeals, statements, offers and notes are sealed with one canonical
  hash (`case_records`). Verifying a changed record raises one critical alert, and the gate checks
  every seal (`phase14_check.py`). The append-only tables are guarded by triggers.
- **Held outcomes and jobs run twice:** a held result is carried out under the case lock and the
  `dispute:{id}` ledger key, so two `finish_due` runs at the deadline move the money once
  (`test_money_waits_for_the_appeal_and_then_moves_once`). `disputes.advance`, `sanctions.expire`
  and `retention.purge` each change nothing when a retry runs them again
  (`tests/jobs/test_phase14_jobs.py`).
- **Change orders and settlements:** a change order is priced on its own (`milestone_gross`); its
  fee, split and payout keep `ledger.verify`'s invariants (`test_a_change_order_is_its_own_price`).
  An accepted offer pays once and closes the case. The stage-3 seed's ledger reconciles too.
- **Content checks:** review comments and client responses go through `check_text` →
  `content_checks.find_problems` (keys, tokens, passwords, emails, phone and ID numbers), which
  gives 422 `CONTENT_REJECTED`. The texts that must pass (versions, amounts, dates, addresses)
  are unit-tested.
- **Case export link:** valid for one hour (`LINK_FOR`), after which its status is EXPIRED and the
  file can't be fetched. Starting an export writes an audit entry with the reason.
- **The legal boundary:** one constant (`core/legal_text.py`) is used in decision and appeal
  notices, sanction notices and the policy, so it can't drift; `test_policy_texts.py` checks the
  policy carries it and that no text claims compliance with a law.
- **Agreements, responses, acceptances:** editing and accepting check the client or membership
  (404 otherwise). A review response is filtered on the reviewee. RLS ties a policy acceptance to
  the caller's own id and role and to a published document.
- **Injection:** SQL goes through the ORM or bound parameters, and the migration runs only constant
  DDL. The frontend has no `dangerouslySetInnerHTML` or `innerHTML`, and policy and case texts are
  rendered as text nodes.

## Fixed during the review

1. **The "reported it" conflict was defined but never applied** (confidence about 6, so below the
   bar, but cheap to close). `case_eligibility` refuses a case's reporter, but
   `dispute_investigation.facts()` never filled in the reporters. So an admin who reported someone
   could take, investigate and decide the misconduct case another admin opened from that report.
   `facts()` now adds the reporter of every report whose action made the case.
   `test_reports_api.py::test_whoever_reported_it_never_takes_the_case_made_from_their_report`
   checks that the claim is refused with `REPORTED_IT`.

## Below the bar (noted, not findings)

1. **"Would work again" in a small team.** It is shown only from 3 answers, but in a three-person
   team a client may still guess who answered no. Recorded as a residual risk in the plan (§16).
2. **The policy texts are proposed, not legally reviewed.** Every page says so, and an admin
   records a legal review separately (§23 item 14). This is not a code finding.

## Not proven here

The visual baselines of the new screens, the Firefox and WebKit runs of the walkthroughs, and the
30-second `demo-reset STAGE=3` target (D446) run on the gate laptop.
