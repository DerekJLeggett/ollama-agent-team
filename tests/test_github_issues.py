from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.github_issues import (
    GitHubIssue,
    fetch_issue,
    fetch_issues,
    is_bug_issue,
    issue_task,
    parse_issues,
    pr_body,
    prioritise_issues,
    repo_from_remote,
    triage_issues,
)


class FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        return "#1 bug: focus scroll\n#2 feature: add tab"


def _config() -> AppConfig:
    return AppConfig(
        ollama=OllamaSettings(base_url="http://localhost:11434", models={"triage": "llama3.2:1b"}),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=1,
            test_commands=[],
            smoke_commands=[],
            deploy_commands=[],
        ),
    )


def _rest_row(number: int, title: str, **extra: object) -> dict:
    row = {
        "number": number,
        "title": title,
        "body": "body text",
        "labels": [{"name": "bug"}],
        "html_url": f"https://github.com/o/r/issues/{number}",
        "state": "open",
        "comments": 2,
        "user": {"login": "derek"},
        "created_at": "2026-12-01T10:00:00Z",
    }
    row.update(extra)
    return row


def test_repo_from_remote_reads_ssh_and_https_urls() -> None:
    assert repo_from_remote("git@github.com:DerekJLeggett/dorey-htpc.git") == "DerekJLeggett/dorey-htpc"
    assert repo_from_remote("https://github.com/DerekJLeggett/ollama-agent-team.git") == (
        "DerekJLeggett/ollama-agent-team"
    )
    assert repo_from_remote("https://github.com/DerekJLeggett/ollama-agent-team/") == (
        "DerekJLeggett/ollama-agent-team"
    )
    assert repo_from_remote("ssh://git@github.com/Owner/Repo.git") == "Owner/Repo"
    assert repo_from_remote("https://gitlab.com/Owner/Repo.git") is None
    assert repo_from_remote("") is None
    assert repo_from_remote(None) is None


def test_parse_issues_reads_rest_rows_and_skips_pull_requests() -> None:
    payload = [
        _rest_row(4, "  Add   dark mode "),
        _rest_row(5, "PR: bump deps", pull_request={"url": "https://api.github.com/..."}),
        {"title": "no number"},
        "junk",
    ]

    issues = parse_issues(payload)

    assert len(issues) == 1
    issue = issues[0]
    assert issue.number == 4
    assert issue.title == "Add dark mode"
    assert issue.labels == ["bug"]
    assert issue.url == "https://github.com/o/r/issues/4"
    assert issue.author == "derek"
    assert issue.comments == 2
    assert issue.created_at == "2026-12-01T10:00:00Z"
    # A gh-style row (labels as objects, url key) parses the same way.
    gh_rows = parse_issues([{"number": 7, "title": "Fix crash", "labels": [{"name": "Bug"}], "url": "u"}])
    assert gh_rows[0].labels == ["Bug"]
    assert gh_rows[0].url == "u"
    assert parse_issues(None) == []


def test_prioritise_puts_bugs_before_features_and_oldest_first() -> None:
    issues = [
        GitHubIssue(3, "Add widgets", created_at="2026-12-03T00:00:00Z"),
        GitHubIssue(2, "Crash on start", labels=["bug"], created_at="2026-12-02T00:00:00Z"),
        GitHubIssue(1, "Bug: old failure", created_at="2026-11-20T00:00:00Z"),
        GitHubIssue(4, "Regression in save", labels=["Regression"], created_at="2026-12-01T00:00:00Z"),
    ]

    ordered = prioritise_issues(issues)

    assert [issue.number for issue in ordered] == [1, 4, 2, 3]
    assert is_bug_issue(ordered[0]) is True
    assert is_bug_issue(GitHubIssue(9, "Add a feature")) is False


def test_issue_task_carries_the_issue_text_and_truncates_a_long_body() -> None:
    issue = GitHubIssue(12, "Fix the save button", body="It does nothing.", labels=["bug"])

    task = issue_task(issue)

    assert task.startswith("Fix GitHub issue #12: Fix the save button")
    assert "Labels: bug" in task
    assert "It does nothing." in task
    assert "smallest change" in task

    long_task = issue_task(GitHubIssue(13, "Big", body="x" * 5000))
    assert "body truncated" in long_task


def test_pr_body_keeps_closes_reference_even_when_truncated() -> None:
    lines = ["Task: demo"] + ["x" * 100 for _ in range(20)]

    body = pr_body(lines, 12, max_chars=300)

    assert body.endswith("\n\nCloses #12")
    assert "chars omitted" in body
    assert len(body) <= 300
    assert pr_body(["Task: demo"], None) == "Task: demo"


def test_fetch_issues_uses_the_rest_url_and_token() -> None:
    seen: list[tuple[str, str | None]] = []

    def fake(url: str, token: str | None) -> list:
        seen.append((url, token))
        return [_rest_row(1, "First")]

    issues = fetch_issues("o/r", limit=5, token="abc", fetch_json=fake)

    assert [issue.number for issue in issues] == [1]
    url, token = seen[0]
    assert url.startswith("https://api.github.com/repos/o/r/issues?state=open")
    assert "per_page=5" in url
    assert token == "abc"


def test_fetch_issue_rejects_a_pull_request() -> None:
    def fake(url: str, token: str | None) -> dict:
        return _rest_row(8, "a PR", pull_request={"url": "x"})

    try:
        fetch_issue("o/r", 8, fetch_json=fake)
    except RuntimeError as exc:
        assert "not an open issue" in str(exc)
    else:
        raise AssertionError("expected RuntimeError for a pull request")


def test_triage_sends_issues_to_the_triage_role() -> None:
    router = FakeRouter()
    issues = [GitHubIssue(1, "Bug: focus scroll", body="The header jumps.", labels=["bug"]), GitHubIssue(2, "Add tabs")]

    answer, chosen = triage_issues(_config(), issues, router=router)

    assert answer.startswith("#1 bug: focus scroll")
    assert chosen == issues
    role, prompt = router.calls[0]
    assert role == "triage"
    assert "#1 Bug: focus scroll" in prompt
    assert "The header jumps." in prompt
    assert "#2 Add tabs" in prompt


def test_triage_skips_the_model_when_there_are_no_issues() -> None:
    router = FakeRouter()

    answer, chosen = triage_issues(_config(), [], router=router)

    assert chosen == []
    assert "No open issues" in answer
    assert router.calls == []
