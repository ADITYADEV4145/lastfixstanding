// Draws the README's pictures: CHROMIUM_PATH=... node brand/readme.mjs
import { readFileSync } from "node:fs";
import { chromium } from "@playwright/test";

const at = (path) => new URL(path, import.meta.url);
const grid = JSON.parse(readFileSync(at("../src/data/grid.json"), "utf8"));

function measured(caseId, fix) {
  const trials = grid.results.filter((r) => r.case_id === caseId && r.candidate_id === fix);
  const { initial_stock: stock, buyers } = grid.cases.find((c) => c.case_id === caseId).params;
  const sold = new Set(trials.map((r) => r.orders_committed));
  if (sold.size !== 1) throw new Error(`${caseId} ${fix}: the trials differ, choose another case`);
  const passed = trials.filter((r) => r.verdict === "pass").length;
  const [first] = trials;
  return {
    stock,
    buyers,
    sold: first.orders_committed,
    lost: Math.max(0, stock - first.orders_committed - first.final_stock),
    charged: first.charges_captured,
    passed: `${passed} of ${trials.length} trials passed`,
  };
}

const bug = measured("15-buyers-one-each", "control");
const planned = measured("15-buyers-one-each", "take-then-pay");
const crash = measured("15-buyers-one-each-crash", "take-then-pay");

const cross = (x, y, s) =>
  `<path d="M${x} ${y}l${s} ${s}m0-${s}-${s} ${s}" stroke="#0f141c" stroke-width="5"/>`;
function shelf({ stock, sold, lost }) {
  const frame = `<path d="M3 47h84v84H3z" stroke="#ece8dd" stroke-width="6"/>`;
  const inside = lost
    ? `<path d="M23 67h44v44H23z" stroke="#f5735f" stroke-width="6"/><path d="M35 79l20 20m0-20-20 20" stroke="#f5735f" stroke-width="6"/>`
    : `<path d="M21 65h48v48H21z" fill="#ece8dd"/>`;
  const extra = Array.from({ length: sold - stock }, (_, i) => {
    const [x, y] = [108 + (i % 5) * 42, 28 + Math.floor(i / 5) * 42];
    return `<path d="M${x} ${y}h35v35h-35z" fill="#f5735f"/>${cross(x + 9, y + 9, 17)}`;
  });
  return `<svg width="320" height="178" fill="none">${frame}${inside}${extra.join("")}</svg>`;
}

const panel = (title, m, figure, words, bad) =>
  `<div><h3>${title}</h3>${shelf(m)}<b class="${bad ? "bad" : ""}">${figure}</b><small>${words}</small></div>`;
const story = [
  panel(
    `The bug: ${bug.buyers} buyers,<br/>${bug.stock} hoodie left`,
    bug,
    `Sold ${bug.sold} of ${bug.stock}`,
    `${bug.charged} people paid for it.<br/>${bug.passed}`,
    true,
  ),
  panel(
    "A fix passes<br/>the test it was built for",
    planned,
    `Sold ${planned.sold} of ${planned.stock}`,
    `${planned.charged} person paid.<br/>${planned.passed}`,
  ),
  panel(
    "Then the shop crashes<br/>while somebody pays",
    crash,
    `Lost ${crash.lost} of ${crash.stock}`,
    `${crash.charged || "Nobody"} paid. It is just gone.<br/>${crash.passed}`,
    true,
  ),
].join("");

const tick = (x, y, colour) => `<path d="M${x} ${y - 13}v26" stroke="${colour}" stroke-width="7"/>`;
const ticks = [
  ...[730, 780, 830, 880, 930].map((x) => tick(x, 43, "#58a6e0")),
  ...[730, 780, 830, 880, 930, 996, 1050].map((x) => tick(x, 187, "#845cd4")),
].join("");

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH,
  args: ["--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 1.5 });
await page.goto(at("readme.html").href);
await page.evaluate(
  ([story, ticks]) => {
    document.querySelector("#story").innerHTML = story;
    document.querySelector("#ticks").innerHTML = ticks;
    return document.fonts.ready;
  },
  [story, ticks],
);
for (const id of ["banner", "story", "run"])
  await page.locator(`#${id}`).screenshot({ path: at(`../../../docs/images/${id}.png`).pathname });
await browser.close();
