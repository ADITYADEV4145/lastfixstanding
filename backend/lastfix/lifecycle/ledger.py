from __future__ import annotations

import json
import os
import threading
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from ..contracts.interfaces import LifecycleError, OwnershipViolation
from ..contracts.models import SandboxRef

EntryState = Literal["creating", "live", "destroyed"]


class LedgerEntry(BaseModel):
    ref: SandboxRef
    state: EntryState


class OwnershipLedger:
    """Every sandbox this controller asked for, written before the request is made.

    Destroy consults it, so a crash can leave a sandbox behind but never an unrecorded one.
    """

    def __init__(self, path: Path) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._entries: dict[str, LedgerEntry] = {}
        if path.exists():
            try:
                raw = json.loads(path.read_text())
                self._entries = {k: LedgerEntry.model_validate(v) for k, v in raw.items()}
            except (ValueError, AttributeError) as error:
                raise LifecycleError(
                    f"the ledger {path} is damaged, so it is not known which Sprites are ours. "
                    "Move the file away, then list what is left with "
                    "infrastructure/sprites_admin.py teardown --keep-hub"
                ) from error

    def begin(self, ref: SandboxRef) -> None:
        with self._lock:
            held = self._entries.get(ref.name)
            if held is not None and held.state != "destroyed":
                raise OwnershipViolation(
                    f"{ref.name} is already recorded as {held.state} in {self._path.name}. "
                    "It has to be destroyed before the name can be used again"
                )
            self._entries[ref.name] = LedgerEntry(ref=ref, state="creating")
            self._save()

    def confirm(self, ref: SandboxRef) -> None:
        self._set(ref, "live")

    def mark_destroyed(self, ref: SandboxRef) -> None:
        self._set(ref, "destroyed")

    def require(self, ref: SandboxRef) -> LedgerEntry:
        entry = self._entries.get(ref.name)
        if entry is None or entry.ref.experiment_id != ref.experiment_id:
            raise OwnershipViolation(
                f"{ref.name} was not created by {ref.experiment_id}, going by {self._path.name}, "
                "so it is left alone"
            )
        if entry.ref.sandbox_id and entry.ref.sandbox_id != ref.sandbox_id:
            raise OwnershipViolation(
                f"{ref.name} has another id than the sandbox that was recorded, so it is left alone"
            )
        return entry

    def entries(self, experiment_id: str) -> list[LedgerEntry]:
        return [
            e
            for e in self._entries.values()
            if e.ref.experiment_id == experiment_id and e.state != "destroyed"
        ]

    def owners(self, prefix: str) -> list[str]:
        """Experiments, or plans, that begin like this and may still have a sandbox."""
        open_ones = (e.ref.experiment_id for e in self._entries.values() if e.state != "destroyed")
        return sorted({owner for owner in open_ones if owner.startswith(prefix)})

    def open_count(self) -> int:
        return sum(e.state != "destroyed" for e in self._entries.values())

    def knows(self, name: str) -> bool:
        return name in self._entries

    def _set(self, ref: SandboxRef, state: EntryState) -> None:
        with self._lock:
            self._entries[ref.name] = LedgerEntry(ref=ref, state=state)
            self._save()

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        staged = self._path.with_suffix(".tmp")
        with staged.open("w") as out:
            json.dump({k: v.model_dump(mode="json") for k, v in self._entries.items()}, out)
            out.flush()
            os.fsync(out.fileno())
        staged.replace(self._path)
