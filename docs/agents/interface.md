# Handoff: interface

```text
status: PARTIAL. Every screen is built, type checked and tested below the browser.
        No page has been seen in a browser yet: see "Not verified".
branch/commit: agent/interface, see `git log`
owned files: apps/web, tests/e2e/ui_server.py, docs/DESIGN.md, docs/agents/interface.md
interface versions: contracts 1.0.0, unchanged. Types generated from schemas/openapi.json
next gate: G2, one local run of the real engine behind this interface, then screenshots
```

## Commands

Run in `apps/web`, Node 22.12 or newer.

| Command | What it does | Result on December 30, 2026 |
| --- | --- | --- |
| `npm ci` | locked install | 0 known vulnerabilities |
| `npm run types:check` | generated types match the contract | clean |
| `npm run typecheck` | strict TypeScript | clean |
| `npm run lint` | ESLint, no warnings allowed | clean |
| `npm test` | unit and server-rendered tests | 90 passed |
| `npm run test:build` | production build, then 8 checks on it, 3 of them over HTTP | 8 passed |
| `npm run e2e` | Playwright, 48 tests | **not run**, no browser here |

`npm run build` writes `apps/web/out`. Pass that folder to `create_app(..., web_dir=...)`.

`npm run types` regenerates the types after a contract change. `npm run build:fixtures` builds the sample data variant into `out-fixtures`.

## Live, mock, skipped

Nothing here touched Fly.io, a connector or a model. The HTTP tests use the real `create_app`, real cookies, the real plan digest and the real event stream, with a test double for the engine in mode `fake` (`tests/e2e/ui_server.py`). That test signs in, adds a project, imports an issue, plans, is refused for an early start and for a wrong digest, approves, starts twice with one key, survives a broken event stream without losing or repeating an event, reads the decision and downloads the patch.

The sample data passes the Pydantic models, validators included.

## Not verified

`/opt/pw-browsers` does not exist on this machine, no other browser is installed and browser downloads are switched off. So these requirements are open:

- screenshots at 1440x900 and 390x844, and the two rounds of improvement based on them
- axe checks in a real page
- no horizontal scroll at 390 pixels
- focus order, keyboard use of the map, reduced motion, downloads and hydration in a real page

What was done instead, and does not replace them: the drawn parts (requests, shelf, marks, graph lines) were rendered from their SVG to PNG and looked at; text widths were calculated from the bundled fonts to set the breakpoints; contrast is computed in a test; and the rendered text of the main screens was read through once.

To close it on a machine with Chromium that matches Playwright 1.63:

```text
cd apps/web && npm ci && npm run build && npm run build:fixtures && npm run e2e
```

Set `CHROMIUM_PATH` to use another Chromium. Screenshots go to `apps/web/e2e/shots`, which git ignores. The Playwright files live in `apps/web/e2e`, not `tests/e2e`, so that they share the lockfile. They have been type checked and listed but never executed, so expect a few selectors to need fixing.

## Contract changes wanted

1. **Patch text in the public copy.** `DemoReport.patch_texts: list[PatchText]` with `patch_id`, `sha256` and `text`. Without it a visitor sees which files changed and the fingerprint, but not the diff. The viewer is ready for it.
2. **The keys of `CaseResult.status_counts`.** Please fix the vocabulary. The interface reads 201, 200, 409, 402, any other three-digit code as an error, and everything else as "no answer". A total below `requests_total` also shows as "no answer".
3. **The saved computer.** `ExperimentView.template: SandboxRef | None` and `checkpoint: CheckpointRef | None`. Its name is only guessed at today from `template.ready` event data (`sandbox_name` or `name`).
4. **Event data.** Document that `experiment.state` and `timeline.state` carry `data.state`. The interface applies it at once and then refetches.
5. **Receipts and memory for the owner.** `connector_evidence` and `memory_matches` exist only in `DemoReport`, so the owner's own log page cannot show them.
6. **A list of verified failures.** `GET /api/memory?project_id=`. Only search exists, so the memory page starts empty until something is typed.

`ComparisonView.cases` has to hold every case that has results, generated and held-out ones included. If one is missing, the replay says how many results it cannot show.

## Known gaps

- The live page refetches the experiment and the comparison after events, at most once every 400 ms.
- "Export to Box" appears when Box is connected or tested and a decision exists. It has only met the test double.
- Voice input and WorkOS sign-in are not built.
- The multiverse has been laid out for up to three timelines with three test forks each.
