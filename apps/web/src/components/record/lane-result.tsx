import Link from "next/link";
import type { CaseResult, WorkloadCase } from "@/api/types";
import { MINUS, plural, sentence } from "@/lib/format";
import type { Lane } from "@/lib/lanes";
import { figureOf, ledgerOf, outcomesOf } from "@/lib/outcomes";
import { brokenWords, invariantWords } from "@/lib/words";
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
  if (outcomes.length === 0) return <p className="text-note text-dim">Not measured</p>;
  return (
    <>
      <Crowd outcomes={outcomes} />
      <ul className="mt-2 text-note">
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
  const { initial, sold, left, charges, oversold, lost } = ledgerOf(result, workload);
  if (initial === null || sold === null)
    return <p className="text-note text-dim">Not measured</p>;
  return (
    <>
      <Shelf initial={initial} sold={sold} lost={lost} />
      <p className="mt-2 text-note">
        {initial} in stock at the start, {left === null ? "stock left not measured" : `${left < 0 ? `${MINUS}${-left}` : left} left`}
        {oversold > 0 && (
          <>
            , <strong>{oversold} sold that did not exist</strong>
          </>
        )}
        {lost > 0 && (
          <>
            , <strong>{lost} gone without a sale</strong>
          </>
        )}
        .
      </p>
      <p className="text-note text-dim">
        {charges === null ? "Charges not measured" : plural(charges, "live charge")}, {plural(result.orders_committed ?? 0, "order")}
      </p>
    </>
  );
}

function Verdict({
  result,
  workload,
  href,
}: {
  result: CaseResult;
  workload: WorkloadCase | undefined;
  href?: string;
}) {
  const figure = figureOf(result, workload);
  const broken = result.invariants.filter((i) => i.verdict !== "pass");
  return (
    <div
      className="settle @max-[54rem]:order-first @max-[54rem]:col-span-2"
      style={{ "--at": 1050 } as React.CSSProperties}
    >
      {figure && (
        <p
          className={`figure ${
            figure.bad ? (figure.text.length > 14 ? "text-head-l" : "text-head-l @min-[70rem]:text-head-xl") : "text-head-m"
          } ${figure.bad ? "text-fail" : ""}`}
        >
          {href ? (
            <Link href={href} className="hover:underline hover:decoration-2 hover:underline-offset-4">
              {figure.text}
            </Link>
          ) : (
            figure.text
          )}
        </p>
      )}
      <div className="mt-2">
        <VerdictLabel verdict={result.verdict} />
      </div>
      {result.infrastructure_error && (
        <p className="mt-1 text-note text-dim">{result.infrastructure_error}</p>
      )}
      {broken.length > 0 && (
        <ul className="mt-1 text-note">
          {broken.map((i) => (
            <li key={i.invariant} className="flex items-start gap-2">
              <span className="mt-1">
                <VerdictGlyph verdict={i.verdict} size={12} />
              </span>
              {i.verdict === "fail" ? sentence(brokenWords[i.invariant]) : invariantWords[i.invariant]}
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
  waiting = "This test did not run here.",
  test,
  patch,
}: {
  lane: Lane;
  result: CaseResult | null;
  workload: WorkloadCase | undefined;
  headings: boolean;
  waiting?: string;
  /** Where the evidence behind the figure is, unless the page itself shows it. */
  test?: string;
  /** Where the patch of this lane can be read. */
  patch?: string;
}) {
  const label = "mb-2 text-note text-dim";
  const hidden = headings ? label : `${label} @min-[54rem]:sr-only`;
  const bad = result ? (figureOf(result, workload)?.bad ?? false) : false;
  return (
    <article
      aria-label={`Timeline ${lane.tag}, ${lane.title}`}
      data-lane={lane.id}
      className={`relative grid content-start gap-x-5 gap-y-4 border-t border-rule py-4 pr-2 pl-5 @max-[54rem]:grid-cols-2 @min-[54rem]:grid-cols-[minmax(8.5rem,0.8fr)_11rem_minmax(15.5rem,1.2fr)_minmax(14.5rem,1fr)] ${
        bad ? "bg-fail-deep" : ""
      }`}
    >
      <LaneLine lane={lane} className="absolute inset-y-0 left-0" />
      <div className="flex items-start gap-3 @max-[54rem]:order-first @max-[54rem]:col-span-2">
        <LaneTag tag={lane.tag} tone={lane.tone} size="lg" />
        <div className="min-w-0">
          <h3 className="leading-snug font-bold">{lane.title}</h3>
          <p className="text-note text-dim">
            {lane.author}
            {patch && lane.patch && (
              <>
                {", "}
                <Link href={patch} className="link whitespace-nowrap">
                  {plural(lane.patch.lines_added + lane.patch.lines_removed, "line")} changed
                </Link>
              </>
            )}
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
          <Verdict result={result} workload={workload} href={test} />
        </>
      ) : (
        <p className="text-dim @max-[54rem]:col-span-2 @min-[54rem]:col-span-3">{waiting}</p>
      )}
    </article>
  );
}
