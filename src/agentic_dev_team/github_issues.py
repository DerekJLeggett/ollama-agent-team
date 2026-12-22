"""GitHub issue tracking for the agent team.

The team reads open issues from the target repo's GitHub origin through the
public REST API (no `gh` install needed), puts bug reports first, and can turn
one issue into the task text for the edit loop. A token from `GITHUB_TOKEN` or
`GH_TOKEN` is optional: it is needed for a private repo or a higher rate limit.

Everything that can be tested without a network — remote URL parsing, issue
parsing, sorting, task text and the PR body — is a pure function here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
import subprocess
from typing import Any, Callable, Sequence
from urllib import error as urlerror
from urllib import request as urlrequest

from .config import AppConfig
from .llm import ModelRouter

GITHUB_API = "https://api.github.com"
MAX_ISSUE_BODY_CHARS = 3000
MAX_TRIAGE_BODY_CHARS = 600
MAX_TRIAGE_ISSUES = 20

# Labels that mark an issue as a bug rather than a feature request.
BUG_LABELS = {"bug", "regression", "crash", "defect", "broken", "error", "hotfix"}

# Title starts that read as a bug report.
_BUG_TITLE_PREFIXES = ("bug:", "bug ", "[bug]", "[bug ", "fix:", "fix ", "[fix]", "crash", "regression")


@dataclass(slots=True)
class GitHubIssue:
    number: int
    title: str
    body: str = ""
    labels: list[str] = field(default_factory=list)
    url: str = ""
    state: str = "open"
    comments: int = 0
    author: str = ""
    created_at: str = ""


def repo_from_remote(remote: str | None) -> str | None:
    """`owner/repo` from a GitHub remote URL, or None when it is not GitHub.

    Accepts `git@github.com:Owner/Repo.git`, `https://github.com/Owner/Repo.git`
    and `ssh://git@github.com/Owner/Repo.git`.
    """
    text = (remote or "").strip()
    if not text:
        return None
    match = re.match(
        r"^(?:git@github\.com:|ssh://git@github\.com/|https?://github\.com/)"
        r"([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?/?$",
        text,
    )
    if not match:
        return None
    return f"{match.group(1)}/{match.group(2)}"


def remote_url(workspace: Path | str) -> str | None:
    """The `origin` remote URL of a git workspace, or None."""
    try:
        done = subprocess.run(
            ["git", "remote", "get-url", "origin"],
            cwd=Path(workspace),
            text=True,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    url = done.stdout.strip()
    return url or None


def github_token() -> str | None:
    """Token from the environment, if the user set one."""
    token = os.getenv("GITHUB_TOKEN") or os.getenv("GH_TOKEN")
    return token.strip() or None if token else None


def _label_names(raw: Any) -> list[str]:
    names: list[str] = []
    for item in raw or []:
        if isinstance(item, dict):
            name = item.get("name")
        else:
            name = item
        if isinstance(name, str) and name.strip():
            names.append(name.strip())
    return names


def parse_issue(row: Any) -> GitHubIssue | None:
    """One issue from an API or `gh --json` row; None for a pull request or junk."""
    if not isinstance(row, dict):
        return None
    # The REST issues endpoint also returns pull requests; those are not issues.
    if row.get("pull_request"):
        return None
    number = row.get("number")
    title = row.get("title")
    if not isinstance(number, int) or not isinstance(title, str) or not title.strip():
        return None
    user = row.get("user") if isinstance(row.get("user"), dict) else {}
    comments = row.get("comments")
    return GitHubIssue(
        number=number,
        title=" ".join(title.split()),
        body=str(row.get("body") or ""),
        labels=_label_names(row.get("labels")),
        url=str(row.get("html_url") or row.get("url") or ""),
        state=str(row.get("state") or "open"),
        comments=comments if isinstance(comments, int) else 0,
        author=str(user.get("login") or row.get("author") or ""),
        created_at=str(row.get("created_at") or ""),
    )


def parse_issues(payload: Any) -> list[GitHubIssue]:
    """Parse an API list (or a `gh issue list --json` list); skip PRs and junk."""
    if isinstance(payload, dict):
        payload = payload.get("issues") if isinstance(payload.get("issues"), list) else []
    if not isinstance(payload, list):
        return []
    issues: list[GitHubIssue] = []
    for row in payload:
        parsed = parse_issue(row)
        if parsed is not None:
            issues.append(parsed)
    return issues


def is_bug_issue(issue: GitHubIssue) -> bool:
    """True when the issue reads as a bug report rather than a feature request."""
    labels = {label.lower() for label in issue.labels}
    if labels & BUG_LABELS:
        return True
    return issue.title.strip().lower().startswith(_BUG_TITLE_PREFIXES)


def prioritise_issues(issues: Sequence[GitHubIssue]) -> list[GitHubIssue]:
    """Bugs first, then oldest first, then the lowest issue number."""
    return sorted(
        issues,
        key=lambda issue: (
            0 if is_bug_issue(issue) else 1,
            issue.created_at or "9999",
            issue.number,
        ),
    )


def issue_task(issue: GitHubIssue) -> str:
    """The task text for the edit loop, built from one issue."""
    body = issue.body.strip()
    if len(body) > MAX_ISSUE_BODY_CHARS:
        body = body[:MAX_ISSUE_BODY_CHARS].rstrip() + "\n... (body truncated)"
    parts = [f"Fix GitHub issue #{issue.number}: {issue.title}"]
    if issue.labels:
        parts.append("Labels: " + ", ".join(issue.labels))
    if body:
        parts.append(f"Issue description:\n{body}")
    parts.append(
        "Make the smallest change that fixes the root cause. Keep existing tests passing. "
        "Do not change a test expectation to match wrong output."
    )
    return "\n\n".join(parts)


def pr_body(
    report_lines: Sequence[str], issue_number: int | None = None, *, max_chars: int = 4000
) -> str:
    """A PR body from the run report, with `Closes #N` kept even when truncated."""
    text = "\n".join(report_lines)
    tail = f"\n\nCloses #{issue_number}" if issue_number is not None else ""
    budget = max(200, max_chars - len(tail))
    if len(text) > budget:
        # The marker counts against the budget too, or a short budget overflows.
        # Size the marker for the longest count it could show, so the head it
        # leaves room for still fits after the count is known.
        marker = f"\n... ({len(text)} chars omitted) ...\n"
        head = max(0, (budget - len(marker)) // 2)
        omitted = len(text) - 2 * head
        marker = f"\n... ({omitted} chars omitted) ...\n"
        text = f"{text[:head]}{marker}{text[-head:] if head else ''}"
    return text + tail


def _github_json(url: str, token: str | None) -> Any:
    headers = {
        "Accept": "application/vnd.github+json",
        "User-Agent": "ollama-agent-team",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urlrequest.Request(url, headers=headers)
    try:
        with urlrequest.urlopen(request, timeout=20) as response:
            return json.loads(response.read().decode("utf-8"))
    except urlerror.HTTPError as exc:
        detail = ""
        try:
            payload = json.loads(exc.read().decode("utf-8"))
            if isinstance(payload, dict):
                detail = str(payload.get("message", "") or "")
        except Exception:  # noqa: BLE001 - the body may be empty or not JSON
            detail = ""
        hint = ""
        if exc.code in (401, 403, 404):
            hint = " Set GITHUB_TOKEN for a private repo or a higher rate limit."
        raise RuntimeError(
            f"GitHub API {exc.code} for {url}: {detail or exc.reason}.{hint}"
        ) from exc
    except (urlerror.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"GitHub API request failed for {url}: {exc}") from exc


FetchJson = Callable[[str, str | None], Any]


def fetch_issues(
    repo: str,
    *,
    limit: int = 20,
    state: str = "open",
    token: str | None = None,
    fetch_json: FetchJson | None = None,
) -> list[GitHubIssue]:
    """Open issues of `owner/repo`, oldest first, pull requests removed."""
    count = max(1, min(100, int(limit)))
    url = (
        f"{GITHUB_API}/repos/{repo}/issues?state={state}"
        f"&per_page={count}&sort=created&direction=asc"
    )
    payload = (fetch_json or _github_json)(url, token)
    return parse_issues(payload)


def fetch_issue(
    repo: str,
    number: int,
    *,
    token: str | None = None,
    fetch_json: FetchJson | None = None,
) -> GitHubIssue:
    """One issue by number. Raises RuntimeError when it is missing or is a PR."""
    url = f"{GITHUB_API}/repos/{repo}/issues/{int(number)}"
    payload = (fetch_json or _github_json)(url, token)
    issue = parse_issue(payload)
    if issue is None:
        raise RuntimeError(f"{repo}#{number} is not an open issue (it may be a pull request).")
    return issue


def _clip(text: str, max_chars: int) -> str:
    text = text.strip()
    if len(text) <= max_chars:
        return text
    return text[:max_chars].rstrip() + "\n... (truncated)"


def triage_issues(
    config: AppConfig,
    issues: Sequence[GitHubIssue],
    *,
    router: ModelRouter | None = None,
) -> tuple[str, list[GitHubIssue]]:
    """Ask the triage model to sort the issues into bugs and features with a first step."""
    chosen = list(issues)[:MAX_TRIAGE_ISSUES]
    if not chosen:
        return "No open issues to triage.", []
    chunks: list[str] = []
    for issue in chosen:
        labels = ", ".join(issue.labels) or "none"
        body = _clip(issue.body, MAX_TRIAGE_BODY_CHARS)
        chunks.append(
            f"--- #{issue.number} {issue.title} ---\n"
            f"labels: {labels}\n"
            f"comments: {issue.comments}\n"
            f"{body or '(no description)'}"
        )
    body_text = "\n\n".join(chunks)
    prompt = (
        "Role: triage\n"
        "Task: Read the GitHub issues below for this project.\n"
        "For each issue, say if it is a bug or a feature request, name the likely files to "
        "inspect, and give a small first step. Put bugs before features.\n"
        "Do not ask for deploy access. Do not edit files.\n"
        "Return plain text with one short section per issue, using its number as the heading.\n\n"
        f"Issues:\n{body_text}\n"
    )
    model_router = router or ModelRouter(config)
    answer = model_router.invoke(
        role="triage",
        prompt=prompt,
        retries=1,
        request_timeout=180,
    )
    return answer, chosen


__all__ = [
    "BUG_LABELS",
    "GITHUB_API",
    "GitHubIssue",
    "fetch_issue",
    "fetch_issues",
    "github_token",
    "is_bug_issue",
    "issue_task",
    "parse_issue",
    "parse_issues",
    "pr_body",
    "prioritise_issues",
    "remote_url",
    "repo_from_remote",
    "triage_issues",
]
