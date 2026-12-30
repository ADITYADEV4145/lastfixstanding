import type { ExperimentView } from "@/api/types";
import { formatMoment } from "@/lib/format";
import { isRehearsal, REHEARSAL } from "@/lib/provenance";
import { modeWords } from "@/lib/words";

/** Stays on top of every page that shows results: when and where they were made, and by whom. */
export function RunBar({ view, recordedAt }: { view: ExperimentView; recordedAt: string }) {
  return (
    <aside
      aria-label="About these results"
      className="sticky top-0 z-20 border-b border-edge bg-raise text-[0.8125rem] sm:text-sm"
    >
      <div className="mx-auto flex max-w-[84rem] flex-wrap items-stretch gap-x-5 px-4 sm:px-8">
        <p className="flex flex-wrap gap-x-4 py-1 sm:gap-x-5 sm:py-1.5">
          <strong>Recorded run</strong>
          <span>{formatMoment(recordedAt)}</span>
          <span>{modeWords[view.spec.mode].name}</span>
        </p>
        {isRehearsal(view) && (
          <p className="-mx-4 bg-hold px-4 py-1 font-bold text-ink sm:mx-0 sm:py-1.5 sm:ml-auto">
            {REHEARSAL}
          </p>
        )}
      </div>
    </aside>
  );
}

/** The same label on the owner's own pages, where the run is not a recording. */
export const RehearsalNote = ({ view }: { view: ExperimentView }) =>
  isRehearsal(view) ? (
    <p role="note" className="sticky top-0 z-20 mb-6 bg-hold px-4 py-1.5 text-sm font-bold text-ink">
      {REHEARSAL}
    </p>
  ) : null;
