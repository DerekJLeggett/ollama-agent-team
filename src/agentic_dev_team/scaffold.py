"""Starter config for a new project workspace.

`agent-team init` writes a small YAML file that extends the default config and
sets the workspace path, code folders and the test commands it can detect.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def detect_test_commands(workspace: Path) -> list[str]:
    """Guess test commands from common project files."""
    commands: list[str] = []

    package_json = workspace / "package.json"
    if package_json.is_file():
        try:
            package = json.loads(package_json.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            package = {}
        scripts = package.get("scripts") if isinstance(package, dict) else {}
        script = str((scripts or {}).get("test", "")).strip()
        if script and "no test specified" not in script.lower():
            commands.append("npm test")

    python_markers = ("pyproject.toml", "pytest.ini", "tox.ini", "setup.cfg")
    if any((workspace / name).is_file() for name in python_markers) or (
        workspace / "tests"
    ).is_dir():
        commands.append("python -m pytest -q")

    if (workspace / "Cargo.toml").is_file():
        commands.append("cargo test")
    if (workspace / "go.mod").is_file():
        commands.append("go test ./...")

    return commands


def starter_config(workspace: Path, *, out_path: Path, defaults_path: Path) -> str:
    """Return YAML for a project config that extends the default config."""
    workspace = workspace.resolve()
    name = workspace.name
    extends = Path(os.path.relpath(defaults_path.resolve(), out_path.resolve().parent)).as_posix()
    workspace_rel = Path(os.path.relpath(workspace, Path.cwd().resolve())).as_posix()
    target_paths = ["."]
    for folder in ("src", "app", "lib"):
        if (workspace / folder).is_dir():
            target_paths = [folder]
            break
    test_commands = detect_test_commands(workspace)
    lines = [
        f"# Project config for {name}.",
        f"# Run: agent-team doctor --config {out_path.as_posix()}",
        f"extends: {extends}",
        "workflow:",
        f"  workspace_path: {workspace_rel}",
        "  target_paths:",
        *[f"    - {folder}" for folder in target_paths],
    ]
    if test_commands:
        lines.append("  test_commands:")
        lines.extend(f"    - {json.dumps(command, ensure_ascii=False)}" for command in test_commands)
    else:
        lines.append("  test_commands: []")
        lines.append("  # Add your project's test command, for example: npm test")
    lines.extend(
        [
            "  smoke_commands: []",
            "  deploy_commands: []",
            "",
        ]
    )
    return "\n".join(lines)
