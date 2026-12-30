const CELL = 17;
const PITCH = 21;
const PAD = 5;
const GAP = 14;
const COLUMNS = 10;
const MAX_EXTRA = 60;

const blockWidth = (n: number) => Math.min(n, COLUMNS) * PITCH - (PITCH - CELL);
const blockHeight = (n: number) => Math.ceil(n / COLUMNS) * PITCH - (PITCH - CELL);
const place = (i: number) => ({
  x: (i % COLUMNS) * PITCH,
  y: Math.floor(i / COLUMNS) * PITCH,
});

/**
 * The frame holds exactly as many slots as the shop had units. Anything sold beyond that has no
 * slot to go in and lands outside the frame.
 */
export function Shelf({ initial, sold }: { initial: number; sold: number }) {
  const inside = Math.min(initial, sold);
  const extra = Math.max(0, sold - initial);
  const drawn = Math.min(extra, MAX_EXTRA);
  const frameWidth = (initial ? blockWidth(initial) : CELL) + PAD * 2;
  const frameHeight = (initial ? blockHeight(initial) : CELL) + PAD * 2;
  const width = frameWidth + (drawn ? GAP + blockWidth(drawn) : 0) + 2;
  const height = Math.max(frameHeight, drawn ? blockHeight(drawn) + PAD : 0) + 2;
  const step = Math.min(35, 600 / Math.max(1, sold));
  return (
    <svg
      width={width}
      height={height}
      viewBox={`0 0 ${width} ${height}`}
      className="h-auto max-w-full"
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
              style={{ "--at": 450 + Math.round(i * step) } as React.CSSProperties}
              x={PAD + x}
              y={PAD + y}
              width={CELL}
              height={CELL}
              fill="var(--color-paper)"
            />
          );
        })}
        <g transform={`translate(${frameWidth + GAP} ${PAD})`}>
          {Array.from({ length: drawn }, (_, i) => {
            const { x, y } = place(i);
            return (
              <g key={i} transform={`translate(${x} ${y})`}>
                <g
                  className="spill"
                  style={{ "--at": 450 + Math.round((inside + i) * step) } as React.CSSProperties}
                >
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
