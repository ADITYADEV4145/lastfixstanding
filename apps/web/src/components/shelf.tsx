const CELL = 17;
const PITCH = 21;
const PAD = 5;
const GAP = 14;
const MAX_EXTRA = 60;

const blockWidth = (n: number, columns: number) => Math.min(n, columns) * PITCH - (PITCH - CELL);
const blockHeight = (n: number, columns: number) =>
  Math.ceil(n / columns) * PITCH - (PITCH - CELL);

const delay = (ms: number) => ({ "--at": Math.round(ms) }) as React.CSSProperties;

/** The natural width of a drawing, for lining up several at one scale. */
export function shelfWidth(initial: number, sold: number, columns = 10): number {
  const extra = Math.min(Math.max(0, sold - initial), MAX_EXTRA);
  const frame = (initial ? blockWidth(initial, columns) : CELL) + PAD * 2;
  return frame + (extra ? GAP + blockWidth(extra, columns) : 0) + 2;
}

/**
 * The frame holds exactly as many slots as the shop had units. A sold unit fills a slot. A unit
 * sold beyond that has no slot and lands outside. A unit that is neither sold nor in stock leaves
 * a red hole.
 */
export function Shelf({
  initial,
  sold,
  lost = 0,
  columns = 10,
  start = 450,
  className = "h-auto max-w-full",
  fill = false,
  zoom = 3.2,
  span,
}: {
  initial: number;
  sold: number;
  lost?: number;
  columns?: number;
  start?: number;
  className?: string;
  /** Scale the drawing to the width of its container. */
  fill?: boolean;
  /** The most a filled drawing may grow. */
  zoom?: number;
  /** Draw as if the picture were this wide, so neighbours share one scale. */
  span?: number;
}) {
  const inside = Math.min(initial, sold);
  const extra = Math.min(Math.max(0, sold - initial), MAX_EXTRA);
  const frameWidth = (initial ? blockWidth(initial, columns) : CELL) + PAD * 2;
  const frameHeight = (initial ? blockHeight(initial, columns) : CELL) + PAD * 2;
  const width = Math.max(span ?? 0, shelfWidth(initial, sold, columns));
  const height = Math.max(frameHeight, extra ? blockHeight(extra, columns) + PAD * 2 : 0) + 2;
  const step = Math.min(45, 800 / Math.max(1, sold));
  const place = (i: number) => ({
    x: (i % columns) * PITCH,
    y: Math.floor(i / columns) * PITCH,
  });
  return (
    <svg
      width={fill ? "100%" : width}
      height={fill ? undefined : height}
      viewBox={`0 0 ${width} ${height}`}
      className={className}
      style={fill ? { maxWidth: width * zoom } : undefined}
      aria-hidden="true"
    >
      <g transform="translate(1 1)">
        <rect
          width={frameWidth}
          height={frameHeight}
          fill="none"
          stroke="var(--color-paper)"
          strokeWidth="1.5"
        />
        {Array.from({ length: initial }, (_, i) => {
          const { x, y } = place(i);
          return (
            <rect
              key={i}
              x={PAD + x + 0.5}
              y={PAD + y + 0.5}
              width={CELL - 1}
              height={CELL - 1}
              fill="none"
              stroke="var(--color-edge)"
              strokeDasharray="2 2"
            />
          );
        })}
        {Array.from({ length: inside }, (_, i) => {
          const { x, y } = place(i);
          return (
            <rect
              key={i}
              className="spill"
              style={delay(start + i * step)}
              x={PAD + x}
              y={PAD + y}
              width={CELL}
              height={CELL}
              fill="var(--color-paper)"
            />
          );
        })}
        {Array.from({ length: lost }, (_, i) => {
          const { x, y } = place(initial - 1 - i);
          return (
            <g key={i} transform={`translate(${PAD + x} ${PAD + y})`}>
              <g className="settle" style={delay(start + 200 + i * 90)}>
                <rect width={CELL} height={CELL} fill="var(--color-ink)" />
                <rect
                  x="1"
                  y="1"
                  width={CELL - 2}
                  height={CELL - 2}
                  fill="none"
                  stroke="var(--color-fail)"
                  strokeWidth="2"
                />
                <path
                  d={`m5 5 ${CELL - 10} ${CELL - 10}m0-${CELL - 10}-${CELL - 10} ${CELL - 10}`}
                  stroke="var(--color-fail)"
                  strokeWidth="2"
                />
              </g>
            </g>
          );
        })}
        <g transform={`translate(${frameWidth + GAP} ${PAD})`}>
          {Array.from({ length: extra }, (_, i) => {
            const { x, y } = place(i);
            return (
              <g key={i} transform={`translate(${x} ${y})`}>
                <g className="spill" style={delay(start + (inside + i) * step)}>
                  <rect width={CELL} height={CELL} fill="var(--color-fail)" />
                  <path d={`M3 ${CELL - 3} ${CELL - 3} 3`} stroke="var(--color-ink)" strokeWidth="2" />
                </g>
              </g>
            );
          })}
        </g>
      </g>
    </svg>
  );
}
