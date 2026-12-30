# Hub handoff

```text
status: DONE against mocks and local processes. Nothing here has reached Fly.io, a connector or a
        model. One contract change is needed before the built-in agent can run, see below.
branch/commit: agent/hub, see `git log`
owned files: backend/forkcast/{compose,planner,workers,connectors,lifecycle}, infrastructure,
        docs/{RUNNING,SPRITES_RUNBOOK,CONNECTORS,AGENT_PROTOCOL,LIVE_RUN}.md, .env.example, this file
also touched: backend/forkcast/{settings,__main__}.py, which had no owner in this wave
interface versions: contracts 1.1.0, Sprites API 2026-12-01
next gate: docs/LIVE_RUN.md, steps 1 to 5
```

## What is new

| Part | Where |
| --- | --- |
| Built-in agent `forkcast-loop`. The controller asks the model, its tools work in the candidate. Every request is counted, for each fix, minute and day | `workers/chat.py`, `workers/loop.py` |
| Planning with the same counted requests on the hub | `planner/models.py`, `ChatPlanModel` |
| Planning in a Sprite of its own for programs whose connector admits candidates only, or on the hub through a second connection | `planner/sandboxed.py`, `FORKCAST_PLANNER_PLACE` |
| The model's address is looked up where it is used, in the candidate or on the hub, not at start | `compose/minds.py` |
| `doctor --live` | `compose/live.py` |
| Calibration with the unchanged shop | `compose/calibrate.py`, `compose/probe.py` |
| The hub stays awake while an experiment runs | `compose/awake.py` |
| One setup command, `on-hub`, `publish` | `infrastructure/sprites_admin.py` |
| Ready settings for each model | `infrastructure/models/*.env` |

## Contract change needed

`AgentRun.adapter` in `contracts/models.py`: add `"forkcast-loop"`, so that it reads

    Literal["claude-code", "codex", "gemini-cli", "forkcast-loop", "fake"]

then run `scripts/export_schemas.py` and regenerate the web client's types. **Until then the built-in agent is refused at start** with a message that says so, because its runs could not be read back from the database. `docs/CONTRACTS.md`, "Names", should say that the model connector admits `forkcast-hub` for the built-in agent and `fcx-cand-` for the others.

`docs/CONTRACTS.md` also says that nothing that costs money or makes a sandbox runs before `approved`. Planning is now the one stated exception, and it is off until `FORKCAST_PLANNING_USD` is set.

## Bugs found on the way

- With the documented connector prefix `fcx-cand-`, the hub could not look the model up, so it had no agent and no planner at all. The lookup now happens in the candidate.
- A copied `.env.example` sets `FORKCAST_SPRITES_BASE_URL` to nothing, which was taken as an address and stopped the hub.
- The review of the Box requirements was saved in `var/connectors`, while the server read `var/sprites/connectors`. An approval never arrived.
- The hub's setup never sent the web pages.
- `run` asked for three sandboxes and 900 seconds in sprites mode. Now 2 and 2400.

## Results

| Command | Result |
| --- | --- |
| `uv run ruff check .`, `ruff format --check .`, `uv run mypy`, `uv run mypy infrastructure/*.py`, `scripts/secret_scan.sh` | clean |
| the full suite in three parts side by side | 639 passed, 2 skipped, 188 s. The two skipped tests need the contract change |
| the two skipped tests with the contract change applied for the run and taken back | passed, with the other tests of the same files |
| a whole local experiment with the built-in agent, a real HTTP endpoint that plays a script and the test-only reference fix | plan, two fixes, 5 requests, both fixes passed, baseline failed, 70 s |
| `doctor --live` against the mock with the real shop | 8 steps ok, nothing left. Seven kinds of failure stop at the right step with their fix |
| `calibrate` against the mock | receipt and projection. Its numbers describe this machine and are not kept |

The scripted endpoint is a double. It says nothing about how well any model does.

## Risks

- The built-in agent has only met a scripted endpoint. How many requests a real model needs is an estimate, and small free models may write weak patches.
- The routes below the OpenRouter and Gemini connectors are taken from the providers' and Fly.io's pages. `FORKCAST_MODEL_PATH` corrects one without a change of code.
- `on-hub` and `keep-awake` depend on two behaviours of Sprites that no page states. Both say so when they fail.
- Setup restarts the server. It refuses while a sandbox exists, but a plan that is being written at that moment is lost.
- For a Gemini key, nothing on our side can tell a free project from one with billing.
- During development one test of `setup` ran its real `pkill -f "forkcast serve$"` on this shared machine, a few times around 13:00 UTC on December 30, before the tests replaced it. The two servers seen right afterwards had other command lines and were up. A server started as plain `python -m forkcast serve`, with no options, would have been stopped.
