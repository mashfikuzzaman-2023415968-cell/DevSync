# User guide: client

For clients of DevSync. Phase 14 (spec §25) adds the policies, the project agreement and the
dispute process described here.

## Newcomers and role assessments

A newcomer (fewer than three finished projects) can only bid for a role after passing a role
assessment for it: the same assessment, built from your project's roles and requirements, for
everyone bidding for that role. In **Bids**, "Why eligible" shows the result, for example
"Role assessment: 78, passed; strongest: API design; weakest: testing". You never see answers,
and the result is a competency check, not completed work: the team is still chosen on
everything else Algorithm 1 checks.

## Fair work and client trust (Phase 14)

### Policies

You accept the rights and dispute policy, the terms of use and the privacy notice when you
register: open each one first, then tick both boxes. When a new version is published you are told
at least 14 days ahead for a material change, and you accept it at your next sign-in. Until then
you can still read everything, export or delete your data and take part in an open dispute.
Every version stays readable at `/policies/rights`, `/terms` and `/privacy`, with a text download.

### The project agreement

The wizard's **Agreement** step turns your plan into the agreement the team accepts:

- for each milestone, 1 to 10 **deliverables** and 1 to 10 **acceptance criteria** (what must be
  true for you to approve);
- the periods: days to fund a milestone once it is ready (3), days to review a submission (5),
  revisions included per milestone (2), the hours to answer a question (48) and the notice to
  leave (2 days). The numbers in brackets are the defaults.

Publishing records version 1 with your acceptance. Changing the terms while bidding makes a new
version; bidders see the current one from the bid sheet. **Start project** needs everyone's
acceptance: each developer accepts the agreement as they accept their invitation.

### Reviewing work and revisions

**Request changes** asks you to tick the acceptance criteria the work doesn't meet and say what
is missing. The card shows "1 of 2 included revisions used". When none are left you can approve,
open a dispute if an agreed criterion fails, or propose a plan change for new work.

### Plan changes and change orders

On **Plan changes** you or the lead can propose more time for a milestone or a **change order**:
new work with its own price, deliverables and criteria. The other side approves or declines by
the answer date; otherwise it expires. An approved change order becomes a milestone you fund on its
own; it never changes the price of the others.

### Payments timeline

**Payments → Timeline** lists every funding, release, refund and decision on the project with its
time and amount.

### Your client profile

`/clients/<you>` is what developers see before they bid: your stars (with "New client" until you
have reviews), the four categories developers rate (requirement clarity, payment reliability,
communication, fairness), your payment record (funded and released on time or late, measured
against the agreement's periods) and, from 3 answers, how many would work with you again.
**Respond** under a review once, within 30 days, in 20 to 1,000 characters; contact details,
passwords and ID numbers are refused. A record under an open dispute shows as "Disputed" and isn't
counted.

### Disputes: five stages

A dispute is about one thing: a milestone, a payment, a split, a review, a member who left, the
scope, a deadline, communication, an abandoned project, intellectual property, confidentiality or
misconduct. The case page shows a line of five stages, with the current one, its target date and
who acts next. Dates are service targets in working days (Sunday to Thursday, Asia/Dhaka).

1. **Direct resolution** (3 working days): write to each other and make offers. An offer shows
   exactly what it would do to the money before you send it. Accepting one settles the case.
   Either side can ask for a formal case at any time.
2. **Formal case** (3 working days): each side adds a statement, events and up to ten project
   files. When everyone has spoken, or the time is up, an admin investigates.
3. **Investigation:** an admin with no tie to the case takes it, declares that, and may ask either
   side a question (answer within 3 working days).
4. **Decision:** the admin writes down what was agreed, what was delivered, which records and
   policy sections the decision rests on, the finding and the outcome. The money in dispute waits
   7 days, the appeal window. "Accept the decision" from everyone ends the wait early.
5. **Appeal:** within 7 days, explain what the decision got wrong (findings, outcome, sanction or
   procedure; at least 50 characters). A senior admin who had no part in the case confirms,
   changes, reverses or sends it back once.

An open dispute never lowers anyone's score or shows as a fault; only a recorded finding does.
DevSync holds only the disputed milestone's money; it never freezes unrelated funds.

### Sanctions and appeals

A sanction names its kind (informal or formal warning, restriction, suspension, ban), its limits,
its dates, the reason and the policy sections it rests on. **My sanctions** (`/sanctions`) lists
them and lets you appeal one within its window. While suspended you can still sign in to read the
policy, export or delete your data, answer a dispute already open about you and appeal; nothing
else opens. A restriction stops only what it names (bidding, publishing projects, messages,
reviews or opening disputes); a report of a threat always goes through.

### Reports

**Report** on a profile, review, response, comment, post or statement sends it to the admins with
a category and a description (at least 20 characters). The person reported is never told who
reported them. **Your reports** (`/reports`) shows what happened, in general terms.

### The legal boundary

These words appear on the policy, on every decision and appeal, and in their emails:

> DevSync's administrators make platform decisions under these rules. They are not courts and their decisions are not legal judgments. Nothing in this policy waives a right you have under the law of Bangladesh or stops you from seeking a remedy from a court or a competent authority.

The policy is a proposal, pending review by a qualified lawyer in Bangladesh, and payments on
DevSync are simulated for this course project.
