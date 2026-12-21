import json
import subprocess
from pathlib import Path

from agentic_dev_team import diagnostics
from agentic_dev_team.diagnostics import (
    fetch_ollama_models,
    missing_models,
    normalize_model,
    workspace_git_state,
)


def test_normalize_model_drops_latest() -> None:
    assert normalize_model("llama3.1:8b") == "llama3.1:8b"
    assert normalize_model("qwen3:latest") == "qwen3"


def test_missing_models_reports_only_uninstalled_roles() -> None:
    configured = {
        "planner": "qwen3.5:4b",
        "implementer": "llama3.1:8b",
        "triage": "llama3.2:3b",
        "reviewer": "qwen3:latest",
    }
    installed = ["qwen3.5:4b", "llama3.1:8b", "qwen3:latest"]

    assert missing_models(configured, installed) == ["triage: llama3.2:3b"]


def test_fetch_ollama_models_reads_the_tags_payload(monkeypatch) -> None:
    payload = {"models": [{"name": "qwen3.5:4b"}, {"name": "llama3.1:8b"}, {"bad": 1}]}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self) -> bytes:
            return json.dumps(payload).encode("utf-8")

    monkeypatch.setattr(diagnostics, "urlopen", lambda url, timeout=5.0: FakeResponse())

    installed, error = fetch_ollama_models("http://localhost:11434")

    assert error == ""
    assert installed == ["qwen3.5:4b", "llama3.1:8b"]


def test_fetch_ollama_models_reports_unreachable(monkeypatch) -> None:
    def boom(url, timeout=5.0):
        raise OSError("connection refused")

    monkeypatch.setattr(diagnostics, "urlopen", boom)

    installed, error = fetch_ollama_models("http://localhost:11434")

    assert installed is None
    assert "connection refused" in error


def test_workspace_git_state(tmp_path: Path) -> None:
    assert workspace_git_state(tmp_path / "missing") == "missing"
    assert workspace_git_state(tmp_path) == "not a git repo"

    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "T"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "t@example.com"], cwd=tmp_path, check=True)
    (tmp_path / "a.txt").write_text("x", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=tmp_path, check=True)
    assert workspace_git_state(tmp_path) == "clean"

    (tmp_path / "b.txt").write_text("y", encoding="utf-8")
    assert workspace_git_state(tmp_path) == "dirty (uncommitted changes)"


def test_plan_returns_plan_and_context_without_git_or_edits(tmp_path: Path) -> None:
    from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
    from agentic_dev_team.workflow import AgentTeam

    app = tmp_path / "app"
    app.mkdir()
    (app / "hello.py").write_text("print('hello')\n", encoding="utf-8")

    calls: list[tuple[str, str]] = []

    class FakeRouter:
        def invoke(self, role: str, prompt: str, **_: object) -> str:
            calls.append((role, prompt))
            return "1. Edit app/hello.py"

    config = AppConfig(
        ollama=OllamaSettings(base_url="http://localhost:11434", models={"planner": "planner"}),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=1,
            target_paths=["app"],
            test_commands=[],
            smoke_commands=[],
            deploy_commands=[],
        ),
    )
    team = AgentTeam(config=config, workspace_path=tmp_path, model_router=FakeRouter())

    answer, context = team.plan("Change the hello greeting")

    assert answer == "1. Edit app/hello.py"
    assert [p.name for p in context.files] == ["hello.py"]
    assert len(calls) == 1
    role, prompt = calls[0]
    assert role == "planner"
    assert "print('hello')" in prompt
    assert not (tmp_path / ".git").exists()
    assert (app / "hello.py").read_text(encoding="utf-8") == "print('hello')\n"
