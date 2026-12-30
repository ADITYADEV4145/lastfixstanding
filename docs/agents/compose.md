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

```diff
diff --git a/backend/forkcast/compose/parts.py b/backend/forkcast/compose/parts.py
index e9d643d..d4e765b 100644
--- a/backend/forkcast/compose/parts.py
+++ b/backend/forkcast/compose/parts.py
@@ -3,6 +3,7 @@
 from __future__ import annotations
 
 import asyncio
+import logging
 import os
 import shutil
 import subprocess
@@ -10,7 +11,10 @@ import sys
 from collections.abc import Awaitable, Callable, Mapping
 from dataclasses import dataclass, field, replace
 from pathlib import Path
+from urllib.parse import urlsplit
 
+from ..connectors import ConnectorConfig, ConnectorError, build_connectors
+from ..connectors.model import ModelKind
 from ..contracts.interfaces import (
     CodingAgent,
     EngineError,
@@ -21,9 +25,27 @@ from ..contracts.interfaces import (
     PlanModel,
     TemplateBuilder,
 )
-from ..contracts.models import Capability, ConnectionState, ExperimentView, PlanRequest
-from ..evaluation import HarnessAssets, LastDropEvaluator
-from ..lifecycle import LocalLifecycle, RepositoryTemplateBuilder, lockfile_digest
+from ..contracts.models import (
+    Capability,
+    ConnectionState,
+    ConnectorEvidence,
+    ExecutionMode,
+    ExperimentView,
+    PlanRequest,
+)
+from ..evaluation import HarnessAssets
+from ..lifecycle import (
+    LocalLifecycle,
+    SpritesApi,
+    SpritesApiConfig,
+    SpritesLifecycle,
+    local_evaluator,
+    local_templates,
+    lockfile_digest,
+    sprites_evaluator,
+    sprites_templates,
+)
+from ..memory.local import LocalFailureMemory
 from ..orchestrator.config import EngineConfig
 from ..orchestrator.engine import (
     CapabilityProvider,
@@ -40,18 +62,12 @@ from ..settings import REPO_ROOT, Mode, Settings
 from ..workers.adapters import ADAPTERS, CliOptions
 from ..workers.agent import CliCodingAgent
 
-# What a package download may need from the surroundings of this process. None of it reaches the
-# application or a coding agent.
-INSTALL_VARIABLES = (
-    "HTTP_PROXY",
-    "HTTPS_PROXY",
-    "NO_PROXY",
-    "SSL_CERT_FILE",
-    "SSL_CERT_DIR",
-    "UV_NATIVE_TLS",
-    "UV_SYSTEM_CERTS",
-    "UV_DEFAULT_INDEX",
-)
+log = logging.getLogger("forkcast.compose")
+MODEL_KINDS: Mapping[str, ModelKind] = {
+    "claude-code": "claude",
+    "codex": "codex",
+    "gemini-cli": "gemini",
+}
 
 
 class SetupError(Exception):
@@ -190,26 +206,72 @@ def _local(settings: Settings, env: Mapping[str, str]) -> _Place:
         max_sandboxes=settings.max_sandboxes,
         search_path=_search_path(env) if settings.coding_agent != "none" else None,
     )
-    install = {k: env[k] for k in INSTALL_VARIABLES if env.get(k)}
-    # The cache that `uv sync` has just filled, so most packages are not downloaded again.
-    install["UV_CACHE_DIR"] = env.get("UV_CACHE_DIR") or str(Path.home() / ".cache" / "uv")
-    evaluator = LastDropEvaluator()
+    evaluator = local_evaluator()
     return _Place(
         lifecycle=lifecycle,
-        templates=RepositoryTemplateBuilder(
-            lifecycle, REPO_ROOT, fixture_digest=evaluator.fixture_digest, install_env=install
-        ),
+        templates=local_templates(lifecycle, env=env),
         evaluator=evaluator,
         capabilities=_local_capabilities(settings),
         route=_Route(settings.model_base_url, {name: env[name] for name in settings.agent_env}),
         issues=IssueFile(settings.issue_file),
+        closers=[evaluator.close],
     )
 
 
 async def _sprites(settings: Settings, env: Mapping[str, str], store: Store) -> _Place:
-    raise SetupError(
-        "Sprites mode is not put together yet. Nothing was created and nothing was contacted. "
-        "docs/agents/compose.md says what is left."
+    try:
+        config = SpritesApiConfig.from_env(env)
+        wanted = replace(
+            ConnectorConfig.from_env(env),
+            state_dir=settings.data_dir / "connectors",
+            model_kind=MODEL_KINDS.get(settings.coding_agent),
+        )
+    except (OSError, ValueError) as exc:
+        raise SetupError(f"The settings for Sprites are not usable: {exc}") from exc
+    if config.token is None and "FORKCAST_SPRITES_BASE_URL" not in env:
+        raise SetupError("Sprites mode needs FORKCAST_SPRITES_TOKEN_FILE. See docs/RUNNING.md.")
+
+    def record(evidence: ConnectorEvidence) -> None:
+        with store.tx() as tx:
+            tx.save_evidence(evidence, None)
+
+    mode = ExecutionMode.SPRITES
+    connected = build_connectors(
+        wanted, record=record, local_memory=LocalFailureMemory(store, mode), mode=mode
+    )
+    route = None
+    if wanted.model_kind is not None:
+        try:
+            endpoint = await connected.model.model_endpoint(wanted.model_kind)
+            route = _Route(endpoint.base_url, endpoint.env, endpoint.extra_args)
+        except ConnectorError as exc:
+            # The public page has to work even when no experiment can.
+            log.warning("no coding agent: %s", exc.message)
+    host = urlsplit(route.base_url or "").hostname if route else None
+
+    api = SpritesApi(config)
+    lifecycle = SpritesLifecycle(api, settings.data_dir / "sprites-ledger.json")
+    evaluator = sprites_evaluator(lifecycle)
+
+    async def capabilities() -> list[Capability]:
+        sprites = Capability(
+            name="sprites",
+            state=ConnectionState.NOT_CONFIGURED,
+            detail="A token is set. It is tested when an experiment starts.",
+        )
+        return [sprites, *await connected.capabilities()]
+
+    return _Place(
+        lifecycle=lifecycle,
+        templates=sprites_templates(lifecycle, model_hosts=[host] if host else []),
+        evaluator=evaluator,
+        capabilities=capabilities,
+        route=route,
+        issues=connected.issues,
+        memory=connected.memory,
+        requirements=connected.requirements,
+        exporter=connected.exporter,
+        closers=[evaluator.close, api.close],
     )
 
 
@@ -228,12 +290,13 @@ def _minds(settings: Settings, place: _Place) -> tuple[PlanModel | None, CodingA
         name = settings.coding_agent
         options = CliOptions(
             model=settings.model,
-            base_url=route.base_url,
+            # On Sprites the connector's own settings already hold the address.
+            base_url=route.base_url if settings.mode is Mode.LOCAL else None,
             # A local sandbox has a short PATH, so the program is named by its full path there.
             executable=shutil.which(ADAPTERS[name].executable)
             if settings.mode is Mode.LOCAL
             else None,
-            env=route.env,
+            env=dict(route.env),
             extra_args=route.extra_args,
             metered=settings.model_metered,
         )
diff --git a/tests/integration/test_compose_sprites.py b/tests/integration/test_compose_sprites.py
new file mode 100644
index 0000000..a6c3600
--- /dev/null
+++ b/tests/integration/test_compose_sprites.py
@@ -0,0 +1,48 @@
+"""Putting sprites mode together. Nothing here reaches Fly.io, so it proves only the wiring."""
+
+from __future__ import annotations
+
+import socket
+from pathlib import Path
+from typing import Any
+
+import pytest
+from forkcast.compose import compose
+from forkcast.contracts.models import ExecutionMode
+from forkcast.lifecycle import SpritesLifecycle
+from forkcast.settings import Settings
+
+
+@pytest.fixture
+def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, str]:
+    def refuse(*_: Any) -> None:
+        raise AssertionError("composing opened a connection")
+
+    monkeypatch.setattr(socket.socket, "connect", refuse)
+    token = tmp_path / "token"
+    token.write_text("example-token-value\n")
+    return {
+        "FORKCAST_MODE": "sprites",
+        "FORKCAST_DATA_DIR": str(tmp_path / "data"),
+        "FORKCAST_SPRITES_TOKEN_FILE": str(token),
+        "FORKCAST_CODING_AGENT": "claude-code",
+        "FORKCAST_GITHUB_REPO": "acme/shop",
+        "FORKCAST_SPRITE_ENV": "no-such-program",
+    }
+
+
+async def test_a_hub_without_connectors_still_starts(env: dict[str, str]) -> None:
+    composition = await compose(Settings.from_env(env), env)
+    try:
+        parts = composition.engine._parts
+        assert composition.engine.mode is ExecutionMode.SPRITES
+        assert isinstance(parts.lifecycle, SpritesLifecycle)
+        assert parts.issues is not None
+        assert parts.agent is None and parts.plan_model is None
+        await composition.engine.start()
+        assert await composition.engine.latest_demo() is None
+        items = {i.name: i.state.value for i in await composition.engine.capabilities()}
+        assert "tested" not in items.values() and "connected" not in items.values()
+        assert "example-token-value" not in repr(composition)
+    finally:
+        await composition.close()
```
