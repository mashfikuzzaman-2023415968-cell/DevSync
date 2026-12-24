/** Policy blocks as text for the editor: a list has one item per line, a table one row per line
 * with cells split by "|" and the headings first. */
import type { PolicyBlock, PolicySection } from "@/features/policies/api";

export const BLOCK_LABELS: Record<PolicyBlock["type"], string> = {
  p: "Paragraph",
  note: "Note",
  ul: "Bulleted list",
  ol: "Numbered list",
  table: "Table",
};

export function blockText(block: PolicyBlock): string {
  if (block.type === "p" || block.type === "note") return block.text;
  if (block.type === "table")
    return [block.head, ...block.rows].map((row) => row.join(" | ")).join("\n");
  return (block as Extract<PolicyBlock, { items: string[] }>).items.join("\n");
}

const lines = (text: string) =>
  text
    .split("\n")
    .map((l) => l.trim())
    .filter(Boolean);

export function toBlock(type: PolicyBlock["type"], text: string): PolicyBlock {
  if (type === "p" || type === "note") return { type, text: text.replace(/\s*\n\s*/g, " ").trim() };
  if (type === "table") {
    const [head = [], ...rows] = lines(text).map((l) => l.split("|").map((c) => c.trim()));
    return { type, head, rows };
  }
  return { type, items: lines(text) };
}

export interface DraftBlock {
  type: PolicyBlock["type"];
  text: string;
}
export interface DraftSection {
  id: string;
  heading: string;
  blocks: DraftBlock[];
}

export const toDraft = (sections: PolicySection[]): DraftSection[] =>
  sections.map((s) => ({
    id: s.id,
    heading: s.heading,
    blocks: s.blocks.map((b) => ({ type: b.type, text: blockText(b) })),
  }));

export const fromDraft = (sections: DraftSection[]): PolicySection[] =>
  sections.map((s) => ({
    id: s.id.trim(),
    heading: s.heading.trim(),
    blocks: s.blocks.filter((b) => b.text.trim()).map((b) => toBlock(b.type, b.text)),
  }));

/** "5", "5.3", "5.3.1" or a word such as "final". */
function isSectionId(id: string): boolean {
  if (/^[a-z]{1,20}$/.test(id)) return true;
  const parts = id.split(".");
  return parts.length <= 3 && parts.every((p) => /^\d{1,3}$/.test(p));
}

/** What is wrong with a section, in words, or null. The server checks the same again. */
export function sectionProblem(section: DraftSection, all: DraftSection[]): string | null {
  const id = section.id.trim();
  if (!isSectionId(id)) return "Use a number such as 5 or 5.3.";
  if (all.filter((s) => s.id.trim() === id).length > 1)
    return `Two sections have the number ${id}.`;
  if (!section.heading.trim()) return "Give the section a heading.";
  for (const b of section.blocks) {
    if (b.text.length > 4000 && (b.type === "p" || b.type === "note"))
      return "A paragraph has at most 4,000 characters.";
    if (b.type !== "table" || !b.text.trim()) continue;
    const table = toBlock("table", b.text);
    if (table.type !== "table") continue;
    if (!table.rows.length) return "A table needs headings and at least one row.";
    if (table.rows.some((r) => r.length !== table.head.length))
      return "Every row of a table needs as many cells as its headings.";
  }
  return null;
}
