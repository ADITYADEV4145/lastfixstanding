from __future__ import annotations

import ipaddress
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from .contracts.models import ExecutionMode

REPO_ROOT = Path(__file__).resolve().parents[2]


class SettingsError(Exception):
    """Says which variables are wrong and why. It never repeats what they held."""

    def __init__(self, problems: list[str]) -> None:
        super().__init__("\n".join(problems))
        self.problems = problems


class Mode(StrEnum):
    LOCAL = "local"
    SPRITES = "sprites"
    REHEARSAL = "rehearsal"

    @property
    def execution(self) -> ExecutionMode:
        """A rehearsal is a local run whose patches come from a folder."""
        return ExecutionMode.SPRITES if self is Mode.SPRITES else ExecutionMode.LOCAL


Agent = Literal["none", "claude-code", "codex", "gemini-cli"]
PlannerChoice = Literal["none", "cli", "messages"]


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", hide_input_in_errors=True)

    mode: Mode = Field(Mode.LOCAL, alias="FORKCAST_MODE")
    data_root: Path = Field(REPO_ROOT / "var", alias="FORKCAST_DATA_DIR")
    web_dir: Path = Field(REPO_ROOT / "apps" / "web" / "out", alias="FORKCAST_WEB_DIR")
    issue_file: Path = Field(REPO_ROOT / "rehearsal" / "issue.md", alias="FORKCAST_ISSUE_FILE")
    host: Annotated[str, Field(min_length=1, max_length=255)] = Field(
        "127.0.0.1", alias="FORKCAST_HOST"
    )
    port: Annotated[int, Field(ge=1, le=65_535)] = Field(8080, alias="FORKCAST_PORT")
    passphrase_sha256: str | None = Field(
        None, alias="FORKCAST_OWNER_PASSPHRASE_SHA256", pattern=r"^[0-9a-fA-F]{64}$", repr=False
    )
    secure_cookies: bool = Field(True, alias="FORKCAST_SECURE_COOKIES")

    coding_agent: Agent = Field("none", alias="FORKCAST_CODING_AGENT")
    model: str | None = Field(None, alias="FORKCAST_MODEL", max_length=200)
    model_metered: bool = Field(True, alias="FORKCAST_MODEL_METERED")
    model_base_url: str | None = Field(
        None, alias="FORKCAST_MODEL_BASE_URL", pattern=r"^https?://\S+$", repr=False
    )
    agent_env: tuple[str, ...] = Field((), alias="FORKCAST_AGENT_ENV")
    planner: PlannerChoice = Field("none", alias="FORKCAST_PLANNER")
    planner_model: str | None = Field(None, alias="FORKCAST_PLANNER_MODEL", max_length=200)
    planner_call_usd: Annotated[float, Field(gt=0, le=5)] = Field(
        0.10, alias="FORKCAST_PLANNER_CALL_USD"
    )

    sprites_token_file: Path | None = Field(None, alias="FORKCAST_SPRITES_TOKEN_FILE")
    rehearsal_set: Literal["mixed", "no-winner"] = Field("mixed", alias="FORKCAST_REHEARSAL_SET")

    trials: Annotated[int, Field(ge=1, le=10)] = Field(3, alias="FORKCAST_TRIALS")
    max_sandboxes: Annotated[int, Field(ge=2, le=8)] = Field(8, alias="FORKCAST_MAX_SANDBOXES")
    max_model_usd: Annotated[float, Field(ge=0, le=20)] = Field(0.0, alias="FORKCAST_MAX_MODEL_USD")
    max_run_seconds: Annotated[int, Field(ge=60, le=3_600)] = Field(
        3_600, alias="FORKCAST_MAX_RUN_SECONDS"
    )
    max_agent_seconds: Annotated[int, Field(ge=30, le=580)] = Field(
        580, alias="FORKCAST_MAX_AGENT_SECONDS"
    )

    @property
    def data_dir(self) -> Path:
        """Each mode has its own database, so a rehearsal never shows up among real runs."""
        return self.data_root / self.mode.value

    @property
    def loopback(self) -> bool:
        return _is_loopback(self.host)

    @field_validator("agent_env", mode="before")
    @classmethod
    def _names(cls, value: Any) -> Any:
        if not isinstance(value, str):
            return value
        names = tuple(part.strip() for part in value.split(",") if part.strip())
        if any(not (n.isidentifier() and n.isascii()) for n in names):
            raise ValueError("should list variable names, separated by commas, and no values")
        return names

    @model_validator(mode="before")
    @classmethod
    def _defaults(cls, raw: Any) -> Any:
        given = dict(raw)
        if given.get("FORKCAST_MODE") == Mode.SPRITES:
            given.setdefault("FORKCAST_HOST", "0.0.0.0")  # noqa: S104
        if given.get("FORKCAST_CODING_AGENT", "none") != "none":
            given.setdefault("FORKCAST_PLANNER", "cli")
        local = _is_loopback(str(given.get("FORKCAST_HOST", "127.0.0.1")))
        # Safari refuses a secure cookie over plain http, even from this machine to itself.
        given.setdefault("FORKCAST_SECURE_COOKIES", not local)
        return given

    @classmethod
    def from_env(cls, env: Mapping[str, str], **changes: Any) -> Self:
        """Read the FORKCAST_ variables. An empty one counts as not set.

        `changes` are command line choices by field name, and they win.
        """
        aliases = {name: str(field.alias) for name, field in cls.model_fields.items()}
        given: dict[str, Any] = {
            alias: env[alias].strip() for alias in aliases.values() if env.get(alias, "").strip()
        }
        given |= {aliases[name]: value for name, value in changes.items() if value is not None}
        try:
            settings = cls.model_validate(given)
        except ValidationError as exc:
            raise SettingsError(_problems(exc)) from None
        settings._require_consistent()
        return settings

    def _require_consistent(self) -> None:
        problems = []
        if self.planner == "cli" and self.coding_agent == "none":
            problems.append(
                "FORKCAST_PLANNER: 'cli' asks the coding agent's own program, "
                "so FORKCAST_CODING_AGENT has to name one"
            )
        if self.planner == "messages":
            if not (self.planner_model or self.model):
                problems.append("FORKCAST_PLANNER_MODEL: 'messages' needs the name of a model")
            if self.mode is Mode.LOCAL and not self.model_base_url:
                problems.append(
                    "FORKCAST_MODEL_BASE_URL: 'messages' needs an address in local mode"
                )
        if self.mode is Mode.REHEARSAL and self.coding_agent != "none":
            problems.append(
                "FORKCAST_CODING_AGENT: a rehearsal uses no model. "
                "Leave this out, or set FORKCAST_MODE to local or sprites"
            )
        if self.mode is Mode.REHEARSAL and self.planner != "none":
            problems.append("FORKCAST_PLANNER: a rehearsal uses no model, so leave this out")
        if self.mode is Mode.SPRITES and self.agent_env:
            problems.append(
                "FORKCAST_AGENT_ENV: only for local mode. "
                "On Sprites the model is reached through a connector and no key is copied"
            )
        if problems:
            raise SettingsError(problems)


VARIABLES = tuple(str(field.alias) for field in Settings.model_fields.values())


def _problems(exc: ValidationError) -> list[str]:
    found = []
    for error in exc.errors(include_input=False, include_url=False, include_context=False):
        name = ".".join(str(part) for part in error["loc"][:1]) or "settings"
        text = error["msg"].removeprefix("Value error, ")
        if "PASSPHRASE" in name:
            text = "should be the 64 hex characters that `hash-passphrase` prints"
        elif name == "FORKCAST_MODEL_BASE_URL":
            text = "should be an http or https address"
        found.append(f"{name}: {text[:1].lower()}{text[1:]}")
    return found


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False
