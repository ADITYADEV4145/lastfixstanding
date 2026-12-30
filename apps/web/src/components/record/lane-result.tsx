import type { CaseResult, WorkloadCase } from "@/api/types";
import { plural } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { ledgerOf, outcomesOf } from "@/lib/outcomes";
import { invariantWords } from "@/lib/words";
import { Crowd, OutcomeSwatch } from "../crowd";
import { LaneTag, toneColor, toneDash, VerdictGlyph, VerdictLabel } from "../glyphs";
import { Shelf } from "../shelf";

export function LaneLine({ lane, className = "" }: { lane: Lane; className?: string }) {
  return (
    <svg className={className} width="4" height="100%" aria-hidden="true" preserveAspectRatio="none">
      <line
        x1="2"
        x2="2"
        y1="0"
        y2="100%"
        stroke={toneColor[lane.tone]}
        strokeWidth="3"
        strokeDasharray={toneDash[lane.tone]}
      />
    </svg>
  );
}

function Told({ result }: { result: CaseResult }) {
  const outcomes = outcomesOf(result);
  if (outcomes.length === 0) return <p className="text-sm text-dim">Not measured</p>;
  return (
    <>
      <Crowd outcomes={outcomes} />
      <ul className="mt-2 text-sm">
        {outcomes.map((o) => (
          <li key={o.kind} className="flex items-center gap-2">
            <OutcomeSwatch kind={o.kind} />
            {o.count} {o.label}
          </li>
        ))}
      </ul>
    </>
  );
}

function Stored({ result, workload }: { result: CaseResult; workload: WorkloadCase | undefined }) {
  const { initial, sold, left, charges, oversold } = ledgerOf(result, workload);
  if (initial === null || sold === null)
    return <p className="text-sm text-dim">Not measured</p>;
  return (
    <>
      <Shelf initial={initial} sold={sold} />
      <p className="mt-2 text-sm">
        {initial} in stock at the start, {left === null ? "stock left not measured" : `${left} left`}
        {oversold > 0 && (
          <>
            , <strong>{oversold} sold that did not exist</strong>
          </>
        )}
        .
      </p>
      <p className="text-sm text-dim">
        {charges === null ? "Charges not measured" : plural(charges, "charge")} for{" "}
        {plural(result.orders_committed ?? 0, "order")}
      </p>
    </>
  );
}

function Verdict({ result, workload }: { result: CaseResult; workload: WorkloadCase | undefined }) {
  const { initial, sold, oversold } = ledgerOf(result, workload);
  const broken = result.invariants.filter((i) => i.verdict !== "pass");
  return (
    <div className="settle" style={{ "--at": 1050 } as React.CSSProperties}>
      {initial !== null && sold !== null && (
        <p className={`figure ${oversold ? "text-[3.5rem] text-fail" : "text-[2.5rem]"}`}>
          Sold {sold} of {initial}
        </p>
      )}
      <div className="mt-2">
        <VerdictLabel verdict={result.verdict} />
      </div>
      {result.infrastructure_error && (
        <p className="mt-1 text-sm text-dim">{result.infrastructure_error}</p>
      )}
      {broken.length > 0 && (
        <ul className="mt-1 text-sm">
          {broken.map((i) => (
            <li key={i.invariant} className="flex items-start gap-2">
              <span className="mt-1">
                <VerdictGlyph verdict={i.verdict} size={13} />
              </span>
              {invariantWords[i.invariant]}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function LaneResult({
  lane,
  result,
  workload,
  headings,
  waiting = "This case has not run here.",
}: {
  lane: Lane;
  result: CaseResult | null;
  workload: WorkloadCase | undefined;
  headings: boolean;
  waiting?: string;
}) {
  const label = "mb-2 text-sm text-dim";
  const hidden = headings ? label : `${label} @min-[54rem]:sr-only`;
  const oversold = result ? ledgerOf(result, workload).oversold > 0 : false;
  return (
    <article
      aria-label={`Timeline ${lane.tag}, ${lane.title}`}
      data-lane={lane.id}
      className={`relative grid grid-cols-1 content-start gap-x-5 gap-y-5 border-t border-rule py-5 pr-2 pl-5 @min-[34rem]:grid-cols-2 @min-[54rem]:grid-cols-[minmax(8.5rem,0.8fr)_9.5rem_minmax(15.5rem,1.2fr)_minmax(14.5rem,1fr)] ${
        oversold ? "bg-fail-deep" : ""
      }`}
    >
      <LaneLine lane={lane} className="absolute inset-y-0 left-0" />
      <div className="flex items-start gap-3">
        <LaneTag tag={lane.tag} tone={lane.tone} />
        <div className="min-w-0">
          <h3 className="leading-snug font-bold">{lane.title}</h3>
          <p className="text-sm text-dim">
            {lane.author}
          </p>
        </div>
      </div>
      {result ? (
        <>
          <div>
            <h4 className={hidden}>What buyers were told</h4>
            <Told result={result} />
          </div>
          <div className="min-w-0">
            <h4 className={hidden}>What the database says</h4>
            <Stored result={result} workload={workload} />
          </div>
          <Verdict result={result} workload={workload} />
        </>
      ) : (
        <p className="text-dim @min-[54rem]:col-span-3">{waiting}</p>
      )}
    </article>
  );
}
