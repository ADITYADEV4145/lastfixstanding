from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from lastfix.__main__ import main
from lastfix.compose import passphrase
from lastfix.contracts.models import ExecutionMode
from lastfix.security.auth import InviteGate, OwnerAuth
from lastfix.settings import REPO_ROOT, VARIABLES, Mode, Settings, SettingsError

MODELS = sorted((REPO_ROOT / "infrastructure" / "models").glob("*.env"))
HASH = hashlib.sha256(b"a phrase for the tests").hexdigest()


def problems(**env: str) -> list[str]:
    with pytest.raises(SettingsError) as caught:
        Settings.from_env({f"LASTFIX_{name}": value for name, value in env.items()})
    return caught.value.problems


def test_defaults_are_local_and_cost_nothing() -> None:
    settings = Settings.from_env({"LASTFIX_PORT": " ", "UNRELATED": "x"})
    assert settings.mode is Mode.LOCAL
    assert (settings.host, settings.port) == ("127.0.0.1", 8080)
    assert not settings.secure_cookies
    assert settings.coding_agent == settings.planner == "none"
    assert settings.max_model_usd == 0
    assert settings.passphrase_sha256 is None


def test_a_sprite_listens_outside_and_keeps_cookies_secure() -> None:
    settings = Settings.from_env({"LASTFIX_MODE": "sprites"})
    assert (settings.host, settings.port, settings.secure_cookies) == ("0.0.0.0", 8080, True)  # noqa: S104
    assert settings.mode.execution is ExecutionMode.SPRITES


@pytest.mark.parametrize(
    ("host", "secure"),
    [("localhost", False), ("::1", False), ("127.0.0.2", False), ("192.168.1.4", True)],
)
def test_cookies_are_secure_unless_the_server_stays_on_this_machine(
    host: str, secure: bool
) -> None:
    assert Settings.from_env({"LASTFIX_HOST": host}).secure_cookies is secure


def test_a_rehearsal_is_local_and_keeps_its_own_data(tmp_path: Path) -> None:
    env = {"LASTFIX_DATA_DIR": str(tmp_path)}
    local, rehearsal = Settings.from_env(env), Settings.from_env(env, mode="rehearsal")
    assert rehearsal.mode.execution is ExecutionMode.LOCAL
    assert local.data_dir != rehearsal.data_dir
    assert rehearsal.data_dir == tmp_path / "rehearsal"


def test_every_wrong_variable_is_named_and_no_value_is_shown() -> None:
    found = problems(MODE="moon", PORT="sesame", OWNER_PASSPHRASE_SHA256="hunter2", TRIALS="0")
    text = "\n".join(found)
    for name in ("MODE", "PORT", "OWNER_PASSPHRASE_SHA256", "TRIALS"):
        assert sum(line.startswith(f"LASTFIX_{name}: ") for line in found) == 1
    assert "'local', 'sprites' or 'rehearsal'" in text
    assert not re.search("moon|sesame|hunter2", text)


@pytest.mark.parametrize(
    ("env", "variable"),
    [
        ({"PLANNER": "cli"}, "LASTFIX_PLANNER"),
        ({"PLANNER": "messages", "MODEL_BASE_URL": "https://x.test"}, "LASTFIX_PLANNER_MODEL"),
        ({"PLANNER": "messages", "MODEL": "m"}, "LASTFIX_MODEL_BASE_URL"),
        ({"MODE": "rehearsal", "CODING_AGENT": "codex"}, "LASTFIX_CODING_AGENT"),
        ({"MODE": "sprites", "AGENT_ENV": "SOME_KEY"}, "LASTFIX_AGENT_ENV"),
        ({"AGENT_ENV": "SOME_KEY=abc"}, "LASTFIX_AGENT_ENV"),
        ({"PLANNER": "loop", "CODING_AGENT": "codex"}, "LASTFIX_PLANNER"),
        ({"CODING_AGENT": "gemini-cli", "MODEL_KIND": "claude"}, "LASTFIX_MODEL_KIND"),
        ({"CODING_AGENT": "lastfix-loop", "MODEL": "m"}, "LASTFIX_MODEL_KIND"),
        ({"CODING_AGENT": "lastfix-loop", "MODEL_KIND": "claude"}, "LASTFIX_MODEL_PRICE"),
        ({"MODEL_PRICE": "cheap"}, "LASTFIX_MODEL_PRICE"),
        ({"MODEL_BASE_URL": "ftp://x.test"}, "LASTFIX_MODEL_BASE_URL"),
    ],
)
def test_choices_that_do_not_fit_together(env: dict[str, str], variable: str) -> None:
    assert any(line.startswith(f"{variable}: ") for line in problems(**env))


def test_choosing_an_agent_also_chooses_its_program_as_the_planner() -> None:
    assert Settings.from_env({"LASTFIX_CODING_AGENT": "codex"}).planner == "cli"


