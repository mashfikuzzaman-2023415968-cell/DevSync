/** One vocabulary for coding challenges (D328), mirroring `app/core/coding_labels.py`; a backend
 * test compares the two. */
export type Verdict = "PASSED" | "WRONG_ANSWER" | "TIME_LIMIT" | "MEMORY_LIMIT" | "RUNTIME_ERROR";

export const VERDICT: Record<Verdict, string> = {
  PASSED: "Passed",
  WRONG_ANSWER: "Wrong output",
  TIME_LIMIT: "Too slow (over 2 s)",
  MEMORY_LIMIT: "Used too much memory",
  RUNTIME_ERROR: "Crashed while running",
};

/** The languages the code runner has (D343): old versions, so they are named in full. */
export const LANGUAGE: Record<number, string> = {
  71: "Python 3.8",
  63: "Node.js 12",
  54: "C++ (GCC 9)",
};
export const languageName = (id: number) => LANGUAGE[id] ?? "Unknown language";

export const PURPOSE = {
  PRACTICE: "Practice",
  ASSESSMENT: "Scored",
} as const;

/** "2 s, 128 MB per test" */
export function limitsText(timeMs: number, memoryKb: number): string {
  return `${String(timeMs / 1000)} s, ${String(Math.round(memoryKb / 1024))} MB per test`;
}

export type CodingStatus =
  "IN_PROGRESS" | "QUEUED" | "RUNNING" | "PASSED" | "FAILED" | "COMPILE_ERROR" | "ERROR";

/** `{n}` and `{m}` are filled in by `statusText`. */
const STATUS: Record<CodingStatus, string> = {
  IN_PROGRESS: "In progress",
  QUEUED: "Waiting to run",
  RUNNING: "Running your code",
  PASSED: "All tests passed",
  FAILED: "{n} of {m} tests passed",
  COMPILE_ERROR: "Your code didn’t compile",
  ERROR: "We couldn’t run your code. This attempt doesn’t count; try again.",
};
export const statusText = (status: CodingStatus, passed: number | null, total: number | null) =>
  STATUS[status].replace("{n}", String(passed ?? 0)).replace("{m}", String(total ?? 0));

export const SESSION = {
  FIRST_LEAVE: "You left the assessment. This is warning 1 of 2. A third leave ends the session.",
  SECOND_LEAVE:
    "Warning 2 of 2. If you leave again, your session ends and your last saved code is submitted.",
  ENDED_BY_LEAVES:
    "Your session ended because you left it three times. Your last saved code was submitted for scoring.",
  PASTE_BLOCKED: "Paste from outside the editor is turned off in scored sessions.",
  EXPIRED: "Time’s up. Your last saved code was submitted.",
  OTHER_WINDOW: "This session continued in another window.",
} as const;
export const NO_POOL = "No scored coding assessment for this skill yet.";
export const RUN_GOING = "Your last run is still going.";
export const JUDGE_BUSY = "The code runner is busy. Try again in a minute.";
