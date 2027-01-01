import type { ExperimentView } from "@/api/types";
import { formatMoment } from "@/lib/format";
import { isRehearsal, REHEARSAL, REHEARSAL_SHORT } from "@/lib/provenance";
import { modeWords } from "@/lib/words";

/** The one strip under the header, on public pages and on the owner's. */
export function Bar({ label, children, below }: { label: string; children: React.ReactNode; below?: React.ReactNode }) {
  return (
    <aside aria-label={label} className="sticky top-0 z-40 mt-4 border-y border-rule bg-raise text-note">
      <div className="page flex min-h-9 flex-wrap items-center gap-x-5 py-1 lg:py-0">{children}</div>
      {below}
    </aside>
  );
}

/** Clear, and in view on every page with results, without being the first thing on it. */
export const RehearsalLabel = ({ view, className = "" }: { view: ExperimentView; className?: string }) =>
  isRehearsal(view) ? (
    <p role="note" className={`flex items-center gap-2 font-bold text-hold ${className}`}>
      <span aria-hidden="true" className="size-3 shrink-0 bg-hold" />
      <span className="sm:hidden">{REHEARSAL_SHORT}</span>
      <span className="hidden sm:inline">{REHEARSAL}</span>
    </p>
  ) : null;

/** When and where the results were made, and by whom. */
export function RunBar({ view, recordedAt }: { view: ExperimentView; recordedAt: string }) {
  return (
    <Bar label="About these results">
      <p className="flex flex-wrap gap-x-5">
        <strong>Recorded run</strong>
        <span>{formatMoment(recordedAt)}</span>
        <span>{modeWords[view.spec.mode].name}</span>
      </p>
      <RehearsalLabel view={view} className="lg:ml-auto" />
    </Bar>
  );
}