def test_the_settings_do_not_print_what_is_private() -> None:
    settings = Settings.from_env(
        {
            "LASTFIX_OWNER_PASSPHRASE_SHA256": HASH,
            "LASTFIX_MODEL_BASE_URL": "https://gateway.test/private-path",
        }
    )
    assert HASH not in repr(settings)
    assert "private-path" not in repr(settings)


def test_the_example_file_and_the_code_name_the_same_variables() -> None:
    lines = (REPO_ROOT / ".env.example").read_text().splitlines()
    given = [line.split("=", 1) for line in lines if line and not line.startswith("#")]
    names = [name for name, _ in given]
    assert {value for _, value in given} == {""}
    assert len(names) == len(set(names))
    code = [*(REPO_ROOT / "backend").rglob("*.py"), *(REPO_ROOT / "infrastructure").glob("*.py")]
    used = {
        n for path in code for n in re.findall(r"\bLASTFIX_[A-Z0-9_]*[A-Z0-9]\b", path.read_text())
    }
    marks = {"LASTFIX_RUN", "LASTFIX_APP"}
    assert marks <= used
    assert used - marks == set(names)
    assert set(VARIABLES) <= set(names)


@pytest.mark.parametrize("path", MODELS, ids=lambda p: p.stem)
def test_each_ready_model_block_is_complete(path: Path) -> None:
    given = dict(
        line.split("=", 1) for line in path.read_text().splitlines() if not line.startswith("#")
    )
    settings = Settings.from_env({**given, "LASTFIX_MODE": "sprites"})
    assert settings.planning_usd is not None and settings.provider
    assert settings.model_metered == ("free" not in path.stem and "plan" not in path.stem)
    assert (settings.max_model_usd > 0) == settings.model_metered


def test_a_free_model_has_to_be_on_the_list() -> None:
    free = {"MODEL_METERED": "false", "CODING_AGENT": "claude-code", "MODEL_KIND": "openrouter"}
    assert "name the free model" in " ".join(problems(**free))
    listed = {**free, "FREE_MODELS": "a/one:free, b/two:free"}
    assert "not in LASTFIX_FREE_MODELS" in " ".join(problems(**listed, MODEL="a/one"))
    assert "does not end" in " ".join(problems(**{**listed, "FREE_MODELS": "a/one"}, MODEL="a/one"))
    text = " ".join(problems(**listed, MODEL="a/one:free", PLANNER_MODEL="c/three:free"))
    assert "LASTFIX_PLANNER_MODEL" in text and "LASTFIX_MODEL:" not in text


def test_a_new_passphrase_is_strong_and_its_hash_signs_in(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["hash-passphrase"]) == 0
    out = capsys.readouterr().out
    phrase = re.findall(r"shown only now: (\S+)", out)
    digest = re.findall(r"^LASTFIX_OWNER_PASSPHRASE_SHA256=([0-9a-f]{64})$", out, re.M)
    assert len(phrase) == len(digest) == 1
    assert out.count(phrase[0]) == 1
    assert len(set(passphrase.ALPHABET)) ** 30 > 2**140
    assert re.fullmatch(r"([a-z2-9]{5}-){5}[a-z2-9]{5}", phrase[0])
    auth = OwnerAuth(digest[0])
    assert auth.sign_in(phrase[0]) and not auth.sign_in(phrase[0].upper())
    main(["hash-passphrase"])
    assert phrase[0] not in capsys.readouterr().out


def test_hashing_a_given_passphrase_does_not_repeat_it(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(passphrase, "read", lambda: "a phrase for the tests")
    assert main(["hash-passphrase", "--stdin"]) == 0
    assert capsys.readouterr().out == f"LASTFIX_OWNER_PASSPHRASE_SHA256={HASH}\n"

    monkeypatch.setattr(passphrase, "read", lambda: "short")
    assert main(["hash-passphrase", "--stdin"]) == 2
    assert "short" not in "".join(capsys.readouterr())


def test_an_invite_code_opens_only_the_challenges(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["hash-passphrase", "--invite"]) == 0
    out = capsys.readouterr().out
    code = re.findall(r"Invite code, shown only now: (\S+)", out)[0]
    digest = re.findall(r"^LASTFIX_INVITE_SHA256=([0-9a-f]{64})$", out, re.M)[0]
    assert "OWNER" not in out and 8 <= len(code) <= 64
    settings = Settings.from_env({"LASTFIX_INVITE_SHA256": digest})
    assert InviteGate(settings.invite_sha256).admits(code)
    assert digest not in repr(settings)
    assert settings.challenges_per_day == 5
    assert "hunter2" not in "".join(problems(INVITE_SHA256="hunter2"))
    assert problems(CHALLENGES_PER_DAY="0")


def test_a_short_invite_code_is_refused(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(passphrase, "read", lambda: "short")
    assert main(["hash-passphrase", "--invite", "--stdin"]) == 2
    assert "short" not in "".join(capsys.readouterr())
