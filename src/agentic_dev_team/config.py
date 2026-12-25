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
    fallbacks: dict[str, list[str]] = field(default_factory=dict)
    prompts: dict[str, str] = field(default_factory=dict)
    temperatures: dict[str, float] = field(default_factory=dict)


def role_model_chain(
    models: dict[str, str], fallbacks: dict[str, list[str]], role: str
) -> list[str]:
    """Return the primary model for a role followed by its fallbacks, in order."""
    primary = models.get(role)
    if not primary:
        return []
    chain = [primary]
    for name in fallbacks.get(role, []):
        if name and name not in chain:
            chain.append(name)
    return chain


@dataclass(slots=True)
class WorkflowSettings:
    max_iterations: int
    max_files_per_patch: int
    test_commands: list[str]
    smoke_commands: list[str]
    deploy_commands: list[str]
    target_paths: list[str] = field(default_factory=lambda: ["."])
    workspace_path: str = "."
    patch_retries: int = 1
    allow_test_edits: bool = False
    candidate_checks: list[list[str]] = field(default_factory=list)
    context_focus: dict[str, list[str]] = field(default_factory=dict)
    qa_instructions: str = ""
    qa_insert_before: dict[str, str] = field(default_factory=dict)


@dataclass(slots=True)
class TriageSettings:
    """Regression reports read by `agent-team triage`.

    Each entry is a path or glob relative to the workspace. An empty list
    reads every regressions.md in the workspace.
    """

    report_paths: list[str] = field(default_factory=list)


@dataclass(slots=True)
class OpsSettings:
    """Live service checks: HTTP endpoints and systemd units on an SSH host."""

    ssh_host: str = ""
    units: list[dict[str, str]] = field(default_factory=list)
    http_checks: list[dict[str, Any]] = field(default_factory=list)


@dataclass(slots=True)
class AppConfig:
    ollama: OllamaSettings
    workflow: WorkflowSettings
    ops: OpsSettings = field(default_factory=OpsSettings)
    triage: TriageSettings = field(default_factory=TriageSettings)


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    return str(value).strip().lower() in {"1", "true", "yes", "on"}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """Merge two config trees. Values in override win; nested dicts merge."""
    merged = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _read_yaml(path: Path, seen: set[Path] | None = None) -> dict[str, Any]:
    """Read a config file and merge its `extends` bases first."""
    if not path.exists():
        return {}
    seen = set(seen or ())
    resolved = path.resolve()
    if resolved in seen:
        return {}
    seen.add(resolved)
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        return {}
    parents = data.pop("extends", None)
    if isinstance(parents, str):
        parents = [parents]
    if not isinstance(parents, list):
        return data
    merged: dict[str, Any] = {}
    for parent in parents:
        if not parent:
            continue
        base = _read_yaml((path.parent / str(parent)).resolve(), seen)
        merged = _deep_merge(merged, base)
    return _deep_merge(merged, data)


