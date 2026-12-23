/** The words for a repository's sync (D328), mirroring `app/core/coding_labels.py`
 * (`SYNC_LABELS`); `github.test.tsx` fails when the two differ. */
import type { GithubEvidence } from "@/api/types";
import { formatDateTime, formatRelative } from "@/lib/format";

export type SyncStatus = GithubEvidence["sync"]["status"];

/** `{relative time}` and `{time}` are filled in by `syncText`. */
export const SYNC: Record<SyncStatus, string> = {
  NEVER: "Not synced yet",
  RUNNING: "Syncing…",
  OK: "Synced {relative time}",
  PARTIAL: "Synced the most recent activity only",
  RATE_LIMITED: "GitHub’s limit was reached. Next try {time}.",
  UNAVAILABLE: "GitHub isn’t answering. We’ll try again soon.",
  NOT_FOUND: "The repository wasn’t found or isn’t public",
  FAILED: "The last sync failed",
};

export const SYNC_TONE: Record<SyncStatus, "neutral" | "info" | "success" | "warning" | "danger"> =
  {
    NEVER: "neutral",
    RUNNING: "info",
    OK: "success",
    PARTIAL: "success",
    RATE_LIMITED: "warning",
    UNAVAILABLE: "warning",
    NOT_FOUND: "danger",
    FAILED: "danger",
  };

export function syncText(sync: GithubEvidence["sync"]): string {
  return SYNC[sync.status]
    .replace("{relative time}", sync.last_synced_at ? formatRelative(sync.last_synced_at) : "")
    .replace("{time}", sync.next_try_at ? formatDateTime(sync.next_try_at) : "later");
}

/** §13.5 screen 38, word for word. */
export const EVIDENCE_NOTE =
  "Evidence only; not used directly in reputation except communication and teamwork signals described in the Reputation page.";

export const BAD_REPO_URL = "Enter a GitHub repository address like https://github.com/owner/repo";
