import type { Bout, Grave } from "@/api/types";
import type { CaseOrigin, DemoReport, InvariantId } from "@/api/types";
import { sentence } from "./format";
import { patchHref, recordHref } from "./tabs";

/** The page labels a rehearsal itself, so the word in front of the name would say it twice. */
export const nameOf = (title: string, rehearsal: boolean): string =>
  rehearsal ? sentence(title.replace(/^rehearsal:\s*/i, "")) : title;

// The evaluator names a test after everything in it. The first match is what the epitaph tells.
const happenings: [RegExp, string][] = [
  [/\b(crash|dies|restart)/i, "Then the shop crashed during a payment."],
  [/\bgive up\b/i, "Then the buyers lost patience and asked again."],
  [/\b(overlapping|repeated)\b/i, "Then the same request came more than once."],
  [/\bdeclin/i, "Then a card was declined."],
  [/\b(authoriser errors|outage)\b/i, "Then the payment service failed."],
  [/\bmulti-unit\b/i, "Then somebody wanted more than one."],
  [/\b(processes|workers)\b/i, "Then the shop ran in several processes at once."],
];

const otherwise: Record<Exclude<CaseOrigin, "fixed">, string> = {
  generated: "Then came a test that was not in the plan.",
  memory: "Then an old failure came back.",
  heldout: "Then came the final exam.",
};

const lastWords: Record<InvariantId, string> = {
  stock_never_negative: "It died owing stock.",
  sales_within_stock: "It sold what it did not have.",
  stock_reconciles: "Its stock and its orders told different stories.",
  idempotent_requests: "It heard one request and wrote several orders.",
  no_orphan_order: "It left an order that nobody had placed.",
  charges_match_orders: "Its orders and its charges were not on speaking terms.",
  responses_truthful: "What it told a buyer was not true.",
};

/** What stands on a gravestone. Every sentence follows from a recorded field and nothing else. */
export function epitaphOf(grave: Grave): string {
  const { passed_planned: passed, planned, origin, case_title: test, invariant } = grave;
  const life =
    planned === 0
      ? "No planned tests are on its record."
      : `Passed ${passed === 0 ? "none" : passed} of ${planned} planned tests.`;
  const end =
    origin === "fixed"
      ? `The death certificate says \u201c${test}\u201d.`
      : (happenings.find(([pattern]) => pattern.test(test))?.[1] ?? otherwise[origin]);
  return `${life} ${end} ${lastWords[invariant]}`;
}

export const boutWords: Record<Bout["outcome"], string> = {
  crowned: "Crowned",
  defended: "Defended",
  dethroned: "Dethroned",
  undecided: "Undecided",
};

export function boutStory(bout: Bout): string {
  const quoted = (title: string | null) => title && `\u201c${nameOf(title, bout.rehearsal)}\u201d`;
  const before = quoted(bout.champion_before);
  const after = quoted(bout.champion_after);
  const challenger = quoted(bout.challenger);
  if (before && !after) return `${before} lost the title, and nobody took it.`;
  switch (bout.outcome) {
    case "crowned":
      return after ? `${after} took the empty title.` : "Somebody won, but the name is not recorded.";
    case "defended":
      return `${after ?? "The champion"} kept the title${challenger ? ` against ${challenger}` : ""}.`;
    case "dethroned":
      return `${after ?? "Another fix"} took the title from ${before ?? "the champion"}.`;
    case "undecided":
      return after ? `Nobody won. ${after} stays champion.` : "Nobody won. The title stays empty.";
  }
}

/** Only one run is published in full, so most entries have no page of their own to lead to. */
const isPublished = (demo: DemoReport | null, experimentId: string): demo is DemoReport =>
  demo?.experiment.spec.experiment_id === experimentId;

export function graveHref(grave: Grave, demo: DemoReport | null): string | null {
  if (!isPublished(demo, grave.experiment_id)) return null;
  const { cases, results } = demo.comparison;
  const kept =
    cases.some((c) => c.case_id === grave.case_id) &&
    results.some((r) => r.case_id === grave.case_id && r.candidate_id === grave.candidate_id);
  return kept ? recordHref("/evidence", { tab: "replay", case: grave.case_id }) : null;
}

export const championHref = (
  champion: { experiment_id: string; candidate_id: string },
  demo: DemoReport | null,
): string | null =>
  isPublished(demo, champion.experiment_id) ? patchHref("/evidence", champion.candidate_id) : null;

export const boutHref = (bout: Bout, demo: DemoReport | null): string | null =>
  isPublished(demo, bout.experiment_id) ? recordHref("/evidence", { tab: "comparison" }) : null;
