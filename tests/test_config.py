from pathlib import Path

from agentic_dev_team.config import load_config


def test_load_config_reads_defaults(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)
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
    assert config.workflow.target_paths == ["api", "thedoreyclient"]
