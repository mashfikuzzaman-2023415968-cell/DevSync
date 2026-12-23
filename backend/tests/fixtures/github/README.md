# Recorded GitHub answers

Read by `app/integrations/github_fixtures.py` (the format is described there) when
`GITHUB_FIXTURES_DIR` is set, which only the test stack does. No test ever calls GitHub (D315).
They are written in GitHub's shape, with made-up people; every `SECRET-…` text is something DevSync
must never store.

| Repository `devsync-fixtures/…` | Ends as |
|---|---|
| `inventory-board` | `OK`: two pages of pull requests, reviews, commits, one commit without an account |
| `limited` | `RATE_LIMITED` (403 with nothing remaining) |
| `private`, or any name without a file | `NOT_FOUND` |
| `broken` | `FAILED` (not a list) |
| `down`, `slow` | `UNAVAILABLE` (500, timeout) |

Times in a file with `recorded_at` are shifted to now. Keep them within seconds of it: a project
counts work from 00:00 of its first day (Asia/Dhaka), so events "ten minutes ago" belong to the day
before when the tests run just after midnight.
