from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable

from ..contracts.interfaces import LifecycleError, LifecycleProvider, SandboxNotFound
from ..contracts.models import EventType, SandboxRef
from ..security.redact import redact
from .config import EngineConfig
from .store import SandboxRow, Store, StoreError

log = logging.getLogger("forkcast.orchestrator")


async def with_retries[T](
    operation: Callable[[], Awaitable[T]],
    config: EngineConfig,
    *,
    timeout_s: float | None = None,
    recover: Callable[[], Awaitable[T | None]] | None = None,
) -> T:
    """Repeat an operation only when the provider says the failure was temporary.

    `recover` runs before each repeat and may return the result of an attempt that did work.
    """
    attempt = 0
    while True:
        attempt += 1
        try:
            async with asyncio.timeout(timeout_s or config.lifecycle_timeout_s):
                return await operation()
        except TimeoutError as exc:
            raise LifecycleError("the infrastructure did not answer in time") from exc
        except LifecycleError as exc:
            if not exc.retryable or attempt >= config.retry_attempts:
                raise
        await asyncio.sleep(config.retry_base_s * 2 ** (attempt - 1))
        if recover is not None and (found := await recover()) is not None:
            return found


class Janitor:
    """Removes the sandboxes of one experiment, and only those its ledger or provider names."""

    def __init__(self, store: Store, lifecycle: LifecycleProvider, config: EngineConfig) -> None:
        self._store = store
        self._lifecycle = lifecycle
        self._config = config

    async def find(self, experiment_id: str, name: str) -> SandboxRef | None:
        owned = await with_retries(lambda: self._lifecycle.list_owned(experiment_id), self._config)
        for ref in owned:
            if ref.experiment_id == experiment_id and ref.name == name:
                return ref
        return None

    async def destroy(self, name: str, ref: SandboxRef | None, experiment_id: str) -> bool:
        """True once the sandbox is known to be gone."""
        try:
            ref = ref or await self.find(experiment_id, name)
            if ref is not None:
                await self._remove(ref)
        except Exception as exc:
            detail = str(exc) or type(exc).__name__
            log.warning("sandbox %s could not be removed: %s", name, redact(detail, 200))
            with self._store.tx() as tx:
                tx.end_sandbox(name, "orphaned", detail)
            return False
        with self._store.tx() as tx:
            tx.end_sandbox(name, "destroyed", None if ref else "it was never created")
        return True

    async def _remove(self, ref: SandboxRef) -> None:
        try:
            await with_retries(lambda: self._lifecycle.destroy(ref), self._config)
        except SandboxNotFound:
            return
        if await with_retries(lambda: self._lifecycle.exists(ref), self._config):
            raise LifecycleError("the sandbox still exists after it was destroyed")

    async def _adopt(self, experiment_id: str) -> str | None:
        """Record sandboxes the provider created for this experiment before we heard back."""
        try:
            owned = await with_retries(
                lambda: self._lifecycle.list_owned(experiment_id), self._config
            )
        except Exception as exc:
            return redact(str(exc) or type(exc).__name__, 200)
        known = {row.name: row for row in self._store.sandboxes(experiment_id)}
        for ref in owned:
            row = known.get(ref.name)
            if ref.experiment_id != experiment_id or (row and row.ref and row.state == "live"):
                continue
            try:
                with self._store.tx() as tx:
                    tx.record_sandbox(ref, "found at the provider")
            except StoreError:
                log.error("the provider listed a sandbox of another experiment")
        return None

    async def sweep(self, experiment_id: str) -> dict[str, object]:
        """Stop and destroy everything left. Safe to call again at any time."""
        problem = await self._adopt(experiment_id)
        rows = [r for r in self._store.sandboxes(experiment_id) if r.state != "destroyed"]

        async def end(row: SandboxRow) -> bool:
            if row.ref is not None:
                ref = row.ref
                try:
                    async with asyncio.timeout(self._config.lifecycle_timeout_s):
                        await self._lifecycle.stop(ref)
                except Exception as exc:
                    log.info("stop before destroy failed: %s", type(exc).__name__)
            return await self.destroy(row.name, row.ref, experiment_id)

        # The template goes last because its checkpoint may be pinned by live forks.
        forks = [r for r in rows if r.role != "template"]
        templates = [r for r in rows if r.role == "template"]
        gone = list(await asyncio.gather(*(end(r) for r in forks)))
        gone += await asyncio.gather(*(end(r) for r in templates))
        names = [r.name for r in (*forks, *templates)]
        report: dict[str, object] = {
            "destroyed": [n for n, ok in zip(names, gone, strict=True) if ok],
            "orphaned": [n for n, ok in zip(names, gone, strict=True) if not ok],
        }
        if problem:
            report["provider_listing_failed"] = problem
        return report

    async def sweep_and_record(self, experiment_id: str) -> dict[str, object]:
        report = await self.sweep(experiment_id)
        left = report["orphaned"]
        with self._store.tx() as tx:
            tx.event(
                experiment_id,
                EventType.CLEANUP_COMPLETED,
                "Some sandboxes could not be removed" if left else "All sandboxes are gone",
                data=report,
            )
        return report
