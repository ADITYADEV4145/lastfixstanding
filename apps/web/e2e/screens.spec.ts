import { readFileSync } from "node:fs";
import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";

const base = "http://127.0.0.1:8771";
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
  ["home-offline", "/?sample=offline", "The Forkcast server did not answer"],
  ["tests", evidence("replay", "win"), "Sold 20 of 1"],
  ["tests-broke", evidence("replay", "win", "&case=probe-d0e92d3f"), "Lost 4 of 5"],
  ["tests-inconclusive", evidence("replay", "inconclusive"), "Could not run"],
  ["multiverse", evidence("multiverse", "win"), "One saved computer"],
  ["comparison", evidence("comparison", "win"), "Recommended:"],
  ["comparison-three", evidence("comparison", "three"), "Recommended:"],
  ["multiverse-three", evidence("multiverse", "three"), "One saved computer"],
  ["comparison-no-winner", evidence("comparison", "no-winner"), "No winner"],
  ["comparison-tie", evidence("comparison", "tie"), "Tie:"],
  ["comparison-inconclusive", evidence("comparison", "inconclusive"), "Inconclusive"],
  ["plan", evidence("plan", "win"), "What was approved"],
  ["log", evidence("log", "win"), "Everything the server recorded"],
  ["workspace", "/workspace?sample=win", "Start with a bug"],
  ["workspace-empty", "/workspace?sample=empty", "No experiments yet"],
  ["memory", "/memory?sample=win", "2 failures on record"],
  ["memory-empty", "/memory?sample=empty", "There is nothing to search yet"],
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

test("the map can be read from the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(base + evidence("multiverse", "win"));
  await page.getByRole("button", { name: "Map" }).focus();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  const names = [];
  for (let i = 0; i < 7; i += 1) {
    names.push(await page.evaluate(() => document.activeElement?.getAttribute("aria-label") ?? ""));
    await page.keyboard.press("Tab");
  }
  expect(names.join("\n")).toMatch(/Timeline 0.*Timeline A.*Timeline B/s);
  await page.getByRole("group", { name: /Timeline A\. Take the stock/ }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("Sandbox ID")).toBeVisible();
  await expect(page.getByRole("heading", { name: /Take the stock/ })).toBeVisible();
});

test("the list opens and closes from the keyboard", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(base + evidence("multiverse", "win"));
  const row = page.getByRole("button", { name: /Reserve with a time limit/ });
  await row.focus();
  await page.keyboard.press("Enter");
  await expect(row).toHaveAttribute("aria-expanded", "true");
  await expect(page.getByText("Sandbox ID")).toBeVisible();
  await page.keyboard.press("Space");
  await expect(row).toHaveAttribute("aria-expanded", "false");
});

test("every fork is inside the map", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}${owned("multiverse", "running")}`);
  const map = await page.locator(".react-flow").boundingBox();
  await expect(page.getByRole("group", { name: /Clean fork/ })).toBeVisible();
  await page.waitForTimeout(400);
  for (const node of await page.locator(".react-flow__node").all()) {
    const box = await node.boundingBox();
    expect(box && map && box.x >= map.x && box.x + box.width <= map.x + map.width).toBe(true);
  }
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
