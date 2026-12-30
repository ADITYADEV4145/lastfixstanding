from __future__ import annotations

import getpass
import hashlib
import secrets
import sys

# No letters or digits that are easy to confuse.
ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"
SHORTEST = 12
LONGEST = 200


def generate() -> str:
    """Six groups of five, a little under 150 bits."""
    return "-".join("".join(secrets.choice(ALPHABET) for _ in range(5)) for _ in range(6))


def digest(passphrase: str) -> str:
    if not SHORTEST <= len(passphrase) <= LONGEST:
        raise ValueError(f"The passphrase has to have {SHORTEST} to {LONGEST} characters.")
    return hashlib.sha256(passphrase.encode()).hexdigest()


def read() -> str:
    if sys.stdin.isatty():
        return getpass.getpass("Passphrase: ")
    return sys.stdin.readline().rstrip("\r\n")
