"""Mocks for the connector tests. No real provider is behind any of this.

The answers follow the fields in the public documentation. They were not recorded.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from lastfix.connectors.gateway import ConnectorFinder, GatewayClient, Provider
from lastfix.contracts import models as m

SCRIPT = """#!{python}
import json, sys
answers = json.loads(open({answers!r}).read())
if sys.argv[1:3] != ["connectors", "find"]:
    sys.exit(64)
sys.stdout.write(answers.get(sys.argv[3], '{{"match": "none"}}'))
"""


def gateway_url(name: str) -> str:
    return f"http://sprite.internal/v1/gateway/{name}/conn_mock1"


def connected(name: str, **fields: Any) -> dict[str, Any]:
    return {
        "match": "connected",
        "connector": {
            "provider": name,
            "gateway_base_url": gateway_url(name),
            "usage_snippet": f'curl -sS "{gateway_url(name)}/example"',
            **fields,
        },
    }


def mock_sprite_env(folder: Path, answers: dict[str, dict[str, Any] | str]) -> str:
    """A stand-in program, so that the real subprocess code is tested too."""
    texts = {k: v if isinstance(v, str) else json.dumps(v) for k, v in answers.items()}
    listing = folder / "mock-answers.json"
    listing.write_text(json.dumps(texts))
    program = folder / "mock-sprite-env"
    program.write_text(SCRIPT.format(python=sys.executable, answers=str(listing)))
    program.chmod(0o755)
    return str(program)


class MockProvider:
    """Answers from a handler and remembers what was asked."""

    def __init__(self, handler: Callable[[httpx.Request], httpx.Response]) -> None:
        self.requests: list[httpx.Request] = []
        self._handler = handler
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        for header in ("authorization", "api-key", "x-api-key", "cookie"):
            assert header not in request.headers, "a credential header left Last Fix Standing"
        assert request.url.host == "sprite.internal"
        return self._handler(request)

    @property
    def calls(self) -> list[str]:
        prefix = "/v1/gateway/"
        return [
            f"{r.method} " + r.url.path.removeprefix(prefix).split("/", 2)[-1]
            for r in self.requests
        ]


class Bench:
    """One provider's client in front of a mock, with its receipts and its waits."""

    def __init__(
        self,
        folder: Path,
        provider: Provider,
        handler: Callable[[httpx.Request], httpx.Response],
        **options: Any,
    ) -> None:
        self.mock = MockProvider(handler)
        self.receipts: list[m.ConnectorEvidence] = []
        self.waits: list[float] = []
        self.finder = ConnectorFinder(mock_sprite_env(folder, {provider: connected(provider)}))
        self.client = GatewayClient(
            provider,
            provider,
            self.finder,
            self.receipts.append,
            transport=self.mock.transport,
            sleep=self.sleep,
            **options,
        )

    async def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)


def replies(*responses: httpx.Response) -> Callable[[httpx.Request], httpx.Response]:
    left = list(responses)

    def handler(_: httpx.Request) -> httpx.Response:
        return left.pop(0) if len(left) > 1 else left[0]

    return handler
