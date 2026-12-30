import type { FailureMatch } from "@/api/types";
import { formatMoment } from "@/lib/format";
import { describeScenario, invariantWords, modeWords } from "@/lib/words";
import { VerdictGlyph } from "./glyphs";
import { Code } from "./states";

export function Matches({ matches }: { matches: FailureMatch[] }) {
  return (
    <ul className="border-b border-rule">
      {matches.map(({ record, reason, match_type, score }) => (
        <li key={record.failure_id} className="border-t border-rule py-5">
          <p className="max-w-[68ch] font-bold">{record.description}</p>
          <p className="mt-1 max-w-[68ch]">
            Broke the rule &ldquo;{invariantWords[record.invariant].toLowerCase()}&rdquo;. Observed:{" "}
            {record.observed}.
          </p>
          <p className="mt-1 max-w-[68ch] text-dim">{describeScenario(record.scenario)}</p>
          <p className="mt-2 max-w-[68ch] text-sm">
            <strong>Why it matched.</strong> {reason}{" "}
            <span className="text-dim">
              ({match_type === "semantic" ? "Similar meaning" : "Same structure"}, score{" "}
              {score.toFixed(2)})
            </span>
          </p>
          <p className="mt-2 flex items-start gap-2 text-sm text-dim">
            <span className="mt-1">
              <VerdictGlyph verdict={record.verified ? "pass" : "unknown"} size={13} />
            </span>
            <span className="min-w-0">
              {record.verified ? "Verified by the evaluator" : "Not verified"},{" "}
              {modeWords[record.mode].name.toLowerCase()}, {formatMoment(record.created_at)}. Case{" "}
              <Code>{record.case_id}</Code>, experiment <Code>{record.experiment_id}</Code>,
              failure <Code>{record.failure_id}</Code>.
            </span>
          </p>
        </li>
      ))}
    </ul>
  );
}
