# Security review — Phase 11 (reviews, reputation update, integrity, post-mortem)

- **Date:** 2026-12-01
- **Reviewer:** Claude Code (the `/security-review` method on `origin/phase-10...phase-11`), with
  Raisa Tabassum. Every new route was traced from its `authz.py` policy, through the service's
  object checks, to the SYSTEM write (D254) and the row-level security (RLS) and triggers of
  migration 0018. Findings were filtered at confidence ≥ 8 out of 10. The review read the code;
  it ran nothing.
- **Scope:**
  - **Migration `0018_reviews`:** review expectations, reviews, review contests, milestone
    ratings, reviewer trust, client reputation, integrity flags; the review window columns;
    `bids.network_hash`; `inputs_revision` on reputation history and log; the `review_guard`,
    `contest_guard`, `flag_guard` and `reject_mutation` triggers; grants and RLS policies.
  - **Services:** `reviews`, `contests`, `integrity`, `reputation_update`, `reputation_check`,
    `post_mortem`, `client_reputation`, `client_analytics`, and the hooks in `payouts`,
    `submissions` and the lifecycle job.
  - **Routes:** every one in `api/v1/reviews.py`, the changed bid route (network hash), and the
    test-only routes added to `api/v1/test_seed.py`.
  - **Core and algorithms:** `core/{authz,netutil,review_labels,review_types,errors,notification_types}.py`,
    `schemas/{reviews,post_mortem,client_analytics}.py`, `algorithms/{review_rules,integrity,communication,teamwork}.py`.
  - **Frontend:** `features/{reviews,postmortem,analytics}`, the reputation page and the bid page's
    client rating.
- **Tester's human check (spec §14.22):** _pending_ (Taeen). As a project member:
  - before the reveal, `GET /projects/{id}/reviews` as each participant and as an admin: only
    the caller's own reviews;
  - review a teammate twice (409), a non-member (422/404), the client as the client (422);
  - after the reveal, a revenge review (409);
  - contest a review about someone else (404), a hidden one, and one past its deadline (409);
  - open another project's post-mortem as a non-participant (404), and as a member look for a
    teammate's payment (none);
  - in `psql` as `devsync_app`, `UPDATE reviews SET overall = 1` and `DELETE FROM reviews`
    (denied).

Unresolved high findings: 0

## Result of the review

No vulnerabilities at confidence ≥ 8 were found.

| Area | Conclusion |
|---|---|
| Blind reviews | Before the reveal the list returns only the caller's own reviews; after it, only VISIBLE ones. No route returns a hidden review written by someone else, admins included. Non-participants and members who left get 404. A review needs the exact expected (project, reviewer, reviewee) pair; the reviewer and kind come from the server; per-kind strict bodies refuse extra fields. |
| Database guards | Only the system role writes reviews, contests, flags and trust. `review_guard` keeps content immutable, lets only system change state and never lets VISIBLE go back to HIDDEN; deletes and truncates are refused. Flags and reviewer trust are readable by admins only. |
| Contests | Anyone but the reviewee gets 404 before any state is read; the review must be VISIBLE, still counting and inside its deadline; evidence must belong to the same project. Decisions have no route yet (Phase 12). |
| Post-mortem and money | Participants and admins only, and only once COMPLETED. A member's copy holds only their own payments; budget, escrow and fees go to the client or an admin. Reputation lines are plain sentences without money or sealed prices. |
| Client reputation, analytics, history | Safe fields only; analytics is limited to the caller's own projects and needs the client role; contribution history shows only the caller's figures. |
| Integrity | Participants see only the neutral "counted at reduced weight while it is being checked", never a rule's name. The bid network hash is a keyed hash of the /24 or /48 prefix (key derived from `SECRET_KEY`, D252), never the address, and never in a response. |
| Test-only routes | `/__test__/projects/{id}/reputation-update`, `/__test__/integrity/scan` and `/__test__/projects/{id}/review-window` are mounted only when `DEVSYNC_ENV` is `test`. |
| Frontend | No `dangerouslySetInnerHTML`; user text renders as text. |

## Note for Phase 12 (not a vulnerability today)

The RLS SELECT policy on `reviews` (`0018_reviews.py`, around line 155) includes `OR is_admin()`,
so an admin's own session can read HIDDEN reviews, which §14.15 allows. No Phase 11 route reads
reviews through that session. Phase 12's admin routes must keep filtering on visibility in the
service, or the policy should stop admins reading hidden rows.
