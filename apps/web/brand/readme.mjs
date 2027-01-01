// Draws the README's pictures: CHROMIUM_PATH=... node brand/readme.mjs
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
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

const shopper = (n, x, y) =>
  `<img class="p" src="../public/art/p${String(n).padStart(2, "0")}.webp" style="left:${x}px;top:${y}px" />`;
const crowd = (n) =>
  Array.from({ length: n }, (_, i) => (i < 8 ? shopper(i + 1, 18 + i * 39, 176) : shopper(i + 1, 38 + (i - 8) * 39, 206))).join("");
const art = (pose, buyers) =>
  `<div class="art"><img src="../public/art/${pose}.webp" />${crowd(buyers)}</div>`;

const panel = (title, pose, m, figure, words, bad) =>
  `<div><h3>${title}</h3>${art(pose, m.buyers)}<b class="${bad ? "bad" : ""}">${figure}</b><small>${words}</small></div>`;
const story = [
  panel(
    `The bug: ${bug.buyers} buyers,<br/>${bug.stock} item left`,
    "shop",
    bug,
    `Sold ${bug.sold} of ${bug.stock}`,
    `${bug.charged} people paid for it.<br/>${bug.passed}`,
    true,
  ),
  panel(
    "A fix passes<br/>the test it was built for",
    "calm-full",
    planned,
    `Sold ${planned.sold} of ${planned.stock}`,
    `${planned.charged} person paid.<br/>${planned.passed}`,
  ),
  panel(
    "Then the shop crashes<br/>while somebody pays",
    "dead-full",
    crash,
    `Lost ${crash.lost} of ${crash.stock}`,
    `${crash.charged || "Nobody"} paid. It is just gone.<br/>${crash.passed}`,
    true,
  ),
].join("");

const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH,
  args: ["--no-sandbox"],
});
const page = await browser.newPage({ viewport: { width: 1200, height: 900 }, deviceScaleFactor: 1.5 });
await page.goto(at("readme.html").href);
await page.evaluate(
  (story) => {
    document.querySelector("#story").innerHTML = story;
    return document.fonts.ready;
  },
  story,
);
await page.waitForLoadState("networkidle");
for (const id of ["story", "run", "button-break", "button-story"])
  await page.locator(`#${id}`).screenshot({ path: fileURLToPath(at(`../../../docs/images/${id}.png`)),
    omitBackground: true });
await browser.close();
