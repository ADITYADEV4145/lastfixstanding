export type Look = "off" | "calm" | "type" | "dead" | "win";

export interface Frame {
  step: 1 | 2 | 3 | 4 | 5;
  ms: number;
  looks: [Look, Look, Look];
  said: [string, string, string];
  /** Which of the three has a crowd in front of it while it is being tested. */
  rush?: [boolean, boolean, boolean];
  pair?: boolean;
  storm?: boolean;
  hit?: boolean;
}

export const steps: [name: string, text: string][] = [
  ["Read the bug", "One GitHub issue goes in."],
  ["Copy the shop", "One saved computer becomes three."],
  ["Write the fixes", "An agent writes a different one in each."],
  ["Send the rush", "15 buyers, 1 shirt, all at once."],
  ["Crash it", "One fix is left standing."],
];

const same = <T>(x: T): [T, T, T] => [x, x, x];
const sold = "Sold 1, had 1";
const twice = "Sold 2, had 1";
const gone = "Shirt gone, nobody got it";
const paying = "Paying when it crashes";

/**
 * One bug, three fixes, one survivor. The counts are measured: they are the first trial of "15 buyers, one each"
 * in src/data/grid.json, as it is, with two server processes and with a crash. test/hero.test.ts compares them.
 */
export const frames: Frame[] = [
  { step: 1, ms: 1900, looks: same("off"), said: same("") },
  { step: 2, ms: 450, looks: ["calm", "off", "off"], said: same("An exact copy") },
  { step: 2, ms: 350, looks: ["calm", "calm", "off"], said: same("An exact copy") },
  { step: 2, ms: 1600, looks: same("calm"), said: same("An exact copy") },
  { step: 3, ms: 3500, looks: same("type"), said: same("Writing a fix") },
  { step: 4, ms: 1700, looks: same("calm"), said: same("15 buyers arrive"), rush: same(true) },
  { step: 4, ms: 700, looks: same("calm"), said: same(sold), rush: same(true) },
  { step: 4, ms: 1000, looks: same("calm"), said: [sold, sold, "A second server joins"], rush: same(true), pair: true },
  { step: 4, ms: 1200, looks: ["calm", "calm", "dead"], said: [sold, sold, twice], rush: [true, true, false] },
  { step: 5, ms: 800, looks: ["calm", "calm", "dead"], said: [paying, paying, twice], rush: [true, true, false], storm: true },
  { step: 5, ms: 900, looks: ["dead", "calm", "dead"], said: [gone, paying, twice], rush: [false, true, false], storm: true, hit: true },
  { step: 5, ms: 5000, looks: ["dead", "win", "dead"], said: [gone, sold, twice] },
];

export const last = frames.at(-1) as Frame;

export const firstOf = (step: number) => frames.findIndex((f) => f.step === step);

export const lengthOf = (step: number) =>
  frames.filter((f) => f.step === step).reduce((sum, f) => sum + f.ms, 0);
