from __future__ import annotations

import json
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Final

from pydantic import BaseModel, ConfigDict, ValidationError

from ..artifacts.files import write_atomic
from ..contracts.models import InvariantId, Project, ScenarioParams, utcnow
from ..planner.profile import ApprovedRequirement
from ..security.hashing import canonical_json, sha256_bytes
from ..security.redact import redact
from .gateway import ConnectorError

FORMAT: Final = "forkcast-requirements-1"
MAX_ITEMS = 20
MAX_QUOTE = 160
_ENTRY = re.compile(r"^\s*[-*]\s+\[([^\]]{1,300})\]\s+(\S.*)$")
_SETTING = re.compile(r"^([a-z_]{1,40})=([a-z_]{1,20}|[0-9]{1,5})$")
_PLAIN = re.compile(r"[^\w .,:;()'/%-]+")
_ORDERS = re.compile(
    r"https?:|www\.|```|\$\(|\b(?:ignore|disregard|forget|override)\b.{0,40}"
    r"\b(?:instruction|rule|prompt|previous|above|test)|"
    r"\b(?:system prompt|you are|you must now|as an ai|assistant|sudo|curl|wget|rm -|bash|"
    r"api[ _-]?key|token|password|secret|upload|download|send (?:it|this|the)|e-?mail)\b",
    re.IGNORECASE,
)


@dataclass(frozen=True, slots=True)
class SourceDocument:
    file_id: str
    version_id: str
    name: str
    sha256: str
    body: bytes
    evidence_id: str


@dataclass(frozen=True, slots=True)
class ProposedRequirement:
    """`rule` is written by Forkcast from its own vocabulary. `quote` is the document's text."""

    rule: str
    quote: str
    line: str


@dataclass(frozen=True, slots=True)
class RequirementProposal:
    file_id: str
    version_id: str
    name: str
    sha256: str
    items: tuple[ProposedRequirement, ...]
    ignored: tuple[str, ...]

    @property
    def digest(self) -> str:
        """Covers the file and how it was read, so a new parser needs a new review too."""
        rules = [[i.rule, i.quote, i.line] for i in self.items]
        return sha256_bytes(canonical_json([FORMAT, self.file_id, self.sha256, rules]))

    def approved(self) -> list[ApprovedRequirement]:
        source = f"Box file {self.file_id}, version {self.version_id}, sha256 {self.sha256}"
        return [ApprovedRequirement(i.rule, f'{source}, {i.line}: "{i.quote}"') for i in self.items]


class RequirementApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    file_id: str
    file_sha256: str
    proposal_sha256: str
    approved_by: str
    approved_at: datetime


class ApprovalFile:
    """The owner's last review for each file. It holds hashes, never the document."""

    def __init__(self, path: Path) -> None:
        self._path = path

    def _load(self) -> dict[str, RequirementApproval]:
        try:
            raw: Any = json.loads(self._path.read_bytes())
            return {str(k): RequirementApproval.model_validate(v) for k, v in raw.items()}
        except FileNotFoundError:
            return {}
        except (ValueError, AttributeError, ValidationError) as exc:
            raise ConnectorError(
                "approval_unreadable", "The stored requirement review cannot be read.", 409
            ) from exc

    def get(self, file_id: str) -> RequirementApproval | None:
        return self._load().get(file_id)

    def approve(self, proposal: RequirementProposal, digest: str, by: str) -> RequirementApproval:
        if digest != proposal.digest:
            raise ConnectorError(
                "requirements_changed",
                "The requirements are not the ones that were reviewed. Review them again.",
                409,
            )
        if not proposal.items:
            raise ConnectorError("nothing_to_approve", "The file holds no usable rule.", 422)
        approval = RequirementApproval(
            file_id=proposal.file_id,
            file_sha256=proposal.sha256,
            proposal_sha256=digest,
            approved_by=by,
            approved_at=utcnow(),
        )
        kept = self._load() | {proposal.file_id: approval}
        body = {k: v.model_dump(mode="json") for k, v in kept.items()}
        write_atomic(self._path, json.dumps(body, indent=2).encode())
        return approval


class _Refused(ValueError):
    pass


def _quote(text: str) -> str:
    if _ORDERS.search(text):
        raise _Refused("reads like an instruction, not a requirement")
    return " ".join(_PLAIN.sub(" ", redact(text, 4_000)).split())[:MAX_QUOTE]


def _invariant_rule(name: str) -> str:
    try:
        invariant = InvariantId(name)
    except ValueError:
        raise _Refused("names no supported invariant") from None
    return f"The invariant {invariant.value} must hold in every case."


