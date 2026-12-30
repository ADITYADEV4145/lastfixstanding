import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { BreakIt } from "@/components/break-it";
import recorded from "@/data/grid.json";
import {
  brokenRules,
  caseOf,
  type Choice,
  daresOf,
  fateOf,
  type Grid,
  type GridTrial,
  headlineFigure,
  RUSH,
  shownTrial,
  trialsOf,
} from "@/lib/grid";

const grid = recorded as unknown as Grid;
const { options } = grid;
const every: Choice[] = options.buyers.flatMap((buyers) =>
  options.orders.flatMap(({ quantity }) =>
    options.repeats.flatMap((repeat) =>
      options.crash.flatMap((crash) =>
        options.processes.map((processes) => ({ buyers, quantity, repeat, crash, processes })),
      ),
    ),
  ),
);

const text = (html: string) =>
  html
    .replace(/<[^>]+>/g, " ")
    .replace(/&#x27;/g, "'")
    .replace(/\s+/g, " ")
    .replace(/ ([.,)])/g, "$1");

describe("the measured grid", () => {
  it("has a test for every choice, except a timeout together with a crash", () => {
    for (const choice of every)
      expect(caseOf(grid, choice) === null, JSON.stringify(choice)).toBe(
        choice.crash && choice.repeat === "after_timeout",
      );
    expect(new Set(every.map((c) => caseOf(grid, c)?.case_id)).size).toBe(grid.cases.length + 1);
  });

  it("holds every trial of every fix, and no other", () => {
    let trials = 0;
    for (const choice of every)
      for (const fix of grid.fixes) {
        const found = trialsOf(grid, choice, fix.fix_id);
        trials += found.length;
        if (caseOf(grid, choice)) expect(found.map((t) => t.trial)).toEqual([1, 2, 3]);
      }
    expect(trials).toBe(grid.results.length);
  });

  it("names a rule and shows a figure whenever something broke", () => {
    for (const choice of every) {
      const workload = caseOf(grid, choice);
      if (!workload) continue;
      for (const { fix_id: id } of grid.fixes) {
        const trials = trialsOf(grid, choice, id);
        const shown = shownTrial(trials);
        const fate = fateOf(trials, grid.trials);
        expect(brokenRules(trials) !== "").toBe(fate === "broke");
        if (fate !== "unmeasured") expect(shown && headlineFigure(shown, workload)).toBeTruthy();
      }
    }
  });

  it("only offers shortcuts that the measurements keep", () => {
    const names = (g: Grid) => daresOf(g).map((d) => d.name);
    expect(names(grid)[0]).toBe("Crash it");
    const kinder: Grid = {
      ...grid,
      results: grid.results.map((r) =>
        r.candidate_id === "one-till" ? { ...r, verdict: "pass" as const, problems: [] } : r,
      ),
    };
    expect(names(kinder)).not.toContain("Break the lock");
  });
});

describe("the fate of a fix", () => {
  const trial = (verdict: GridTrial["verdict"]) => ({ verdict }) as GridTrial;
  it("is broken by one trial and never made up", () => {
    expect(fateOf([trial("pass"), trial("fail"), trial("pass")], 3)).toBe("broke");
    expect(fateOf([trial("pass"), trial("pass"), trial("pass")], 3)).toBe("survived");
    expect(fateOf([trial("pass"), trial("pass")], 3)).toBe("unmeasured");
    expect(fateOf([trial("pass"), trial("infra_error"), trial("pass")], 3)).toBe("unmeasured");
    expect(fateOf([], 3)).toBe("unmeasured");
  });
});

describe("the page", () => {
  const page = text(renderToStaticMarkup(<BreakIt grid={grid} />));

  it("starts with a fix that survives the rush and dies in the crash", () => {
    expect(page).toContain("3 of 4 fixes survive");
    expect(page).toContain("“Take stock, then pay” survives the plain rush and breaks here: stock went missing.");
    expect(page).toContain("Lost 1 of 1");
    expect(page).toContain("Nobody was charged");
  });

  it("says nothing odd", () => {
    expect(page).not.toMatch(/\u2014|undefined|null|NaN|\[object/);
  });

  it("says so when a combination could not be measured", () => {
    const start = caseOf(grid, { ...RUSH, crash: true })?.case_id;
    const cut: Grid = {
      ...grid,
      results: grid.results.map((r) =>
        r.case_id === start && r.candidate_id === "control"
          ? {
              ...r,
              verdict: "infra_error" as const,
              orders_committed: null,
              final_stock: null,
              charges_captured: null,
              infrastructure_error: "the authoriser did not start",
            }
          : r,
      ),
    };
    const shown = text(renderToStaticMarkup(<BreakIt grid={cut} />));
    expect(shown).toContain("Could not be measured");
    expect(shown).toContain("the authoriser did not start");
  });
});
