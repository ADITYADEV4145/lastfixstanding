"""Write the JSON schemas and the OpenAPI document that the web client is generated from."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from forkcast.api.app import create_app  # noqa: E402
from forkcast.contracts import models as m  # noqa: E402
from forkcast.contracts.interfaces import Engine  # noqa: E402
from forkcast.security.auth import OwnerAuth  # noqa: E402

EXPORTED = [
    m.Project,
    m.ExperimentSpec,
    m.Timeline,
    m.PatchArtifact,
    m.WorkloadCase,
    m.CaseResult,
    m.Decision,
    m.FailureRecord,
    m.ConnectorEvidence,
    m.Event,
    m.DemoReport,
]


class _NoEngine:
    mode = m.ExecutionMode.FAKE


def build() -> dict[str, str]:
    def text(value: Any) -> str:
        return json.dumps(value, indent=2, sort_keys=True) + "\n"

    files = {f"{t.__name__}.json": text(t.model_json_schema()) for t in EXPORTED}
    app = create_app(cast(Engine, _NoEngine()), OwnerAuth(None))
    spec = app.openapi()
    event = m.Event.model_json_schema(ref_template="#/components/schemas/{model}")
    event.pop("$defs", None)
    spec["components"]["schemas"].setdefault("Event", event)
    files["openapi.json"] = text(spec)
    return files


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for name, body in build().items():
        path = ROOT / "schemas" / name
        if check:
            if not path.exists() or path.read_text() != body:
                stale.append(name)
        else:
            path.write_text(body)
    if stale:
        print("stale schemas:", ", ".join(stale))
        return 1
    print("schemas ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
