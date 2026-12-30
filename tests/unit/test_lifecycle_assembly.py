from __future__ import annotations

from pathlib import Path

import pytest
from forkcast.lifecycle import (
    LocalLifecycle,
    local_evaluator,
    local_templates,
    sprites_evaluator,
    sprites_templates,
)

from tests.unit.test_eval_support import ROOT
from tests.unit.test_lifecycle_support import FakeSprites


def test_only_what_an_installer_needs_is_passed_on(tmp_path: Path) -> None:
    env = {"SSL_CERT_FILE": "/ca.pem", "HTTPS_PROXY": "", "GITHUB_TOKEN": "t", "PATH": "/bin"}
    builder = local_templates(LocalLifecycle(tmp_path), ROOT, env=env)
    assert builder._install_env == {"SSL_CERT_FILE": "/ca.pem"}
    assert builder._fixture_digest == local_evaluator(ROOT).fixture_digest


def test_a_sprites_template_reaches_its_model_and_nothing_else(tmp_path: Path) -> None:
    life = FakeSprites(tmp_path).lifecycle()
    builder = sprites_templates(life, ROOT, model_hosts=["gateway.example"])
    assert builder._policy == [
        {"domain": "*", "action": "deny"},
        {"domain": "gateway.example", "action": "allow"},
    ]
    assert life.settings.measuring_policy == [{"domain": "*", "action": "deny"}]


def test_both_modes_judge_with_the_same_evaluator(tmp_path: Path) -> None:
    life = FakeSprites(tmp_path).lifecycle()
    remote, local = sprites_evaluator(life, ROOT), local_evaluator(ROOT)
    assert remote.version == local.version
    assert remote.heldout_digest() == local.heldout_digest()
    for lanes in (0, 5):
        with pytest.raises(ValueError, match="lanes"):
            sprites_evaluator(life, ROOT, lanes=lanes)
