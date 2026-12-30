import Link from "next/link";
import { MINUS } from "@/lib/format";
import { type Column, type LaneRun, type Outcome, type Run, worstOf } from "@/lib/run";
import { caseName } from "@/lib/words";
import { VerdictGlyph } from "../glyphs";

export interface Picking {
  chosen: string;
  onPick: (id: string) => void;
}

/** A label that opens the details of a fork where there are details to open. */
export function Pick({
  id,
  picking,
  label,
  className = "",
  style,
  children,
}: {
  id: string;
  picking?: Picking;
  label?: string;
  className?: string;
  style?: React.CSSProperties;
  children?: React.ReactNode;
}) {
  if (!picking)
    return children ? (
      <div className={className} style={style}>
        {children}
      </div>
    ) : null;
  return (
    <button
      type="button"
      aria-label={label}
      aria-pressed={picking.chosen === id}
      onClick={() => picking.onPick(id)}
      className={`text-left ${className}`}
      style={style}
    >
      {children}
    </button>
  );
}

export const patchSize = (run: LaneRun) =>
  run.patched && run.lane.patch ? `+${run.lane.patch.lines_added} ${MINUS}${run.lane.patch.lines_removed}` : null;

export function laneNote(run: LaneRun): string {
  if (run.lane.id === "control") return "The shop as it was";
  if (run.patched) return run.lane.author;
  return { active: "No patch yet", cancelled: "No patch", error: "No patch", done: "", refused: "", none: "Proposed", waiting: "Proposed", forking: "Proposed" }[run.writing];
}

export function OutcomeWords({ outcome, className = "" }: { outcome: Outcome | null; className?: string }) {
  if (!outcome) return null;
  return (
    <div key={outcome.title.replace(/\d+/g, "")} className={`settle ${className}`}>
      <p
        className={
          outcome.tone === "now"
            ? "leading-7 font-bold whitespace-nowrap"
            : "figure flex items-center gap-2 text-head-s whitespace-nowrap"
        }
      >
        {outcome.tone === "pass" && <VerdictGlyph verdict="pass" size={20} />}
        {outcome.title}
      </p>
      {outcome.detail && (
        <p className="line-clamp-3 text-note text-dim low:line-clamp-2 [overflow-wrap:anywhere]">{outcome.detail}</p>
      )}
    </div>
  );
}

const resultWords = { pass: "passes", fail: "fails", unknown: "could not be judged", unsupported: "could not run", infra_error: "could not run" };

export function tellTest(run: Run, column: Column, index: number): string {
  const told = run.lanes.flatMap((l) => {
    const worst = worstOf(l.marks[index]?.trials ?? []);
    return worst ? [`${l.lane.id === "control" ? "no fix" : `fix ${l.lane.tag}`} ${resultWords[worst]}`] : [];
  });
  return `Test ${column.number}, ${caseName(column.workload)}: ${told.join(", ") || "not run yet"}`;
}

export type TestLink = (caseId: string) => string;
export type PatchLink = (fix: string) => string;

export const TestAnchor = ({
  run,
  column,
  index,
  href,
  className,
  style,
  children,
}: {
  run: Run;
  column: Column;
  index: number;
  href: TestLink;
  className: string;
  style?: React.CSSProperties;
  children?: React.ReactNode;
}) => (
  <Link href={href(column.workload.case_id)} aria-label={tellTest(run, column, index)} className={className} style={style}>
    {children}
  </Link>
);
