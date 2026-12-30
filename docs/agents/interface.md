# Handoff: interface

```text
status: READY for a real run. Every screen was looked at in Chromium 158 at both sizes, with sample
        data and with a real local rehearsal. No run on Sprites and no model-written patch exists yet.
branch: agent/interface, see `git log`
owned files: apps/web, tests/e2e/ui_server.py, docs/DESIGN.md, docs/agents/interface.md
interface versions: contracts 1.1.0, unchanged. Types generated from schemas/openapi.json
next gate: G2, one real run on Sprites behind this interface, then new screenshots
```

## Commands

Run in `apps/web`, Node 22.12 or newer. Results from December 30, 2026.

| Command | What it does | Result |
| --- | --- | --- |
| `npm ci` | locked install | clean |
| `npm audit` | known vulnerabilities | 0 |
| `npm run types:check` | generated types match the contract | clean |
| `npm run typecheck` | strict TypeScript | clean |
| `npm run lint` | ESLint, no warnings allowed | clean |
| `npm test` | unit and server-rendered tests | 122 passed |
| `npm run test:build` | production build, then checks on it, some over HTTP | 8 passed |
| `npm run e2e` | Playwright, both builds must exist | 73 passed |

```text
npm run build && npm run build:fixtures && CHROMIUM_PATH=/path/to/chrome npm run e2e
```

`npm run build` writes `apps/web/out`. Pass that folder to `create_app(..., web_dir=...)`. Set `FORKCAST_SITE_URL` to the public address when you build for release. Link previews need full addresses, so without it the pages carry no picture for them.

`node brand/render.mjs` draws the social card and the touch icon again after a change in `brand/card.html` or `src/app/icon.svg`.

## What the browser tests cover

- every screen at 1440x900 and 390x844: axe, no sideways scrolling, an empty console
- the replay at both sizes and with two and three fixes: every scene, its height, axe, the rehearsal label in view
- the replay by itself from start to end in real time, with a pause, and the true time at the end
- keyboard only: the map, the list, the replay
- reduced motion: nothing moves
- the owner's path through the real HTTP layer, with the event stream broken once at event 40: no event lost, none shown twice
- downloads by the owner and by a visitor

## Live, mock, skipped

Nothing here touched Fly.io, a connector or a model.

The browser tests use sample data, or the real `create_app` with a test double for the engine.

Separately, a scratch merge of `agent/core`, `agent/partners`, `agent/compose` and this branch was driven by hand. A rehearsal with three hand-written fixes ran for real in local mode (162 results, 240 events) and was exported and read through the production build. Then the owner's path was run three times in a browser against that server, from sign-in to the decision. That is where these were found and fixed: counterexample events name their fixes in `candidate_ids`, a later fix is forked after an earlier one is written, four rows did not fit on the first screen, and the map did not make room for new forks. This check is not in the test suite.

## Contract notes

The six changes asked for last time are in 1.1.0 and are used. Wanted now, none of them blocking:

1. `Timeline` keeps only the last sandbox name, while a test timeline is forked once for each phase. The map therefore shows fewer forks than the log. The page counts forks from the log.
2. `facts` has no fixed keys. The page reads `template_tree_before`, `template_tree_after`, `parallelism` and `peak_live_sandboxes`, and lists the rest as they are.
3. The time at which each request ended is not recorded, so marks are grouped by answer and not by order.

## Known gaps

- `CONTRACTS.md` calls the tab Replay Lab. On the page it is now called Tests, because the public page has the real replay.
- The live page refetches the experiment and the comparison after events, at most once every 400 ms.
- "Export to Box" appears when Box is connected or tested and a decision exists. It has only met the test double.
- Voice input and WorkOS sign-in are not built.
- The replay was timed with about 150 events. The real rehearsal has 240 and steps correctly, but was not watched from start to end.
- Only Chromium was used. Safari and Firefox were not.
