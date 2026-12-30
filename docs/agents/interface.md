# Handoff: interface

```text
status: READY for a real run. Every screen was looked at in Chromium 158 at 1440x900, 1280x720,
        768x1024 and 390x844, with sample data and with real local rehearsals.
        No run on Sprites and no model-written patch exists yet.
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
| `npm test` | unit and server-rendered tests | 159 passed |
| `npm run test:build` | production build, then checks on it, some over HTTP | 8 passed |
| `npm run e2e` | Playwright, both builds must exist | 108 passed |

```text
npm run build && npm run build:fixtures && CHROMIUM_PATH=/path/to/chrome npm run e2e
```

`npm run build` writes `apps/web/out`. Pass that folder to `create_app(..., web_dir=...)`. Set `FORKCAST_SITE_URL` to the public address when you build for release. Link previews need full addresses, so without it the pages carry no picture for them.

`node brand/render.mjs` draws the social card and the touch icon again after a change in `brand/card.html` or `src/app/icon.svg`.

The product name is `NAME` in `apps/web/src/lib/brand.ts`, with `TAGLINE` next to it. Change it there, run `node brand/render.mjs`, build again. Pages, header, social card and tests follow.

## What changed after the design review

All 30 findings of the review of December 30 are dealt with. The larger ones:

- The node editor is gone, and `@xyflow/react` with it. The branching view, the board of the home page, the phone version and the strips in the list are one drawing in plain SVG. `lib/run.ts` turns a run into lanes and marks, `lib/plot.ts` gives them places, `components/lines/` draws them.
- One visual system for every screen, the owner's included. It is written down in `docs/DESIGN.md` and closed in `globals.css`.
- Code is set in JetBrains Mono, and the brackets of B612 are replaced everywhere.
- The replay was timed again and keeps its layout. On a phone it has a strip of the lines under the controls.
- Every sentence about the rehearsal, what agents could see, and the search was checked against what the code does.
- `redacted` from contract 1.1.0 is in the sample data, so the sample build compiles again.

Built differently from the review's drawing: the red block itself is the stop, so there is no second cross behind it. The home page shows the writing part of each line too, so that both places tell the same story. Later rounds of tests get their own ring, because the log shows a fresh fork for each.

## What the browser tests cover

- every screen at 1440x900 and 390x844: axe, no sideways scrolling, an empty console
- the drawing with one, two and three fixes, a refused patch, a lost fork and long titles, at five window sizes: no words on top of each other
- the replay at both sizes and with two and three fixes: every scene, its height, axe, the rehearsal label in view
- the replay by itself from start to end in real time, with a pause, and the true time at the end
- keyboard only: the drawing, the list, the replay
- reduced motion: nothing moves
- the owner's path through the real HTTP layer, with the event stream broken once at event 40: no event lost, none shown twice
- downloads by the owner and by a visitor

## Live, mock, skipped

Nothing here touched Fly.io, a connector or a model.

The browser tests use sample data, or the real `create_app` with a test double for the engine.

Separately, three runs of the local rehearsal at commit 9d90952 were exported and read through the production build: three fixes with three trials (2 min 51 s, 16 tests), two fixes with one trial, and one that stopped on an error. Every scene of the replay was stepped through and filmed with the first of them. This check is not in the test suite.

## Contract notes

The six changes asked for last time are in 1.1.0 and are used. Wanted now, none of them blocking:

1. `Timeline` keeps only the last sandbox name, while a test timeline is forked once for each phase. The page therefore counts and draws forks from the log.
2. `facts` has no fixed keys. The page reads `template_tree_before`, `template_tree_after`, `parallelism` and `peak_live_sandboxes`, and lists the rest as they are.
3. The time at which each request ended is not recorded, so marks are grouped by answer and not by order.

## Known gaps

- At commit 2759e64 the rehearsal itself does not finish: it ends inconclusive because the evaluator meets a charge without `amount_cents` (`StoreCharge.amount_cents Field required`). The page shows that run correctly. The fix belongs to the evaluator.
- Texts that come from the server are shown as they are. Some of the rehearsal's own texts still say "by hand".
- At 1280x720 a home page with three fixes shows the third line, and its notes begin under the edge of the screen.
- The specification's Replay laboratory is the tab called Tests, because the public page now has the real replay.
- The live page refetches the experiment and the comparison after events, at most once every 400 ms.
- "Export to Box" appears when Box is connected or tested and a decision exists. It has only met the test double.
- Voice input and WorkOS sign-in are not built.
- Only Chromium was used. Safari and Firefox were not.
