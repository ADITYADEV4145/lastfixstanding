import type { CaseResult, DemoReport, PatchText, WorkloadCase } from "@/api/types";
import { type Progress, stagesOf } from "@/lib/board";
import { explain, headlineOf } from "@/lib/decision";
import { type DiffFile, parseDiff } from "@/lib/diff";
import { joinWords, plainText, shortHash } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { figureOf, ledgerOf } from "@/lib/outcomes";
import { isRehearsal } from "@/lib/provenance";
import type { Scene } from "@/lib/replay";
import { brokenWords, caseName, describeScenario, modeWords } from "@/lib/words";
import { LaneTag, VerdictGlyph } from "../glyphs";
import { Shelf, shelfWidth } from "../shelf";
import { Code } from "../states";

const small = ["no", "one", "two", "three", "four"];
const word = (n: number) => small[n] ?? String(n);
const fixes = (lanes: Lane[]) =>
  lanes.length === 1 ? `Fix ${lanes[0]?.tag}` : `Fixes ${joinWords(lanes.map((l) => l.tag))}`;

function Said({ title, children }: { title: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div>
      <p className="figure text-[2.25rem] text-balance sm:text-[3.25rem] lg:text-[4.25rem] lg:leading-[0.98]">
        {title}
      </p>
      {children && (
        <div className="mt-3 max-w-[48ch] space-y-2 text-dim lg:mt-5 lg:text-lg lg:leading-relaxed">
          {children}
        </div>
      )}
    </div>
  );
}

/** The part of a patch that says most about it: a hunk that replaces old lines with new ones. */
export function excerptOf(files: DiffFile[], most = 13) {
  const hunks = files.flatMap((file) => file.hunks.map((hunk) => ({ file, hunk })));
  const weight = (kind: "add" | "remove", h: (typeof hunks)[number]) =>
    h.hunk.lines.filter((l) => l.kind === kind).length;
  // Past three replaced lines a longer hunk says no more, so the first one wins.
  const score = (h: (typeof hunks)[number]) =>
    Math.min(3, weight("add", h), weight("remove", h)) * 1000 +
    (weight("remove", h) ? 0 : weight("add", h));
  const [best] = [...hunks].sort((a, b) => score(b) - score(a));
  if (!best) return null;
  const { lines } = best.hunk;
  const from = Math.max(0, lines.findIndex((l) => l.kind === "add" || l.kind === "remove") - 1);
  const start = lines[from]?.text.trim() ? from : from + 1;
  const part = lines.slice(start, start + most);
  const margin = Math.min(...part.filter((l) => l.text.trim()).map((l) => l.text.search(/\S/)));
  return { path: best.file.path, lines: part.map((l) => ({ ...l, text: l.text.slice(margin) })) };
}

export function Excerpt({ text, most }: { text: string; most?: number }) {
  const part = excerptOf(parseDiff(text), most);
  if (!part) return null;
  return (
    <figure className="min-w-0">
      <figcaption className="mb-2 text-sm text-dim">
        <Code>{part.path}</Code>
      </figcaption>
      <pre className="overflow-hidden font-mono text-[0.75rem] leading-[1.6] sm:text-[0.8125rem]">
        {part.lines.map((line, i) => (
          <span
            key={i}
            className={`block overflow-hidden px-2 text-ellipsis whitespace-pre ${
              line.kind === "add" ? "bg-[#14301f]" : line.kind === "remove" ? "bg-[#38191b]" : "text-dim"
            }`}
          >
            {line.kind === "add" ? "+" : line.kind === "remove" ? "-" : " "} {line.text || " "}
          </span>
        ))}
      </pre>
    </figure>
  );
}

