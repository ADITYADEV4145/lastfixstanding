import { expect, test } from "@playwright/test";
import { samples as base } from "./servers.ts";

test("a visitor challenges the champion with the keyboard, past every refusal", async ({ page }) => {
  await page.goto(`${base}/title?sample=win`);
  await page.getByRole("button", { name: /refund the buyers who came too late/ }).focus();
  await page.keyboard.press("Enter");
  const fix = page.getByLabel("Your fix, in one sentence");
  await expect(fix).toBeFocused();
  await expect(fix).toHaveValue(/refund the buyers/);
  const invite = page.getByLabel("Invite code");
  for (const [code, said] of [
    ["not-the-code", "That invite code is not right"],
    ["sample-closed", "Challenges are closed"],
    ["sample-full", "enough challenges for today"],
  ] as const) {
    await invite.fill(code);
    await page.keyboard.press("Enter");
    await expect(page.getByRole("alert").filter({ hasText: said })).toBeVisible();
    await expect(fix).toHaveValue(/refund the buyers/);
  }
  await fix.fill("<img src=x onerror=alert(1)> stays plain text");
  await invite.fill("sample-invite");
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Your challenge is waiting" })).toBeFocused();
  const bar = await page.getByLabel("About these results").boundingBox();
  const heading = await page.getByRole("heading", { name: "Your challenge is waiting" }).boundingBox();
  expect(heading?.y ?? 0).toBeGreaterThanOrEqual((bar?.y ?? 0) + (bar?.height ?? 0));
  await expect(page.getByText("<img src=x onerror=alert(1)> stays plain text")).toBeVisible();
});

test("a sentence that is too short is not sent", async ({ page }) => {
  await page.goto(`${base}/title?sample=win`);
  await page.getByLabel("Your fix, in one sentence").fill("Lock it   ");
  await page.getByLabel("Invite code").fill("sample-invite");
  await page.getByRole("button", { name: "Send the challenge" }).click();
  await expect(page.getByText("13 more needed")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Your challenge is waiting" })).toHaveCount(0);
});

test("a gravestone leads to its evidence", async ({ page }) => {
  await page.goto(`${base}/title?sample=win`);
  await page.getByRole("link", { name: /^See the evidence/ }).click();
  await expect(page).toHaveURL(/\/evidence\?tab=replay&case=probe-d0e92d3f/);
  await expect(page.getByText("Lost 4 of 5").first()).toBeVisible();
});

test("the owner declines one challenge and plans the other", async ({ page }) => {
  await page.goto(`${base}/workspace?sample=win`);
  await page.getByRole("button", { name: "Decline", exact: true }).first().click();
  await expect(page.getByText(/^Declined: Give every buyer/)).toBeFocused();
  await page.getByRole("button", { name: "Plan this fight" }).click();
  await expect(page).toHaveURL(/\/experiment\?id=exp_sample_approval&tab=plan/);
  await expect(page.getByRole("button", { name: "Approve this plan" })).toBeVisible();
});

for (const width of [320, 375, 640, 768])
  test(`the header stays on one line at ${width} pixels`, async ({ page }) => {
    await page.setViewportSize({ width, height: 800 });
    await page.goto(`${base}/title?sample=win`);
    await expect(page.getByText("Reigning champion")).toBeVisible();
    const boxes = await page.locator("header a").evaluateAll((links) =>
      links
        .map((a) => a.getBoundingClientRect())
        .filter((b) => b.width > 0)
        .map((b) => [b.left, b.right, b.height] as const),
    );
    boxes.forEach(([left, right, height], i) => {
      expect(left).toBeGreaterThanOrEqual(boxes[i - 1]?.[1] ?? 0);
      expect(right).toBeLessThanOrEqual(width);
      expect(height).toBeLessThanOrEqual(56);
    });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });

test("the workspace with its challenges fits a narrow phone", async ({ page }) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await page.goto(`${base}/workspace?sample=win`);
  await expect(page.getByRole("button", { name: "Plan this fight" }).first()).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(375);
});

test("the page stands still when the visitor asks for less motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(`${base}/title?sample=win`);
  await expect(page.getByText("Reigning champion")).toBeVisible();
  expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
});
