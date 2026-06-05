from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.workflow import AgentTeam


def test_run_commands_stops_on_failure(tmp_path) -> None:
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

    team = AgentTeam(config=config, workspace_path=tmp_path)
    result = team.run("demo task")

    assert result.status == "failed"
    assert "Test failure" in result.report