def load_config(path: Path | str = Path("config/defaults.yaml")) -> AppConfig:
    config_path = Path(path)
    data = _read_yaml(config_path)

    ollama_data = data.get("ollama", {}) if isinstance(data.get("ollama"), dict) else {}
    workflow_data = data.get("workflow", {}) if isinstance(data.get("workflow"), dict) else {}

    base_url = os.getenv("OLLAMA_BASE_URL") or str(ollama_data.get("base_url", "http://localhost:11434"))
    models: dict[str, str] = {}
    fallbacks: dict[str, list[str]] = {}
    for role, value in dict(ollama_data.get("models", {})).items():
        if isinstance(value, (list, tuple)):
            names = [str(name).strip() for name in value if str(name).strip()]
            if names:
                models[str(role)] = names[0]
                if len(names) > 1:
                    fallbacks[str(role)] = names[1:]
        elif value is not None and str(value).strip():
            models[str(role)] = str(value).strip()
    for role, value in dict(ollama_data.get("fallbacks", {}) or {}).items():
        names = [value] if isinstance(value, str) else list(value or [])
        extra = [str(name).strip() for name in names if str(name).strip()]
        if not extra:
            continue
        existing = fallbacks.setdefault(str(role), [])
        existing.extend(name for name in extra if name not in existing)
    prompts = {
        str(role): str(text)
        for role, text in dict(ollama_data.get("prompts", {}) or {}).items()
        if text is not None and str(text).strip()
    }
    temperatures: dict[str, float] = {}
    for role, value in dict(ollama_data.get("temperatures", {}) or {}).items():
        try:
            temperatures[str(role)] = float(value)
        except (TypeError, ValueError):
            continue

    if "reviewer" in models:
        models.setdefault("qa", models["reviewer"])

    workflow = WorkflowSettings(
        max_iterations=int(os.getenv("MAX_ITERATIONS", workflow_data.get("max_iterations", 5))),
        max_files_per_patch=int(os.getenv("MAX_FILES_PER_PATCH", workflow_data.get("max_files_per_patch", 8))),
        target_paths=list(workflow_data.get("target_paths", ["."])),
        workspace_path=str(
            os.getenv("WORKSPACE_PATH")
            or workflow_data.get("workspace_path", ".")
        ),
        test_commands=list(workflow_data.get("test_commands", [])),
        smoke_commands=list(workflow_data.get("smoke_commands", [])),
        deploy_commands=list(workflow_data.get("deploy_commands", [])),
        candidate_checks=list(workflow_data.get("candidate_checks", [])),
        context_focus=dict(workflow_data.get("context_focus", {})),
        qa_instructions=str(workflow_data.get("qa_instructions", "")),
        qa_insert_before=dict(workflow_data.get("qa_insert_before", {})),
        patch_retries=int(os.getenv("PATCH_RETRIES", workflow_data.get("patch_retries", 1))),
        allow_test_edits=_as_bool(
            os.getenv("ALLOW_TEST_EDITS", workflow_data.get("allow_test_edits", False))
        ),
    )

    triage_data = data.get("triage", {}) if isinstance(data.get("triage"), dict) else {}
    report_paths = [
        str(item).strip()
        for item in triage_data.get("report_paths", []) or []
        if str(item).strip()
    ]
    triage = TriageSettings(report_paths=report_paths)

    ops_data = data.get("ops", {}) if isinstance(data.get("ops"), dict) else {}
    http_checks: list[dict[str, Any]] = []
    for row in ops_data.get("http_checks", []) or []:
        if isinstance(row, dict) and row.get("url"):
            http_checks.append(
                {
                    "name": str(row.get("name") or row["url"]),
                    "url": str(row["url"]),
                    "expect_status": int(row.get("expect_status", 200)),
                }
            )
    units: list[dict[str, str]] = []
    for row in ops_data.get("units") or []:
        if isinstance(row, str) and row.strip():
            units.append({"name": row.strip(), "scope": "user"})
        elif isinstance(row, dict):
            unit_name = str(row.get("name") or row.get("unit") or "").strip()
            if unit_name:
                scope = "system" if str(row.get("scope", "user")).strip().lower() == "system" else "user"
                units.append({"name": unit_name, "scope": scope})
    ops = OpsSettings(
        ssh_host=str(os.getenv("OPS_SSH_HOST") or ops_data.get("ssh_host", "")),
        units=units,
        http_checks=http_checks,
    )

    return AppConfig(
        ollama=OllamaSettings(
            base_url=base_url,
            models=models,
            num_ctx=int(ollama_data.get("num_ctx", 8192)),
            num_predict=int(ollama_data.get("num_predict", 1024)),
            fallbacks=fallbacks,
            prompts=prompts,
            temperatures=temperatures,
        ),
        workflow=workflow,
        ops=ops,
        triage=triage,
    )
