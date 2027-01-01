import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { NAME, TAGLINE } from "../src/lib/brand.ts";
import { samples as base } from "./servers.ts";

const sizes = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
];
const evidence = (tab: string, sample: string, more = "") =>
  `/evidence?sample=${sample}&tab=${tab}${more}`;
const owned = (tab: string, sample: string) =>
  `/experiment?sample=${sample}&id=exp_sample_${sample}&tab=${tab}`;

const screens: [name: string, path: string, ready: string][] = [
  ["home", "/?sample=win", "It sold 20."],
  ["home-three", "/?sample=three", "Recommended"],
  ["home-tie", "/?sample=tie", "Tied"],
  ["home-no-winner", "/?sample=no-winner", "No winner"],
  ["home-inconclusive", "/?sample=inconclusive", "Could not be tested"],
  ["home-empty", "/?sample=empty", "No run has been published yet"],
  ["home-error", "/?sample=error", "That did not work"],
  ["home-offline", "/?sample=offline", `The ${NAME} server did not answer`],
  ["tests", evidence("replay", "win"), "Sold 20 of 1"],
  ["tests-broke", evidence("replay", "win", "&case=probe-d0e92d3f"), "Lost 4 of 5"],
  ["tests-inconclusive", evidence("replay", "inconclusive"), "Could not run"],
  ["multiverse", evidence("multiverse", "win"), "One saved computer"],
  ["comparison", evidence("comparison", "win"), "Recommended:"],
  ["comparison-three", evidence("comparison", "three"), "Recommended:"],
  ["multiverse-three", evidence("multiverse", "three"), "One saved computer"],
  ["multiverse-single", evidence("multiverse", "single"), "One saved computer"],
  ["multiverse-mixed", evidence("multiverse", "mixed"), "Refused"],
  ["multiverse-inconclusive", evidence("multiverse", "inconclusive"), "Could not be tested"],
  ["multiverse-cancelled", owned("multiverse", "cancelled"), "Cancelled"],
  ["home-mixed", "/?sample=mixed", "Refused"],
  ["comparison-no-winner", evidence("comparison", "no-winner"), "No winner"],
  ["comparison-tie", evidence("comparison", "tie"), "Tie:"],
  ["comparison-inconclusive", evidence("comparison", "inconclusive"), "Inconclusive"],
  ["plan", evidence("plan", "win"), "What was approved"],
  ["log", evidence("log", "win"), "Everything the server recorded"],
  ["workspace", "/workspace?sample=win", "Start with a bug"],
  ["workspace-empty", "/workspace?sample=empty", "No experiments yet"],
  ["memory", "/memory?sample=win", "2 failures on record"],
  ["memory-empty", "/memory?sample=empty", "There is nothing to search yet"],
  ["title", "/title?sample=win", "Reigning champion"],
  ["title-vacant", "/title?sample=no-winner", "The title is vacant"],
  ["title-fresh", "/title?sample=single", "Nobody is buried here yet"],
  ["title-mixed", "/title?sample=mixed", "12 title defences"],
  ["title-empty", "/title?sample=empty", "No champion has been published yet"],
  ["title-error", "/title?sample=error", "That did not work"],
  ["experiment-approval", owned("plan", "approval"), "Approve this plan"],
  ["experiment-running", owned("multiverse", "running"), "Live"],
  ["experiment-cancelled", owned("comparison", "cancelled"), "There is no decision"],
  ["experiment-failed", owned("comparison", "failed"), "The experiment failed"],
  ["experiment-patch", owned("comparison", "win"), "UPDATE items SET stock"],
];

const overflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);

for (const size of sizes)
  for (const [name, path, ready] of screens)
    test(`${name} at ${size.name}`, async ({ page }) => {
      const complaints: string[] = [];
      page.on("console", (m) => m.type() === "error" && complaints.push(m.text()));
      page.on("pageerror", (e) => complaints.push(e.message));
      await page.setViewportSize(size);
      await page.goto(base + path);
      await expect(page.getByText(ready).filter({ visible: true }).first()).toBeVisible();
      await page.waitForTimeout(1600);
      expect(await overflow(page)).toBeLessThanOrEqual(0);
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
      expect(complaints).toEqual([]);
      await page.screenshot({ path: `e2e/shots/${name}-${size.name}.png`, fullPage: true });
    });

