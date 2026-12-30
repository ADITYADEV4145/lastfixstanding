from __future__ import annotations

import re

# Patches are shown through this too, so ordinary code such as `authorization = client.ask(...)`
# has to survive. A value counts only when it looks like a credential and not like an expression.
_HEADERS = re.compile(
    r"(?i)([\"']?\b(?:authorization|x-api-key|x-goog-api-key)[\"']?\s*[:=]\s*[\"']?)"
    r"(?:(?:bearer|basic|token)\s+[^\s\"',}]+|[A-Za-z0-9._~+/=-]{16,}(?![\w.]*[(\[]))"
)
_COOKIES = re.compile(r"(?i)([\"']?\b(?:set-)?cookie[\"']?\s*:\s*)[^\r\n]*=[^\r\n]*")
_PATTERNS = [
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{30,}"),
    re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    re.compile(r"\bxox[abeprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b(?:gh[pousr]_|github_pat_)[A-Za-z0-9_]{20,}"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bpcsk_[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bfm[12]_[A-Za-z0-9+/=_,-]{16,}"),
    re.compile(r"\bFlyV1\s+\S+"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
]
_ASSIGNED = re.compile(
    r"(?i)([\"']?\b(?:[a-z0-9]+[_-])*(?:password|passwd|passphrase|secret|api[_-]?key|access[_-]?key|"
    r"secret[_-]?key|token)[\"']?\s*[:=]\s*)"
    r"(?:([\"'])[^\s\"']{6,}\2|(?![\w.]*[(\[])(?=[^\s\"',;)}]*[0-9])[^\s\"',;)}]{6,})"
)
_QUERY = re.compile(r"(https?://[^\s?\"'<>]+)\?[^\s\"'<>]+")
_FRAGMENT = re.compile(r"(https?://[^\s\"'<>#]+)#[^\s\"'<>]*=[^\s\"'<>]*")
_USERINFO = re.compile(r"(\b[a-z][a-z0-9+.-]*://)[^\s/@\"'<>]+@", re.I)
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_CONTROL = re.compile(r"\x1b\[[0-9;?]*[A-Za-z]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def redact(text: str, limit: int = 20_000) -> str:
    text = _CONTROL.sub("", text)
    text = _HEADERS.sub(r"\1[redacted]", text)
    text = _COOKIES.sub(r"\1[redacted]", text)
    for pattern in _PATTERNS:
        text = pattern.sub("[redacted]", text)
    text = _ASSIGNED.sub(r"\1[redacted]", text)
    text = _QUERY.sub(r"\1?[redacted]", text)
    text = _FRAGMENT.sub(r"\1#[redacted]", text)
    text = _USERINFO.sub(r"\1[redacted]@", text)
    text = _EMAIL.sub("[email]", text)
    return text if len(text) <= limit else text[-limit:]
