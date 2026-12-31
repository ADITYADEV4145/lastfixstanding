import Link from "next/link";
import type { Grave } from "@/api/types";
import { formatMoment, sentence, tidy } from "@/lib/format";
import { epitaphOf, nameOf } from "@/lib/title";
import { invariantWords, modeWords } from "@/lib/words";
import { VerdictGlyph } from "../glyphs";
import { RehearsalWord } from "./rehearsal";

const ended = (text: string) => (/[.!?]$/.test(text) ? text : `${text}.`);

function Stone({ grave, evidence }: { grave: Grave; evidence: React.ReactNode }) {
  return (
    <li className="row-span-2 grid grid-rows-subgrid">
      <div className="flex flex-col justify-end border-b-2 border-edge px-3">
        <div aria-hidden="true" className="relative mx-8 -mb-px flex h-8 items-end justify-center border border-b-0 border-edge bg-panel pb-1">
          <VerdictGlyph verdict="fail" />
        </div>
        <div className="relative border border-b-0 border-edge bg-panel px-5 pt-5 pb-6 text-center">
          <span aria-hidden="true" className="absolute inset-x-8 -top-px h-px bg-panel" />
          <h3 className="figure text-head-s [overflow-wrap:anywhere]">{nameOf(grave.title, grave.rehearsal)}</h3>
          <p className="mt-1 text-note text-dim">{formatMoment(grave.at)}</p>
          <p className="mt-4 [overflow-wrap:anywhere]">{epitaphOf(grave)}</p>
          {grave.rehearsal && (
            <p className="mt-4">
              <RehearsalWord />
            </p>
          )}
        </div>
      </div>
      <div className="px-3 pt-3 pb-10 text-note [overflow-wrap:anywhere] text-dim">
        <p>
          <span className="text-paper">Broken rule:</span> {invariantWords[grave.invariant]}.
        </p>
        <p>
          <span className="text-paper">What the evaluator saw:</span> {ended(sentence(tidy(grave.observed)))}
        </p>
        <p>
          <span className="text-paper">In the test:</span> {ended(grave.case_title)}
        </p>
        <p>{modeWords[grave.mode].name}.</p>
        {evidence}
      </div>
    </li>
  );
}

export function Graveyard({
  graves,
  evidence,
}: {
  graves: Grave[];
  evidence: (grave: Grave) => { href: string | null; missing: string | null };
}) {
  return (
    <section aria-labelledby="graveyard" className="page">
      <h2 id="graveyard" className="figure text-head-l">
        The graveyard
      </h2>
      <p className="mt-3 max-w-[72ch]">
        Fixes that broke. The causes of death come from what the evaluator recorded, not from anyone&rsquo;s opinion.
      </p>
      {graves.length === 0 ? (
        <p className="mt-6 text-dim">Nobody is buried here yet.</p>
      ) : (
        <ul className="mt-8 grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3">
          {graves.map((grave) => {
            const { href, missing } = evidence(grave);
            return (
              <Stone
                key={`${grave.experiment_id}/${grave.candidate_id}`}
                grave={grave}
                evidence={
                  href ? (
                    <Link href={href} className="link link-alone text-paper">
                      See the evidence
                      <span className="sr-only"> against {nameOf(grave.title, grave.rehearsal)}</span>
                    </Link>
                  ) : (
                    missing && <p>{missing}</p>
                  )
                }
              />
            );
          })}
        </ul>
      )}
    </section>
  );
}
