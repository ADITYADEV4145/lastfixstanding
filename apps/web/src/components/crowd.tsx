import type { Outcome, OutcomeKind } from "@/lib/outcomes";

const PITCH = 15;
const SIZE = 11;

function Shape({ kind }: { kind: OutcomeKind }) {
  const frame = { x: 0.75, y: 0.75, width: SIZE - 1.5, height: SIZE - 1.5 };
  switch (kind) {
    case "confirmed":
      return <rect width={SIZE} height={SIZE} fill="var(--color-paper)" />;
    case "repeat":
      return (
        <>
          <rect {...frame} stroke="var(--color-paper)" strokeWidth="1.5" fill="none" />
          <rect x="3.5" y="3.5" width="4" height="4" fill="var(--color-paper)" />
        </>
      );
    case "sold_out":
      return <rect {...frame} stroke="var(--color-edge)" strokeWidth="1.5" fill="none" />;
    case "declined":
      return (
        <>
          <rect {...frame} stroke="var(--color-edge)" strokeWidth="1.5" fill="none" />
          <path d={`M1 ${SIZE - 1} ${SIZE - 1} 1`} stroke="var(--color-dim)" strokeWidth="1.5" />
        </>
      );
    case "unavailable":
      return (
        <>
          <rect {...frame} stroke="var(--color-edge)" strokeWidth="1.5" fill="none" />
          <path d={`M3 ${SIZE / 2}h${SIZE - 6}`} stroke="var(--color-dim)" strokeWidth="1.5" />
        </>
      );
    case "error":
      return (
        <path
          d={`m1 1 ${SIZE - 2} ${SIZE - 2}M${SIZE - 1} 1 1 ${SIZE - 1}`}
          stroke="var(--color-hold)"
          strokeWidth="2.2"
        />
      );
    case "gave_up":
      return (
        <circle
          cx={SIZE / 2}
          cy={SIZE / 2}
          r="4"
          fill="none"
          stroke="var(--color-edge)"
          strokeWidth="1.5"
        />
      );
    case "cut_off":
      return (
        <path
          d={`M0 ${SIZE / 2}h3.5m4 0H${SIZE}M4.5 2.5v6m2-6v6`}
          stroke="var(--color-dim)"
          strokeWidth="1.5"
        />
      );
    case "silent":
      return <circle cx={SIZE / 2} cy={SIZE / 2} r="1.8" fill="var(--color-edge)" />;
  }
}

export function OutcomeSwatch({ kind }: { kind: OutcomeKind }) {
  return (
    <svg width={SIZE} height={SIZE} viewBox={`0 0 ${SIZE} ${SIZE}`} aria-hidden="true" className="shrink-0">
      <Shape kind={kind} />
    </svg>
  );
}

/** One mark for each request, grouped by answer. The order says nothing about timing. */
export function Crowd({ outcomes }: { outcomes: Outcome[] }) {
  const marks = outcomes.flatMap((o) => Array.from({ length: o.count }, () => o.kind));
  const columns = marks.length > 60 ? 25 : 10;
  const width = columns * PITCH - (PITCH - SIZE);
  const rows = Math.max(1, Math.ceil(marks.length / columns));
  const height = rows * PITCH - (PITCH - SIZE);
  const spread = Math.min(18, 500 / Math.max(1, marks.length));
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="h-auto max-w-full"
      style={{ maxWidth: columns === 25 ? "min(100%, 14rem)" : "100%" }}
      aria-hidden="true"
    >
      {marks.map((kind, i) => (
        <g key={i} transform={`translate(${(i % columns) * PITCH} ${Math.floor(i / columns) * PITCH})`}>
          <g className="arrive" style={{ "--at": Math.round(i * spread) } as React.CSSProperties}>
            <Shape kind={kind} />
          </g>
        </g>
      ))}
    </svg>
  );
}
