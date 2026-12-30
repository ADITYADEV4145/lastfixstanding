# Platform handoff

    status: PARTIAL. Local mode is done and tested. Sprites mode is written from the documentation and only mocked. Live gate: BLOCKED on Fly.io access.
    branch/commit: agent/platform, code at df0ef6b, this page follows it
    owned files: backend/forkcast/lifecycle, infrastructure, tests/unit/test_lifecycle*, tests/live/test_sprites_smoke.py, docs/SPRITES_RUNBOOK.md, docs/agents/platform.md
    interface versions: contracts 1.0.0, Sprites API 2026-12-01
    next gate: G0, then the smoke test for G1

## Commands and results

| Command | Result |
| --- | --- |
| `uv run ruff check .` | clean |
| `uv run mypy` and `uv run mypy infrastructure/*.py` | clean, strict |
| `uv run pytest -q` | 74 passed, 1 deselected |
| `uv run pytest -m live` | 1 skipped, no configuration |
| `scripts/secret_scan.sh` | clean |
| the real LastDrop, copied from the evaluation worktree while still uncommitted, through the local builder | template in 2.8 s, 6 of its own tests pass in a fork, digest equals the evaluator's |

## Live, mock, skipped

- Real: `LocalLifecycle`, the local template builder, process killing, path checks, the shell scripts that also run inside a Sprite.
- Mocked: everything that speaks to `api.sprites.dev`, the setup, teardown and smoke scripts, `SpritesRuntimeFactory`. The mock runs the commands in local folders, so it proves our side of the exchange and nothing about Fly.io.
- Skipped: the live smoke test. No Sprite has been created.

## Wiring

    from forkcast.lifecycle import *

    LocalLifecycle(data_dir, *, max_sandboxes=None, search_path=None)
    SpritesApiConfig.from_env(os.environ)
    SpritesApi(config, http=None)
    SpritesLifecycle(api, ledger_path, settings=None)          # SpritesSettings
    RepositoryTemplateBuilder(lifecycle, repo, *, fixture_digest, install_env=None, python=None,
        app_python=None, build_policy=BUILD_POLICY, policy=None, labels=())
    SpritesRuntimeFactory(sprites_lifecycle, *, read_store, tree_digest, settings=None, http=None)
    hub_service_url(hub="forkcast-hub", *, port=9100, service="authoriser")
    lockfile_digest(repo, commit)
    run_policy(allowed_hosts)

- `fixture_digest` is `HarnessAssets().fixture().digest`.
- `read_store` is `lambda path, stock: evaluation.runtime.read_store(path, fixture, stock)`, `tree_digest` is `builder.tree_digest`.
- `RuntimeSettings(application_error=ApplicationStartError, infrastructure_error=InfrastructureError)` with the evaluator's classes, or a broken patch will not be told apart from broken machinery.
- On the controller the authoriser needs `host="0.0.0.0", port=9100, public_url=hub_service_url()`.
- `policy=run_policy([model gateway host])` for templates whose forks call a model.
- `install_env` for the local builder must carry proxy and certificate variables if this machine needs them. Nothing is passed on by itself.
- `prepare` returns `BuiltTemplate`, a `PreparedTemplate` with `upstream_commit`, `first_commit` and `lockfile_digest`.
- Setup gives the served command `FORKCAST_MODE=sprites` and `FORKCAST_SPRITES_TOKEN_FILE`. The entry point has to read them.

## Observed failure cases

Tested: timeout and cancellation with children in their own session, an unconfirmed kill, an error inside a 200, a cut stream, a fork that happened although its answer was lost, a cancelled fork, plan and rate limits, a 502 on exec, links and traversal, a replaced Sprite, a stranger with our name, an inherited controller label, a commit with a credential or a link, an application that does not start.

## Unresolved risks

The Unconfirmed table of the runbook. The largest three: how granted lifecycle calls are made from inside a Sprite, whether a name-prefix token is enough, and whether deny-all rules leave the internal network open.

## Proposed changes for the lead

1. `per_worker_seconds` allows 900, a Sprite command 585. Lower the limit to 580 or check it in the planner for `sprites`.
2. The coding agent's test command is `python -m pytest`. In a fork the packages are in `.venv`, so it should be `.venv/bin/python -m pytest`.
3. Labels asked for in `fork` are not applied unless an administrator's token is used, because forks inherit them. `SandboxRef.labels` holds the real ones. To let only candidates use the model connector, put the role first in names, for example `forkcast-cand-exp-...`, and give the connector that prefix. It needs a change in `names.py`, the token prefix and the pipeline together.
4. `Budget.max_live_sandboxes` should be 2 for the Free plan.
