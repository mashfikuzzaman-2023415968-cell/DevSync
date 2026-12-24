# USER GUIDE ADMIN

To be written in the phase that builds it (spec §21).

## Coding challenges (Content → Coding challenges)

1. **Create** a challenge: skill, language, purpose (practice or scored), time limit, the task and
   the starter code. A scored one is only ever seen inside a session; never reuse its text.
2. **Tests:** 1 to 3 samples people can see, and at least 3 hidden ones; there must be more hidden
   tests than samples. Save the whole list.
3. **Reference solution:** a program that solves it. Only admins see it.
4. **Verify** runs the solution against every test on the judge. Fix what doesn't pass.
5. **Activate.** It needs a verification of exactly the tests that are saved now. A skill offers
   scored sessions once it has two active scored challenges.

An active challenge can't be changed, so a score always means the same tests: deactivate it first.
While a session on it is still open, it stays locked.

## Reviewing coding sessions (Assessments → Coding)

Sessions with a signal are listed first: three leaves, long silences, many large insertions, or a
match with other code.

1. **Open** the session. You see the signals, every test's verdict and the focus events.
2. Move **Saved version** to see how the code was written, one save after the other.
3. A match shows both programs side by side. Names, texts, numbers and comments are ignored when
   they are compared, so look at the structure.
4. **Mark reviewed** when there is nothing to do. **Void session** when the score mustn't count: give
   a reason (at least 20 characters) and confirm with your authenticator code. The score goes, the
   developer is told, and they can start a new session at once.
5. A **Code similarity** flag is decided under **Integrity flags**. Confirming it voids the session
   and stops new scored sessions for 180 days. It never changes the developer's reputation.

A signal isn't proof. Two good solutions to a short task can look alike, and a window can lose focus
by accident.

## Policies (Policies, screen 57)

1. **Start a draft** copies the version in effect. Edit its sections, then write **What changed**.
2. **Preview** shows it as users will read it.
3. **Publish** (authenticator code) sets the date it takes effect: at least 14 days ahead for a
   material change, when everyone is told and asked to accept again.
4. **Record the legal review** (authenticator code) notes the lawyer's review once; until then every
   page says the policy is proposed. Never present it as final.

## Disputes (Disputes)

The dashboard counts open cases by stage, overdue ones (a stage target passed, or investigation
over 7 days) and appeals waiting. Each card shows the stage, its target date and who acts next.

1. **Take this case** with the declaration that you have no tie to it. You are refused if you are
   a party, were on the team, opened the case, reported what became it, or (after an appeal sent
   it back) investigated or decided it before. A senior admin can assign a case to another admin.
2. **Ask a question** of either side (answer due in 3 working days). Notes are for admins only.
3. **Write the decision:** pick the outcome, tick the nine "I have reviewed" checks, choose the
   records and policy sections it rests on, and write the summary, findings and explanation
   (a template can fill in the text; it never picks the outcome). **Preview the effect** shows
   what the money will do; **Decide** asks for your authenticator code.
4. The money waits for the 7-day appeal window. Appeals are decided by a senior admin with no part
   in the case: **Take this appeal**, then confirm, change, reverse or send it back once.
5. **Records** lists every record of the case with its fingerprint; **Check the records** finds
   any change and raises a critical alert. A senior admin can make a lawful-request export (a
   reason of at least 50 characters and the authenticator code); its link works for one hour.
6. Closed cases lose their texts after 5 years; fingerprints and decisions stay. The disputes page
   lists the cases due in the next 30 days.

## Sanctions (Users) and reports (Reports, screen 59)

- A sanction needs its kind, limits (a restriction names what it stops), up to 90 days for a
  restriction or suspension, a reason of at least 50 characters, the policy sections and the six
  factors of policy 10.4, weighed in words. A ban and making an admin senior need a senior admin;
  all of them need the authenticator code. The last admin or last senior can't be removed.
- Reports of threats come first. Open one to see it, then hide the content, issue a sanction, open
  a misconduct case (in your own words: the reporter is never named to anyone) or record no
  action. You never handle a report you made or one about you.

### The legal boundary

These words appear on the policy, on every decision and appeal, and in their emails:

> DevSync's administrators make platform decisions under these rules. They are not courts and their decisions are not legal judgments. Nothing in this policy waives a right you have under the law of Bangladesh or stops you from seeking a remedy from a court or a competent authority.

The policy is a proposal, pending review by a qualified lawyer in Bangladesh, and payments on
DevSync are simulated for this course project.
