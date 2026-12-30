# Handoff: evaluation

```
status: DONE for local mode. No Sprites run and no coding-agent patch has been evaluated.
branch/commit: agent/evaluation, see git log
owned files: demo/lastdrop/, evaluation/, backend/forkcast/evaluation/, tests/unit/test_eval*,
  tests/integration/test_lastdrop*, docs/EXPERIMENT_PROTOCOL.md, this file
interface versions: contracts 1.0.0, evaluator lastdrop-1.0.0+a216ba96fc6d, fixture lastdrop-v1,
  held-out suite lastdrop-heldout-v1
actual commands and output summary:
  uv run pytest -q                       122 passed in 88 s
  uv run ruff check . ; uv run mypy      clean
  (in demo/lastdrop) uv run pytest -q    6 passed
  uv run python -m forkcast.evaluation --trials 3 --patch ...   table in EXPERIMENT_PROTOCOL.md
live vs mock vs skipped: all local, with real uvicorn processes, SQLite files and HTTP. Decision
  tests use synthetic results. Nothing ran on Fly.io.
observed failure cases: the baseline oversold in 20 of 20 flash-sale trials. Three of five
  reference fixes are rejected, one of them only by a generated crash case.
unresolved risks: below
required lead integration: below
next gate: G1 needs the same baseline run on a Sprite, through a Sprites RuntimeFactory
```

## For the platform agent

`LastDropEvaluator(runtimes, authoriser, source, client_factory=..., lanes=...)` takes everything that depends on where the shop runs.

- `RuntimeFactory.open` returns a `TargetRuntime`. Return `charges=[]` from `read_state`; the evaluator adds the ledger. `read_store` and `verify_clean_store` in `runtime.py` can be reused on a database copied out of the sandbox.
- Raise `ApplicationStartError` when the patched code does not start and `InfrastructureError` or a `LifecycleError` for everything else. The verdict depends on it.
- Count one `Application startup complete` per worker and wait for `Uvicorn running on` before trusting `/health`. Uvicorn prints the first line before it binds, so another process on that port can answer for it. This happened to us locally.
- `kill_and_restart` must kill the whole process group with SIGKILL and keep the database.
- `source_tree_sha256` must be `tree_digest` of `demo/lastdrop`. The protocol page has a shell version. If it differs from the validated patch, the candidate does not qualify.
- `ProcessAuthoriserProvider(host=..., port=..., public_url=...)` runs the authoriser beside the controller. `public_url(sandbox, port)` returns the address the shop can reach. The admin port stays on loopback. The shop needs egress to that one address.
- A private sandbox URL that needs headers goes in `client_factory`.
- `lanes` defaults to 1 outside local mode. Expect about 90 seconds a timeline on hardware like this one, plus network time.

## For the orchestrator

- Call `propose_counterexamples` once, after the fixed cases, and run the same cases on the control and every candidate.
- Run the held-out cases before asking whether anyone qualified. `summarise` returns `qualified=False` with `gate_verdict=unknown` until then.
- `parse_model_cases` turns a model's JSON into extra cases.
- With more than one lane, results reach `on_result` one at a time but not in case order. The returned list is in order.
- If timelines are evaluated at the same time on one machine, their response times are not comparable. Serialise at least `steady-sale`.

## Proposed contract changes

1. `LatencySummary.values_ms: list[float]`. Raw samples now travel as a line in `CaseResult.evidence`, because `summarise` cannot pool percentiles without them.
2. `CaseResult.source_tree_sha256` optional. It is 64 zeros when the sandbox never opened.
3. `TargetRuntime.close()`. The evaluator calls it if it exists.
4. `docs/CONTRACTS.md`, `responses_truthful`: add that a status outside the contract breaks it, that a repeated finished request must return 200, and that a lone buyer must be served while stock is left. The evaluator already checks this.
5. `docs/CONTRACTS.md`, authoriser: add that a caller who hangs up before the decision is not charged, and that a new authorisation after a void makes a new charge.
6. Consider a tie when the per-trial values of two candidates overlap. Today only `noise_floor_pct` decides, and an overlap is reported as a limit.

## Risks

- Response times vary by more than the 10% noise floor between runs on a shared machine.
- The hold limit of 500 ms assumes twenty requests reach the authoriser in that time. On a slow sandbox raise `HarnessTiming.hold_limit_ms`, below the shop's authoriser timeout of two seconds. It changes the workload digest.
- A crash between capture and order is not tested.
- `process-local-lock` survived the held-out crash case in one trial of three. Cases without a full hold can be intermittent for wrong patches. The correct ones passed 240 of 240.
