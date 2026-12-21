from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import os
import yaml


@dataclass(slots=True)
class OllamaSettings:
    base_url: str
    models: dict[str, str]
    num_ctx: int = 8192
    num_predict: int = 1024


@dataclass(slots=True)
class WorkflowSettings:
    max_iterations: int
    max_files_per_patch: int
    test_commands: list[str]
    smoke_commands: list[str]
    deploy_commands: list[str]
    target_paths: list[str] = field(default_factory=list)
    workspace_path: str = "../dorey-htpc"
    patch_retries: int = 1
    allow_test_edits: bool = False


@dataclass(slots=True)
class AppConfig:
    ollama: OllamaSettings
    workflow: WorkflowSettings


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _read_yaml(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def load_config(path: Path | str = Path("config/defaults.yaml")) -> AppConfig:
    config_path = Path(path)
    data = _read_yaml(config_path)

    ollama_data = data.get("ollama", {}) if isinstance(data.get("ollama"), dict) else {}
    workflow_data = data.get("workflow", {}) if isinstance(data.get("workflow"), dict) else {}

    base_url = os.getenv("OLLAMA_BASE_URL") or str(ollama_data.get("base_url", "http://localhost:11434"))
    models = dict(ollama_data.get("models", {}))

    workflow = WorkflowSettings(
        max_iterations=int(os.getenv("MAX_ITERATIONS", workflow_data.get("max_iterations", 5))),
        max_files_per_patch=int(os.getenv("MAX_FILES_PER_PATCH", workflow_data.get("max_files_per_patch", 8))),
        target_paths=list(
            workflow_data.get(
                "target_paths",
                ["frontend/src", "frontend/src-tauri/src", "scripts"],
            )
        ),
        workspace_path=str(
            os.getenv("WORKSPACE_PATH")
            or workflow_data.get("workspace_path", "../dorey-htpc")
        ),
        test_commands=list(workflow_data.get("test_commands", ["bash scripts/ci-local.sh"])),
        smoke_commands=list(
            workflow_data.get(
                "smoke_commands",
                ["curl -fsS -o /dev/null http://192.168.1.238:8780/"],
            )
        ),
        deploy_commands=list(workflow_data.get("deploy_commands", [])),
        patch_retries=int(os.getenv("PATCH_RETRIES", workflow_data.get("patch_retries", 1))),
        allow_test_edits=_as_bool(
            os.getenv("ALLOW_TEST_EDITS", workflow_data.get("allow_test_edits", False))
        ),
    )

    return AppConfig(
        ollama=OllamaSettings(
            base_url=base_url,
            models=models,
            num_ctx=int(ollama_data.get("num_ctx", 8192)),
            num_predict=int(ollama_data.get("num_predict", 1024)),
        ),
        workflow=workflow,
    )
