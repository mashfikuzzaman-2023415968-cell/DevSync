# How the rights policy works in DevSync

For the team and the examiners. Users read the policy itself at `/policies/rights`.

**Status:** version 1 is a proposal, pending review by a qualified lawyer in Bangladesh. Payments on
DevSync are simulated for this course project. DevSync's administrators make platform decisions;
they are not courts (`backend/app/core/legal_text.py`).

- **Source:** the draft is `docs/policy/briefs/rights-policy-draft.md`. `backend/scripts/build_policies.py`
  turns it into the version 1 texts in `docs/policy/`, with only the edits spec §25.12 lists.
  A unit test fails if a text and its source differ.
- **Rules as built:** spec §25 and `DECISIONS.md` D366 to D420.
- **Later versions** are made on the Policies screen, never by editing version 1.

## How it works, as built

### Policies and acceptance (§25.2, D368, D369)

- Three documents: the rights and dispute policy, the terms of use and the privacy notice. Each
  version is stored as structured sections with a SHA-256 of its canonical form; a published
  version never changes (a trigger allows only the legal-review fields afterwards).
- Registration needs both boxes (the policy, and the acknowledgement of the role); the policy box
  is enabled only once the policy was opened. The acceptance records the versions, the time, the
  IP address and the browser in the audit log.
- A new version is published with a date it takes effect. A material change gives at least 14
  days' notice (`policy.min_notice_days`), and everyone accepts it at their next sign-in.
- **The gate:** until a user has accepted the versions in effect, every write route listed as
  GATED in `core/policy_gate.py` refuses with 403 `POLICY_ACCEPTANCE_REQUIRED`. Reading, the policy
  pages, export, deletion, appeals and an open case of one's own are never gated. A route missing
  from the table fails a test.

### The project agreement (§25.5, D370, D371)

- Version 1 is written when the client publishes, from the plan: each milestone's deliverables and
  acceptance criteria, and the periods (funding, review, revisions included, response hours,
  notice). Terms are hashed; a new version supersedes the last.
- The client and every active member accept the current version; "Start project" refuses without
  all acceptances. Projects that started before Phase 14 got a `legacy` agreement with no invented
  acceptances.
- A change request names unmet criteria. Plan changes (more time, a change order) need the other
  side's approval and write a new agreement version in the same transaction. A change order has
  its own price and is funded on its own.

### Disputes and appeals (§25.6, §25.7, D379–D385)

- Five stages: direct resolution (3 working days, offers), formal case (3 working days,
  statements), investigation (an eligible admin), decision with a 7-day appeal window, appeal
  (an eligible senior admin). Working days are Sunday to Thursday in Asia/Dhaka.
- An admin is refused a case they are tied to: a party, a past member, its opener, the reporter of
  what became it; for an appeal or a returned case also its decider and investigator.
- A decision is a record: the terms cited, the evidence weighed, the policy sections, nine review
  checks, the finding, the outcome and its explanation, sealed with a hash. Templates prefill text
  only. Money in dispute waits for the appeal window, then moves once.
- Only the disputed milestone's money is held; an open case never lowers a score.

### Sanctions, reports and evidence (§25.8, §25.9, D386–D389)

- Sanctions: informal and formal warnings, restrictions (named scopes), suspensions (up to 90
  days) and bans. Each names its reason, sections and the six factors of policy 10.4, and can be
  appealed. A suspended account signs in to a restricted mode: policies, export, deletion, its own
  open case and appeals only.
- Reports never reveal the reporter to the person reported. Case records are hashed and can be
  verified; closed cases lose their texts after 5 years (`retention.case_years`) while hashes and
  decisions stay. A senior admin can export a case for a lawful request.

Parts 15 and 16 of the draft are about building the policy, not about users' rights, so §25.12
moves them here. They are kept as written.

## Part 15 of the draft: implementation plan

The policy should be introduced in phases.

### Phase 1: Legal and Policy Preparation

- Consult a qualified Bangladeshi lawyer.
- Review applicable laws.
- Finalize worker and client rights.
- Define payment and intellectual property rules.
- Establish dispute categories and remedies.
- Finalize policy language.

### Phase 2: Policy Acceptance System

- Create a policy page.
- Add role-specific acknowledgement.
- Implement mandatory acceptance.
- Store versioned acceptance records.
- Notify users when policies change.

### Phase 3: Project Agreement Integration

- Add mandatory project agreement fields.
- Require mutual acceptance before execution.
- Record scope changes.
- Track milestone acceptance and revisions.
- Preserve agreement history.

### Phase 4: Dispute Management

- Implement dispute submission.
- Add evidence uploads.
- Create administrative investigation workflow.
- Add predefined decision templates.
- Implement appeals.
- Add dispute status notifications.

### Phase 5: Audit and Reputation Integration

- Connect dispute records with project history.
- Preserve payment evidence.
- Add verified review eligibility.
- Separate pending allegations from confirmed findings.
- Implement administrative audit logs.

### Phase 6: Testing and Deployment

Test scenarios such as:

1. Client refuses to pay for an approved milestone.
2. Developer submits incomplete work.
3. Client demands additional features without extra payment.
4. Developer misses a deadline.
5. Client fails to respond to submitted work.
6. Developer abandons a project.
7. Either party submits false evidence.
8. A user appeals an administrative decision.
9. An administrator has a conflict of interest.
10. A user attempts to accept an outdated policy version.

---

## Part 16 of the draft: success criteria

The policy implementation will be considered successful when:

- Every developer and client has accepted the applicable policy version.
- Project agreements are recorded before work begins.
- Both parties can submit disputes.
- Administrators have access to relevant evidence.
- Decisions follow predefined procedures.
- Every decision includes an explanation.
- Appeals can be submitted and reviewed.
- Important actions are recorded in audit logs.
- Users can access the policy at any time.
- Applicable legal rights are not restricted by platform rules.