test("everything stands still when the visitor asks for less motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(base + evidence("replay", "win"));
  await expect(page.getByText("Sold 20 of 1")).toBeVisible();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("the drawing can be read and opened from the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(base + evidence("multiverse", "win"));
  await page.getByRole("button", { name: "Map" }).focus();
  await page.keyboard.press("Tab");
  const names = [];
  for (let i = 0; i < 20; i += 1) {
    await page.keyboard.press("Tab");
    names.push(
      await page.evaluate(() => {
        const at = document.activeElement;
        return at?.getAttribute("aria-label") ?? at?.textContent ?? "";
      }),
    );
  }
  expect(names.join("\n")).toMatch(
    /The saved computer.*No fix.*Clean fork.* no fix.*Take the stock.*fix A.*Reserve.*fix B.*Test 1,.*Test 13,/s,
  );
  await page.getByRole("button", { name: /Take the stock in one statement/ }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: /Take the stock/ })).toBeVisible();
  await expect(page.getByText("lfx-cand-sample-1", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: /^Test 8, Crash during payment/ }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Crash during payment, 2 items each" })).toBeVisible();
});

test("the list opens and closes from the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + evidence("multiverse", "win"));
  await page.getByRole("button", { name: "List" }).click();
  const row = page.getByRole("button", { name: /Reserve with a time limit/ });
  await row.focus();
  await page.keyboard.press("Enter");
  await expect(row).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText("Last sandbox ID")).toBeVisible();
  await page.keyboard.press("Space");
  await expect(row).toHaveAttribute("aria-expanded", "false");
});

for (const sample of ["single", "win", "three", "mixed", "inconclusive"])
  for (const [width, height] of [[1144, 900], [1280, 900], [1440, 900], [1144, 720], [1280, 720]] as const)
    test(`nothing in the drawing of ${sample} overlaps at ${width}x${height}`, async ({ page }) => {
      await page.setViewportSize({ width, height });
      await page.goto(base + (height < 800 ? `/?sample=${sample}` : evidence("multiverse", sample)));
      await expect(page.locator("[data-lines=wide]")).toBeVisible();
      await page.waitForTimeout(500);
      const clashes = await page.evaluate(() => {
        for (const e of document.querySelectorAll("[data-lines] .sr-only")) e.remove();
        const texts = [...document.querySelectorAll("[data-lines] p:not(.sr-only), [data-lines] li span.text-note, [data-lines] li .font-bold")]
          .filter((e) => e.textContent?.trim() && getComputedStyle(e).visibility === "visible")
          .map((e) => {
            const range = document.createRange();
            range.selectNodeContents(e);
            const text = range.getBoundingClientRect();
            // What a line clamp cuts off is not on the screen.
            const bottom = Math.min(text.bottom, e.getBoundingClientRect().bottom);
            const box = { left: text.left, right: text.right, top: text.top, width: text.width, bottom };
            return { e, box, words: e.textContent };
          })
          .filter((t) => t.box.width > 1 && !t.e.closest("a"));
        return texts.flatMap((a, i) =>
          texts.slice(i + 1).flatMap((b) => {
            if (a.e.contains(b.e) || b.e.contains(a.e)) return [];
            const x = Math.min(a.box.right, b.box.right) - Math.max(a.box.left, b.box.left);
            const y = Math.min(a.box.bottom, b.box.bottom) - Math.max(a.box.top, b.box.top);
            return x > 1 && y > 3 ? [`${a.words} / ${b.words}`] : [];
          }),
        );
      });
      expect(clashes).toEqual([]);
      const tight = await page.locator("[data-board]").evaluateAll((rows) =>
        rows.slice(1).filter((row, i) => {
          const name = rows[i]?.querySelector("span.text-note")?.getBoundingClientRect();
          const next = row.querySelector("span")?.getBoundingClientRect();
          return name && next && name.bottom > next.top + 2;
        }).length,
      );
      expect(tight).toBe(0);
    });

test("the headline is there from the start and the result comes under it", async ({ page }) => {
  await page.goto(`${base}/?sample=win`, { waitUntil: "commit" });
  const seen: string[] = [];
  for (let i = 0; i < 12; i += 1) {
    seen.push((await page.locator("h1").allTextContents()).join());
    await page.waitForTimeout(60);
  }
  await expect(page.getByRole("heading", { level: 1 })).toHaveText(TAGLINE);
  expect(new Set(seen.filter(Boolean)).size, "the headline never changes").toBe(1);
  await expect(page.getByRole("heading", { level: 2, name: /It sold 20\./ })).toBeVisible();
});

test("a visitor can take the patch away", async ({ page }) => {
  await page.goto(base + evidence("comparison", "win"));
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download leased-reservation.patch" }).click();
  const file = await (await download).path();
  expect(readFileSync(file, "utf8")).toContain("+        order_id = store.reserve(conn, body)");
});

test("the link to the whole patch lands on it", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/?sample=win`);
  await page.getByRole("link", { name: "Read the whole patch" }).click();
  await expect(page.getByRole("heading", { name: "Patches" })).toBeInViewport();
});
