# Handoff: personal agent, planner and orchestration

```text
status: DONE for local code. The acceptance point "real model produces a plan and two patches" is
        BLOCKED on model access and a spending limit.
branch/commit: agent/orchestration, see `git log`
owned files: backend/forkcast/{orchestrator,planner,workers,memory,artifacts},
        tests/unit/test_{orchestrator,planner,workers,memory,artifacts}*, docs/AGENT_PROTOCOL.md,
        docs/agents/orchestration.md
interface versions: contracts 1.0.0, unchanged
commands: uv run ruff check . | uv run mypy | uv run pytest -q
live vs mock vs skipped: every committed test uses doubles with mode `fake` and real git on
        throwaway repositories. No Fly.io call, no connector call and no model call was made.
next gate: G1, then G2 with one real provider
```

## Putting it together

```python
from forkcast.orchestrator.build import build_engine
from forkcast.orchestrator.config import EngineConfig
from forkcast.orchestrator.engine import EngineParts
from forkcast.planner.models import CliPlanModel, MessagesPlanModel
from forkcast.planner.profile import lastdrop_profile
from forkcast.workers.adapters import CliOptions
from forkcast.workers.agent import CliCodingAgent

engine = build_engine(
    data_dir,                       # forkcast.db, artifacts/ and public/demo.json live here
    EngineParts(
        lifecycle=lifecycle,        # LifecycleProvider; its mode is the engine's mode
        templates=templates,        # TemplateBuilder
        evaluator=evaluator,        # Evaluator
        profile=lastdrop_profile(fixture_digest=..., lockfile_digest=...),
        plan_model=None,            # CliPlanModel(adapter, CliOptions(...), max_usd_per_call=...)
                                    # or MessagesPlanModel(base_url, model, headers=...)
        agent=None,                 # CliCodingAgent(adapter, lifecycle, CliOptions(...))
        issues=None,                # IssueSource
        memory=None,                # FailureMemory; None means LocalFailureMemory
        capabilities=None,          # async () -> list[Capability]
        requirements=None,          # async (Project) -> list[ApprovedRequirement]
        exporter=None,              # async (ExperimentView, [(ArtifactRef, bytes)]) -> receipts
        config=EngineConfig(),
    ),
    store=None,                     # Store(path), when another part shares the database
)
await engine.start()                # settles interrupted work; `run` answers 503 before this
app = create_app(engine, auth, web_dir=...)
await engine.close()                # stops runs, cleans up, releases the database
```

`create_app` has no lifespan hook, so the entry point has to call `start` and `close` on the server's own event loop.

Not in the Engine protocol but useful to the entry point: `record_evidence(evidence, experiment_id=None)` for connectors, `demo_report(experiment_id, source_commit)` to review the public copy, `publish_demo(experiment_id, source_commit, confirm=True)` to publish it, and `join(experiment_id)`.

An issue source should call `record_evidence` before it returns an `IssueRef` with that `evidence_id`. The engine then attaches the receipt to each experiment that uses the issue.

## Decisions worth knowing

- **One controller.** The database is locked for one process and one experiment runs at a time (`max_active_experiments`), because the Free plan's Sprites are shared by all experiments.
- **Every phase has a new fork.** Fixed cases, exploratory cases and held-out cases never share a sandbox. With default settings that is up to nine evaluation forks for two candidates.
- **Evaluation is serial unless the mode is `sprites`.** On one machine, evaluating side by side would distort latency. `parallel_evaluation` overrides it.
- **Overlap is measured.** The manifest fact `parallelism` holds the peak number of coding agents at work together and the seconds they overlapped. With two slots it is always one.
- **Terminal state is the last event.** Evidence is written, then sandboxes are removed, then the state changes, so the event stream never ends before cleanup.
- **A sandbox that cannot be removed keeps its slot**, is listed as orphaned in `cleanup.completed`, and is tried again at the next start.
- **"No winner" needs everyone tested.** If infrastructure stopped a candidate and nobody else qualified, the evaluator's `no_winner` is lowered to `inconclusive`. The engine never raises an outcome.
- **The control timeline ends as `rejected`** when the baseline breaks an invariant. The interface may want a softer word for it.
- **Held-out failures are not saved to memory.** They would reach the next plan and stop being held out.
- **Approval also covers the setup.** A run is refused when the evaluator version, held-out digest, fixture or lockfile changed since approval.

## Checked against the other branches

On December 30, unfinished working copies of `agent/platform` and `agent/evaluation` were combined with this branch in a scratch folder outside the repository. `LocalLifecycle`, `RepositoryTemplateBuilder` and `LastDropEvaluator` ran a complete experiment in mode `local`, once with three slots (96 s) and once with two (83 s), one trial each. The two patches were written by hand and applied by a stand-in for the CLI, so this shows that the parts fit. It is not a result, and nothing from it is kept.

It needed `install_env` with this machine's certificate settings for the template builder, and it needs `test_command` to be `.venv/bin/python -m pytest -q`, which is now the default.

## Assumptions about other modules

- `SandboxRef.workdir` is the root of a git repository whose `HEAD` is the clean template commit.
- `fork`, `destroy` and `exec` raise `LifecycleError` and set `retryable` only when a repeat is safe. A failed `fork` can be looked up by name through `list_owned`.
- `exec` kills the command when its caller is cancelled or its timeout passes.
- `list_owned` and `destroy` use a record that survives a controller restart.
- Results carry the tree digest that `validate_patch` returned or the one from `TemplateBuilder.tree_digest`. **The evaluator itself accepts only its own format, and the platform's digest has another one.** In `sprites` mode the `tree_digest` given to `SpritesRuntimeFactory` has to produce the evaluator's format, or every candidate stays unqualified.

## Unresolved risks

- No command in the adapter table has met a real provider. Expect one round of adjustment, mostly around authentication.
- Fly.io's exec limit is 10 minutes and `per_worker_seconds` allows 15. Keep the budget at 600 or less on Sprites.
- Only one trial for each case was run in that check, never three. One trial for two candidates takes about 90 s on this machine, so three trials should fit in the default 15 minutes, but measure it on Sprites before recording.
- The near-duplicate check compares words, not mechanisms.
- Planning calls a model before approval. It is an owner action with its own budget check, but it is not covered by the plan's approval.

## Contract changes proposed

None are needed. Two would help later:

1. `AgentTask.max_model_usd`, so that the adapter does not work out its share from the budget.
2. An optional `PlanModel.last_usage`, so that planning cost can be shown beside the agents' cost.
