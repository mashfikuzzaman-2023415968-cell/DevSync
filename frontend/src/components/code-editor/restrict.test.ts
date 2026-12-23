/** The scored editor's rules (D331): outside text is blocked and counted, the editor's own copies
 * are not, and only big typed, pasted or dropped insertions count as large. */
import { EditorState } from "@codemirror/state";
import { EditorView } from "@codemirror/view";
import { history, undo } from "@codemirror/commands";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import "@/test/editor"; // the layout functions jsdom lacks
import { LARGE_INSERT_CHARS, restrictInput } from "./restrict";

const onBlocked = vi.fn();
const onLargeInsert = vi.fn();
const own = "x = 1\n".repeat(60);
let view: EditorView;

beforeEach(() => {
  vi.clearAllMocks();
  view = new EditorView({
    parent: document.body,
    state: EditorState.create({
      doc: own,
      extensions: [history(), restrictInput({ onBlocked, onLargeInsert })],
    }),
  });
});
afterEach(() => {
  view.destroy();
});

function fire(type: "paste" | "copy" | "cut" | "drop", text = "") {
  const event = new Event(type, { bubbles: true, cancelable: true });
  Object.assign(event, {
    clipboardData: { getData: () => text, setData: () => undefined, clearData: () => undefined },
    dataTransfer: { getData: () => text, files: [] },
  });
  view.contentDOM.dispatchEvent(event);
  return event;
}
const insert = (text: string, userEvent: string) => {
  view.dispatch({ changes: { from: 0, insert: text }, userEvent });
};

it("blocks text from outside, pasted or dropped, and counts it", () => {
  const before = view.state.doc.toString();
  expect(fire("paste", "from a website").defaultPrevented).toBe(true);
  expect(fire("drop", "dragged in").defaultPrevented).toBe(true);
  expect(onBlocked).toHaveBeenCalledTimes(2);
  expect(view.state.doc.toString()).toBe(before);
});

it("lets the editor's own text be copied, cut and pasted, however long", () => {
  view.dispatch({ selection: { anchor: 0, head: 300 } });
  const text = view.state.sliceDoc(0, 300);
  fire("copy");
  fire("paste", text.replaceAll("\n", "\r\n")); // Windows clipboards change line ends
  insert(text, "input.paste");
  expect(onBlocked).not.toHaveBeenCalled();
  expect(onLargeInsert).not.toHaveBeenCalled();
});

it("remembers the whole line when nothing is selected", () => {
  view.dispatch({ selection: { anchor: 2 } });
  fire("copy");
  fire("paste", "x = 1");
  expect(onBlocked).not.toHaveBeenCalled();
});

it.each(["input.type", "input.paste", "input.drop"])("counts a large %s", (event) => {
  insert("y".repeat(LARGE_INSERT_CHARS), event);
  expect(onLargeInsert).not.toHaveBeenCalled();
  insert("y".repeat(LARGE_INSERT_CHARS + 1), event);
  expect(onLargeInsert).toHaveBeenCalledTimes(1);
});

it("never counts undo, completions or a reset", () => {
  view.dispatch({ changes: { from: 0, to: view.state.doc.length }, userEvent: "delete" });
  undo(view);
  insert("z".repeat(500), "input.complete");
  view.dispatch({ changes: { from: 0, insert: "z".repeat(500) } });
  expect(onLargeInsert).not.toHaveBeenCalled();
});
