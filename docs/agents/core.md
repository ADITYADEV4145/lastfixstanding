# Core follow-up handoff

    status: DONE for local mode. Sprites mode works against the mocked API only. No Sprite, connector or model was used.
    branch: agent/core
    interface versions: contracts 1.1.0, evaluator lastdrop-1.0.0+7ecbcfe7167f
    owned files: backend/forkcast/{orchestrator,planner,workers,memory,artifacts,lifecycle,evaluation}, demo,
      evaluation, infrastructure, their tests and docs
    next gate: smoke test on real Sprites, then the baseline through sprites_evaluator on the hub

This page replaces what `platform.md`, `orchestration.md` and `evaluation.md` say about names, wiring, fork use, ties and the control's last state.

## Putting it together

```python
from forkcast.lifecycle import (
    LocalLifecycle, SpritesApi, SpritesApiConfig, SpritesLifecycle,
    local_evaluator, local_templates, sprites_evaluator, sprites_templates, lockfile_digest,
)

local_evaluator(repo=REPO_ROOT, *, lanes=2) -> LastDropEvaluator
sprites_evaluator(lifecycle, repo=REPO_ROOT, *, hub="forkcast-hub", authoriser_port=9100, lanes=2,
                  settings=None, http=None) -> LastDropEvaluator
local_templates(lifecycle, repo=REPO_ROOT, *, env=None) -> RepositoryTemplateBuilder
sprites_templates(lifecycle, repo=REPO_ROOT, *, model_hosts=(), internal_hosts=(), python=None,
                  app_python=None) -> RepositoryTemplateBuilder
```

- `repo` is a git checkout that contains the project's `allowed_revision`.
- `local_templates` takes `SSL_CERT_FILE`, `HTTPS_PROXY`, `NO_PROXY`, `UV_SYSTEM_CERTS` and `UV_CACHE_DIR` from the environment, if they are set, and nothing else.
- `model_hosts` are the gateway's host names. Without them no candidate can call a model.
- Await `evaluator.close()` after `engine.close()`. It ends the authoriser, which otherwise ends with the controller's process.
- `lastdrop_profile(fixture_digest=evaluator.fixture_digest, lockfile_digest=lockfile_digest(repo, commit))` as before.
- `sprites_evaluator` has to run on the hub, because forks reach the authoriser through the hub's service.

A failure memory of its own also needs `list_records(project_id)`, newest first.

## What changed

- **Names.** `fcx-<role>-<experiment>-<n>`, counted from 1. A name of another role or experiment is refused.
- **Two locks on the model.** The connector admits by prefix. Control and evaluation forks also lose the network rule for the gateway as soon as they exist.
- **Readiness.** The Sprite itself checks that every worker is up, the port is bound, and each socket on it belongs to a process of this start. Another program on the port is an infrastructure error.
- **Fewer calls.** One command prepares a trial and returns its database, one reads the store. A trial takes about nine commands, before about twenty. The template compiles bytecode, which halves each start of the shop in both modes.
- **Lanes.** Several trials run side by side in one fork, each with its own service and port. Timed trials run while the evaluator does nothing else, also across timelines.
- **Forks.** Fixed and generated cases share a fork when nobody waits for its slot. Held-out cases always get a new one.
- **Ties.** Overlapping single trials are a tie. The baseline is a speed target only when it passes.
- **Cancelling.** The evaluator cancelled its lanes twice, and the second time could interrupt the clean-up of the first. Fixed, and so is an authoriser left behind by a cancellation while it started.
- **Sources.** A fork whose digest differs from the validated patch is refused, and a result without a digest cannot pass or fail.
- **Public report.** Patch text is redacted, shown whole or left out, and only for patches in the view. `sha256` always names the original bytes.

## Results

| Command | Result |
| --- | --- |
| `uv run ruff check .`, `uv run mypy`, `uv run mypy infrastructure/*.py` | clean |
| `uv run pytest -q` | 384 passed, 1 deselected (live), 230 s |
| three candidates end to end, local, one trial | 54 trials in 59 to 68 s |
| two wrong candidates end to end, local | 33 trials in 32 to 41 s, `no_winner` |
| cancel in the middle of a trial | about 7 s with the template, no process, folder or temporary file left |
| five reference fixes, three trials | table in `docs/EXPERIMENT_PROTOCOL.md`, same verdicts as before |

In the end-to-end run the plan and the agent are test doubles and the patches are the test-only reference fixes, marked `test_only`. The compensation fix passed all seven fixed cases and failed two generated crash cases. The process lock failed with two processes. The leased reservation passed all 16 cases and was recommended. The template's digest did not change.

A complete experiment also ran in mode `sprites` against the mock with the real shop, 129 trials, on 2 and on 4 slots. It was a rehearsal of our code and is not kept as a result.

The suite was 159 s before and is now 230 s, of which about 105 s are the new end-to-end runs. The 20-trial baseline reproduction is unchanged.

## Budgets for real Sprites

`docs/SPRITES_RUNBOOK.md`, "How long an experiment takes". Free plan: 2 slots, 1 worker, 300 s for each agent, `wall_clock_seconds` 2400. Four slots: 2 workers, 1500. The default of 900 s with 3 slots fits neither.

## Proposed contract changes

1. `Budget` defaults: `max_live_sandboxes=2`, `max_concurrent_workers=1`, `wall_clock_seconds=2400`. With 3 the second candidate's fork is refused on the Free plan and counts as never tested.
2. `ScenarioParams.crash_point: "before_decision" | "after_capture"`, the second allowed only with stock for every buyer. It would close the last disclosed gap. `docs/EXPERIMENT_PROTOCOL.md` explains why it is fair only then.
3. `PatchText.redacted: bool`, so a page can say why a text does not match its hash.

## Risks

- Everything in the Unconfirmed table of the runbook. New there: whether forks keep four services, and whether new network rules on a fork apply in place.
- The time estimate assumes 0.3 s for a command. The smoke test now measures it.
- Redaction can blank a harmless line of a patch, for example one that assigns to a name like `authorization`. Read the report before publishing it.
- The end-to-end tests need `uv` and either PyPI or a filled cache. Without a git checkout they are skipped.
