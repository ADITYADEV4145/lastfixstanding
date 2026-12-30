import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { samples as base } from "./servers.ts";

const sizes = [
  { name: "desktop", width: 1440, height: 900 },
  { name: "mobile", width: 390, height: 844 },
];
const section = (page: Page) => page.locator("#break");
const row = (page: Page, fix: string) => section(page).locator(`[data-fix=${fix}]`);

for (const size of sizes)
  test(`a visitor breaks the fixes at ${size.name}`, async ({ page }) => {
    const asked: string[] = [];
    const complaints: string[] = [];
    page.on("console", (m) => m.type() === "error" && complaints.push(m.text()));
    page.on("pageerror", (e) => complaints.push(e.message));
    await page.setViewportSize(size);
    await page.goto(`${base}/?sample=empty#break`);
    await expect(section(page).getByRole("heading", { name: "3 of 4 fixes survive" })).toBeInViewport();
    // The font for code arrives with the first code on the page.
    page.on("request", (r) => r.resourceType() !== "font" && asked.push(r.url()));

    await expect(row(page, "take-then-pay")).toContainText("Lost 1 of 1");
    await section(page).getByRole("button", { name: "Break the lock" }).click();
    await expect(row(page, "one-till")).toContainText("Broke");
    await expect(row(page, "take-then-pay")).toContainText("Survived");

    if (size.name === "mobile") await section(page).getByText("Change the test yourself").click();
    const again = section(page).getByRole("radio", { name: "Again after a timeout" });
    await section(page).getByText("During a payment", { exact: true }).click();
    await expect(again).toBeDisabled();
    await section(page).getByText("None", { exact: true }).click();
    await expect(again).toBeEnabled();

    await section(page).getByRole("button", { name: "Crash it" }).click();
    await row(page, "take-then-pay").getByRole("button").first().click();
    const opened = row(page, "take-then-pay");
    await expect(opened).toContainText(
      "uv run python -m lastfix.grid replay 15-buyers-one-each-crash take-then-pay",
    );
    await expect(opened).toContainText("Stock 0 plus confirmed 0 is 0");
    await opened.getByText("The patch").click();
    await expect(opened).toContainText("def put_back");

    await page.waitForTimeout(600);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth),
    ).toBeLessThanOrEqual(0);
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
    expect(asked).toEqual([]);
    expect(complaints).toEqual([]);
    await section(page).screenshot({ path: `e2e/shots/break-open-${size.name}.png` });
  });

test("every combination on offer shows five results", async ({ page }) => {
  await page.goto(`${base}/?sample=empty`);
  const groups = section(page).getByRole("group").filter({ has: page.getByRole("radio") });
  await expect(groups).toHaveCount(5);
  const pick = async (group: number, option: number) => {
    const radio = groups.nth(group).getByRole("radio").nth(option);
    if (await radio.isDisabled()) return false;
    await radio.check({ force: true });
    return true;
  };
  let seen = 0;
  for (let b = 0; b < 3; b += 1)
    for (let o = 0; o < 2; o += 1)
      for (let r = 0; r < 3; r += 1) {
        await pick(3, 0);
        for (let c = 0; c < 2; c += 1)
          for (let p = 0; p < 2; p += 1) {
            await pick(0, b);
            await pick(1, o);
            if (!(await pick(2, r)) || !(await pick(3, c))) continue;
            await pick(4, p);
            const rows = section(page).locator("[data-fix]");
            await expect(rows.filter({ hasText: /Survived|Broke|Could not be measured/ })).toHaveCount(5);
            seen += 1;
          }
      }
  expect(seen).toBe(60);
});

test("the section works from the keyboard and stands still with less motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`${base}/?sample=win`);
  await page.getByRole("link", { name: "Try to break it" }).first().click();
  await expect(section(page).getByRole("heading", { name: "Try to break it" })).toBeInViewport();
  await section(page).getByRole("radio", { name: "15" }).focus();
  await page.keyboard.press("ArrowLeft");
  await expect(section(page).getByRole("radio", { name: "5", exact: true })).toBeChecked();
  const first = row(page, "control").getByRole("button").first();
  await first.focus();
  await page.keyboard.press("Enter");
  await expect(first).toHaveAttribute("aria-expanded", "true");
  await page.keyboard.press("Tab");
  await expect(section(page).getByRole("region", { name: "Every trial" }).first()).toBeFocused();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});

test("numbers lead to what is behind them", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/?sample=win`);
  await page.locator("[data-lane=control]").first().getByRole("link", { name: "Sold 20 of 1" }).click();
  await expect(page).toHaveURL(/evidence\?tab=replay&case=flash-sale/);
  await page.locator("[data-lane=atomic-decrement]").getByRole("link", { name: /lines changed/ }).click();
  await expect(page.getByRole("heading", { name: "Patches" })).toBeInViewport();
  await expect(page.getByRole("link", { name: "Download atomic-decrement.patch" })).toBeVisible();
  await page.goto(`${base}/evidence?sample=win&tab=comparison`);
  await page.getByRole("link", { name: /^p95/ }).first().click();
  await page.getByText("Raw evidence for this trial").click();
  await expect(page.getByText(/40 requests timed: median/).first()).toBeVisible();
  await expect(page.getByText("python -m lastfix.evaluation --trials 3 --patch")).toBeVisible();
});
