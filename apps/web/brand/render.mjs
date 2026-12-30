// Draws the social card and the touch icon: CHROMIUM_PATH=... node brand/render.mjs
import { chromium } from "@playwright/test";
import { NAME, TAGLINE } from "../src/lib/brand.ts";

const here = (path) => new URL(path, import.meta.url);
const browser = await chromium.launch({
  executablePath: process.env.CHROMIUM_PATH,
  args: ["--no-sandbox"],
});
const card = await browser.newPage({ viewport: { width: 1200, height: 630 } });
await card.goto(here("card.html").href);
await card.evaluate(
  ([name, tagline]) => {
    // An article at the end of a line reads badly at this size.
    document.querySelector("h1").textContent = tagline.replace(/\b(the|a|an) /g, "$1\u00a0");
    document.querySelector("b").textContent = name;
    return document.fonts.ready;
  },
  [NAME, TAGLINE],
);
await card.screenshot({ path: here("../public/social-card.png").pathname });
const icon = await browser.newPage({ viewport: { width: 180, height: 180 } });
await icon.goto(here("../src/app/icon.svg").href);
await icon.screenshot({ path: here("../src/app/apple-icon.png").pathname });
await browser.close();
