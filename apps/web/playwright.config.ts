import { defineConfig, devices } from "@playwright/test";

const server = (web: string, port: number, more = "") => ({
  command: `node fixtures/export.ts /tmp/forkcast-ui-${port}.json && cd ../.. && uv run python tests/e2e/ui_server.py --samples /tmp/forkcast-ui-${port}.json --web apps/web/${web} --port ${port} ${more}`,
  url: `http://127.0.0.1:${port}/health`,
  reuseExistingServer: false,
});

/** Build both variants first: npm run build && npm run build:fixtures. */
export default defineConfig({
  testDir: "e2e",
  forbidOnly: true,
  reporter: "list",
  use: { ...devices["Desktop Chrome"], launchOptions: { executablePath: process.env.CHROMIUM_PATH, args: ["--no-sandbox"] } },
  webServer: [server("out-fixtures", 8771), server("out", 8772, "--break-stream-at 40")],
});
