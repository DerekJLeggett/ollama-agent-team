from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel

from .config import load_config
from .workflow import AgentTeam

app = typer.Typer(add_completion=False, help="Run a local Ollama-based agent team.")
console = Console()


@app.command()
def doctor(config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file.")) -> None:
    settings = load_config(config)
    console.print(Panel.fit(
        f"Ollama base URL: {settings.ollama.base_url}\n"
        f"Planner model: {settings.ollama.models.get('planner', 'unset')}\n"
        f"Max iterations: {settings.workflow.max_iterations}\n"
        f"Test commands: {len(settings.workflow.test_commands)}\n"
        f"Deploy commands: {len(settings.workflow.deploy_commands)}",
        title="Agent Team Config",
    ))


@app.command()
def run(
    task: str = typer.Option(..., "--task", "-t", help="Task to execute."),
    workspace_path: Path = typer.Option(Path("."), help="Workspace to operate on."),
    config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file."),
) -> None:
    team = AgentTeam(config=load_config(config), workspace_path=workspace_path)
    result = team.run(task)
    console.print(Panel.fit(result.report, title=f"Run result: {result.status}"))
    if result.last_test_output:
        console.print(Panel(result.last_test_output, title="Last output", expand=False))


if __name__ == "__main__":
    app()
