"""One call for each part that differs between modes, so the entry point holds no wiring."""

from __future__ import annotations

import os
from collections.abc import Mapping, Sequence
from dataclasses import replace
from pathlib import Path
from typing import cast

from ..evaluation.assets import REPO_ROOT, HarnessAssets
from ..evaluation.authoriser import ProcessAuthoriserProvider
from ..evaluation.evaluator import LastDropEvaluator, default_source
from ..evaluation.runtime import LocalRuntimeFactory
from .local import LocalLifecycle
from .names import HUB
from .network import AUTHORISER_PORT, MAX_LANES, run_policy
from .runtime import (
    HttpFactory,
    RuntimeSettings,
    SpritesRuntime,
    SpritesRuntimeFactory,
    hub_service_url,
)
from .sprites import SpritesLifecycle
from .template import RepositoryTemplateBuilder

SPRITES_LANES = 2
# What uv may need from this machine: its proxy, certificates and cache. Nothing else goes on.
INSTALL_VARIABLES = (
    "SSL_CERT_FILE",
    "HTTPS_PROXY",
    "NO_PROXY",
    "UV_SYSTEM_CERTS",
    "UV_CACHE_DIR",
)


def local_evaluator(repo: Path = REPO_ROOT, *, lanes: int = 2) -> LastDropEvaluator:
    """Real processes on this machine. Call `close` on it when the controller stops."""
    assets = HarnessAssets()
    return LastDropEvaluator(
        LocalRuntimeFactory(assets),
        ProcessAuthoriserProvider(assets, keep_running=True),
        default_source(repo),
        assets=assets,
        lanes=lanes,
    )


def sprites_evaluator(
    lifecycle: SpritesLifecycle,
    repo: Path = REPO_ROOT,
    *,
    hub: str = HUB,
    authoriser_port: int = AUTHORISER_PORT,
    lanes: int = SPRITES_LANES,
    settings: RuntimeSettings | None = None,
    http: HttpFactory | None = None,
) -> LastDropEvaluator:
    """Runs on the hub. Forks reach its authoriser through the hub's service of that name.

    Call `close` on it when the controller stops. `http` makes the client for one base address,
    for a route that needs headers.
    """
    if not 1 <= lanes <= MAX_LANES:
        raise ValueError(f"lanes has to be between 1 and {MAX_LANES}")
    assets = HarnessAssets()
    chosen = replace(settings or RuntimeSettings(), lanes=lanes)
    return LastDropEvaluator(
        SpritesRuntimeFactory(lifecycle, assets=assets, settings=chosen, http=http),
        ProcessAuthoriserProvider(
            assets,
            host="0.0.0.0",  # noqa: S104
            port=authoriser_port,
            public_url=hub_service_url(hub, port=authoriser_port),
            keep_running=True,
        ),
        default_source(repo),
        assets=assets,
        client_factory=lambda runtime: cast(SpritesRuntime, runtime).client(),
        lanes=lanes,
    )


def local_templates(
    lifecycle: LocalLifecycle, repo: Path = REPO_ROOT, *, env: Mapping[str, str] | None = None
) -> RepositoryTemplateBuilder:
    source = os.environ if env is None else env
    install_env = {name: source[name] for name in INSTALL_VARIABLES if source.get(name)}
    return RepositoryTemplateBuilder(
        lifecycle,
        repo,
        fixture_digest=HarnessAssets().fixture().digest,
        install_env=install_env,
    )


def sprites_templates(
    lifecycle: SpritesLifecycle,
    repo: Path = REPO_ROOT,
    *,
    model_hosts: Sequence[str] = (),
    internal_hosts: Sequence[str] = (),
    python: str | None = None,
    app_python: str | None = None,
) -> RepositoryTemplateBuilder:
    """`model_hosts` are the only outside addresses a candidate may reach.

    `internal_hosts` is for the case that the deny-all rule also covers Fly.io's own network. Put
    the same hosts into `SpritesSettings.measuring_policy` then.
    """
    return RepositoryTemplateBuilder(
        lifecycle,
        repo,
        fixture_digest=HarnessAssets().fixture().digest,
        policy=run_policy([*internal_hosts, *model_hosts]),
        python=python,
        app_python=app_python,
    )
