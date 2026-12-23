/** Drive CodeMirror in jsdom, which has no layout: find the editor and type through its state. */
import { EditorView } from "@codemirror/view";
import { act } from "@testing-library/react";

const empty = () => [] as unknown as DOMRectList;
Range.prototype.getClientRects = empty;
Range.prototype.getBoundingClientRect = () => new DOMRect();

export function editorOf(node: HTMLElement): EditorView {
  const view = EditorView.findFromDOM(node);
  if (!view) throw new Error("no editor here");
  return view;
}

/** Replace the text, as typing would (one `input.type` change). */
export function typeCode(node: HTMLElement, text: string): void {
  const view = editorOf(node);
  act(() => {
    view.dispatch({
      changes: { from: 0, to: view.state.doc.length, insert: text },
      userEvent: "input.type",
    });
  });
}
