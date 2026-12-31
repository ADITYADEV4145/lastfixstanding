import type { TitleView } from "@/api/types";
import { REHEARSAL, REHEARSAL_SHORT } from "@/lib/provenance";
import { Bar } from "../run-bar";

const Square = () => <span aria-hidden="true" className="size-3 shrink-0 bg-hold" />;

export const RehearsalWord = () => (
  <span className="inline-flex items-center gap-2 text-note font-bold text-hold">
    <Square />
    Rehearsal
  </span>
);

/** Stays in view while anything on the page comes from a rehearsal. Each entry carries the word too. */
export function RehearsalBar({ view }: { view: TitleView }) {
  const entries = [...(view.champion ? [view.champion] : []), ...view.bouts, ...view.graves];
  const rehearsed = entries.filter((e) => e.rehearsal).length;
  if (rehearsed === 0) return null;
  const all = rehearsed === entries.length;
  return (
    <Bar label="About these results">
      <p role="note" className="flex items-center gap-2 font-bold text-hold">
        <Square />
        {all ? (
          <>
            <span className="sm:hidden">{REHEARSAL_SHORT}</span>
            <span className="hidden sm:inline">{REHEARSAL}</span>
          </>
        ) : (
          <span>Some of these were rehearsals, with fixes prepared in advance. Each one says so.</span>
        )}
      </p>
    </Bar>
  );
}
