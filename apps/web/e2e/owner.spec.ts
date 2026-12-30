import { expect, test } from "@playwright/test";

const base = "http://127.0.0.1:8772";

test("a visitor cannot start anything", async ({ page }) => {
  await page.goto(base);
  await expect(page.getByText("Recorded run").first()).toBeVisible();
  await page.goto(`${base}/workspace`);
  await expect(page.getByRole("heading", { name: "Owner sign-in" })).toBeVisible();
  await expect(page.getByRole("button", { name: /plan|start/i })).toHaveCount(0);
});

test("the owner plans, approves, runs and reads the result", async ({ page }) => {
  await page.goto(`${base}/workspace`);
  await page.getByLabel("Passphrase").fill("sample passphrase");
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByLabel("GitHub owner").fill("someone");
  await page.getByLabel("Repository").fill("shop");
  await page.getByLabel("Commit").fill("a".repeat(40));
  await page.getByRole("button", { name: "Add project" }).click();
  await page.getByLabel("Issue number").fill("7");
  await page.getByRole("button", { name: "Read issue" }).click();
  await expect(page.getByText("Checkout can sell the last item").first()).toBeVisible();
  await page.getByRole("button", { name: "Write a plan" }).click();
  await page.getByRole("button", { name: "Approve this plan" }).click();
  await page.getByRole("button", { name: "Start the experiment" }).click();
  await expect(page.getByText("Finished, no more updates")).toBeVisible({ timeout: 20_000 });
  await page.getByRole("link", { name: "Comparison" }).click();
  await expect(page.getByRole("heading", { name: /^Recommended:/ })).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download leased-reservation.patch" }).first().click();
  expect((await download).suggestedFilename()).toBe("leased-reservation.patch");
});
