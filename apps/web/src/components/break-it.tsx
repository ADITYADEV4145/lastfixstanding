"use client";

import { useEffect, useId, useState } from "react";
import type { WorkloadCase } from "@/api/types";
import { useLoad } from "@/hooks/use-load";
import { useMedia } from "@/hooks/use-media";
import { parseDiff } from "@/lib/diff";
import { formatMoment, MINUS, plural, sentence, shortHash, tidy } from "@/lib/format";
import {
  brokenRules,
  caseOf,
  type Choice,
  daresOf,
  type Fate,
  fateOf,
  type Grid,
  type GridFix,
  type GridTrial,
  headlineFigure,
  replayCommand,
  RUSH,
  shownTrial,
  trialsOf,
} from "@/lib/grid";
import { ledgerOf, outcomesOf } from "@/lib/outcomes";
import { describeScenario, invariantWords, spell, verdictWords } from "@/lib/words";
import { VerdictGlyph } from "./glyphs";
import { Diff } from "./record/patch-viewer";
import { Shelf } from "./shelf";
import { Code, Command, Facts, Loading, Problem } from "./states";

const ideas: Record<string, string> = {
  control: "The shop as it was",
  "take-then-pay": "Takes the item, then asks for the money",
  "hold-then-confirm": "Sets the item aside while the buyer pays",
  "one-till": "One buyer at a time, by a lock in memory",
  "pay-then-refund": "Charges everyone, then refunds the losers",
};

const fates: Record<Fate, { word: string; verdict: "pass" | "fail" | "unknown" }> = {
  survived: { word: "Survived", verdict: "pass" },
  broke: { word: "Broke", verdict: "fail" },
  unmeasured: { word: "Could not be measured", verdict: "unknown" },
};

const same = (a: Choice, b: Choice) =>
  (Object.keys(a) as (keyof Choice)[]).every((key) => a[key] === b[key]);

