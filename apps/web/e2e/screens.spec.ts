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
  ["home", "/?sample=win", "Sold 20 of 1"],
  ["home-empty", "/?sample=empty", "No run has been published yet"],
  ["home-error", "/?sample=error", "That did not work"],
  ["home-offline", "/?sample=offline", "The Forkcast server did not answer"],
  ["replay", evidence("replay", "win"), "Sold 20 of 1"],
  ["replay-counterexample", evidence("replay", "win", "&case=bulk-order-two-workers"), "Counterexample: it broke B"],
  ["replay-inconclusive", evidence("replay", "inconclusive"), "Could not run"],
  ["multiverse", evidence("multiverse", "win"), "One saved computer"],
  ["comparison", evidence("comparison", "win"), "Recommended:"],
  ["comparison-no-winner", evidence("comparison", "no-winner"), "No winner"],
  ["comparison-tie", evidence("comparison", "tie"), "Tie:"],
  ["comparison-inconclusive", evidence("comparison", "inconclusive"), "Inconclusive"],
  ["plan", evidence("plan", "win"), "What was approved"],
  ["log", evidence("log", "win"), "Everything the server recorded"],
  ["workspace", "/workspace?sample=win", "Start with a bug"],
  ["workspace-empty", "/workspace?sample=empty", "No experiments yet"],
  ["memory", "/memory?sample=win", "What went wrong"],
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
  const node = page.getByRole("group", { name: /Timeline A\. Take the stock/ });
  await node.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByText("sample-atomic-update").filter({ visible: true }).last()).toBeVisible();
  await expect(page.getByText("Sandbox ID")).toBeVisible();
});
