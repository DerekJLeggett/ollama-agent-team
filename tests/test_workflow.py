import json
import subprocess
import sys
from pathlib import Path

from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.workflow import AgentTeam

TEST_COMMAND = (
    f'"{sys.executable}" -c "import pathlib,sys; '
    "sys.exit(0 if 'world' in pathlib.Path('app/hello.py').read_text() else 1)\""
)


class FakeRouter:
    def __init__(self, replies: dict[str, object]) -> None:
        self.replies = replies
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        reply = self.replies[role]
        return reply(prompt) if callable(reply) else str(reply)


class FailingRouter:
    def invoke(self, role: str, prompt: str, **_: object) -> str:
        raise RuntimeError("connection refused")


def _config(max_iterations: int = 1) -> AppConfig:
    return AppConfig(
        ollama=OllamaSettings(
            base_url="http://localhost:11434",
            models={
                "planner": "planner",
                "implementer": "implementer",
                "reviewer": "reviewer",
                "fixer": "fixer",
            },
        ),
        workflow=WorkflowSettings(
            max_iterations=max_iterations,
            max_files_per_patch=2,
            target_paths=["app"],
            test_commands=[TEST_COMMAND],
            smoke_commands=[],
            deploy_commands=[],
        ),
    )


def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    (path / "app").mkdir()
    (path / "app" / "hello.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=path, check=True)


def _edits(path: str, find: str, replace: str, summary: str = "change") -> str:
    return json.dumps(
        {
            "summary": summary,
            "edits": [{"path": path, "find": find, "replace": replace}],
        }
    )


def _git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, text=True, capture_output=True, check=True
    ).stdout.strip()


def test_run_requires_clean_workspace(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "notes.txt").write_text("wip", encoding="utf-8")
    router = FakeRouter({})

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run("demo task")

    assert result.status == "dirty_workspace"
    assert "notes.txt" in result.report
    assert router.calls == []


def test_run_applies_edits_commits_on_branch_and_runs_tests(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Change the greeting to world.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": "Change is safe.",
            "fixer": "not needed",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world", branch="agent/test"
    )

    assert result.status == "passed"
    assert "All checks passed." in result.report
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('world')\n"
    assert _git(tmp_path, "rev-parse", "--abbrev-ref", "HEAD") == "agent/test"
    assert _git(tmp_path, "status", "--porcelain") == ""
    log = _git(tmp_path, "log", "-1", "--pretty=%s")
    assert log == "agent: greet world"

    planner_prompt = dict(router.calls)["planner"]
    assert "app/hello.py" in planner_prompt
    assert "print('hello')" in planner_prompt
    implementer_prompt = [p for r, p in router.calls if r == "implementer"][0]
    assert "Return ONLY a JSON object" in implementer_prompt
    assert [r for r, _ in router.calls] == ["planner", "implementer", "reviewer"]


def test_run_reports_patch_failed_for_bad_json(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": "I would change the greeting.",
            "reviewer": "unused",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run("demo task")

    assert result.status == "patch_failed"
    assert "not return valid JSON" in result.report
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('hello')\n"


def test_fixer_retries_after_test_failure(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "there", "wrong word"),
            "reviewer": "Looks fine.",
            "fixer": _edits("app/hello.py", "there", "world", "use world"),
        }
    )

    result = AgentTeam(config=_config(max_iterations=2), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    assert result.status == "passed"
    assert result.iterations == 2
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('world')\n"
    fixer_prompt = [p for r, p in router.calls if r == "fixer"][0]
    assert "Last test output" in fixer_prompt


def test_implementer_retries_once_with_the_apply_error(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    replies = [
        _edits("app/hello.py", "not in the file", "world", "bad find"),
        _edits("app/hello.py", "hello", "world", "greet world"),
    ]

    def implementer(prompt: str) -> str:
        return replies.pop(0)

    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": implementer,
            "reviewer": "Looks fine.",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    assert result.status == "passed"
    assert "attempt 1/2: Edit 0 in app/hello.py" in result.report
    implementer_prompts = [p for r, p in router.calls if r == "implementer"]
    assert len(implementer_prompts) == 2
    assert "Your previous reply could not be applied" in implementer_prompts[1]
    assert "matched 0 time" in implementer_prompts[1]
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('world')\n"


def test_run_stops_after_last_patch_retry(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "not in the file", "world"),
            "reviewer": "unused",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run("demo task")

    assert result.status == "patch_failed"
    assert len([r for r, _ in router.calls if r == "implementer"]) == 2
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('hello')\n"


def test_truncate_keeps_head_and_tail() -> None:
    text = "START" + ("x" * 500) + "FAIL_AT_END"

    short = AgentTeam._truncate(text, 80)

    assert short.startswith("START")
    assert short.endswith("FAIL_AT_END")
    assert "chars omitted" in short
    assert len(short) <= 130


def test_reviewer_receives_the_committed_diff(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": "Looks fine.",
            "fixer": "unused",
        }
    )

    AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    reviewer_prompt = [p for r, p in router.calls if r == "reviewer"][0]
    assert "Diff:" in reviewer_prompt
    assert "-print('hello')" in reviewer_prompt
    assert "+print('world')" in reviewer_prompt


def test_initial_output_is_shown_in_iteration_one(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": "Looks fine.",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world",
        initial_output="FAILED app/test_x.py::test_greeting - expected world",
    )

    assert result.status == "passed"
    assert "Seeded test output" in result.report
    implementer_prompt = [p for r, p in router.calls if r == "implementer"][0]
    assert "FAILED app/test_x.py::test_greeting" in implementer_prompt


def test_run_blocks_test_edits_by_default(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "app" / "test_hello.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "add test"], cwd=tmp_path, check=True)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/test_hello.py", "hello", "world"),
            "reviewer": "unused",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    assert result.status == "patch_failed"
    assert "touches a test file" in result.report
    assert (tmp_path / "app" / "test_hello.py").read_text(encoding="utf-8") == "print('hello')\n"
    assert len([r for r, _ in router.calls if r == "implementer"]) == 2


def test_run_flag_allows_test_edits_for_one_run(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "app" / "test_hello.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "add test"], cwd=tmp_path, check=True)
    config = _config()
    config.workflow.test_commands = [
        f'"{sys.executable}" -c "import pathlib,sys; '
        "sys.exit(0 if 'world' in pathlib.Path('app/test_hello.py').read_text() else 1)\""
    ]
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/test_hello.py", "hello", "world"),
            "reviewer": "unused",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=config, workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world", allow_test_edits=True
    )

    assert result.status == "passed"
    assert "Test edits: allowed for this run" in result.report
    assert (tmp_path / "app" / "test_hello.py").read_text(encoding="utf-8") == "print('world')\n"
    assert config.workflow.allow_test_edits is False


def test_push_publishes_the_branch_to_origin(tmp_path: Path) -> None:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(origin)], check=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    subprocess.run(["git", "remote", "add", "origin", str(origin)], cwd=repo, check=True)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": "Looks fine.",
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=repo, model_router=router).run(
        "Change the hello greeting to world", branch="agent/push-test", push=True
    )

    assert result.status == "passed"
    assert "Pushed agent/push-test to origin" in result.report
    refs = subprocess.run(
        ["git", "ls-remote", "--heads", str(origin), "agent/push-test"],
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    assert "agent/push-test" in refs


def test_run_returns_llm_failed_on_ollama_error(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    team = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=FailingRouter())

    result = team.run("demo task")

    assert result.status == "llm_failed"
    assert "connection refused" in result.report
