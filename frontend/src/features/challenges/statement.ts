/** Pure text helpers of the coding screens (D326): a statement is plain text with fenced code
 * blocks, never HTML; outputs are compared line by line for display only (the server decides). */
export interface StatementPart {
  kind: "text" | "code";
  text: string;
}

const FENCE = /^ {0,3}```/;

export function splitStatement(statement: string): StatementPart[] {
  const parts: StatementPart[] = [];
  let kind: StatementPart["kind"] = "text";
  let lines: string[] = [];
  const close = () => {
    const text = kind === "code" ? lines.join("\n") : lines.join("\n").trim();
    if (text) parts.push({ kind, text });
    lines = [];
  };
  for (const line of statement.replaceAll("\r\n", "\n").split("\n")) {
    if (FENCE.test(line)) {
      close();
      kind = kind === "text" ? "code" : "text";
    } else lines.push(line);
  }
  close(); // a fence that never closes is still shown, as code
  return parts;
}

export interface DiffLine {
  line: number;
  expected: string | null;
  actual: string | null;
  same: boolean;
}

/** As the server compares: line ends and trailing blank lines don't count. */
const linesOf = (text: string): string[] => {
  const trimmed = text
    .replaceAll("\r\n", "\n")
    .split("\n")
    .map((l) => l.replace(/[ \t]+$/, ""));
  while (trimmed.length && trimmed[trimmed.length - 1] === "") trimmed.pop();
  return trimmed;
};

export const DIFF_LINES = 200;

export function diffLines(expected: string, actual: string): DiffLine[] {
  const want = linesOf(expected);
  const got = linesOf(actual);
  return Array.from({ length: Math.min(DIFF_LINES, Math.max(want.length, got.length)) }, (_, i) => {
    const e = want[i] ?? null;
    const a = got[i] ?? null;
    return { line: i + 1, expected: e, actual: a, same: e === a };
  });
}
