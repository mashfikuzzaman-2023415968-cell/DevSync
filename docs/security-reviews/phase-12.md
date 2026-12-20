# Security review — Phase 12 (disputes and the admin console)

Reviewed 2026-12-06 with `/security-review` over `608f187..phase-12` (the Phase 12 code: disputes,
the admin console, data export and account deletion, migration 0019, job and lockout alerts, the
upload path and Nginx changes, the question CSV import, test routes). Code was read end to end;
findings below 8/10 confidence are not counted as findings.

Unresolved high findings: 0

## What was checked

- **Admin area:** every route in the eleven new `api/v1/admin_*.py` files authorizes through
  `acting("admin.<area>.<verb>")` → `_require_admin` (ADMIN, TOTP-verified session, ACTIVE);
  everyone else gets 404. Step-up (`require_step_up`) on suspend, restore, create admin, dispute
  resolve, project cancel (admin), settings update, flag confirm, contest decide, reputation
  recalculate and an admin's own account deletion. An admin can't decide a dispute they are a
  party to, nor a flag or contest about themselves. The preview hash is compared in constant time.
- **Disputes read as SYSTEM:** evidence only for parties, reduced to the party view; observers get
  the observer view (D266, D292); party lists scoped to the caller; statements and withdraw check
  the caller's side; statement files must be live project files of that dispute's project; hidden
  reviews never enter a snapshot (D271).
- **Files:** `file_access()` limits `DATA_EXPORT` to its owner; dispute parties see a project
  file only while a dispute they are in references it. `application/zip` is servable only, never
  an upload type.
- **Data export / deletion:** every exported table is filtered by the caller's id and secret
  columns are dropped; the link is built with the caller's own RLS session. Deletion needs the
  password, the typed confirmation and (admins) a step-up; the last admin can't leave.
- **Database (0019):** new tables readable only by admins or SYSTEM, written only by SYSTEM;
  the skill definers check `is_admin()` and pin `search_path`; coding challenges have no DELETE
  grant.
- **Injection:** no raw SQL built from input; the CSV import uses `csv.DictReader` and
  parameter-bound definers; CSV exports are spreadsheet-safe.
- **Test routes** are mounted only with `DEVSYNC_ENV=test` (`assert_no_test_routes`).

## Below the bar (noted, not findings)

1. **Export carries the user's own integrity markers** (`services/data_export.py`): raw
   `reviews.flags` and whole `test_attempts` rows (seed, question ids, proctoring flags). Only the
   user's own data, no cross-user exposure; it does contradict D229's neutral wording to
   participants. Follow-up: switch the export to per-table column allow-lists (BACKLOG).
2. **A member who left, as the subject of a MEMBER_LEFT case,** can attach and then open a live
   project file whose id they already know. Requires a known UUID; D267 intends a party to see
   their case's files. Accepted.
