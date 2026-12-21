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
