from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.workflow import AgentTeam


class FakeRouter:
    def __init__(self) -> None:
        self.roles: list[str] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.roles.append(role)
        return f"{role} guidance"


class FailingRouter:
    def invoke(self, role: str, prompt: str, **_: object) -> str:
        raise RuntimeError("connection refused")


def _config() -> AppConfig:
    config = AppConfig(
        ollama=OllamaSettings(base_url="http://localhost:11434", models={"planner": "qwen2.5-coder:7b"}),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=2,
            test_commands=["python -c \"import sys; sys.exit(1)\""],
            smoke_commands=["python -c \"print('ok')\""],
            deploy_commands=["python -c \"print('deploy')\""],
        ),
    )
    config.ollama.models.update(
        {
            "implementer": "qwen2.5-coder:7b",
            "reviewer": "qwen2.5-coder:7b",
            "fixer": "qwen2.5-coder:7b",
        }
    )
    return config


def test_run_commands_stops_on_failure(tmp_path) -> None:
    router = FakeRouter()
    team = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router)
    result = team.run("demo task")

    assert result.status == "failed"
    assert "Test failure" in result.report
    assert router.roles == ["planner", "implementer", "reviewer", "fixer"]


def test_run_returns_llm_failed_on_ollama_error(tmp_path) -> None:
    team = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=FailingRouter())

    result = team.run("demo task")

    assert result.status == "llm_failed"
    assert "connection refused" in result.report
