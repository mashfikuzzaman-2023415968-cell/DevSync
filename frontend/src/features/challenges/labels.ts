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
