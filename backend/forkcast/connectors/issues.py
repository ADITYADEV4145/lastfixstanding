from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..contracts.models import IssueRef
from ..security.redact import redact
from .gateway import ConnectorError, GatewayClient, segment

API_VERSION = "2026-03-10"
MAX_BODY = 20_000
MAX_LOCAL_BYTES = 200_000
CUT = "\n\n[The rest of this issue was cut off.]"
_OWNER = re.compile(r"^[A-Za-z0-9-]{1,39}$")
_REPO = re.compile(r"^[A-Za-z0-9._-]{1,100}$")
_SHA = re.compile(r"^[0-9a-f]{40}$")
_HEADER = re.compile(r"^(repository|issue|state):\s*(\S+)\s*$", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class RepositoryInfo:
    full_name: str
    default_branch: str
    private: bool
    archived: bool
    evidence_id: str


@dataclass(frozen=True, slots=True)
class CommitInfo:
    sha: str
    tree_sha: str | None
    evidence_id: str


def _clean(text: str, limit: int) -> str:
    text = redact(text, max(len(text), 1) * 2 + 100)
    return text if len(text) <= limit else text[: limit - len(CUT)] + CUT


def _issue_link(value: Any, owner: str, repo: str, number: int) -> str:
    parts = urlsplit(value) if isinstance(value, str) else urlsplit("")
    wanted = f"/{owner}/{repo}/issues/{number}".lower()
    if (parts.scheme, parts.netloc, parts.path.lower()) != ("https", "github.com", wanted):
        raise ConnectorError(
            "issue_mismatch", "GitHub answered with a different issue or repository."
        )
    return f"https://github.com{parts.path}"


class GitHubIssueSource:
    """Reads one approved repository. It has no way to write, and issue text is only text."""

    def __init__(self, gateway: GatewayClient, repository: str) -> None:
        owner, _, repo = repository.partition("/")
        if not _OWNER.match(owner) or not _REPO.match(repo) or repo in {".", ".."}:
            raise ValueError("the approved repository has to look like owner/name")
        self._gateway = gateway
        self._owner = owner
        self._repo = repo

    def _scope(self, owner: str, repo: str) -> str:
        if (owner.lower(), repo.lower()) != (self._owner.lower(), self._repo.lower()):
            raise ConnectorError(
                "repository_not_approved", "That repository is not the approved one.", 403
            )
        return f"repos/{segment(self._owner)}/{segment(self._repo)}"

    @property
    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": API_VERSION}

    async def fetch_issue(self, owner: str, repo: str, number: int) -> IssueRef:
        base = self._scope(owner, repo)
        if number < 1:
            raise ConnectorError("issue_mismatch", "Issue numbers start at 1.", 422)
        answer = await self._gateway.request(
            "GET",
            f"{base}/issues/{number}",
            operation="read issue",
            resource_id=f"{self._owner}/{self._repo}#{number}",
            headers=self._headers,
        )
        issue = answer.json_object()
        if issue.get("pull_request") is not None:
            raise ConnectorError("not_an_issue", f"#{number} is a pull request, not an issue.", 422)
        link = _issue_link(issue.get("html_url"), self._owner, self._repo, number)
        title, body, state = issue.get("title"), issue.get("body"), issue.get("state")
        if issue.get("number") != number or not isinstance(title, str) or not title.strip():
            raise ConnectorError("issue_mismatch", "GitHub's answer is not the requested issue.")
        if body is not None and not isinstance(body, str):
            raise ConnectorError("unreadable_answer", "The issue has an unknown format.")
        return IssueRef(
            repo_owner=self._owner,
            repo_name=self._repo,
            number=number,
            title=" ".join(redact(title, 2_000).split())[:300],
            body=_clean(body or "", MAX_BODY),
            html_url=link,
            state=state if state in {"open", "closed"} else "unknown",
            source="sprites_connector",
            evidence_id=answer.evidence.evidence_id,
        )

    async def repository(self) -> RepositoryInfo:
        answer = await self._gateway.request(
            "GET",
            self._scope(self._owner, self._repo),
            operation="read repository",
            resource_id=f"{self._owner}/{self._repo}",
            headers=self._headers,
        )
        found = answer.json_object()
        name, branch = found.get("full_name"), found.get("default_branch")
        if not isinstance(name, str) or not isinstance(branch, str):
            raise ConnectorError("unreadable_answer", "The repository has an unknown format.")
        if name.lower() != f"{self._owner}/{self._repo}".lower():
            raise ConnectorError(
                "repository_mismatch", "GitHub answered with a different repository."
            )
        return RepositoryInfo(
            full_name=name,
            default_branch=branch,
            private=found.get("private") is not False,
            archived=found.get("archived") is True,
            evidence_id=answer.evidence.evidence_id,
        )

    async def verify_commit(self, sha: str) -> CommitInfo:
        if not _SHA.match(sha):
            raise ConnectorError("commit_mismatch", "A full 40-character commit is needed.", 422)
        answer = await self._gateway.request(
            "GET",
            f"{self._scope(self._owner, self._repo)}/git/commits/{sha}",
            operation="verify commit",
            resource_id=f"{self._owner}/{self._repo}@{sha}",
            headers=self._headers,
        )
        found = answer.json_object()
        if found.get("sha") != sha:
            raise ConnectorError("commit_mismatch", "GitHub answered with a different commit.")
        tree = found.get("tree")
        tree_sha = tree.get("sha") if isinstance(tree, dict) else None
        return CommitInfo(
            sha=sha,
            tree_sha=tree_sha if isinstance(tree_sha, str) and _SHA.match(tree_sha) else None,
            evidence_id=answer.evidence.evidence_id,
        )


class LocalIssueSource:
    """An issue from a Markdown file, for work without a connector. It is labelled as such.

    The file starts with `Repository: owner/name` and `Issue: 12`, then a `# Title`, then text.
    """

    def __init__(self, path: Path) -> None:
        self._path = path

    async def fetch_issue(self, owner: str, repo: str, number: int) -> IssueRef:
        try:
            raw = self._path.read_bytes()
            text = raw.decode()
        except (OSError, UnicodeDecodeError) as exc:
            raise ConnectorError(
                "local_issue_unreadable", "The local issue file could not be read.", 409
            ) from exc
        if len(raw) > MAX_LOCAL_BYTES:
            raise ConnectorError("too_large", "The local issue file is too large.", 413)
        fields: dict[str, str] = {}
        lines = text.splitlines()
        while lines and not lines[0].startswith("# "):
            line = lines.pop(0)
            if (found := _HEADER.match(line)) is not None:
                fields[found[1].lower()] = found[2]
            elif line.strip():
                break
        named = (fields.get("repository", "").lower(), fields.get("issue", ""))
        if named != (f"{owner}/{repo}".lower(), str(number)):
            raise ConnectorError(
                "issue_mismatch", "The local file holds a different issue or repository.", 404
            )
        if not lines or not lines[0].startswith("# ") or not lines[0][2:].strip():
            raise ConnectorError(
                "local_issue_unreadable", "The local issue file has no '# Title' line.", 409
            )
        return IssueRef(
            repo_owner=owner,
            repo_name=repo,
            number=number,
            title=redact(lines[0][2:].strip(), 2_000)[:300],
            body=_clean("\n".join(lines[1:]).strip(), MAX_BODY),
            html_url="",
            state=fields.get("state", "open"),
            source="local_fixture",
        )
