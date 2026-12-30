"use client";

import { useState } from "react";
import type { FailureMatch, FailureRecord } from "@/api/types";
import { formatMoment } from "@/lib/format";
import { describeScenario, invariantWords, modeWords } from "@/lib/words";
import { VerdictGlyph } from "./glyphs";
import { Code } from "./states";

type Found = Omit<FailureMatch, "record">;

function Failure({ record, found }: { record: FailureRecord; found?: Found }) {
  return (
    <li className="border-t border-rule py-5">
      <p className="max-w-[68ch] text-lg leading-snug font-bold">{record.description}</p>
      <p className="mt-1.5 max-w-[68ch]">
        Broke the rule &ldquo;{invariantWords[record.invariant].toLowerCase()}&rdquo;. Observed:{" "}
        {record.observed}.
      </p>
      <p className="mt-1.5 max-w-[68ch] text-dim">{describeScenario(record.scenario)}</p>
      {found && (
        <p className="mt-2 max-w-[68ch] text-sm">
          <strong>Why it matched.</strong> {found.reason}{" "}
          <span className="text-dim">
            ({found.match_type === "semantic" ? "Similar meaning" : "Same structure"}, score{" "}
            {found.score.toFixed(2)})
          </span>
        </p>
      )}
      <p className="mt-2 flex items-start gap-2 text-sm text-dim">
        <span className="mt-1">
          <VerdictGlyph verdict={record.verified ? "pass" : "unknown"} size={13} />
        </span>
        <span className="min-w-0">
          {record.verified ? "Confirmed by the evaluator" : "Not confirmed"},{" "}
          {formatMoment(record.created_at)}. {modeWords[record.mode].name}. Experiment{" "}
          <Code>{record.experiment_id}</Code>, failure <Code>{record.failure_id}</Code>.
        </span>
      </p>
    </li>
  );
}

const PAGE = 8;

export function Failures({ records }: { records: FailureRecord[] }) {
  const [shown, setShown] = useState(PAGE);
  return (
    <>
      <ul className="border-b border-rule">
        {records.slice(0, shown).map((record, i) => (
          <Failure key={record.failure_id ?? i} record={record} />
        ))}
      </ul>
      {records.length > shown && (
        <button type="button" className="button mt-5" onClick={() => setShown(shown + PAGE)}>
          Show {Math.min(PAGE, records.length - shown)} more
        </button>
      )}
    </>
  );
}

export const Matches = ({ matches }: { matches: FailureMatch[] }) => (
  <ul className="border-b border-rule">
    {matches.map(({ record, ...found }, i) => (
      <Failure key={record.failure_id ?? i} record={record} found={found} />
    ))}
  </ul>
);
