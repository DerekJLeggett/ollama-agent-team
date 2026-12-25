import json
from pathlib import Path

from agentic_dev_team.config import load_config
from agentic_dev_team.scaffold import detect_test_commands, starter_config


def test_detect_test_commands_finds_npm_test(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": "vitest run"}}), encoding="utf-8"
    )

    assert detect_test_commands(tmp_path) == ["npm test"]


def test_detect_test_commands_skips_placeholder_npm_script(tmp_path: Path) -> None:
    (tmp_path / "package.json").write_text(
        json.dumps({"scripts": {"test": "echo \"Error: no test specified\" && exit 1"}}),
        encoding="utf-8",
    )

    assert detect_test_commands(tmp_path) == []


def test_detect_test_commands_finds_python_and_cargo(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    (tmp_path / "Cargo.toml").write_text("[package]\nname = 'x'\n", encoding="utf-8")

    assert detect_test_commands(tmp_path) == ["python -m pytest -q", "cargo test"]


def test_starter_config_extends_defaults_and_loads(tmp_path: Path, monkeypatch) -> None:
    workspace = tmp_path / "my-project"
    (workspace / "src").mkdir(parents=True)
    (workspace / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    defaults = tmp_path / "config" / "defaults.yaml"
    defaults.parent.mkdir(parents=True)
    defaults.write_text(
        "ollama:\n  models:\n    planner: qwen3.5:4b\nworkflow:\n  max_iterations: 4\n",
        encoding="utf-8",
    )
    out = tmp_path / "config" / "projects" / "my-project.yaml"
    out.parent.mkdir(parents=True)
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("WORKSPACE_PATH", raising=False)
    monkeypatch.delenv("OLLAMA_BASE_URL", raising=False)

    out.write_text(starter_config(workspace, out_path=out, defaults_path=defaults), encoding="utf-8")
    config = load_config(out)

    assert config.ollama.models["planner"] == "qwen3.5:4b"
    assert config.workflow.max_iterations == 4
    assert config.workflow.workspace_path == "my-project"
    assert config.workflow.target_paths == ["src"]
    assert config.workflow.test_commands == ["python -m pytest -q"]
