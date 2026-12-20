/**
 * The R3 ring view (D272): the accounts of a rating circle on a circle, an arrow for each high
 * rating one gave another. A table lists the same arrows for screen readers and for anyone who
 * prefers it (the SVG is `aria-hidden`; the table is the accessible version, §13.6).
 */
import { useState } from "react";
import { Button } from "@/components/ui/Button";

export interface RingNode {
  id: string;
  name: string;
}

const SIZE = 280;
const R = 104;
const NODE = 16;

export function RingView({ nodes, edges }: { nodes: RingNode[]; edges: [string, string][] }) {
  const [table, setTable] = useState(false);
  const name = (id: string) => nodes.find((n) => n.id === id)?.name ?? "Unknown account";
  const at = new Map(
    nodes.map((n, i) => {
      const a = (2 * Math.PI * i) / nodes.length - Math.PI / 2;
      return [n.id, { x: SIZE / 2 + R * Math.cos(a), y: SIZE / 2 + R * Math.sin(a) }];
    }),
  );
  const rows = edges.map(([from, to]) => ({ from: name(from), to: name(to) }));
  return (
    <div className="flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <p className="text-body-sm text-text-muted">
          {nodes.length} accounts, {edges.length} high ratings between them.
        </p>
        <Button
          variant="ghost"
          size="sm"
          className="min-h-11 lg:min-h-9"
          onClick={() => {
            setTable((t) => !t);
          }}
        >
          {table ? "View as a picture" : "View as a table"}
        </Button>
      </div>
      {table ? (
        <table className="w-full text-body-sm">
          <caption className="sr-only">Who rated whom highly</caption>
          <thead>
            <tr className="border-b border-border text-left text-text-muted">
              <th scope="col" className="py-1.5 font-medium">
                Rated by
              </th>
              <th scope="col" className="py-1.5 font-medium">
                Rated
              </th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => (
              <tr key={i} className="border-b border-border last:border-0">
                <td className="py-1.5 text-text">{r.from}</td>
                <td className="py-1.5 text-text">{r.to}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : (
        <>
          <svg
            viewBox={`0 0 ${String(SIZE)} ${String(SIZE)}`}
            className="mx-auto w-full max-w-72"
            aria-hidden="true"
            data-testid="ring-svg"
          >
            <defs>
              <marker
                id="ring-arrow"
                viewBox="0 0 10 10"
                refX="9"
                refY="5"
                markerWidth="6"
                markerHeight="6"
                orient="auto-start-reverse"
              >
                <path d="M0 0L10 5L0 10z" className="fill-accent" />
              </marker>
            </defs>
            {edges.map(([from, to], i) => {
              const a = at.get(from);
              const b = at.get(to);
              if (!a || !b) return null;
              const dx = b.x - a.x;
              const dy = b.y - a.y;
              const len = Math.hypot(dx, dy) || 1;
              const ux = dx / len;
              const uy = dy / len;
              // A slight sideways offset keeps A→B and B→A apart.
              const ox = -uy * 4;
              const oy = ux * 4;
              return (
                <line
                  key={i}
                  x1={a.x + ux * NODE + ox}
                  y1={a.y + uy * NODE + oy}
                  x2={b.x - ux * (NODE + 2) + ox}
                  y2={b.y - uy * (NODE + 2) + oy}
                  className="stroke-accent"
                  strokeWidth="1.5"
                  markerEnd="url(#ring-arrow)"
                />
              );
            })}
            {nodes.map((n) => {
              const p = at.get(n.id);
              if (!p) return null;
              return (
                <g key={n.id}>
                  <circle cx={p.x} cy={p.y} r={NODE} className="fill-surface-2 stroke-border" />
                  <text
                    x={p.x}
                    y={p.y}
                    dy="0.35em"
                    textAnchor="middle"
                    className="fill-text text-[11px] font-semibold"
                  >
                    {initials(n.name)}
                  </text>
                </g>
              );
            })}
          </svg>
          <ul className="flex flex-wrap gap-x-4 gap-y-1 text-body-sm text-text-muted">
            {nodes.map((n) => (
              <li key={n.id}>
                <span className="font-semibold text-text">{initials(n.name)}</span> {n.name}
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

function initials(name: string): string {
  return (
    name
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((p) => p[0]?.toUpperCase() ?? "")
      .join("") || "?"
  );
}