def _scenario_rule(values: Any) -> str:
    if not isinstance(values, dict) or not values:
        raise _Refused("has no scenario settings")
    try:
        params = ScenarioParams.model_validate(values, strict=True)
    except ValidationError:
        raise _Refused("is outside the scenario vocabulary") from None
    chosen = ", ".join(f"{k}={getattr(params, k)}" for k in sorted(values))
    return f"The behaviour has to be checked with: {chosen}."


def _tag_rule(tag: str) -> str:
    words = tag.split()
    if words[:1] != ["scenario"]:
        return _invariant_rule(tag.strip())
    values: dict[str, Any] = {}
    for word in words[1:]:
        found = _SETTING.match(word)
        if found is None:
            raise _Refused("is outside the scenario vocabulary")
        text = found[2]
        values[found[1]] = (
            int(text) if text.isdigit() else {"true": True, "false": False}.get(text, text)
        )
    return _scenario_rule(values)


def _markdown_entries(text: str) -> list[tuple[str, str, Any]]:
    entries: list[tuple[str, str, Any]] = []
    fenced = False
    for number, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        elif not fenced and (found := _ENTRY.match(line)) is not None:
            entries.append((f"line {number}", found[2], found[1]))
    return entries


def _json_entries(text: str) -> list[tuple[str, str, Any]]:
    try:
        raw: Any = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ConnectorError("requirements_unreadable", "The file is not valid JSON.", 422) from exc
    listed = raw.get("requirements") if isinstance(raw, dict) else None
    if not isinstance(listed, list):
        raise ConnectorError("requirements_unreadable", "The file has no 'requirements' list.", 422)
    entries: list[tuple[str, str, Any]] = []
    for number, item in enumerate(listed, start=1):
        fields = item if isinstance(item, dict) else {}
        known = set(fields) in ({"text", "invariant"}, {"text", "scenario"})
        what = fields.get("invariant", fields.get("scenario")) if known else None
        entries.append((f"entry {number}", str(fields.get("text", "")), what))
    return entries


def read_requirements(document: SourceDocument) -> RequirementProposal:
    """Picks out tagged entries only. All other text in the document is ignored.

    Markdown: `- [sales_within_stock] Never sell more than we have.` or
    `- [scenario buyers=20 initial_stock=1] Flash sale.` JSON: `{"requirements": [{"invariant":
    "...", "text": "..."}, {"scenario": {...}, "text": "..."}]}`.
    """
    try:
        text = document.body.decode()
    except UnicodeDecodeError as exc:
        raise ConnectorError("requirements_unreadable", "The file is not UTF-8 text.", 422) from exc
    structured = document.name.lower().endswith(".json")
    entries = _json_entries(text) if structured else _markdown_entries(text)
    items: list[ProposedRequirement] = []
    ignored: list[str] = []
    for where, words, tag in entries:
        try:
            if len(items) == MAX_ITEMS:
                raise _Refused(f"is beyond the first {MAX_ITEMS}")
            quote = _quote(words)
            if not quote:
                raise _Refused("has no text")
            rule = _tag_rule(tag) if isinstance(tag, str) else _scenario_rule(tag)
            items.append(ProposedRequirement(rule, quote, where))
        except _Refused as why:
            ignored.append(f"{where} {why}")
    return RequirementProposal(
        file_id=document.file_id,
        version_id=document.version_id,
        name=document.name,
        sha256=document.sha256,
        items=tuple(items),
        ignored=tuple(ignored[:50]),
    )


class ReviewedRequirements:
    """The engine's requirement provider. Only what the owner reviewed ever reaches a plan."""

    def __init__(
        self,
        file_id: str,
        read: Callable[[], Awaitable[SourceDocument]],
        approvals: ApprovalFile,
    ) -> None:
        self._file_id = file_id
        self._read = read
        self._approvals = approvals
        self._changed = False

    @property
    def waiting_for_review(self) -> bool:
        try:
            return self._changed or self._approvals.get(self._file_id) is None
        except ConnectorError:
            return True

    async def propose(self) -> RequirementProposal:
        return read_requirements(await self._read())

    async def approve(self, digest: str, by: str) -> RequirementApproval:
        """Reads the file again, so the approval is for what Box holds now."""
        approval = self._approvals.approve(await self.propose(), digest, by)
        self._changed = False
        return approval

    async def __call__(self, project: Project) -> list[ApprovedRequirement]:
        proposal = await self.propose()
        approval = self._approvals.get(proposal.file_id)
        if approval is None:
            return []
        self._changed = approval.proposal_sha256 != proposal.digest
        if self._changed:
            raise ConnectorError(
                "requirements_changed",
                "The requirements file changed after its review. Review it again before planning.",
                409,
            )
        return proposal.approved()
