import Link from "next/link";
import type { Bout } from "@/api/types";
import { formatMoment } from "@/lib/format";
import { boutStory, boutWords } from "@/lib/title";
import { modeWords } from "@/lib/words";
import { RehearsalWord } from "./rehearsal";

export function Bouts({ bouts, evidence }: { bouts: Bout[]; evidence: (bout: Bout) => string | null }) {
  return (
    <section aria-labelledby="bouts" className="page">
      <h2 id="bouts" className="figure text-head-l">
        Every bout so far
      </h2>
      {bouts.length === 0 ? (
        <p className="mt-6 text-dim">No bout is on record yet.</p>
      ) : (
        <ol className="mt-6 border-b border-rule">
          {bouts.map((bout) => {
            const href = evidence(bout);
            return (
              <li
                key={bout.experiment_id}
                className="grid grid-cols-1 gap-x-10 gap-y-1 border-t border-rule py-4 md:grid-cols-[15rem_minmax(0,1fr)]"
              >
                <p className="figure text-head-s">{boutWords[bout.outcome]}</p>
                <div className="min-w-0">
                  <p className="max-w-[72ch] [overflow-wrap:anywhere]">{boutStory(bout)}</p>
                  <p className="flex flex-wrap items-center gap-x-4 text-note text-dim">
                    <span>
                      {formatMoment(bout.at)}. {modeWords[bout.mode].name}.
                    </span>
                    {bout.rehearsal && <RehearsalWord />}
                    {href && (
                      <Link href={href} className="link link-alone text-paper">
                        See the results
                      </Link>
                    )}
                  </p>
                </div>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
