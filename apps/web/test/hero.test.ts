import { expect, it } from "vitest";
import { firstOf, frames, last, steps } from "@/components/hero/frames";
import grid from "@/data/grid.json";

const first = (caseId: string, fix: string) => {
  const found = grid.results.find((r) => r.case_id === caseId && r.candidate_id === fix && r.trial === 1);
  if (!found) throw new Error(`no result for ${fix} in ${caseId}`);
  return found;
};

it("the picture on the first page shows counts that were measured", () => {
  const [taken, held, till] = last.said;
  expect(first("15-buyers-one-each", "control").orders_committed, "15 sold").toBe(15);
  for (const fix of ["take-then-pay", "hold-then-confirm", "one-till"])
    expect(first("15-buyers-one-each", fix).orders_committed, "Sold 1, had 1").toBe(1);
  expect(held).toBe(`Sold ${first("15-buyers-one-each-crash", "hold-then-confirm").orders_committed}, had 1`);
  expect(till).toBe(`Sold ${first("15-buyers-one-each-two-processes", "one-till").orders_committed}, had 1`);
  const lost = first("15-buyers-one-each-crash", "take-then-pay");
  expect([taken, lost.orders_committed, lost.final_stock]).toEqual(["Shirt gone, nobody got it", 0, 0]);
});

it("every part of the story has its pictures, in order", () => {
  expect(frames.map((f) => f.step)).toEqual(frames.map((f) => f.step).sort());
  steps.forEach((_, i) => expect(firstOf(i + 1)).toBeGreaterThanOrEqual(0));
  expect(last.looks).toEqual(["dead", "win", "dead"]);
});
