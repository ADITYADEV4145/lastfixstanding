from __future__ import annotations

import getpass
import hashlib
import secrets
import sys

# No letters or digits that are easy to confuse.
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
SHORTEST = 12
LONGEST = 200
INVITE_SHORTEST = 8
INVITE_LONGEST = 64


def generate() -> str:
    """Six groups of five, a little under 150 bits."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(5)) for _ in range(6))


def digest(passphrase: str) -> str:
    if not SHORTEST <= len(passphrase) <= LONGEST:
        raise ValueError(f"The passphrase has to have {SHORTEST} to {LONGEST} characters.")
    return hashlib.sha256(passphrase.encode()).hexdigest()


def invite_digest(code: str) -> str:
    if not INVITE_SHORTEST <= len(code) <= INVITE_LONGEST:
        raise ValueError(
            f"The invite code has to have {INVITE_SHORTEST} to {INVITE_LONGEST} characters."
        )
    return hashlib.sha256(code.encode()).hexdigest()


def read() -> str:
    if sys.stdin.isatty():
        return getpass.getpass("Not shown while you type: ")
    return sys.stdin.readline().rstrip("\r\n")
