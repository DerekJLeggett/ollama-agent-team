from pathlib import Path

from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.triage import find_reports, triage_regressions


class FakeRouter:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        return "likely cause: focus scroll"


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


def test_find_reports_collects_nightly_reports(tmp_path: Path) -> None:
    parity = tmp_path / "parity-out" / "regressions.md"
    parity.parent.mkdir(parents=True)
    parity.write_text("- /upcoming failed", encoding="utf-8")

    lineup = tmp_path / "lineup-out" / "regressions.md"
    lineup.parent.mkdir(parents=True)
    lineup.write_text("- station missing", encoding="utf-8")

    explore_good = tmp_path / "frontend" / "explore-out" / "minime" / "regressions.md"
    explore_good.parent.mkdir(parents=True)
    explore_good.write_text("- route failed", encoding="utf-8")
    explore_skip = tmp_path / "frontend" / "explore-out" / "model-runs" / "regressions.md"
    explore_skip.parent.mkdir(parents=True)
    explore_skip.write_text("- ignored", encoding="utf-8")

    extra = tmp_path / "extra.md"
    extra.write_text("- extra failure", encoding="utf-8")

    reports = find_reports(tmp_path, [extra, "missing.md"])

    assert parity in reports
    assert lineup in reports
    assert explore_good in reports
    assert extra in reports
    assert explore_skip not in reports


def test_find_reports_resolves_relative_path_from_cwd_first(
    tmp_path: Path, monkeypatch: object
) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    cwd = tmp_path / "cwd"
    cwd.mkdir()
    report = cwd / "report.md"
    report.write_text("- failure from cwd", encoding="utf-8")
    workspace_report = workspace / "report.md"
    workspace_report.write_text("- failure from workspace", encoding="utf-8")
    monkeypatch.chdir(cwd)  # type: ignore[attr-defined]

    reports = find_reports(workspace, ["report.md"])

    assert report.resolve() in reports
    assert workspace_report.resolve() not in reports


def test_find_reports_falls_back_to_workspace_for_relative_path(tmp_path: Path) -> None:
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    report = workspace / "notes.md"
    report.write_text("- failure in workspace", encoding="utf-8")

    reports = find_reports(workspace, ["notes.md"])

    assert report.resolve() in reports


def test_triage_sends_reports_to_triage_role(tmp_path: Path) -> None:
    report = tmp_path / "parity-out" / "regressions.md"
    report.parent.mkdir(parents=True)
    report.write_text("- /upcoming header scroll regression", encoding="utf-8")
    router = FakeRouter()

    answer, reports = triage_regressions(_config(), tmp_path, router=router)

    assert answer == "likely cause: focus scroll"
    assert reports == [report]
    role, prompt = router.calls[0]
    assert role == "triage"
    assert "/upcoming header scroll regression" in prompt
    assert "parity-out" in prompt


def test_triage_reports_when_no_reports_exist(tmp_path: Path) -> None:
    router = FakeRouter()

    answer, reports = triage_regressions(_config(), tmp_path, router=router)

    assert reports == []
    assert "No regression reports found" in answer
    assert router.calls == []
