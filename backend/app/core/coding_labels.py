"""The words for coding attempts and GitHub syncs, one vocabulary (D328, like D199 and D241).

The frontend's copy is `features/challenges/labels.ts`; its `labels.test.ts` fails
when the two differ. `{n}` and `{m}` are filled in by whoever shows the label.
"""

from __future__ import annotations

from app.core.coding_types import CodingStatus, GithubSyncStatus, Verdict

STATUS_LABELS: dict[CodingStatus, str] = {
    CodingStatus.IN_PROGRESS: "In progress",
    CodingStatus.QUEUED: "Waiting to run",
    CodingStatus.RUNNING: "Running your code",
    CodingStatus.PASSED: "All tests passed",
    CodingStatus.FAILED: "{n} of {m} tests passed",
    CodingStatus.COMPILE_ERROR: "Your code didn't compile",
    CodingStatus.ERROR: "We couldn't run your code. This attempt doesn't count; try again.",
}
VERDICT_LABELS: dict[Verdict, str] = {
    Verdict.PASSED: "Passed",
    Verdict.WRONG_ANSWER: "Wrong output",
    Verdict.TIME_LIMIT: "Too slow (over 2 s)",
    Verdict.MEMORY_LIMIT: "Used too much memory",
    Verdict.RUNTIME_ERROR: "Crashed while running",
}
SESSION_MESSAGES = {
    "FIRST_LEAVE": "You left the assessment. This is warning 1 of 2. A third leave ends the "
                   "session.",
    "SECOND_LEAVE": "Warning 2 of 2. If you leave again, your session ends and your last saved "
                    "code is submitted.",
    "ENDED_BY_LEAVES": "Your session ended because you left it three times. Your last saved code "
                       "was submitted for scoring.",
    "PASTE_BLOCKED": "Paste from outside the editor is turned off in scored sessions.",
    "EXPIRED": "Time's up. Your last saved code was submitted.",
    "OTHER_WINDOW": "This session continued in another window.",
}  # fmt: skip
SYNC_LABELS: dict[GithubSyncStatus, str] = {
    GithubSyncStatus.NEVER: "Not synced yet",
    GithubSyncStatus.RUNNING: "Syncing…",
    GithubSyncStatus.OK: "Synced {relative time}",
    GithubSyncStatus.PARTIAL: "Synced the most recent activity only",
    GithubSyncStatus.RATE_LIMITED: "GitHub's limit was reached. Next try {time}.",
    GithubSyncStatus.UNAVAILABLE: "GitHub isn't answering. We'll try again soon.",
    GithubSyncStatus.NOT_FOUND: "The repository wasn't found or isn't public",
    GithubSyncStatus.FAILED: "The last sync failed",
}
NO_POOL = "No scored coding assessment for this skill yet."
RUN_GOING = "Your last run is still going."
JUDGE_BUSY = "The code runner is busy. Try again in a minute."
