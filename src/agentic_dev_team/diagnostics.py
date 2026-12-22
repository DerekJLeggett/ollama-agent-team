from __future__ import annotations

import json
from pathlib import Path
import subprocess
from typing import Any
from urllib.request import urlopen


def normalize_model(name: str) -> str:
    name = name.strip()
    if name.endswith(":latest"):
        return name[: -len(":latest")]
    return name


def fetch_ollama_models(base_url: str, timeout: float = 5.0) -> tuple[list[str] | None, str]:
    """Return installed model names from Ollama, or (None, error text)."""
    url = base_url.rstrip("/") + "/api/tags"
    try:
        with urlopen(url, timeout=timeout) as response:  # noqa: S310 (local Ollama URL)
            payload: Any = json.loads(response.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001
        return None, str(exc)
    items = payload.get("models", []) if isinstance(payload, dict) else []
    installed: list[str] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            installed.append(item["name"])
    return installed, ""


def missing_models(
    configured: dict[str, str | list[str]], installed: list[str]
) -> list[str]:
    """Return 'role: model' entries whose model is not installed.

    A role value may be one model name or a list (primary plus fallbacks).
    """
    names = {normalize_model(name) for name in installed}
    missing: list[str] = []
    for role, value in configured.items():
        chain = [value] if isinstance(value, str) else list(value)
        for model in chain:
            if normalize_model(model) not in names:
                missing.append(f"{role}: {model}")
    return missing


def workspace_git_state(workspace: Path | str) -> str:
    root = Path(workspace)
    if not root.is_dir():
        return "missing"
    completed = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=root,
        text=True,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        return "not a git repo"
    if completed.stdout.strip():
        return "dirty (uncommitted changes)"
    return "clean"
