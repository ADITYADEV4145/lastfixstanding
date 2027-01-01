// Draws the social card and the touch icon: CHROMIUM_PATH=... node brand/render.mjs
import { fileURLToPath } from "node:url";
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
    const [first, second] = tagline.split(/(?<=\.) /);
    document.querySelector("h1").textContent = first;
    document.querySelector("em").textContent = second;
    document.querySelector("b").textContent = name;
    return document.fonts.ready;
  },
  [NAME, TAGLINE],
);
await card.screenshot({ path: fileURLToPath(here("../public/social-card.png")) });
const icon = await browser.newPage({ viewport: { width: 180, height: 180 } });
await icon.goto(here("../src/app/icon.svg").href);
await icon.screenshot({ path: fileURLToPath(here("../src/app/apple-icon.png")) });
await browser.close();
