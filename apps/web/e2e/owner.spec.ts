import { expect, test } from "@playwright/test";
import { production as base } from "./servers.ts";


test("a visitor cannot start anything", async ({ page }) => {
  await page.goto(base);
  await expect(page.getByText("Recorded run").first()).toBeVisible();
  await page.goto(`${base}/workspace`);
  await expect(page.getByRole("heading", { name: "Owner sign-in" })).toBeVisible();
  await expect(page.getByRole("button", { name: /plan|start/i })).toHaveCount(0);
});

test.setTimeout(90_000);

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
  await expect(page.getByLabel("Goal"), "the bug is not the goal").toHaveValue("");
  await page.getByLabel("Goal").fill("The last item is sold once, however many people click.");
  await page.getByRole("button", { name: "Write a plan" }).click();

  const cancel = page.getByRole("button", { name: "Cancel", exact: true });
  await cancel.click();
  await expect(page.getByText("Drop this plan? Nothing has run yet.")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByText("Drop this plan?")).toHaveCount(0);
  await expect(cancel).toBeFocused();
  await cancel.click();
  const approve = page.getByRole("button", { name: "Approve this plan" });
  const before = await approve.boundingBox();
  await approve.click();
  const start = page.getByRole("button", { name: "Start the experiment" });
  await expect(start).toBeVisible();
  await expect(page.getByText("Drop this plan?"), "approving closes the question").toHaveCount(0);
  const after = await start.boundingBox();
  expect(after?.x).toBeCloseTo(before?.x ?? 0, 0);
  expect(after?.width).toBeCloseTo(before?.width ?? 0, 0);
  await start.click();

  await page.getByRole("link", { name: "Multiverse" }).click();
  await expect(page.locator("[data-lines]")).toBeVisible({ timeout: 20_000 });
  await expect(page.getByLabel("This experiment").getByText("Finished")).toBeVisible({ timeout: 40_000 });
  await expect(page.locator("[data-lines]").getByText("Recommended")).toBeVisible();

  // The server drops the stream once, at event 40. Nothing may be lost or shown twice.
  await page.getByRole("link", { name: "Log" }).click();
  await expect(page.getByRole("region", { name: "Event log" })).toBeVisible();
  const numbers = await page
    .getByRole("region", { name: "Event log" })
    .locator("[data-seq]")
    .allTextContents();
  expect(numbers.length).toBeGreaterThan(100);
  expect(numbers.map(Number)).toEqual(numbers.map((_, i) => i + 1));

  await page.getByRole("link", { name: "Comparison" }).click();
  await expect(page.getByRole("heading", { name: /^Recommended:/ })).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "Download leased-reservation.patch" }).first().click();
  expect((await download).suggestedFilename()).toBe("leased-reservation.patch");

  await page.getByRole("link", { name: "Workspace" }).click();
  await page.getByRole("link", { name: "Failure memory" }).click();
  await expect(page.getByRole("heading", { name: "1 failure on record" })).toBeVisible();
  await page.getByLabel("What went wrong").fill("two orders for one request");
  await page.getByRole("button", { name: "Search" }).click();
  await expect(page.getByRole("heading", { name: "1 match" })).toBeVisible();
  await page.getByRole("button", { name: "Show all" }).click();
  await expect(page.getByRole("heading", { name: "1 failure on record" })).toBeVisible();
});
