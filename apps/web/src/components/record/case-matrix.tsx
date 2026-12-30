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
}: {
  rows: CaseVerdicts[];
  lanes: Lane[];
  selected: string | null;
  onSelect: (caseId: string) => void;
  counterexamples: Set<string>;
}) {
  return (
    <table className="w-full border-collapse text-sm">
      <caption className="sr-only">
        Trials passed for each test, by timeline. Choose a test to replay it.
      </caption>
      <thead>
        <tr className="align-bottom">
          <th scope="col" className="pb-2 text-left font-normal text-dim">
            Test
          </th>
          {lanes.map((lane) => (
            <th key={lane.id} scope="col" className="w-11 pb-2">
              <span className="inline-flex" title={lane.title}>
                <LaneTag tag={lane.tag} tone={lane.tone} small />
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
              className={`border-t border-rule ${active ? "bg-raise" : "hover:bg-panel"}`}
            >
              <th scope="row" className="p-0 text-left font-normal">
                <button
                  type="button"
                  aria-pressed={active}
                  onClick={() => onSelect(workload.case_id)}
                  className={`block min-h-11 w-full border-l-4 py-2 pr-2 pl-3 text-left ${
                    active ? "border-paper" : "border-transparent"
                  }`}
                >
                  <span className="block leading-snug">{caseName(workload)}</span>
                  <span className="text-xs text-dim">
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
                        <span className="text-xs whitespace-nowrap">
                          {passed}/{ran}
                        </span>
                        <span className="sr-only">
                          {passed} of {ran} trials passed, {verdictWords[worst].toLowerCase()}
                        </span>
                      </span>
                    ) : (
                      <span className="text-dim">
                        <span aria-hidden="true">·</span>
                        <span className="sr-only">not run</span>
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
