from pathlib import Path

from agentic_dev_team.config import load_config


def test_load_config_reads_defaults(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("WORKSPACE_PATH", raising=False)
    monkeypatch.delenv("MAX_ITERATIONS", raising=False)
    monkeypatch.delenv("MAX_FILES_PER_PATCH", raising=False)

    config_path = tmp_path / "defaults.yaml"
    config_path.write_text(
        """
ollama:
  base_url: http://localhost:11434
  models:
    planner: qwen2.5-coder:7b
workflow:
  max_iterations: 3
  max_files_per_patch: 4
  test_commands:
    - python -m pytest -q
  smoke_commands:
    - python -m pytest -q tests/test_config.py
  deploy_commands:
    - docker compose up -d --build
""",
        encoding="utf-8",
    )

    config = load_config(config_path)

    assert config.ollama.base_url == "http://localhost:11434"
    assert config.ollama.models["planner"] == "qwen2.5-coder:7b"
    assert config.workflow.max_iterations == 3
    assert config.workflow.max_files_per_patch == 4
    assert config.workflow.target_paths == ["frontend/src", "frontend/src-tauri/src", "scripts"]
    assert config.workflow.workspace_path == "../dorey-htpc"


def test_default_config_targets_dorey_htpc(monkeypatch) -> None:
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
    monkeypatch.delenv("WORKSPACE_PATH", raising=False)
    monkeypatch.delenv("MAX_ITERATIONS", raising=False)
    monkeypatch.delenv("MAX_FILES_PER_PATCH", raising=False)

    config_path = Path(__file__).resolve().parents[1] / "config" / "defaults.yaml"
    config = load_config(config_path)

    assert config.workflow.workspace_path == "../dorey-htpc"
    assert "frontend/src" in config.workflow.target_paths
    assert config.workflow.test_commands == ["bash scripts/ci-local.sh"]
    assert any("192.168.1.238:8780" in command for command in config.workflow.smoke_commands)
    assert config.workflow.deploy_commands == []
    assert "test_agent" in config.ollama.models
    assert "explorer" in config.ollama.models
