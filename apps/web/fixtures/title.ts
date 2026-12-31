import type { Bout, Challenge, Grave, TitleView } from "../src/api/types.ts";
import { cases, SENTINEL } from "./build.ts";

const day = (n: number, minute = 0) => new Date(Date.UTC(2026, 11, n, 9, minute)).toISOString();

const grave = (
  title: string,
  test: keyof typeof cases,
  what: Pick<Grave, "at" | "passed_planned" | "invariant" | "observed"> & Partial<Grave>,
): Grave => ({
  experiment_id: `exp_sample_title_${test}`,
  candidate_id: `sample-${test}`,
  title: `Rehearsal: ${title}`,
  mode: "fake",
  rehearsal: true,
  planned: 7,
  case_id: cases[test].case_id,
  case_title: cases[test].title,
  origin: cases[test].origin,
  ...what,
});

const bout = (experiment_id: string, at: string, what: Omit<Bout, "experiment_id" | "at" | "mode" | "rehearsal">): Bout => ({
  experiment_id,
  at,
  mode: "fake",
  rehearsal: true,
  ...what,
});

const lease = "Rehearsal: reserve with a time limit";
const queue = "Rehearsal: sample fix that serves one buyer at a time";
const refunds = "Rehearsal: sample fix that refunds the late buyers";

const graves: Grave[] = [
  grave("take the stock in one statement", "crash", {
    experiment_id: "exp_sample_win",
    candidate_id: "atomic-decrement",
    at: day(30, 7),
    passed_planned: 7,
    invariant: "stock_reconciles",
    observed: "stock 1 plus confirmed 0 is 1",
  }),
  grave("sample fix that serves one buyer at a time", "flashTwo", {
    at: day(29),
    passed_planned: 6,
    invariant: "sales_within_stock",
    observed: "2 orders for 1 item",
  }),
  grave("sample fix that remembers nothing", "memory", {
    at: day(28),
    passed_planned: 7,
    invariant: "idempotent_requests",
    observed: "2 requests have several orders, up to 2 each",
  }),
];

const full: TitleView = {
  champion: {
    experiment_id: "exp_sample_win",
    candidate_id: "leased-reservation",
    title: lease,
    patch_id: "pat_sample_leased-reservation",
    patch_sha256: "c4".repeat(32),
    mode: "fake",
    rehearsal: true,
    since: day(28),
    defences: 2,
  },
  bouts: [
    bout("exp_sample_win", day(30, 7), {
      outcome: "defended",
      champion_before: lease,
      champion_after: lease,
      challenger: "Rehearsal: take the stock in one statement",
    }),
    bout("exp_sample_title_flashTwo", day(29), {
      outcome: "defended",
      champion_before: lease,
      champion_after: lease,
      challenger: queue,
    }),
    bout("exp_sample_title_tie", day(28, 30), {
      outcome: "undecided",
      champion_before: lease,
      champion_after: lease,
      challenger: refunds,
    }),
    bout("exp_sample_title_memory", day(28), {
      outcome: "dethroned",
      champion_before: refunds,
      champion_after: lease,
      challenger: lease,
    }),
    bout("exp_sample_title_first", day(27), {
      outcome: "crowned",
      champion_before: null,
      champion_after: refunds,
      challenger: null,
    }),
  ],
  graves,
};

const long = "Sample fix that serves one buyer at a time behind a lock that every process of the shop shares and nobody forgets";

export const titles = {
  full,
  vacant: { ...full, champion: null, bouts: full.bouts.slice(-1) },
  fresh: { champion: { ...(full.champion ?? never()), defences: 0 }, bouts: full.bouts.slice(-1), graves: [] },
  /** Rehearsals next to runs that were none, long names, and more defences than the belt has room for. */
  mixed: {
    champion: { ...(full.champion ?? never()), title: long, rehearsal: false, defences: 12 },
    bouts: full.bouts.map((b, i) => (i ? b : { ...b, rehearsal: false, champion_before: long, champion_after: long })),
    graves: [
      ...graves,
      grave("x", "heldMixed", {
        title: long,
        rehearsal: false,
        at: day(27),
        passed_planned: 7,
        invariant: "charges_match_orders",
        observed: "a_sample_value_without_any_space_that_goes_on_for_longer_than_a_gravestone_is_wide",
      }),
    ],
  },
} satisfies Record<string, TitleView>;

function never(): never {
  throw new Error("the sample title has a champion");
}

export const INVITE = "sample-invite";

export const challenges: Challenge[] = [
  {
    challenge_id: "chl_sample0000000002",
    text: `Give every buyer a paper ticket and serve the numbers in order (${SENTINEL}).`,
    name: "Sample visitor",
    at: day(30, 40),
    state: "waiting",
    experiment_id: null,
  },
  {
    challenge_id: "chl_sample0000000001",
    text: "<b>Sample markup</b> that must stay text: count the orders again after each payment.",
    name: null,
    at: day(30, 20),
    state: "waiting",
    experiment_id: null,
  },
  {
    challenge_id: "chl_sample0000000000",
    text: "A sample sentence that was planned long ago and waits for nothing.",
    name: null,
    at: day(29),
    state: "planned",
    experiment_id: "exp_sample_win",
  },
];
