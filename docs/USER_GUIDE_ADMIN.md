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
