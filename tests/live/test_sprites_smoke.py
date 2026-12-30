"""Needs real Fly.io access and spends a few cents of credit.

LASTFIX_LIVE_SPRITES=1 SPRITES_TOKEN=... uv run pytest -m live tests/live/test_sprites_smoke.py
"""

from __future__ import annotations

import json
import os

import pytest

from infrastructure.smoke import smoke

pytestmark = pytest.mark.live


@pytest.mark.skipif(
    os.environ.get("LASTFIX_LIVE_SPRITES") != "1" or not os.environ.get("SPRITES_TOKEN"),
    reason="set LASTFIX_LIVE_SPRITES=1 and SPRITES_TOKEN to use real Sprites",
)
async def test_two_forks_differ_and_the_source_does_not() -> None:
    receipt = await smoke(dict(os.environ))
    print(json.dumps(receipt, indent=2))
    assert receipt["passed"], receipt["checks"]
    assert receipt["left_behind"] == []
