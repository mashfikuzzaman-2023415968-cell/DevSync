/** Two panes with a separator to drag or move with the arrow keys; stacked below 1024 px. The
 * position is remembered on this device (D326). */
import { useRef, useState, type ReactNode } from "react";
import { readPref, writePref } from "@/lib/storage";

const KEY = "devsync:code-split";
const MIN = 25;
const MAX = 65;
const START = 40;
const clamp = (n: number) => Math.min(MAX, Math.max(MIN, Math.round(n)));

export function SplitPane({ left, right }: { left: ReactNode; right: ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [share, setShare] = useState(() => {
    const saved = Number(readPref(KEY));
    return saved ? clamp(saved) : START;
  });
  const move = (to: number) => {
    const next = clamp(to);
    setShare(next);
    writePref(KEY, String(next));
  };
  return (
    <div
      ref={box}
      className="isolate flex min-h-0 flex-1 flex-col gap-4 lg:grid lg:gap-0"
      style={{ gridTemplateColumns: `${String(share)}fr 20px ${String(100 - share)}fr` }}
    >
      <div className="flex min-h-0 min-w-0 flex-col">{left}</div>
      {/* A focusable separator is a widget (ARIA window splitter); the rule doesn't know it. */}
      {/* eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions */}
      <div
        role="separator"
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex
        tabIndex={0}
        aria-label="Resize the task and the editor"
        aria-orientation="vertical"
        aria-valuenow={share}
        aria-valuemin={MIN}
        aria-valuemax={MAX}
        className="group hidden touch-none cursor-col-resize items-center justify-center rounded-md lg:flex"
        onKeyDown={(e) => {
          const to = {
            ArrowLeft: share - 2,
            ArrowRight: share + 2,
            Home: MIN,
            End: MAX,
          }[e.key];
          if (to === undefined) return;
          e.preventDefault();
          move(to);
        }}
        onPointerDown={(e) => {
          e.currentTarget.setPointerCapture(e.pointerId);
        }}
        onPointerMove={(e) => {
          const area = box.current?.getBoundingClientRect();
          if (!area?.width || !e.currentTarget.hasPointerCapture(e.pointerId)) return;
          move(((e.clientX - area.left) / area.width) * 100);
        }}
      >
        <span
          aria-hidden="true"
          className="h-12 w-1 rounded-full bg-border transition-colors duration-fast group-hover:bg-primary group-focus-visible:bg-primary"
        />
      </div>
      <div className="flex min-h-0 min-w-0 flex-col">{right}</div>
    </div>
  );
}
