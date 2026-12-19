/** The CodeMirror instance (D326): line numbers, matching and closing brackets, indentation, and
 * keyword completion. Loaded lazily by `CodeEditor`. CodeMirror owns the text; React only hears
 * about changes, so typing never waits for a render. */
import {
  autocompletion,
  closeBrackets,
  closeBracketsKeymap,
  completeFromList,
  completionKeymap,
} from "@codemirror/autocomplete";
import { defaultKeymap, history, historyKeymap, indentWithTab } from "@codemirror/commands";
import {
  bracketMatching,
  indentOnInput,
  indentUnit,
  syntaxHighlighting,
} from "@codemirror/language";
import { Compartment, EditorState, type Extension } from "@codemirror/state";
import {
  drawSelection,
  EditorView,
  highlightActiveLine,
  highlightActiveLineGutter,
  keymap,
  lineNumbers,
} from "@codemirror/view";
import { useEffect, useImperativeHandle, useRef, type Ref } from "react";
import { readNonce } from "@/lib/nonce";
import { keywordsOf, loadLanguage } from "./languages";
import { editorTheme, highlight } from "./theme";

export interface EditorHandle {
  /** Replace everything (Reset to starter code). Undo brings the old text back. */
  replace: (text: string) => void;
  focus: () => void;
}

export interface EditorProps {
  initial: string;
  languageId: number;
  label: string;
  onChange: (text: string) => void;
  /** More behaviour, fixed when the editor opens (a scored session's rules). */
  extensions?: Extension[];
  handle?: Ref<EditorHandle>;
}

export default function EditorCore({
  initial,
  languageId,
  label,
  onChange,
  extensions,
  handle,
}: EditorProps) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const changed = useRef(onChange);
  changed.current = onChange;
  const start = useRef({ initial, label, extensions });

  useEffect(() => {
    if (!host.current) return undefined;
    const language = new Compartment();
    const nonce = readNonce();
    const editor = new EditorView({
      parent: host.current,
      state: EditorState.create({
        doc: start.current.initial,
        extensions: [
          ...(nonce ? [EditorView.cspNonce.of(nonce)] : []),
          lineNumbers(),
          highlightActiveLineGutter(),
          highlightActiveLine(),
          history(),
          drawSelection(),
          indentUnit.of("    "),
          indentOnInput(),
          bracketMatching(),
          closeBrackets(),
          autocompletion({ override: [completeFromList(keywordsOf(languageId))], icons: false }),
          syntaxHighlighting(highlight),
          editorTheme,
          keymap.of([
            ...closeBracketsKeymap,
            ...defaultKeymap,
            ...historyKeymap,
            ...completionKeymap,
            indentWithTab,
          ]),
          EditorView.contentAttributes.of({ "aria-label": start.current.label }),
          EditorView.updateListener.of((u) => {
            if (u.docChanged) changed.current(u.state.doc.toString());
          }),
          language.of([]),
          start.current.extensions ?? [],
        ],
      }),
    });
    view.current = editor;
    let live = true;
    void loadLanguage(languageId).then((support) => {
      if (live && support) editor.dispatch({ effects: language.reconfigure(support) });
    });
    return () => {
      live = false;
      editor.destroy();
      view.current = null;
    };
  }, [languageId]);

  useImperativeHandle(handle, () => ({
    replace: (text) => {
      const editor = view.current;
      editor?.dispatch({
        changes: { from: 0, to: editor.state.doc.length, insert: text },
        userEvent: "reset",
      });
    },
    focus: () => view.current?.focus(),
  }));

  return <div ref={host} className="h-full min-h-0 text-body lg:text-body-sm" />;
}
