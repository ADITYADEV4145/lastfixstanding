import type { CaseResult, Verdict } from "@/api/types";
import type { Lane } from "@/lib/lanes";
import type { CaseVerdicts } from "@/lib/outcomes";
import { caseName, originWords, verdictWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";

const severity: Verdict[] = ["fail", "infra_error", "unknown", "unsupported", "pass"];

export function tally(results: CaseResult[]) {
  const worst = severity.find((v) => results.some((r) => r.verdict === v)) ?? null;
  return { worst, passed: results.filter((r) => r.verdict === "pass").length, ran: results.length };
}

export function CaseMatrix({
  rows,
  lanes,
  selected,
  onSelect,
  counterexamples,
  compact = false,
}: {
  rows: CaseVerdicts[];
  lanes: Lane[];
  selected: string | null;
  onSelect: (caseId: string) => void;
  counterexamples: Set<string>;
  /** Beside the test itself there is only room for the mark. */
  compact?: boolean;
}) {
  return (
    <table className="w-full border-collapse text-note">
      <caption className="sr-only">
        Trials passed for each test, by timeline. Choose a test to replay it.
      </caption>
      <thead>
        <tr className="align-bottom">
          <th scope="col" className="pb-2 text-left font-normal text-dim">
            Test
          </th>
          {lanes.map((lane) => (
            <th key={lane.id} scope="col" className={compact ? "w-11 pb-2" : "w-16 pb-2"}>
              <span className="inline-flex" title={lane.title}>
                <LaneTag tag={lane.tag} tone={lane.tone} size="sm" />
              </span>
              <span className="sr-only">{lane.title}</span>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {rows.map(({ workload, byCandidate }) => {
          const active = workload.case_id === selected;
          return (
            <tr
              key={workload.case_id}
              className={`relative border-t border-rule ${active ? "bg-raise shadow-[-12px_0_0_var(--color-raise)]" : "hover:bg-panel hover:shadow-[-12px_0_0_var(--color-panel)]"}`}
            >
              <th scope="row" className="p-0 text-left font-normal">
                <button
                  type="button"
                  aria-pressed={active}
                  onClick={() => onSelect(workload.case_id)}
                  className="block min-h-11 w-full py-2 pr-2 text-left after:absolute after:inset-0"
                >
                  {active && <span aria-hidden="true" className="absolute inset-y-0 -left-3 w-1 bg-paper" />}
                  <span className="block leading-5">{caseName(workload)}</span>
                  <span className="text-note text-dim">
                    {originWords[workload.origin].name}
                    {counterexamples.has(workload.case_id) && ", broke a fix"}
                  </span>
                </button>
              </th>
              {lanes.map((lane) => {
                const { worst, passed, ran } = tally(byCandidate.get(lane.id) ?? []);
                return (
                  <td key={lane.id} className="px-1 text-center align-middle">
                    {worst ? (
                      <span className="inline-flex flex-col items-center gap-0.5">
                        <VerdictGlyph verdict={worst} />
                        <span className="text-note whitespace-nowrap">
                          {passed === 0 && worst !== "fail" ? "\u2013" : `${passed}/${ran}`}
                        </span>
                        <span className="sr-only">
                          {passed} of {ran} trials passed, {verdictWords[worst].toLowerCase()}
                        </span>
                      </span>
                    ) : (
                      <span className="inline-flex flex-col items-center gap-0.5 text-note whitespace-nowrap text-dim">
                        <span aria-hidden="true" className="my-[7px] h-0.5 w-2 bg-edge" />
                        <span className={compact ? "sr-only" : ""}>not run</span>
                      </span>
                    )}
                  </td>
                );
              })}
            </tr>
          );
        })}
      </tbody>
    </table>
  );
}
