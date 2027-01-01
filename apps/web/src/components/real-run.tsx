import judged from "@/data/rejudge.json";
import { SOURCE } from "@/lib/brand";
import { Figure } from "./hero/art";

const control = "control";
const names: Record<string, { title: string; idea: string }> = {
  control: { title: "No fix", idea: "The shop as it was, with the bug." },
  atomic: { title: "Reserve in one step", idea: "Takes the item and writes the order in a single database step, then asks for the payment." },
  "two-phase": { title: "Pending, then confirm", idea: "Writes a pending order, takes the payment, and only then takes the item." },
};
const groups: [origin: string[], name: string][] = [
  [["fixed"], "Planned tests"],
  [["generated", "memory"], "Surprise tests"],
  [["heldout"], "Hidden tests"],
];
const passed = judged.cases.map((c) => ({ origin: c.origin, passed: c.passed as Record<string, number> }));

function score(id: string, origins: string[]) {
  const cases = passed.filter((c) => origins.includes(c.origin));
  return `${cases.filter((c) => c.passed[id] === judged.trials).length} of ${cases.length}`;
}

/** The two fixes that the agent wrote on Fly.io, and what the judge found there. */
export function RealRun() {
  const ids = [control, ...Object.keys(judged.verdicts).filter((id) => id !== control)];
  const survived = (id: string) => passed.every((c) => c.passed[id] === judged.trials);
  return (
    <section id="real" aria-labelledby="real-title" className="page scroll-mt-4">
      <h2 id="real-title" className="figure text-head-l">
        Two fixes, written by the agent
      </h2>
      <p className="mt-3 max-w-[64ch] text-dim">
        On January 1, 2027 the agent read the bug report from GitHub and wrote two rival fixes, each on its own Fly.io
        Sprite. This is how they did against the judge.
      </p>
      <ul className="mt-6 border-b border-rule">
        {ids.map((id) => (
          <li
            key={id}
            className="grid grid-cols-[4rem_minmax(0,1fr)] items-center gap-x-5 gap-y-2 border-t border-rule py-3 lg:grid-cols-[4rem_minmax(0,1fr)_auto_9rem]"
          >
            <Figure pose={survived(id) ? "win" : "dead"} className="size-16" />
            <div>
              <h3 className="figure text-head-m">{names[id]?.title ?? id}</h3>
              <p className="text-note text-dim">
                {names[id]?.idea}{" "}
                {id !== control && (
                  <a className="link" href={`${SOURCE}/blob/main/docs/runs/2027-01-01/${id}.patch`}>
                    Read the patch
                  </a>
                )}
              </p>
            </div>
            <dl className="col-start-2 flex flex-wrap gap-x-8 gap-y-1 lg:col-start-auto">
              {groups.map(([origins, name]) => (
                <div key={name} className="min-w-[6.5rem]">
                  <dt className="text-note text-dim">{name}</dt>
                  <dd>{score(id, origins)}</dd>
                </div>
              ))}
            </dl>
            <p className="col-start-2 lg:col-start-auto">
              <span
                className={`inline-block rounded-sm px-2.5 py-1 font-semibold ${survived(id) ? "bg-sun-soft text-paper" : "bg-fail-deep text-fail"}`}
              >
                {survived(id) ? "Left standing" : id === control ? "The bug" : "Broke"}
              </span>
            </p>
          </li>
        ))}
      </ul>
      <p className="mt-3 max-w-[90ch] text-note text-dim">
        A test counts when it passed {judged.trials} times out of {judged.trials}. In the first run the judge rejected
        both fixes, because it took errors from Fly.io&apos;s network for answers from the shop. We repaired the judge
        and ran the same two patches through it again on fresh Sprites. These are those results.
      </p>
    </section>
  );
}
