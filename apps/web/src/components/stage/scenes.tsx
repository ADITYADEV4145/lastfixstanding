import type { CaseResult, DemoReport, PatchText, WorkloadCase } from "@/api/types";
import { explain, headlineOf } from "@/lib/decision";
import { type DiffFile, parseDiff } from "@/lib/diff";
import { joinWords, MINUS, opening, plainText, shortHash } from "@/lib/format";
import { type Lane, lanesOf } from "@/lib/lanes";
import { figureOf, ledgerOf } from "@/lib/outcomes";
import { isRehearsal } from "@/lib/provenance";
import type { Scene } from "@/lib/replay";
import { type Run, worstOf } from "@/lib/run";
import { brokenWords, caseName, describeScenario, modeWords, scenarioFacts } from "@/lib/words";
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
      <p className="figure text-head-m text-balance sm:text-head-l lg:text-head-xl low:text-head-l">
        {title}
      </p>
      {children && (
        <div className="mt-2 max-w-[50ch] space-y-2 text-dim lg:mt-4 lg:text-lead low:mt-2 low:text-body">
          {children}
        </div>
      )}
    </div>
  );
}

/** How many lines to show so that the last one closes a statement and nothing stays open. */
function restingPlace(lines: DiffFile["hunks"][number]["lines"], most: number): number {
  if (lines.length <= most) return lines.length;
  let open = 0;
  let best = 0;
  for (const [i, { kind, text }] of lines.slice(0, most).entries()) {
    if (kind !== "remove") open += (text.match(/[([{]/g) ?? []).length - (text.match(/[)\]}]/g) ?? []).length;
    if (open === 0 && text.trim() && !/[:,(\\]$/.test(text.trimEnd())) best = i + 1;
  }
  return best > most / 2 ? best : most;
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
  const part = lines.slice(start, start + restingPlace(lines.slice(start), most));
  const margin = Math.min(...part.filter((l) => l.text.trim()).map((l) => l.text.search(/\S/)));
  return { path: best.file.path, lines: part.map((l) => ({ ...l, text: l.text.slice(margin) })) };
}

export function Excerpt({ text, most }: { text: string; most?: number }) {
  const part = excerptOf(parseDiff(text), most);
  if (!part) return null;
  return (
    <figure className="min-w-0">
      <figcaption className="mb-2 text-note text-dim">
        <Code>{part.path}</Code>
      </figcaption>
      <pre className="overflow-hidden font-mono text-note max-lg:in-data-scene:max-h-60 low:in-data-scene:max-h-[12.5rem]">
        {part.lines.map((line, i) => (
          <span
            key={i}
            className={`block pr-2 pl-[calc(2ch+0.5rem)] -indent-[2ch] break-words whitespace-pre-wrap ${
              line.kind === "add" ? "bg-added" : line.kind === "remove" ? "bg-removed" : "text-dim"
            }`}
          >
            {line.kind === "add" ? "+" : line.kind === "remove" ? MINUS : " "} {hang(line.text)}
          </span>
        ))}
      </pre>
    </figure>
  );
}

/** Keeps the indentation of a line when it wraps. At full width, rounding can push it below its sign. */
function hang(text: string) {
  const deep = text.search(/\S/);
  return deep <= 0 ? (
    text || " "
  ) : (
    <span className="inline-block w-[calc(100%-1px)] indent-0 align-top" style={{ paddingLeft: `${deep}ch` }}>
      {text.trimStart()}
    </span>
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
  /** Results that have arrived at this moment, and every result there will be, for one shared scale. */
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
    <ul className={lanes.length > 3 ? "space-y-1" : "space-y-2 lg:space-y-4 low:space-y-1"}>
      {lanes.map((lane) => {
        const result = pick(lane);
        const figure = result ? figureOf(result, workload) : null;
        const ledger = result ? ledgerOf(result, workload) : null;
        const known = ledger && ledger.initial !== null && ledger.sold !== null;
        return (
          <li
            key={lane.id}
            className={`grid min-h-12 grid-cols-[2rem_minmax(0,1fr)_8.75rem] items-center gap-x-3 lg:grid-cols-[2rem_minmax(0,1fr)_18.5rem] lg:gap-x-5 ${
              lanes.length > 3 ? "lg:min-h-[3.75rem] low:min-h-12" : "lg:min-h-20 low:min-h-14"
            }`}
          >
            <LaneTag tag={lane.tag} tone={lane.tone} size="lg" />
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
                      ? "text-head-m text-fail lg:text-head-xl low:text-head-l"
                      : "text-head-s lg:text-head-l low:text-head-m"
                  }`}
                  style={{ "--at": 700 } as React.CSSProperties}
                >
                  {figure?.text}
                </p>
              </>
            ) : (
              <p className="text-note text-dim">{result ? "Not measured" : "Waiting"}</p>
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
        <li key={c.case_id} className="flex min-h-12 items-center gap-3 border-t border-rule py-1.5 lg:gap-4 low:min-h-9 low:py-1">
          <div className="min-w-0 flex-1">
            <p className="leading-5 font-bold">{caseName(c)}</p>
            {note && <p className="hidden text-note text-dim lg:block low:hidden">{note(c)}</p>}
          </div>
          {lanes.map((lane) => {
            const mine = results.filter((r) => r.case_id === c.case_id && r.candidate_id === lane.id);
            const worst = worstOf(mine.map((r) => r.verdict));
            return (
              <span key={lane.id} className="flex w-12 items-center gap-1.5 lg:w-14">
                {worst && (
                  <>
                    <LaneTag tag={lane.tag} tone={lane.tone} size="sm" />
                    <span className="settle">
                      <VerdictGlyph verdict={worst} size={18} />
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
        <dt className="text-note leading-6 text-dim">{name}</dt>
        <dd className="min-w-0">{value}</dd>
      </div>
    ))}
  </dl>
);

/** What one moment of the replay says, and the picture that goes with it. */
export function sceneOf(
  report: DemoReport,
  scene: Scene,
  run: Run,
): { said: React.ReactNode; shown: React.ReactNode } {
  const { experiment: view, comparison } = report;
  const { results } = run;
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
          <blockquote>
            <p className="figure text-head-m lg:text-head-l">{issue?.title ?? view.spec.goal}</p>
            {issue?.body && <p className="mt-3 max-w-[60ch] lg:text-lead">{opening(plainText(issue.body), 240)}</p>}
            {issue && (
              <p className="mt-4 text-note text-dim">
                From issue {issue.number} in {issue.repo_owner}/{issue.repo_name}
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
              <li key={l.id} className="flex gap-4 border-t border-rule py-3 low:py-2">
                <LaneTag tag={l.tag} tone={l.tone} />
                <div className="min-w-0">
                  <p className="text-lead font-bold low:text-body">{l.title}</p>
                  <p className="text-note text-dim lg:text-body low:text-note">{opening(l.hypothesis?.approach ?? "", 110)}</p>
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
          <div className="border-2 border-paper p-4 lg:p-6 low:p-4">
            <p className="figure mb-3 text-head-m">One {words.saved}</p>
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
              <li key={l.id} className="flex items-center gap-4 border-t border-rule py-3 low:py-2">
                <LaneTag tag={l.tag} tone={l.tone} />
                <span className="min-w-0">
                  {run.lanes.find((x) => x.lane.id === l.id)?.written ? (
                    <>
                      <span className="block font-mono break-all lg:text-lead">
                        {l.worker?.sandbox_name ?? "Name not recorded"}
                      </span>
                      <span className="text-note text-dim">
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
                ? "This is a rehearsal, so the fixes were prepared in advance. In a real run an agent works in each fork."
                : view.spec.mode === "sprites"
                  ? "It sees the bug and the code. It never sees the evaluator or its tests."
                  : "It sees the bug and the code. The evaluator is a separate program, but local copies are not isolated from each other."}
            </p>
          </Said>
        ),
        shown: (
          <ul className="border-b border-rule">
            {proposals.map((l) => (
              <li key={l.id} className="flex gap-4 border-t border-rule py-3 low:py-2">
                <LaneTag tag={l.tag} tone={l.tone} />
                <div className="min-w-0">
                  <p className="text-lead font-bold low:text-body">{l.title}</p>
                  <p className="text-note text-dim lg:text-body low:text-note">{opening(l.hypothesis?.differs_by ?? "", 110)}</p>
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
            {workload && <p>{describeScenario(workload.params)}</p>}
            <p className="hidden sm:block">The evaluator reads the database itself.</p>
          </Said>
        ),
        shown: workload ? (
          <div>
            <p className="mb-3 text-note text-dim lg:text-body low:mb-1">{scenarioFacts(workload.params)}</p>
            <Figures lanes={lanes} workload={workload} results={results} every={comparison.results} trial={scene.trial ?? 1} />
          </div>
        ) : null,
      };
    case "search": {
      const clean = proposals.filter((l) => cleanAfter(l.id, planned));
      const searched = run.columns.filter((c) => c.stage === "search").map((c) => c.workload);
      return {
        said: (
          <Said title={clean.length ? `${fixes(clean)} passed every planned test.` : "Now for tests that were not in the plan."}>
            <p>
              {clean.length ? "Then come" : "These are"} scenarios the plan left out, chosen from what was tested so
              far. The search never looks at the patches.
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
                : scenarioFacts(c.params)
            }
          />
        ),
      };
    }
    case "broke": {
      const result = comparison.results.find(
        (r) =>
          r.candidate_id === scene.candidateId &&
          r.case_id === scene.caseId &&
          r.verdict === "fail" &&
          (scene.trial === undefined || r.trial === scene.trial),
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
                : `Then: ${workload ? caseName(workload).toLowerCase() : "a test that was not in the plan"}.`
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
              <p className="mb-3 text-note text-dim lg:text-body low:mb-1">
                {caseName(workload)}. {scenarioFacts(workload.params)}
              </p>
              <Figures
                lanes={[...(lane ? [lane] : []), ...others]}
                workload={workload}
                results={results}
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
              {view.spec.mode === "sprites"
                ? "No agent ever saw them."
                : "The approved plan holds their fingerprint, so they are the same tests as then."}
              {taking.length > 0 && ` ${fixes(taking)} ${taking.length === 1 ? "is" : "are"} still in.`}
            </p>
          </Said>
        ),
        shown: (
          <div>
            <TestList cases={held} lanes={taking} results={results} />
            <p className="mt-2 text-note text-dim low:hidden">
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
            <p className="hidden lg:block low:hidden">Nothing was merged. The patch is there to review.</p>
          </Said>
        ),
        shown: text ? (
          <Excerpt text={text.text} most={12} />
        ) : (
          <ul className="space-y-3 text-lead">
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

