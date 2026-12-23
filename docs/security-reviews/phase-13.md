# Security review — Phase 13 (GitHub evidence, coding challenges, email hardening)

Reviewed 2026-12-19 with `/security-review` over `eb521d2..phase-13` (the Phase 13 code). Routes,
services, jobs, clients, migration 0020, the Judge0 configuration and the Compose changes were read
from start to end by the same assistant that wrote them; no second reviewer has read them yet.
Findings below 8/10 confidence are not counted as findings.

Unresolved high findings: 0

## What was checked

- **Running code:** only `jobs/coding_jobs.py` reaches Judge0, never a request. The client sends
  fixed limits, no network and no expected output, follows no redirect, and checks the shape, the
  size and every number of the answer. Judge0 publishes no port and shares only the internal
  `sandbox` network with `worker`; only `worker` holds its token (and `tests`, for the sandbox tests).
- **Hidden tests:** three definers return samples only, and a scored problem only to the owner of the
  open session. The tables are readable by admins and SYSTEM. Of a hidden test only the verdict, time
  and memory are stored, and the developer gets the number passed. No audit entry or log has them.
- **Scored sessions:** every write finds the attempt through the caller's own context (404 otherwise),
  locks the row and compares the window token in constant time; the server owns the clock, the
  problem and the one submission. Starts are serialised by one lock shared with the other tests.
- **Admin:** all new routes go through `acting("admin.…")` (404 for everyone else). Voiding needs a
  step-up; the void function checks `is_admin()` or SYSTEM itself and pins `search_path`.
- **GitHub (SSRF):** the address is taken apart and matched against an allow-list, never fetched. The
  transport refuses any host, scheme or port but `api.github.com`; redirects and `Link` addresses are
  never followed. Answers are parsed into types; no text or code is kept. The token is only sent there.
- **Authorization on links:** client and team lead may link; participants and admins may read and sync.
- **Webhooks:** raw body, size limit, constant-time signature before anything is read, repeat
  protection; refuses everything without a secret; no route uses it.
- **Email:** line breaks in subjects and addresses are refused; permanent failures aren't retried.
- **Export:** columns come from an allow-list; a new column fails a test.
- **Injection:** SQL is parameter-bound; no `dangerouslySetInnerHTML`; statements, code and output are
  text nodes. The fake judge, the recorded GitHub answers and the test routes can't start in production.

## Below the bar (noted, not findings)

1. **GitHub usernames aren't proven.** A member can enter an outsider's or a teammate's login and so
   change the suggested split, which is what a release pays when the team agreed none. It needs a
   dishonest member, is visible to the whole team and can be disputed, and it follows from D320 and
   D321. Taeen decides (D364).
2. **Judge0's workers are privileged** because `isolate` needs it. Accepted for the demo (§14.12);
   production should give them their own machine (docs/SECURITY.md).

## Not proven here

The containment of hostile programs was not tested on this laptop: Judge0 1.13.1 can't run on cgroup
v2. `scripts/judge0_isolation_check.py` and `tests/sandbox/` must pass on the gate laptop, and
`make gate PHASE=13` fails without them.
