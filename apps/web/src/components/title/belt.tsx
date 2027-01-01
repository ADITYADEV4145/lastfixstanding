import Link from "next/link";
import type { Champion } from "@/api/types";
import { formatMoment, plural, shortHash } from "@/lib/format";
import { nameOf } from "@/lib/title";
import { modeWords } from "@/lib/words";
import { Figure } from "../hero/art";
import { Code } from "../states";
import { RehearsalWord } from "./rehearsal";

const PER_SIDE = 4;

/** One small plate for each defence, the first ones next to the big plate. */
function Plates({ from, count, side }: { from: number; count: number; side: "left" | "right" }) {
  return (
    <ol
      className={`hidden flex-1 items-center gap-4 lg:flex ${side === "left" ? "flex-row-reverse pr-8" : "pl-8"}`}
    >
      {Array.from({ length: count }, (_, i) => (
        <li
          key={i}
          className="figure flex h-20 w-12 items-center justify-center rounded-sm border-2 border-paper bg-white text-head-s"
        >
          {from + i * 2}
        </li>
      ))}
    </ol>
  );
}

export function Belt({ champion, evidence }: { champion: Champion | null; evidence: string | null }) {
  const plates = Math.min(champion?.defences ?? 0, PER_SIDE * 2);
  return (
    <section aria-labelledby="champion">
      <div className="relative">
        <div aria-hidden="true" className="absolute inset-x-0 top-1/2 h-36 -translate-y-1/2 border-y-2 border-edge bg-panel">
          <div className="absolute inset-x-0 top-2 border-t border-dashed border-edge" />
          <div className="absolute inset-x-0 bottom-2 border-t border-dashed border-edge" />
        </div>
        <div className="page relative flex items-center">
          <div aria-hidden="true" className="contents">
            <Plates side="left" from={1} count={Math.ceil(plates / 2)} />
          </div>
          <div className="mx-auto w-full max-w-2xl rounded-[1.6rem] border-2 border-paper bg-white p-1.5">
            <div className="flex flex-col items-center rounded-[1.2rem] border border-sun px-4 py-8 text-center sm:px-10">
              <Figure pose={champion ? "win" : "calm"} className="size-36" />
              {champion ? (
                <>
                  <p className="mt-4 text-dim">Reigning champion</p>
                  <h2 id="champion" className="figure mt-1 text-head-l [overflow-wrap:anywhere]">
                    {nameOf(champion.title, champion.rehearsal)}
                  </h2>
                  <p className="figure mt-3 text-head-s">
                    {champion.defences === 0 ? "No title defence yet" : plural(champion.defences, "title defence")}
                  </p>
                  {champion.rehearsal && (
                    <p className="mt-3">
                      <RehearsalWord />
                    </p>
                  )}
                </>
              ) : (
                <>
                  <h2 id="champion" className="figure mt-4 text-head-l">
                    The title is vacant
                  </h2>
                  <p className="mt-3 text-dim">No fix holds it. The next winner takes it.</p>
                </>
              )}
            </div>
          </div>
          <div aria-hidden="true" className="contents">
            <Plates side="right" from={2} count={Math.floor(plates / 2)} />
          </div>
        </div>
      </div>
      {champion && (
        <p className="page mt-4 text-center text-note text-dim">
          Champion since {formatMoment(champion.since)}. {modeWords[champion.mode].name}. Patch{" "}
          <Code>{shortHash(champion.patch_sha256)}</Code>.{" "}
          {evidence && (
            <Link href={evidence} className="link link-alone text-paper">
              Read its patch
            </Link>
          )}
        </p>
      )}
    </section>
  );
}