function Figures({
  lanes,
  workload,
  results,
  every,
  trial,
}: {
  lanes: Lane[];
  workload: WorkloadCase;
  /** Results that have arrived at this moment, out of every result there will be. */
  results: CaseResult[];
  every: CaseResult[];
  trial: number;
}) {
  const pick = (lane: Lane) =>
    results.find(
      (r) => r.candidate_id === lane.id && r.case_id === workload.case_id && r.trial === trial,
    );
  const span = Math.max(
    60,
    ...lanes.map((lane) => {
      const result = every.find(
        (r) => r.candidate_id === lane.id && r.case_id === workload.case_id && r.trial === trial,
      );
      const ledger = result && ledgerOf(result, workload);
      return ledger ? shelfWidth(ledger.initial ?? 0, ledger.sold ?? 0) : 0;
    }),
  );
  return (
    <ul className={lanes.length > 3 ? "space-y-1.5" : "space-y-3 lg:space-y-5"}>
      {lanes.map((lane) => {
        const result = pick(lane);
        const figure = result ? figureOf(result, workload) : null;
        const ledger = result ? ledgerOf(result, workload) : null;
        const known = ledger && ledger.initial !== null && ledger.sold !== null;
        return (
          <li
            key={lane.id}
            className={`grid min-h-12 grid-cols-[2rem_minmax(0,1fr)_8.75rem] items-center gap-x-3 lg:grid-cols-[2rem_minmax(0,1fr)_18.5rem] lg:gap-x-5 ${
              lanes.length > 3 ? "lg:min-h-16" : "lg:min-h-20"
            }`}
          >
            <LaneTag tag={lane.tag} tone={lane.tone} />
            {known ? (
              <>
                <Shelf
                  initial={ledger.initial ?? 0}
                  sold={ledger.sold ?? 0}
                  lost={ledger.lost}
                  start={0}
                  fill
                  zoom={2.2}
                  span={span}
                />
                <p
                  className={`settle figure text-right whitespace-nowrap ${
                    figure?.bad
                      ? "text-[2.25rem] text-fail lg:text-[4.25rem]"
                      : "text-[1.75rem] lg:text-[2.5rem]"
                  }`}
                  style={{ "--at": 700 } as React.CSSProperties}
                >
                  {figure?.text}
                </p>
              </>
            ) : (
              <p className="text-sm text-dim">{result ? "Not measured" : "Waiting"}</p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Tests in the order they were added, with each fix's letter crossed out or ticked as results come in. */
function TestList({
  cases,
  lanes,
  results,
  note,
}: {
  cases: WorkloadCase[];
  lanes: Lane[];
  results: CaseResult[];
  note?: (c: WorkloadCase) => string;
}) {
  return (
    <ul className="border-b border-rule">
      {cases.slice(0, 5).map((c) => (
        <li key={c.case_id} className="flex min-h-14 items-center gap-4 border-t border-rule py-2">
          <div className="min-w-0 flex-1">
            <p className="leading-snug font-bold lg:text-lg">{caseName(c)}</p>
            {note && <p className="line-clamp-1 text-sm text-dim">{note(c)}</p>}
          </div>
          {lanes.map((lane) => {
            const mine = results.filter((r) => r.case_id === c.case_id && r.candidate_id === lane.id);
            const bad = mine.find((r) => r.verdict !== "pass");
            return (
              <span key={lane.id} className="flex w-14 items-center gap-1.5">
                {mine.length > 0 && (
                  <>
                    <LaneTag tag={lane.tag} tone={lane.tone} small />
                    <span className="settle">
                      <VerdictGlyph verdict={bad?.verdict ?? "pass"} size={18} />
                    </span>
                  </>
                )}
              </span>
            );
          })}
        </li>
      ))}
    </ul>
  );
}

const Rows = ({ rows }: { rows: [string, React.ReactNode][] }) => (
  <dl className="border-b border-rule">
    {rows.map(([name, value]) => (
      <div key={name} className="grid grid-cols-[8rem_minmax(0,1fr)] gap-4 border-t border-rule py-2.5">
        <dt className="text-sm leading-6 text-dim">{name}</dt>
        <dd className="min-w-0">{value}</dd>
      </div>
    ))}
  </dl>
);

/** What one moment of the replay says, and the picture that goes with it. */
export function sceneOf(
  report: DemoReport,
  scene: Scene,
  progress: Progress,
): { said: React.ReactNode; shown: React.ReactNode } {
  const { experiment: view, comparison } = report;
  const { results } = progress;
  const lanes = lanesOf(view);
  const proposals = lanes.slice(1);
  const words = modeWords[view.spec.mode];
  const { issue } = view.spec;
  const rehearsal = isRehearsal(view);
  const lane = lanes.find((l) => l.id === scene.candidateId);
  const workload = comparison.cases.find((c) => c.case_id === scene.caseId);
  const planned = comparison.cases.filter((c) => c.origin === "fixed");
  const cleanAfter = (id: string, cases: WorkloadCase[]) =>
    cases.every((c) => {
      const mine = comparison.results.filter((r) => r.candidate_id === id && r.case_id === c.case_id);
      return mine.length > 0 && mine.every((r) => r.verdict === "pass");
    });

  switch (scene.kind) {
    case "bug":
      return {
        said: (
          <Said title="It starts with a bug report.">
            <p>
              {!issue
                ? "The owner typed it in."
                : issue.source === "sprites_connector"
                  ? "Read from GitHub through the Sprites connector."
                  : "Read from a local file, not from GitHub."}
            </p>
          </Said>
        ),
        shown: (
          <blockquote className="border-l-4 border-paper pl-6">
            <p className="figure text-[2rem] sm:text-[2.5rem]">{issue?.title ?? view.spec.goal}</p>
            {issue?.body && <p className="mt-4 line-clamp-5 max-w-[60ch] text-lg">{plainText(issue.body)}</p>}
            {issue && (
              <p className="mt-4 text-sm text-dim">
                Issue {issue.number}, {issue.repo_owner}/{issue.repo_name}
              </p>
            )}
          </blockquote>
        ),
      };
    case "plan":
      return {
        said: (
          <Said title={`There ${proposals.length === 1 ? "is" : "are"} ${word(proposals.length)} plausible ${proposals.length === 1 ? "fix" : "fixes"}.`}>
            <p>
              The tests, the limits and the rule for choosing are fixed now, before anything runs.
              The owner has to approve them.
            </p>
          </Said>
        ),
        shown: (
          <ul className="border-b border-rule">
            {proposals.map((l) => (
              <li key={l.id} className="flex gap-4 border-t border-rule py-3 lg:py-3.5">
                <LaneTag tag={l.tag} tone={l.tone} />
                <div className="min-w-0">
                  <p className="text-lg font-bold">{l.title}</p>
                  <p className={`mt-1 text-dim ${proposals.length > 2 ? "line-clamp-2" : "line-clamp-3"}`}>
                    {l.hypothesis?.approach}
                  </p>
                </div>
              </li>
            ))}
          </ul>
        ),
      };
    case "saved":
      return {
        said: (
          <Said title="The shop is saved once.">
            <p>
              Code, packages and data, frozen at one checkpoint. Every fork starts from here, and
              none of them can change it.
            </p>
          </Said>
        ),
        shown: (
          <div className="border-2 border-paper p-6">
            <p className="figure mb-4 text-[2rem]">One {words.saved}</p>
            <Rows
              rows={[
                ["Checkpoint", <Code key="c">{view.checkpoint?.checkpoint_id ?? view.spec.checkpoint_id ?? "Not recorded"}</Code>],
                ["Name", <Code key="n">{view.template?.name ?? view.checkpoint?.source_sandbox ?? "Not recorded"}</Code>],
                ["Commit", <Code key="g">{shortHash(view.spec.base_commit, 12)}</Code>],
              ]}
            />
          </div>
        ),
      };
    case "forks":
      return {
        said: (
          <Said title={`Each fix gets its own ${words.one}.`}>
            <p>
              {view.spec.mode === "sprites"
                ? "Forked from the same checkpoint, so they start out identical and cannot see each other."
                : "Made from the same checkpoint, so they start out identical."}
            </p>
          </Said>
        ),
        shown: (
          <ul className="border-b border-rule">
            {proposals.map((l) => (
              <li key={l.id} className="flex items-center gap-4 border-t border-rule py-3 lg:py-3.5">
                <LaneTag tag={l.tag} tone={l.tone} />
                <span className="min-w-0">
                  {progress.forked(l.id) ? (
                    <>
                      <span className="block font-mono leading-snug break-all lg:text-xl">
                        {l.worker?.sandbox_name ?? "Name not recorded"}
                      </span>
                      <span className="text-sm text-dim">
                        forked from{" "}
                        <Code>{l.worker?.checkpoint_id ?? "an unknown checkpoint"}</Code>
                      </span>
                    </>
                  ) : (
                    <span className="text-dim">Not forked yet</span>
                  )}
                </span>
              </li>
            ))}
          </ul>
        ),
      };
    case "writing":
      return {
        said: (
          <Said title={rehearsal ? "Here a coding agent would write each fix." : "A coding agent writes each fix."}>
            <p>
              {rehearsal
                ? "This is a rehearsal, so the patches were written by hand beforehand. In a real run an agent works in each fork and never sees the evaluator or its tests."
                : "It sees the bug and the code. It never sees the evaluator or its tests."}
            </p>
          </Said>
        ),
        shown: (
          <ul className="border-b border-rule">
            {proposals.map((l) => (
              <li key={l.id} className="flex gap-4 border-t border-rule py-3 lg:py-3.5">
                <LaneTag tag={l.tag} tone={l.tone} />
                <div className="min-w-0">
                  <p className="text-lg font-bold">{l.title}</p>
                  <p className="mt-1 line-clamp-2 text-dim">{l.hypothesis?.differs_by}</p>
                </div>
              </li>
            ))}
          </ul>
        ),
      };
    case "patch": {
      const text = textFor(report, scene.candidateId);
      return {
        said: (
          <Said title={lane?.patch?.validation?.accepted === false ? `Fix ${lane.tag} is refused.` : `Fix ${lane?.tag} is ready.`}>
            <p className="font-bold text-paper">{lane?.title}</p>
            <p>
              {lane?.author}. {lane?.patch?.lines_added} lines added, {lane?.patch?.lines_removed}{" "}
              removed.
            </p>
            {lane?.patch?.validation?.accepted === false && (
              <p>{(lane.patch.validation.reasons ?? []).join(" ")}</p>
            )}
          </Said>
        ),
        shown: text ? <Excerpt text={text.text} most={12} /> : null,
      };
    }
    case "planned":
      return {
        said: (
          <Said title="The same tests hit every fork.">
            {workload && <p className="line-clamp-4">{describeScenario(workload.params)}</p>}
            <p className="hidden sm:block">The evaluator reads the database itself. It does not trust what the shop says.</p>
          </Said>
        ),
        shown: workload ? (
          <div>
            <p className="mb-3 font-bold lg:mb-5 lg:text-lg">{workload.title}</p>
            <Figures lanes={lanes} workload={workload} results={results} every={comparison.results} trial={scene.trial ?? 1} />
          </div>
        ) : null,
      };
    case "search": {
      const clean = proposals.filter((l) => cleanAfter(l.id, planned));
      const searched = stagesOf(comparison).find((s) => s.id === "search")?.cases ?? [];
      return {
        said: (
          <Said title={clean.length ? `${fixes(clean)} passed every planned test.` : "Now for tests nobody planned."}>
            <p>
              {clean.length ? "So now the evaluator looks for a way to break them. " : ""}
              It picks combinations the plan left out and runs them on every fork.
            </p>
          </Said>
        ),
        shown: (
          <TestList
            cases={searched}
            lanes={proposals}
            results={results}
            note={(c) =>
              c.origin === "memory"
                ? "Taken from an earlier failure"
                : `${c.params.buyers} buyers, ${c.params.initial_stock} in stock`
            }
          />
        ),
      };
    }
    case "broke": {
      const result = comparison.results.find(
        (r) => r.candidate_id === scene.candidateId && r.case_id === scene.caseId && r.verdict === "fail",
      );
      const ledger = result ? ledgerOf(result, workload) : null;
      const broken = result?.invariants.find((i) => i.verdict === "fail");
      const others = proposals.filter((l) => l.id !== scene.candidateId);
      return {
        said: (
          <Said
            title={
              workload?.params.restart_during_auth
                ? "Then the shop crashed in the middle of a payment."
                : `Then: ${workload ? caseName(workload).toLowerCase() : "a test nobody planned"}.`
            }
          >
            <p className="text-paper">
              Fix {lane?.tag} had passed all {planned.length} planned tests.{" "}
              {ledger?.lost
                ? `When the shop came back, ${ledger.lost} of ${ledger.initial} items were gone: not in stock and not sold.`
                : broken
                  ? `Here, ${brokenWords[broken.invariant]}.`
                  : ""}
            </p>
          </Said>
        ),
        shown:
          workload && result ? (
            <div>
              <p className="mb-3 font-bold lg:mb-5 lg:text-lg">{caseName(workload)}</p>
              <Figures
                lanes={[...(lane ? [lane] : []), ...others]}
                workload={workload}
                results={comparison.results}
                every={comparison.results}
                trial={result.trial}
              />
            </div>
          ) : null,
      };
    }
    case "heldout": {
      const held = comparison.cases.filter((c) => c.origin === "heldout");
      const taking = proposals.filter((l) =>
        comparison.results.some((r) => r.candidate_id === l.id && r.origin === "heldout"),
      );
      return {
        said: (
          <Said title="Last, the tests that were written before any fix.">
            <p>
              They stayed sealed until now.
              {taking.length > 0 && ` ${fixes(taking)} ${taking.length === 1 ? "is" : "are"} still in.`}
            </p>
          </Said>
        ),
        shown: (
          <div>
            <TestList cases={held} lanes={taking} results={results} />
            <p className="mt-3 text-sm text-dim">
              Fingerprint in the approved plan <Code>{shortHash(view.spec.heldout_suite_digest, 16)}</Code>
            </p>
          </div>
        ),
      };
    }
    case "decision": {
      const headline = headlineOf(view, comparison);
      const winner = lanes.find((l) => l.id === view.decision?.recommended_candidate);
      const text = textFor(report, winner?.id);
      return {
        said: (
          <Said title={headline?.title ?? "No decision was recorded"}>
            <p>{explain(view, comparison)}</p>
            <p>Nothing was merged. The patch is there to review.</p>
          </Said>
        ),
        shown: text ? (
          <Excerpt text={text.text} most={12} />
        ) : (
          <ul className="space-y-3 text-lg">
            {proposals.map((l) => (
              <li key={l.id} className="flex items-center gap-3">
                <LaneTag tag={l.tag} tone={l.tone} />
                {l.title}
                <VerdictGlyph
                  verdict={
                    view.decision?.candidates.find((c) => c.candidate_id === l.id)?.gate_verdict ?? "unknown"
                  }
                />
              </li>
            ))}
          </ul>
        ),
      };
    }
  }
}

export const textFor = (report: DemoReport, candidateId: string | null | undefined): PatchText | null =>
  (report.patch_texts ?? []).findLast((p) => p.candidate_id === candidateId) ?? null;

