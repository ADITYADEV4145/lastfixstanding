import type { DemoReport } from "@/api/types";
import { formatMoment } from "@/lib/format";
import { modeWords } from "@/lib/words";

export function RecordedBar({ report }: { report: DemoReport }) {
  const mode = modeWords[report.experiment.spec.mode];
  return (
    <aside
      aria-label="About this recording"
      className="sticky top-0 z-20 border-b border-edge bg-raise"
    >
      <p className="mx-auto flex max-w-[84rem] flex-wrap gap-x-4 px-4 py-1.5 text-sm sm:px-8">
        <strong>Recorded run</strong>
        <span>{formatMoment(report.recorded_at)}</span>
        <span>{mode.name}</span>
      </p>
    </aside>
  );
}
