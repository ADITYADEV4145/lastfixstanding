from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from collections import deque

COOKIE = "forkcast_session"
CSRF_HEADER = "x-forkcast-request"
SESSION_SECONDS = 12 * 3600


class OwnerAuth:
    """Single-owner sign-in. Only a hash of the passphrase is kept, sessions live in memory."""

    owner_id = "owner"

    def __init__(self, passphrase_sha256: str | None) -> None:
        self._hash = passphrase_sha256.lower() if passphrase_sha256 else None
        self._sessions: dict[str, float] = {}
        self._failures: deque[float] = deque(maxlen=20)

    @property
    def configured(self) -> bool:
        return self._hash is not None

    def penalty_seconds(self) -> float:
        """How long to hold back the answer to a wrong passphrase. A right one never waits."""
        now = time.monotonic()
        recent = sum(1 for t in self._failures if now - t < 300)
        return min(0.25 * recent, 5.0)

    def sign_in(self, passphrase: str) -> str | None:
        if self._hash is None:
            return None
        candidate = hashlib.sha256(passphrase.encode()).hexdigest()
        if not hmac.compare_digest(candidate, self._hash):
            self._failures.append(time.monotonic())
            return None
        now = time.time()
        self._sessions = {k: v for k, v in self._sessions.items() if v > now}
        token = secrets.token_urlsafe(32)
        self._sessions[hashlib.sha256(token.encode()).hexdigest()] = now + SESSION_SECONDS
        return token

    def check(self, token: str | None) -> bool:
        if not token:
            return False
        key = hashlib.sha256(token.encode()).hexdigest()
        expires = self._sessions.get(key)
        if expires is None:
            return False
        if expires < time.time():
            self._sessions.pop(key, None)
            return False
        return True

    def sign_out(self, token: str | None) -> None:
        if token:
            self._sessions.pop(hashlib.sha256(token.encode()).hexdigest(), None)