function Pick<T>({
  legend,
  options,
  value,
  onPick,
}: {
  legend: string;
  options: { value: T; label: string; off?: boolean }[];
  value: T;
  onPick: (value: T) => void;
}) {
  const name = useId();
  return (
    <fieldset className="min-w-0">
      <legend className="mb-1 text-note text-dim">{legend}</legend>
      <div className="flex">
        {options.map((option) => (
          <label
            key={option.label}
            className="flex min-h-11 min-w-11 cursor-pointer items-center justify-center border border-edge bg-white px-3 text-center leading-5 first:rounded-l-[0.7rem] last:rounded-r-[0.7rem] not-first:border-l-0 hover:bg-raise has-checked:bg-paper has-checked:text-ink has-disabled:cursor-not-allowed has-disabled:bg-transparent has-disabled:text-dim has-disabled:line-through has-focus-visible:z-10 has-focus-visible:outline-2 has-focus-visible:outline-offset-2 has-focus-visible:outline-paper"
          >
            <input
              type="radio"
              name={name}
              className="sr-only"
              checked={option.value === value}
              disabled={option.off}
              onChange={() => onPick(option.value)}
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

function Controls({ grid, choice, onChange }: { grid: Grid; choice: Choice; onChange: (choice: Choice) => void }) {
  const { options } = grid;
  const set = <K extends keyof Choice>(key: K) => (value: Choice[K]) => onChange({ ...choice, [key]: value });
  const offered = (part: Partial<Choice>) => caseOf(grid, { ...choice, ...part }) !== null;
  const repeats = { none: "Once", concurrent: "Twice at once", after_timeout: "Again after a timeout" };
  return (
    <div className="flex flex-wrap gap-x-6 gap-y-4">
      <Pick
        legend="Buyers"
        value={choice.buyers}
        onPick={set("buyers")}
        options={options.buyers.map((n) => ({ value: n, label: String(n) }))}
      />
      <Pick
        legend="Each wants"
        value={choice.quantity}
        onPick={set("quantity")}
        options={options.orders.map((o) => ({
          value: o.quantity,
          label: `${plural(o.quantity, "item")}, ${o.initial_stock} in stock`,
        }))}
      />
      <Pick
        legend="Each request is sent"
        value={choice.repeat}
        onPick={set("repeat")}
        options={options.repeats.map((r) => ({ value: r, label: repeats[r], off: !offered({ repeat: r }) }))}
      />
      <Pick
        legend="Crash"
        value={choice.crash}
        onPick={set("crash")}
        options={options.crash.map((c) => ({ value: c, label: c ? "During a payment" : "None", off: !offered({ crash: c }) }))}
      />
      <Pick
        legend="Server processes"
        value={choice.processes}
        onPick={set("processes")}
        options={options.processes.map((n) => ({ value: n, label: String(n) }))}
      />
    </div>
  );
}

function Passed({ trials, wanted, bare = false }: { trials: GridTrial[]; wanted: number; bare?: boolean }) {
  const fate = fates[fateOf(trials, wanted)];
  const passed = trials.filter((t) => t.verdict === "pass").length;
  return (
    <span className="flex items-start gap-2">
      <span className="mt-1">
        <VerdictGlyph verdict={fate.verdict} />
      </span>
      <span>
        <span className={bare ? "sr-only" : "block font-bold"}>{fate.word}</span>{" "}
        <span className={bare ? "text-dim" : "block text-note text-dim"}>
          {passed} of {wanted}
          <span className="sr-only"> trials passed</span>
        </span>
      </span>
    </span>
  );
}

function What({ trials, workload }: { trials: GridTrial[]; workload: WorkloadCase }) {
  const shown = shownTrial(trials);
  if (!shown) return null;
  const { sold, charges } = ledgerOf(shown, workload);
  const figure = headlineFigure(shown, workload);
  const failed = trials.filter((t) => t.verdict === "fail").length;
  const rules = brokenRules(trials);
  if (!figure || sold === null)
    return <span className="text-dim">{shown.infrastructure_error ?? "Nothing could be read afterwards"}</span>;
  return (
    <span>
      <span className={`figure block text-head-s ${failed ? "text-fail" : ""}`}>{figure}</span>
      <span className="block text-note">
        {rules && `${sentence(rules)}${failed < trials.length ? `, in ${failed} of ${trials.length} trials` : ""}. `}
        <span className="text-dim">
          {charges === null ? "Charges not measured" : charges === 0 ? "Nobody was charged" : `${plural(charges, "buyer")} charged`}.
        </span>
      </span>
    </span>
  );
}

function Trials({ trials, workload }: { trials: GridTrial[]; workload: WorkloadCase }) {
  return (
    <div tabIndex={0} role="region" aria-label="Every trial" className="overflow-x-auto">
      <table className="w-full min-w-[34rem] border-collapse text-left text-note">
        <thead>
          <tr className="align-bottom text-dim">
            {["Trial", "Seed", "Result", "Sold", "Left", "Charged", "Buyers were told"].map((name) => (
              <th key={name} scope="col" className="pr-4 pb-2 font-normal">
                {name}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {trials.map((t) => {
            const { sold, left, charges } = ledgerOf(t, workload);
            return (
              <tr key={t.trial} className="border-t border-rule align-top [&>*]:py-2 [&>*]:pr-4">
                <th scope="row" className="font-normal">
                  {t.trial}
                </th>
                <td>{t.seed}</td>
                <td>
                  <span className="flex items-center gap-2 whitespace-nowrap">
                    <VerdictGlyph verdict={t.verdict} size={12} />
                    {verdictWords[t.verdict]}
                  </span>
                </td>
                {[sold, left, charges].map((n, i) => (
                  <td key={i}>{n === null ? "Not measured" : n < 0 ? `${MINUS}${-n}` : n}</td>
                ))}
                <td>
                  {outcomesOf(t)
                    .map((o) => `${o.count} ${o.label}`)
                    .join(", ") || "Not measured"}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Seen({ trials }: { trials: GridTrial[] }) {
  const shown = shownTrial(trials);
  if (!shown || shown.problems.length === 0) return null;
  return (
    <div>
      <h4 className="font-bold">What the evaluator saw in trial {shown.trial}</h4>
      <ul className="mt-1 text-note">
        {shown.problems.map((p) => (
          <li key={p.invariant} className="flex items-start gap-2 py-1">
            <span className="mt-1">
              <VerdictGlyph verdict={p.verdict} size={12} />
            </span>
            <span>
              <span className="block font-bold">{invariantWords[p.invariant]}</span>
              <span className="block text-dim">{sentence(tidy(p.observed))}</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Evidence({ grid, fix, trials, workload }: { grid: Grid; fix: GridFix; trials: GridTrial[]; workload: WorkloadCase }) {
  const p = workload.params;
  const settings = [
    `${plural(p.buyers ?? 0, "buyer")}, ${p.quantity} each, ${p.initial_stock} in stock`,
    `${plural(p.server_workers ?? 1, "process", "processes")}`,
    `payment answers after ${p.auth_latency_ms} ms`,
    p.auth_hold_for ? `held until ${plural(p.auth_hold_for, "request")} wait, for half a second at most` : null,
  ].filter(Boolean);
  return (
    <div className="space-y-6 border-t border-rule py-5">
      <div className="grid grid-cols-1 gap-x-12 gap-y-6 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <div className="min-w-0 space-y-5">
          <Trials trials={trials} workload={workload} />
          <Seen trials={trials} />
        </div>
        <Facts
          rows={[
            ["Test", <Code key="t">{workload.case_id}</Code>],
            ["Settings", `${sentence(settings.join(", "))}.`],
            [
              "Requests",
              <span key="r">
                The same for every fix, fingerprints{" "}
                <Code>{(grid.workload_digests[workload.case_id] ?? []).map((d) => shortHash(d)).join(" ")}</Code>
              </span>,
            ],
            [
              "Measured",
              <span key="m">
                {formatMoment(grid.finished_at)}, on {grid.machine}, at commit <Code>{shortHash(grid.source_commit)}</Code>,
                by evaluator <Code>{grid.evaluator_version}</Code>
              </span>,
            ],
          ]}
        />
      </div>
      <div>
        <h4 className="font-bold">Run exactly this again</h4>
        <Command>{replayCommand(workload.case_id, fix.fix_id)}</Command>
        <p className="mt-1 text-note text-dim">
          In a checkout of the repository. It takes a few seconds and compares the result with this one.
          A single trial can end differently where a collision depends on timing, as with the lock.
        </p>
      </div>
      {fix.patch ? (
        <details>
          <summary className="flex min-h-11 flex-wrap items-center">
            <span className="font-bold">The patch</span>
            <span className="text-note text-dim">
              {fix.lines_added} lines added, {fix.lines_removed} removed
            </span>
          </summary>
          <p className="mb-3 text-note text-dim">
            SHA-256 <Code>{fix.sha256}</Code>
          </p>
          <Diff files={parseDiff(fix.patch)} />
        </details>
      ) : (
        <p className="text-note text-dim">There is no patch here. This is the shop with its bug.</p>
      )}
    </div>
  );
}

const columns =
  "lg:grid-cols-[minmax(15rem,1.2fr)_7rem_8.5rem_minmax(17rem,1.3fr)_minmax(15rem,1.1fr)_1rem]";

function Row({
  grid,
  fix,
  choice,
  workload,
  open,
  onToggle,
}: {
  grid: Grid;
  fix: GridFix;
  choice: Choice;
  workload: WorkloadCase;
  open: boolean;
  onToggle: () => void;
}) {
  const panel = useId();
  const trials = trialsOf(grid, choice, fix.fix_id);
  const shown = shownTrial(trials);
  const { initial, sold, lost } = shown ? ledgerOf(shown, workload) : { initial: null, sold: null, lost: 0 };
  const rush = same(choice, RUSH);
  return (
    <li data-fix={fix.fix_id} className={`border-t border-rule ${fix.patch && fateOf(trials, grid.trials) === "broke" ? "bg-fail-deep" : ""}`}>
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panel}
        onClick={onToggle}
        className={`relative grid w-full grid-cols-2 items-start gap-x-5 gap-y-3 px-3 py-4 text-left lg:py-3 ${columns}`}
      >
        <span className="max-lg:col-span-2 max-lg:pr-6">
          <span className="block leading-snug font-bold">{fix.title}</span>
          <span className="block text-note text-dim">{ideas[fix.fix_id]}</span>
        </span>
        <span>
          <span className="block text-note text-dim lg:sr-only">Plain rush</span>
          {rush ? <span className="text-dim">This is it</span> : <Passed trials={trialsOf(grid, RUSH, fix.fix_id)} wanted={grid.trials} bare />}
        </span>
        <span>
          <span className="block text-note text-dim lg:sr-only">Your test</span>
          <Passed trials={trials} wanted={grid.trials} />
        </span>
        <span key={workload.case_id} className="block">
          {initial !== null && sold !== null && <Shelf initial={initial} sold={sold} lost={lost} start={0} columns={12} />}
        </span>
        <What trials={trials} workload={workload} />
        <span className="absolute top-6 right-4 lg:static lg:mt-1.5" aria-hidden="true">
          <span className={`chevron block ${open ? "rotate-90" : ""}`} />
        </span>
      </button>
      <div id={panel} hidden={!open} className="bg-ink px-3">
        {open && <Evidence grid={grid} fix={fix} trials={trials} workload={workload} />}
      </div>
    </li>
  );
}

function verdictOn(grid: Grid, choice: Choice): { title: string; detail: string } {
  const fixes = grid.fixes.slice(1).map((fix) => {
    const trials = trialsOf(grid, choice, fix.fix_id);
    return { fix, trials, fate: fateOf(trials, grid.trials), before: fateOf(trialsOf(grid, RUSH, fix.fix_id), grid.trials) };
  });
  const alive = fixes.filter((f) => f.fate === "survived").length;
  const fell = fixes.filter((f) => f.fate === "broke" && f.before === "survived");
  const title = `${alive} of ${fixes.length} fixes ${alive === 1 ? "survives" : "survive"}`;
  const [only] = fell;
  if (!only || same(choice, RUSH)) return { title, detail: "" };
  return {
    title,
    detail:
      fell.length === 1
        ? `\u201c${only.fix.title}\u201d survives the plain rush and breaks here: ${brokenRules(only.trials)}.`
        : `${sentence(spell(fell.length))} that survive the plain rush break here.`,
  };
}

export function BreakIt({ grid }: { grid: Grid }) {
  const dares = daresOf(grid);
  const [choice, setChoice] = useState<Choice>(dares[0]?.choice ?? RUSH);
  const [open, setOpen] = useState<string | null>(null);
  // On a phone the choices would push the result off the screen.
  const roomy = useMedia("(min-width: 48rem)");
  const workload = caseOf(grid, choice);
  if (!workload) return null;
  const { title, detail } = verdictOn(grid, choice);
  const controls = (
    <>
      <Controls grid={grid} choice={choice} onChange={setChoice} />
      <p className="mt-2 min-h-5 text-note text-dim">
        {(choice.crash || choice.repeat === "after_timeout") &&
          "A timeout and a crash are not offered together, because the evaluator could not tell one from the other."}
      </p>
    </>
  );
  return (
    <>
      <div className="mt-6 flex flex-wrap gap-2" role="group" aria-label="Tests to start with">
        {[{ name: "Plain rush", choice: RUSH }, ...dares].map((dare) => (
          <button
            key={dare.name}
            type="button"
            aria-pressed={same(dare.choice, choice)}
            onClick={() => setChoice(dare.choice)}
            className="button aria-pressed:border-paper aria-pressed:bg-raise"
          >
            {dare.name}
          </button>
        ))}
      </div>
      {roomy ? (
        <div className="mt-4">{controls}</div>
      ) : (
        <details className="mt-2">
          <summary className="flex min-h-11 items-center">Change the test yourself</summary>
          <div className="mt-2">{controls}</div>
        </details>
      )}
      <div aria-live="polite" className="mt-4">
        <h3 className="figure text-head-m">{title}</h3>
        <p className="mt-1 max-w-[96ch]">
          {detail} <span className="text-dim">{describeScenario(workload.params)}</span>
        </p>
      </div>
      <div className="mt-4">
        <div aria-hidden="true" className={`hidden gap-x-5 px-3 pb-2 text-note text-dim lg:grid ${columns}`}>
          <span>Fix</span>
          <span>Plain rush</span>
          <span>Your test</span>
          <span>The shelf afterwards</span>
          <span>What happened</span>
        </div>
        <ul className="border-b border-rule">
          {grid.fixes.map((fix) => (
            <Row
              key={fix.fix_id}
              grid={grid}
              fix={fix}
              choice={choice}
              workload={workload}
              open={open === fix.fix_id}
              onToggle={() => setOpen(open === fix.fix_id ? null : fix.fix_id)}
            />
          ))}
        </ul>
      </div>
      <p className="mt-3 max-w-[80ch] text-note text-dim">
        A fix survives when every rule holds in all {grid.trials} trials. The plain rush is {RUSH.buyers} buyers, one
        item, no repeat and no crash. The picture shows the first trial that broke, or else the first trial. Open a row
        for its trials, patch and the command that measures it again.
      </p>
    </>
  );
}

const loadGrid = () => import("@/data/grid.json").then((file) => file.default as unknown as Grid);

export function BreakItSection() {
  const { data, error, reload } = useLoad("grid", loadGrid);
  useEffect(() => {
    // The section arrives after the browser has looked for the address after the #.
    if (data && location.hash === "#break") document.getElementById("break")?.scrollIntoView();
  }, [data]);
  return (
    <section id="break" aria-labelledby="break-title" className="page scroll-mt-12 max-sm:scroll-mt-24">
      <h2 id="break-title" className="figure text-head-l">
        Try to break it
      </h2>
      <p className="mt-3 max-w-[96ch]">
        Choose what the shop has to go through and see which fixes are left. These results were measured ahead of time
        on one machine, with four fixes prepared in advance, and nothing runs when you click.
      </p>
      {data ? (
        <BreakIt grid={data} />
      ) : error ? (
        <div className="mt-6">
          <Problem error={error} retry={reload} />
        </div>
      ) : (
        <div className="min-h-screen">
          <Loading what="the measurements" />
        </div>
      )}
    </section>
  );
}
