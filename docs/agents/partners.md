# Partner integrations handoff

    status: PARTIAL. All code is written and tested against mocks. No real provider was called. Live gate: BLOCKED on Fly.io access.
    branch/commit: agent/partners, see `git log`
    owned files: backend/forkcast/connectors, tests/unit/test_connectors*, tests/live/test_connectors_live.py, docs/CONNECTORS.md, docs/SPONSOR_EVIDENCE.md, docs/agents/partners.md
    interface versions: contracts 1.1.0
    next gate: G1 for GitHub, G3 for Box and Pinecone

## Commands and results

| Command | Result |
| --- | --- |
| `uv run ruff check .` | clean |
| `uv run mypy` | clean for `connectors`. Three known errors in `artifacts/demo.py` and `orchestrator/engine.py`, as before this work |
| `uv run pytest -q` | 454 passed, 3 failed, 6 deselected. The same 3 failed before this work, from the unfinished move to contract 1.1.0 |
| `uv run pytest -q tests/unit/test_connectors*` | 119 passed |
| `uv run pytest -m live tests/live/test_connectors_live.py` | 5 skipped, not configured |

## Live, mock, skipped

- Real: the subprocess call, with a stand-in program for `sprite-env`. Parsing, limits, hashes, the review file, export of an experiment from the fake engine.
- Mocked: every HTTP answer, shaped from public documentation, not recorded. Mock embeddings and scores are fixed values.
- Skipped: every live check.

A receipt says `sprites_gateway` only when no transport was injected, so tests cannot make one that looks real.

## Wiring

    from forkcast.connectors import ConnectorConfig, build_connectors

    parts = build_connectors(
        ConnectorConfig.from_env(),
        record=record_evidence,      # called for each attempt, before a result is returned
        local_memory=LocalFailureMemory(store, mode),
        mode=mode,
    )
    EngineParts(..., issues=parts.issues, memory=parts.memory, requirements=parts.requirements,
                exporter=parts.exporter, capabilities=parts.capabilities)

`record` is `engine.record_evidence`, but the engine needs the parts first. Pass a small function that looks the engine up when it is called. Building makes no call and starts no process.

`capabilities()` covers github, model, box, pinecone and deepgram. The composition adds sprites and workos. `parts.model.model_endpoint("claude")` gives `base_url`, `env` and `extra_args` for `CliOptions`.

## Decisions

- Connector failures are `EngineError`s with safe text, so the HTTP layer can show them as they are.
- Nothing follows a redirect. Proxies and `.netrc` are ignored, because `.netrc` could add credentials.
- Reads are repeated after 429 and 5xx, writes only after 429. Pinecone's embed, upsert and query count as repeatable.
- Unreviewed Box requirements are left out and shown as waiting. A file that changed after its review stops planning, so that approved rules do not vanish quietly.
- A scenario from Box reaches the planner as text. It does not become a case.
- Pinecone uses the hosted `/embed` with a plain dense index. The newer document index would hide the model from us, and it is not known whether the connector passes those routes on.
- `CompositeMemory` keeps every failure locally and gives Pinecone 15 seconds. The engine allows 30.
- `PineconeIndex` alone is not a `FailureMemory`: it has no `list_records`. The composite has it, from the local store.

## Failure cases covered

Restricted, not connected, outside a Sprite, slow lookup, cut-off JSON, foreign gateway address, 3xx, 401, 403 in three forms, 404, 409, 429 with a wait that is too long, 5xx, oversize, network loss. Wrong repository, pull request instead of an issue, moved issue. Foreign Box folder, trash, wrong type, hash mismatch after download and upload, taken folder names. Wrong index, metric, model or embedding size, foreign or unverified search results. Instructions in issue and Box text.

## Unresolved risks

- See the unconfirmed list in `docs/CONNECTORS.md`. The Pinecone index route is the one that blocks a feature.
- The instruction filter for Box is a word list. The owner's review is the real protection.
- `export` can stop halfway. Its receipts are recorded without an experiment id then, and the folder stays in Box.
- `build_demo_report` clears Box and Pinecone ids from its evidence list, but `connector.completed` events carry the same receipts in `data`.

## For the lead

1. **`docs/CONTRACTS.md`, Names:** "The model connector admits `fcx-cand-` and `forkcast-hub`" is not possible with one connector, which has a single name prefix. Decide how the controller plans. `docs/CONNECTORS.md` lists the choices.
2. Give `LocalFailureMemory` the contract's `list_records`, which the composite calls.
3. Optional: a route that calls `requirements.propose()` and `approve()`. Until then `python -m forkcast.connectors.review` does it.
4. Optional: put `memory.status` in the experiment's facts, to show who answered.
5. Clear `resource_id` in published events too.
