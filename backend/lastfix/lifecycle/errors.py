from __future__ import annotations

from ..contracts.interfaces import LifecycleError, TransientLifecycleError


class InvalidPath(LifecycleError):
    code = "invalid_path"


class AccessDenied(LifecycleError):
    code = "forbidden"


class StreamInterrupted(LifecycleError):
    """The answer ended before its final event, so the outcome is unknown."""

    code = "stream_interrupted"


class RemoteFailure(LifecycleError):
    """An error the provider named itself."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}" if message else code)
        self.code = code


class ProviderBusy(TransientLifecycleError):
    """`refused` means the provider certainly did nothing, so sending again cannot repeat work."""

    def __init__(
        self, message: str, retry_after_s: float | None = None, *, refused: bool = False
    ) -> None:
        super().__init__(message)
        self.retry_after_s = retry_after_s
        self.refused = refused


class TemplateError(LifecycleError):
    code = "template_failed"
