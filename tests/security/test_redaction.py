"""Secrets that could reach a log, an event, a stored artifact or the public report."""

from __future__ import annotations

import pytest
from forkcast.artifacts.demo import _clean
from forkcast.security.redact import redact

HIDDEN = {
    "github token": "ghp_" + "a1" * 15,
    "model key": "sk-or-v1-" + "b2" * 12,
    "fly token": "FlyV1 fm2_" + "c3" * 20,
    "header": "Authorization: Bearer " + "d4" * 12,
    "query": "https://example.com/a?token=" + "e5" * 8,
    "address": "someone" + "@example.com",
}
GAPS = {
    "header inside JSON": '{"Authorization": "Bearer ' + "f6" * 12 + '"}',
    "bearer alone": "sent Bearer " + "a7" * 16,
    "google key": "AIza" + "Sy" + "b8" * 16 + "c",
    "google header": "x-goog-api-key: " + "c9" * 12,
    "aws key": "AKIA" + "IOSFODNN7EXAMPLE",
    "slack token": "xoxb-" + "123456789012-" + "abcdefghij",
    "password in an address": "https://user:" + "s3cr3t" + "@db:5432/x",
    "named password": "password=" + "hunter2hunter2",
    "fragment": "https://example.com/#access_token=" + "d1" * 8,
}


def secret(text: str) -> str:
    for mark in ("Bearer ", "token=", "password=", "key: ", "user:"):
        if mark in text:
            return text.split(mark, 1)[1].split('"')[0].split("@")[0]
    return text.removeprefix("FlyV1 ")


@pytest.mark.parametrize("name", HIDDEN)
def test_known_shapes_are_hidden(name: str) -> None:
    assert secret(HIDDEN[name]) not in redact(HIDDEN[name])


@pytest.mark.parametrize("name", GAPS)
def test_shapes_the_review_found(name: str) -> None:
    assert secret(GAPS[name]) not in redact(GAPS[name])


@pytest.mark.parametrize("path", ["/home/someone/notes.md", "/var/run-1/server.log", "/root/x"])
def test_the_public_report_hides_usual_folders(path: str) -> None:
    assert path not in _clean(f"failed in {path}")


@pytest.mark.parametrize("path", ["/workspace/ada/notes.md", "/mnt/disk/ada/x", "/data/ada/run/x"])
def test_the_public_report_hides_other_folders(path: str) -> None:
    assert path not in _clean(f"failed in {path}")


@pytest.mark.parametrize("text", ["demo/lastdrop/data/x.py", "GET /items/last-drop", "a/code/b"])
def test_the_public_report_keeps_paths_inside_the_project(text: str) -> None:
    assert _clean(text) == text


@pytest.mark.parametrize(
    "line",
    [
        "+    token = secrets.token_urlsafe(32)",
        "+    authorization = client.authorise(request_id, amount)",
        "+    authorization: Charge | None = None",
        '+    reservation_token = row["token"]',
        "+    api_key: str",
        "input_tokens: 12345",
    ],
)
def test_ordinary_code_survives(line: str) -> None:
    assert redact(line) == line
