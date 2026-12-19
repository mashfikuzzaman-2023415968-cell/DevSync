/** A scored session's rules for the editor (D331). Only text copied inside this editor can be
 * pasted; nothing can be dropped in; an insertion of more than 200 characters at once that isn't
 * such a copy is counted. Undo, redo, reset, indentation and completions carry other user events,
 * so they never count. This runs in the browser and only feeds a human review. */
import { type EditorState, type Extension } from "@codemirror/state";
import { EditorView } from "@codemirror/view";

export const LARGE_INSERT_CHARS = 200;
const COUNTED = ["input.type", "input.paste", "input.drop"];
const COPIES_KEPT = 50;
const normal = (text: string) => text.replaceAll("\r\n", "\n");

/** What CodeMirror puts on the clipboard: the selections, or whole lines when nothing is selected. */
function copied(state: EditorState): string {
  const chosen = state.selection.ranges.filter((r) => !r.empty);
  return (
    chosen.length
      ? chosen.map((r) => state.sliceDoc(r.from, r.to))
      : state.selection.ranges.map((r) => state.doc.lineAt(r.head).text)
  ).join("\n");
}

export interface RestrictionEvents {
  /** A paste or a drop from outside was blocked. */
  onBlocked: () => void;
  onLargeInsert: () => void;
}

export function restrictInput({ onBlocked, onLargeInsert }: RestrictionEvents): Extension {
  const copies: string[] = [];
  const remember = (_event: Event, view: EditorView) => {
    copies.push(copied(view.state));
    if (copies.length > COPIES_KEPT) copies.shift();
    return false; // CodeMirror still does the copying
  };
  return [
    EditorView.domEventHandlers({
      copy: remember,
      cut: remember,
      paste: (event) => {
        const text = normal(event.clipboardData?.getData("text/plain") ?? "");
        if (copies.includes(text)) return false;
        event.preventDefault();
        onBlocked();
        return true;
      },
      drop: (event) => {
        event.preventDefault();
        onBlocked();
        return true;
      },
    }),
    EditorView.updateListener.of((update) => {
      for (const tr of update.transactions) {
        if (!tr.docChanged || !COUNTED.some((e) => tr.isUserEvent(e))) continue;
        tr.changes.iterChanges((_fromA, _toA, _fromB, _toB, inserted) => {
          if (inserted.length > LARGE_INSERT_CHARS && !copies.includes(inserted.toString()))
            onLargeInsert();
        });
      }
    }),
  ];
}
