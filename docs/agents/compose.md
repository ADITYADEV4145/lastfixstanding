# Handoff: composition

```text
status: DONE for local mode and rehearsals. Sprites mode is wired in the patch at the end of
        this page, which needs agent/core and agent/partners. It has not reached Fly.io.
branch/commit: agent/compose, see `git log`
owned files: backend/forkcast/{__main__.py,settings.py,rehearsal.py,compose/}, rehearsal/,
        tests/unit/test_settings*, tests/integration/test_compose*, README.md, LICENSE,
        .env.example, scripts/dev.sh, docs/RUNNING.md, this file
interface versions: contracts 1.1.0, unchanged
live vs mock vs skipped: rehearsals ran here with real processes and hand-written patches.
        No model, no connector and no Fly.io call was made. The pages were served and answered,
        but nobody looked at them in a browser.
next gate: G2, after the merge and with real access
```

## Where things are

| File | Holds |
| --- | --- |
| `settings.py` | every `FORKCAST_` variable of the entry point, with checks |
| `compose/parts.py` | the only place where modes differ and where other modules are put together |
| `compose/serve.py` | the server and its shutdown |
| `compose/headless.py` | `run` |
| `compose/public.py` | `export-demo`, `import-demo`, `replay` |
| `compose/doctor.py` | `doctor` |
| `rehearsal.py` | stand-ins for the planner and the coding agent, and the issue file |

## Commands and results, December 30, 2026

| Command | Result |
| --- | --- |
| `uv run ruff check .` | clean |
| `uv run mypy` | 4 errors, all because the engine and `artifacts/demo.py` are still on contract 1.0. None after merging `agent/core` |
| `uv run pytest -q` on this branch | 382 passed, 4 failed. The four build a `DemoReport` with fields that 1.1.0 removed: two in `test_artifacts.py`, one in `test_orchestrator_http.py`, and `test_the_report_is_public_only_after_an_export` here |
| `uv run pytest -q` on a scratch merge with `agent/core` 6a33389, `agent/partners` 9fc3610 and the patch below | 537 passed |
| `scripts/dev.sh rehearsal` in a new clone | installs, builds the pages, serves them, stops on SIGTERM |

## Measured rehearsals

Mode `local`, four shared cores, trials passed out of three. The patches were written by hand.

| Case | Unfixed | take-then-pay | hold-then-confirm | one-till |
| --- | --- | --- | --- | --- |
| `flash-sale` | 0 | 3 | 3 | 3 |
| `flash-sale-two-workers` | 0 | 3 | 3 | 0 |
| `steady-sale` | 0 | 3 | 3 | 3 |
| `double-click` | 0 | 3 | 3 | 3 |
| `retry-after-timeout` | 0 | 3 | 3 | 3 |
| `declined-then-next-buyer` | 3 | 3 | 3 | 3 |
| `authoriser-outage` | 3 | 3 | 3 | 3 |
| `probe-d0e92d3f`, crash, two units each | 0 | 0 | 3 | 3 |
| `probe-17aa8668`, repeats after errors | 3 | 3 | 3 | 3 |
| `probe-9fc31e8a`, copies, two processes | 0 | 3 | 3 | 1 |
| `probe-e34b6869`, crash, two processes | 3 | 0 | 3 | 3 |
| five held-out cases | 0 of 15 | not run | 15 of 15 | not run |
| p95 of `steady-sale`, ms | 300 | 282 | 209 | 1386 |
| lines changed | | 29 | 131 | 7 |

Recommended: hold-then-confirm. It took 5 min 7 s, and 1 min 42 s with one trial. The `no-winner` set (one-till, take-then-pay, pay-then-refund) ended in `no_winner` after 4 min 22 s. Its third patch broke `charges_match_orders` in `double-click` and `retry-after-timeout`, 3 of 3 each. That run also used a case remembered from the first one.

## Behaviour worth knowing

- **Data is kept by mode**, in `var/local`, `var/rehearsal` and `var/sprites`.
- **A rehearsal says so in five places**: `planner_model`, every hypothesis title and rationale, adapter `fake`, the model field of the agent run, and patch origin `test_only`. Candidate ids start with `rehearsal-`, so each event does too. `is_rehearsal` checks the record, not the setting.
- **Model spending is refused until the operator allows it.** `FORKCAST_MAX_MODEL_USD` is 0 by default. `LimitedEngine` checks it and the number of sandboxes at planning time.
- **`run` can only approve a saved plan.** Every plan has a new id and time, so its hash is new as well. `--approve` looks for a waiting plan with that hash and otherwise does nothing.
- **Export needs the database**, so the server has to be stopped first.
- **Uvicorn skips the lifespan after a second Ctrl-C.** `serve` closes the engine again itself for that reason.
- The text of an issue or a plan is stripped of control characters before it is printed.

## What is left for the lead

1. Merge `agent/core` and `agent/partners`, then this branch. A trial merge had no conflicts.
2. Apply the wiring:

   ```
   sed -n '/^```diff$/,/^```$/p' docs/agents/compose.md | sed '1d;$d' | git apply
   ```

   It replaces `_sprites`, uses the factories of `lifecycle/assembly.py` in both modes, closes the shared authoriser and the API client at shutdown, and adds `tests/integration/test_compose_sprites.py`. If a factory was renamed since, only the imports of `parts.py` need a look. Remove the patch from this page afterwards.
3. Add the variables of `ConnectorConfig.from_env` to `.env.example`. Leave out `FORKCAST_MODEL_KIND`, which follows from `FORKCAST_CODING_AGENT`, and `FORKCAST_CONNECTOR_STATE_DIR` and `FORKCAST_LOCAL_ISSUE`, which are not used here.
4. **The pages do not reach the hub.** `sprites_admin.py setup` copies a git bundle, and `apps/web/out` is not in git. It is 1.4 MB, so one more upload would do.
5. After the first real run, update the box at the top of `README.md`, the connector table and the hub section of `docs/RUNNING.md`.
6. The owner has to confirm the MIT licence and the name in it before anything is public.

## Contract changes wanted

1. A field that says a run is a rehearsal, on `ExperimentSpec` or `ExperimentView`, so that the pages can show one clear label. Today they only show the words above.
2. A connection state between `not_configured` and `connected`, for something that was chosen but never tried. It is reported as `not_configured` with a sentence for now.
3. The operator's ceilings for money and sandboxes in `EngineConfig`, next to the two time limits. Then `LimitedEngine` can go.

## Risks

- `/api/capabilities` is public. In sprites mode it asks `sprite-env` about each connector. `ConnectorFinder` keeps the answers for a while, so visitors cannot start a program with every request.
- The model connector is looked up once, at start. If it is connected later, restart the server. The public page works without it.
- The planner runs on the controller with the agent's program, so that program has to be installed on the hub too, or `FORKCAST_PLANNER=messages` used with the Claude connector.
- `docs/STATUS.md` and `docs/DESIGN.md` were not touched. The pages say "Agents at once" and "fake" during a rehearsal.
- Local mode with a real coding agent has never been run.

## Wiring patch

The patch was applied by the lead on December 30.
