from __future__ import annotations

import re

_PATTERNS = [
    re.compile(r"(?i)(authorization|x-api-key|cookie|set-cookie)(\s*[:=]\s*)[^\r\n]+"),
    re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bpcsk_[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bfm[12]_[A-Za-z0-9+/=_,-]{16,}"),
    re.compile(r"\bFlyV1\s+\S+"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
]
_QUERY = re.compile(r"(https?://[^\s?\"'<>]+)\?[^\s\"'<>]+")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def redact(text: str, limit: int = 20_000) -> str:
    text = _CONTROL.sub("", text)
    text = _PATTERNS[0].sub(r"\1\2[redacted]", text)
    for pattern in _PATTERNS[1:]:
        text = pattern.sub("[redacted]", text)
    text = _QUERY.sub(r"\1?[redacted]", text)
    text = _EMAIL.sub("[email]", text)
    return text if len(text) <= limit else text[-limit:]
