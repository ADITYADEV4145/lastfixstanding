"""Shared by every test."""

from __future__ import annotations

import pytest
from lastfix.lifecycle import network


@pytest.fixture(autouse=True)
def no_waiting_for_connections(monkeypatch: pytest.MonkeyPatch) -> None:
    """Nothing here limits connections, so the pace for Fly.io would only cost time."""
    monkeypatch.setattr(network, "CONNECTIONS_PER_S", 1e6)
