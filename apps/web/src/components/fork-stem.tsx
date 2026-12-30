import type { Lane } from "@/lib/lanes";
import { toneColor, toneDash } from "./glyphs";

/** Lane rows share one height, so each curve can aim at the top edge of its row. */
export function ForkStem({ lanes, count }: { lanes: Lane[]; count: number }) {
  return (
    <svg
      viewBox="0 0 100 100"
      preserveAspectRatio="none"
      className="h-full w-full overflow-visible"
      fill="none"
      aria-hidden="true"
    >
      {lanes.map((lane) => {
        const i = lane.tag === "0" ? 0 : lane.tag.charCodeAt(0) - 64;
        const y = (i / count) * 100;
        return (
          <path
            key={lane.id}
            className="settle"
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
