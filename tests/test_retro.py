from pathlib import Path

from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.retro import MAX_INPUT_CHARS, review_runs


class FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        return "1. Problem: bad patch. Recommendation: retry. Where: workflow.py"


def _config() -> AppConfig:
    return AppConfig(
        ollama=OllamaSettings(
            base_url="http://localhost:11434",
            models={"test_agent": "qwen3.5:4b"},
        ),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=1,
            test_commands=[],
            smoke_commands=[],
            deploy_commands=[],
        ),
    )


def test_review_runs_sends_logs_to_the_test_agent_role(tmp_path: Path) -> None:
    first = tmp_path / "run1.log"
    first.write_text("Run result: patch_failed\nfind text matched 0 time(s)", encoding="utf-8")
    second = tmp_path / "run2.log"
    second.write_text("Run result: passed\nAll checks passed.", encoding="utf-8")
    router = FakeRouter()

    answer, files = review_runs(_config(), [first, second, tmp_path / "missing.log"], router=router)

    assert answer.startswith("1. Problem")
    assert files == [first, second]
    role, prompt = router.calls[0]
    assert role == "test_agent"
    assert "Role: test_agent" in prompt
    assert "patch_failed" in prompt
    assert "All checks passed." in prompt
    assert "at most 5 items" in prompt
    assert "Recommend workflow improvements" in prompt
    assert "patch_retries=1" in prompt
    assert "missing.log" not in prompt


def test_review_runs_reports_when_no_files_exist(tmp_path: Path) -> None:
    router = FakeRouter()

    answer, files = review_runs(_config(), [tmp_path / "nope.log"], router=router)

    assert files == []
    assert "No run report files found" in answer
    assert router.calls == []


def test_review_runs_keeps_head_and_tail_of_long_reports(tmp_path: Path) -> None:
    report = tmp_path / "long.log"
    report.write_text("START_MARKER\n" + ("x" * (MAX_INPUT_CHARS * 3)) + "\nEND_MARKER", encoding="utf-8")
    router = FakeRouter()

    review_runs(_config(), [report], router=router)

    _, prompt = router.calls[0]
    assert "START_MARKER" in prompt
    assert "END_MARKER" in prompt
    assert "chars omitted" in prompt
