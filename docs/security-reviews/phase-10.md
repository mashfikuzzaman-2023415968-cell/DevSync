# Security review — Phase 10 (deliverables, escrow and payments)

- **Date:** 2026-11-30
- **Reviewer:** Claude Code (the `/security-review` method on `main...phase-10`), with Sara Binte
  Shafayet. Every money route was traced from its `authz.py` policy, through the service's
  object checks (the project's client, the lead, the split's members), to the SYSTEM write and
  the `post_transaction` definer, and then to the row-level security (RLS) of migration 0017.
  Findings were filtered at confidence ≥ 8 out of 10.
- **Scope:**
  - **Migration `0017_money`:**
    - the ledger tables (accounts, transactions, entries, balances), escrows, submissions,
      splits, payouts, disputes, platform alerts and verify runs;
    - the `post_transaction` definer and its per-kind rules;
    - the `is_account_reader` and `ledger_txn_visible` helpers;
    - the append-only, Σ = 0, escrow, submission, split and project guards;
    - the grants (SELECT only on the ledger) and the RLS policies.
  - **Services:** `ledger`, `wallet`, `escrow`, `payments`, `payouts`, `submissions`, `splits`,
    `disputes`, `earnings`, `money_notify`, `ledger_verify`, `alerts`, `monitoring` (money
    inputs), and the start in `team`.
  - **Routes:** every one in `api/v1/{wallet,escrow,submissions,splits,disputes,earnings}.py`,
    and the changed `POST /projects/{id}/start`.
  - **Core:** `core/{authz,idempotency,csv_safe,money,money_labels,notification_types}.py`, and
    `schemas/money.py`.
  - **Frontend:** `features/payments`, the Milestones and Payments tabs, the Start dialog and the
    money components.
- **Tester's human check (spec §14.22):** _pending_ (Sara). As a member of one project:
  - approve or fund a milestone through the API (403), and another project's (404);
  - as one client, fund or approve another client's milestone by id (404);
  - replay an approval's Idempotency-Key with another rating (409), then use a fresh key after
    it succeeded (409 `INVALID_STATE`);
  - post `{"amount_paisa": 99.5}`, `"10000"`, `9999` and `100000001` to the deposit (422);
  - as a member, look for a teammate's reward in `/payments`, `/me/earnings` and
    notifications (none);
  - name a project `=HYPERLINK("http://x")`, get paid on it, and open the CSV in a spreadsheet
    (shown as text);
  - in `psql` as `devsync_app`, `UPDATE account_balances …` and `INSERT INTO ledger_entries …`
    (denied).

Unresolved high findings: 0

## Result of the review

No high- or medium-confidence vulnerabilities were found. The §14.13 row 10 controls hold.

| Area | Conclusion |
|---|---|
| Who moves money | Every write but the deposit runs as SYSTEM after the service checked the caller: funding and the start need the project's client (404 otherwise); submit needs an ACTIVE lead of that project; approve and request changes resolve the project from the submission and need its client; propose needs the lead; agree and object need an ACTIVE member listed in the split, and an open split; disputes need the client (quality) or a split member (split). Reads go through `workspace.load()` (404 for non-participants). |
| The ledger | Written only through `post_transaction` (SECURITY DEFINER, pinned `search_path`; EXECUTE revoked from PUBLIC). The runtime roles have SELECT only on the four ledger tables. Each kind has fixed accounts and signs; entries must balance (also a deferred trigger); balances can't go negative except EXTERNAL; append-only triggers apply even to the migrator. Accounts are named by owner and resolved by the definer, never by a caller-supplied id. |
| Idempotency | Keys are stored per user and fingerprinted with method, path (so the target id) and body; reserved and completed in the money transaction, so a refusal leaves nothing behind. A replay returns the stored response; another body is 409; a fresh key after success is `INVALID_STATE`. |
| Privacy (D130, D181, D220) | Members get `PayoutForMember`: a teammate's paid amount, reward, adjustment and policy (V, c) are null; the bonus pool shows only its funded amount; the wallet and budget are client-only; each member's notification and email carry only their own amount; earnings, the CSV and wallet lines read only the caller's rows under RLS. A scanning test checks nine member responses. |
| Input and injection | Request bodies are strict (unknown fields, floats and strings for integers are 422); amounts, ratings, shares and text lengths are bounded and repeated in CHECK constraints and triggers. SQL uses bound parameters; the fixed reconciliation SQL takes no input. Email values are HTML-escaped; the CSV makes formula-like text inert and sends `nosniff` and `no-store`; cursors are JSON with type checks. No `dangerouslySetInnerHTML` in the frontend. |
| Concurrency | Locks in one order (project, milestones, escrows, submission, split, balances by account id); double approvals, fundings and deposits at the cap are tested. A lock cycle between two multi-posting transactions is refused as "try again" with nothing written (D221). |
| Test-only routes | `/__test__/ledger/verify` and `as_of` on `/__test__/lifecycle/expire` are mounted only when `DEVSYNC_ENV` is `TEST`. |

## Observations below the bar, fixed in this phase

- **The definer's web branch accepted ESCROW_FUND and BONUS_FUND** for the project's own client,
  without the escrow-state checks the services make. No route reached it (fundings are SYSTEM
  writes), but it went beyond D202's "the web branch posts DEPOSIT only". It now refuses every
  kind but DEPOSIT from a web session, and `test_the_web_session_posts_only_its_own_deposits_and_fundings`
  covers the project's own client too.
- **The CSV guard looked only at the first character.** Some spreadsheets read a formula after
  leading spaces, so `safe_cell` now looks past spaces and no-break spaces (unit cases added).
  The text comes from titles that only that project's client can set, so the risk was small.
