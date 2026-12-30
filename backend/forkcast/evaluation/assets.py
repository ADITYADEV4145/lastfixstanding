from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..security.hashing import canonical_json, sha256_bytes

REPO_ROOT = Path(__file__).resolve().parents[3]
APP_SUBDIR = "demo/lastdrop"


@dataclass(frozen=True, slots=True)
class Item:
    item_id: str
    name: str
    price_cents: int
    stock: int


@dataclass(frozen=True, slots=True)
class Fixture:
    """What a clean shop contains. The stock of the scarce item is all that a case may choose.

    `others` are items that no buyer of a workload wants. The follow-ups after it buy some.
    """

    fixture_id: str
    item_id: str
    name: str
    price_cents: int
    tables: dict[str, list[str]]
    digest: str
    others: tuple[Item, ...] = ()

    def price(self, item_id: str) -> int:
        prices = {self.item_id: self.price_cents} | {i.item_id: i.price_cents for i in self.others}
        return prices[item_id]


@dataclass(frozen=True, slots=True)
class HarnessAssets:
    """Trusted files that live outside the application and never enter a candidate sandbox."""

    root: Path = field(default=REPO_ROOT / "evaluation")

    @property
    def authoriser_script(self) -> Path:
        return self.root / "authoriser.py"

    def fixture(self) -> Fixture:
        raw = json.loads((self.root / "fixture.json").read_bytes())
        return Fixture(
            fixture_id=raw["fixture_id"],
            tables=raw["tables"],
            digest=sha256_bytes(canonical_json(raw)),
            others=tuple(Item(**item) for item in raw["other_items"]),
            **raw["item"],
        )

    def heldout(self) -> tuple[dict[str, Any], str]:
        raw: dict[str, Any] = json.loads(
            (self.root / "heldout" / "lastdrop-heldout-v1.json").read_bytes()
        )
        return raw, sha256_bytes(canonical_json(raw))

    def evaluator_digest(self) -> str:
        files = sorted(Path(__file__).parent.glob("*.py")) + [self.authoriser_script]
        digest = hashlib.sha256()
        for path in files:
            digest.update(f"{path.name}\0{sha256_bytes(path.read_bytes())}\n".encode())
        return digest.hexdigest()
