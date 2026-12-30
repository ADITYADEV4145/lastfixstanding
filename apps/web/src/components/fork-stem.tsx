import type { Lane } from "@/lib/lanes";
import { toneColor, toneDash } from "./glyphs";

/** Lane rows share one height, so each curve can aim at the middle of its row. */
export function ForkStem({ lanes }: { lanes: Lane[] }) {
  return (
    <svg
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      className="h-full w-full"
      fill="none"
      aria-hidden="true"
    >
      {lanes.map((lane, i) => {
        const y = ((i + 0.5) / lanes.length) * 100;
        return (
          <path
            key={lane.id}
            d={`M0 50C55 50 45 ${y} 100 ${y}`}
            stroke={toneColor[lane.tone]}
            strokeWidth="3"
            strokeDasharray={toneDash[lane.tone]}
            vectorEffect="non-scaling-stroke"
          />
        );
      })}
    </svg>
  );
}
