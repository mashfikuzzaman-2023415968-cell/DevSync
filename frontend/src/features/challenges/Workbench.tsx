/** The coding screen both kinds of challenge share (§13.5 screen 14; D326): the task on the left,
 * the editor and its console on the right; stacked with a sticky Run bar below 1024 px. */
import type { Extension } from "@codemirror/state";
import { Play, RotateCcw } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { CodeEditor } from "@/components/code-editor/CodeEditor";
import type { EditorHandle } from "@/components/code-editor/EditorCore";
import { Button } from "@/components/ui/Button";
import { Card } from "@/components/ui/Display";
import { ConfirmDialog } from "@/components/ui/Overlay";
import { toast } from "@/components/ui/toast-store";
import { useCodeRun, type StartRun } from "./api";
import { Console, type ConsoleTab } from "./Console";
import { SplitPane } from "./SplitPane";
import { TaskPane, type CodingTask } from "./TaskPane";

const SOURCE_MAX_BYTES = 64 * 1024;
const INPUT_MAX_BYTES = 16 * 1024;
const bytes = (text: string) => new TextEncoder().encode(text).length;

export function Workbench({
  task,
  initial,
  onSource,
  start,
  extensions,
  onStatementCopy,
}: {
  task: CodingTask;
  /** The code to open with (a resumed session's last save); the starter code by default. */
  initial?: string;
  onSource?: (source: string) => void;
  start: StartRun;
  extensions?: Extension[];
  onStatementCopy?: () => void;
}) {
  const source = useRef(initial ?? task.starter);
  const editor = useRef<EditorHandle>(null);
  const [tab, setTab] = useState<ConsoleTab>("results");
  const [input, setInput] = useState("");
  const [useInput, setUseInput] = useState(false);
  const { running, result, error, run } = useCodeRun(start);

  // Before paint, so the result never flashes on the tab being left.
  useLayoutEffect(() => {
    if (result) setTab(result.custom_input || result.compile_output ? "output" : "results");
  }, [result]);

  const go = () => {
    const problem = !source.current.trim()
      ? "Write some code first."
      : bytes(source.current) > SOURCE_MAX_BYTES
        ? "Code can be at most 64 KB."
        : useInput && bytes(input) > INPUT_MAX_BYTES
          ? "Your input can be at most 16 KB."
          : null;
    if (problem) {
      toast({ tone: "danger", title: "Not run", description: problem });
      return;
    }
    if (tab === "input") setTab("output");
    void run({ source: source.current, stdin: useInput ? input : null });
  };

  return (
    <SplitPane
      left={<TaskPane task={task} {...(onStatementCopy ? { onCopy: onStatementCopy } : {})} />}
      right={
        <Card className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3 lg:py-1">
            <p className="text-caption text-text-muted">
              Tab indents. Press Escape, then Tab, to leave the editor.
            </p>
            <ConfirmDialog
              trigger={
                <Button
                  variant="ghost"
                  size="sm"
                  className="min-h-11 shrink-0"
                  icon={<RotateCcw aria-hidden="true" />}
                >
                  Reset to starter code
                </Button>
              }
              title="Reset to the starter code?"
              description="Your code in the editor is replaced. You can still undo it afterwards."
              confirmLabel="Reset code"
              onConfirm={() => {
                editor.current?.replace(task.starter);
              }}
            />
          </div>
          <div className="h-[50dvh] min-h-64 lg:h-auto lg:min-h-48 lg:flex-[3]">
            <CodeEditor
              handle={editor}
              initial={source.current}
              languageId={task.languageId}
              label="Your code"
              onChange={(text) => {
                source.current = text;
                onSource?.(text);
              }}
              {...(extensions ? { extensions } : {})}
            />
          </div>
          <div className="flex min-h-0 flex-col border-t border-border px-4 pb-4 lg:min-h-56 lg:flex-[2]">
            <Console
              tab={tab}
              onTab={setTab}
              run={result}
              running={running}
              error={error}
              samples={task.samples}
              input={input}
              onInput={setInput}
              useInput={useInput}
              onUseInput={setUseInput}
              action={
                <div className="sticky bottom-[calc(env(safe-area-inset-bottom)+4rem)] z-10 mt-4 border-t border-border bg-surface pt-3 md:bottom-0 lg:absolute lg:right-4 lg:top-1 lg:mt-0 lg:border-0 lg:bg-transparent lg:p-0">
                  <Button
                    variant="outline"
                    className="w-full lg:min-h-9 lg:w-auto"
                    loading={running}
                    onClick={go}
                    icon={<Play aria-hidden="true" />}
                  >
                    {useInput ? "Run on my input" : "Run"}
                  </Button>
                </div>
              }
            />
          </div>
        </Card>
      }
    />
  );
}
