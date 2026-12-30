"""The only way the shop talks to the authoriser. Protected: patches may call it, not change it."""

import os

import httpx

_URL = os.environ.get("LASTDROP_AUTHORISER_URL", "http://127.0.0.1:9100").rstrip("/")
_TIMEOUT_S = int(os.environ.get("LASTDROP_AUTHORISER_TIMEOUT_MS", "2000")) / 1000
_client = httpx.Client(timeout=_TIMEOUT_S, trust_env=False)


class Declined(Exception):
    pass


class AuthoriserUnavailable(Exception):
    """No decision was made, or none was received. Safe to try again with the same request_id."""


def authorise(request_id: str, amount_cents: int) -> str:
    """Captures the amount and returns a charge_id.

    Calling again with the same request_id returns the charge that already exists.
    """
    body = {"request_id": request_id, "amount_cents": amount_cents}
    try:
        reply = _client.post(f"{_URL}/authorise", json=body)
    except httpx.HTTPError as exc:
        raise AuthoriserUnavailable(str(exc)) from exc
    if reply.status_code == 402:
        raise Declined
    if reply.status_code != 200:
        raise AuthoriserUnavailable(f"status {reply.status_code}")
    return str(reply.json()["charge_id"])


def void(charge_id: str) -> None:
    """Releases a captured charge. Voiding twice is harmless."""
    try:
        reply = _client.post(f"{_URL}/void", json={"charge_id": charge_id})
    except httpx.HTTPError as exc:
        raise AuthoriserUnavailable(str(exc)) from exc
    if reply.status_code != 200:
        raise AuthoriserUnavailable(f"status {reply.status_code}")
