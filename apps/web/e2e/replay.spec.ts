import AxeBuilder from "@axe-core/playwright";
import { expect, type Page, test } from "@playwright/test";
import { REHEARSAL, REHEARSAL_SHORT } from "../src/lib/provenance.ts";
import { samples as base } from "./servers.ts";

const scene = (page: Page) => page.locator("[data-scene]");
test.describe.configure({ timeout: 120_000 });

const press = (page: Page, name: string) => page.getByRole("button", { name, exact: true }).click();

const story = [
  "bug", "plan", "saved", "forks", "writing", "patch", "patch", "planned", "search", "broke",
  "heldout", "decision",
];
const three = [...story.slice(0, 6), "patch", ...story.slice(6)];

for (const [name, width, height, sample, expected] of [
  ["desktop", 1440, 900, "win", story],
  ["mobile", 390, 844, "win", story],
  ["desktop", 1440, 900, "three", three],
  ["mobile", 390, 844, "three", three],
] as const)
  test(`the replay of ${sample} steps through the recorded run at ${name}`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.goto(`${base}/?sample=${sample}`);
    if (name === "desktop" && sample === "win") {
      await page.getByRole("link", { name: "Watch the recorded run" }).click();
      await page.waitForTimeout(600);
      const top = await page.getByRole("heading", { name: /The shop had 1 item/ }).boundingBox();
      const last = await page.locator("[data-board]").last().boundingBox();
      expect(top?.y ?? -1, "the result is not behind the strip").toBeGreaterThanOrEqual(0);
      expect((last?.y ?? 0) + (last?.height ?? 900), "the whole result fits in one window").toBeLessThan(900);
    }
    await press(page, "Play the run");
    await press(page, "Pause");
    const tops = new Set<number>();
    const kinds: (string | null)[] = [];
    for (;;) {
      kinds.push(await scene(page).getAttribute("data-scene"));
      await page.waitForTimeout(900);
      // Text that is still fading in has less contrast than it ends up with.
      await page.waitForFunction(() =>
        document.getAnimations().every((a) => a.playState !== "running" || a.effect?.getTiming().iterations === Infinity),
      );
      await page.screenshot({ path: `e2e/shots/replay-${sample}-${kinds.length}-${kinds.at(-1)}-${name}.png` });
      const box = await scene(page).boundingBox();
      expect(box?.height, String(kinds.at(-1))).toBeLessThanOrEqual(name === "desktop" ? 312 : 496);
      const controls = await page.getByRole("group", { name: "Replay" }).boundingBox();
      tops.add(Math.round((controls?.y ?? 0) - (box?.y ?? 0)));
      expect(
        await page.evaluate(
          () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
        ),
      ).toBeLessThanOrEqual(0);
      await expect(page.getByText(name === "desktop" ? REHEARSAL : REHEARSAL_SHORT, { exact: true })).toBeInViewport();
      const { violations } = await new AxeBuilder({ page }).analyze();
      expect(violations.map((v) => `${v.id}: ${v.nodes[0]?.html}`)).toEqual([]);
      if (await page.getByRole("button", { name: "Step", exact: true }).isDisabled()) break;
      await press(page, "Step");
    }
    expect(kinds).toEqual(expected);
    expect(tops.size, "the controls never move").toBe(1);
    await press(page, "Close");
    await expect(page.getByRole("heading", { name: /The shop had 1 item/ })).toBeVisible();
  });

test("it plays by itself to the end in about a minute, and the clock shows the true time", async ({ page }) => {
  await page.goto(`${base}/?sample=win`);
  await press(page, "Play the run");
  const started = Date.now();
  await expect(scene(page)).toHaveAttribute("data-scene", "plan", { timeout: 10_000 });
  await press(page, "Pause");
  await page.waitForTimeout(5_000);
  await expect(scene(page)).toHaveAttribute("data-scene", "plan");
  await press(page, "Continue");
  await expect(scene(page)).toHaveAttribute("data-scene", "broke", { timeout: 70_000 });
  await expect(page.getByText("Lost 4 of 5").first()).toBeVisible();
  await expect(scene(page)).toHaveAttribute("data-scene", "decision", { timeout: 30_000 });
  await expect(page.getByText("5:55 into the run").first()).toBeVisible({ timeout: 5_000 });
  const seconds = (Date.now() - started) / 1000;
  expect(seconds).toBeGreaterThan(40);
  expect(seconds).toBeLessThan(90);
  console.log(`played in ${seconds.toFixed(0)} s, with a 5 s pause`);
  await press(page, "Play again");
  await expect(scene(page)).toHaveAttribute("data-scene", "bug");
  await press(page, "Skip");
  await expect(scene(page)).toHaveAttribute("data-scene", "decision");
});

test("it works from the keyboard and keeps the focus", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto(`${base}/?sample=win`);
  const play = page.getByRole("button", { name: "Play the run" });
  await play.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("button", { name: "Pause" })).toBeFocused();
  await page.keyboard.press("Space");
  await page.getByRole("button", { name: "Search", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(scene(page)).toHaveAttribute("data-scene", "search");
  await expect(page.getByRole("button", { name: "Search", exact: true })).toHaveAttribute("aria-current", "step");
});

test("with less motion it goes from one finished picture to the next", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.clock.install();
  await page.goto(`${base}/?sample=win`);
  await page.clock.runFor(500);
  await press(page, "Play the run");
  const kinds = [];
  for (let i = 0; i < 12; i += 1) {
    kinds.push(await scene(page).getAttribute("data-scene"));
    expect(await page.evaluate(() => document.getAnimations().length)).toBe(0);
    await page.clock.runFor(5_100);
  }
  expect(kinds).toContain("broke");
  expect(kinds.at(-1)).toBe("decision");
});
