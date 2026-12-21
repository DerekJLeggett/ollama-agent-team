from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel

from .config import load_config
from .triage import triage_regressions
from .workflow import AgentTeam

app = typer.Typer(add_completion=False, help="Run a local Ollama-based agent team.")
console = Console()


@app.command()
def doctor(config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file.")) -> None:
    settings = load_config(config)
    console.print(Panel.fit(
        f"Ollama base URL: {settings.ollama.base_url}\n"
        f"Workspace: {settings.workflow.workspace_path}\n"
        f"Planner model: {settings.ollama.models.get('planner', 'unset')}\n"
        f"Triage model: {settings.ollama.models.get('triage', 'unset')}\n"
        f"Max iterations: {settings.workflow.max_iterations}\n"
        f"Test commands: {len(settings.workflow.test_commands)}\n"
        f"Deploy commands: {len(settings.workflow.deploy_commands)}",
        title="Agent Team Config",
    ))


@app.command()
def run(
    task: str = typer.Option(..., "--task", "-t", help="Task to execute."),
    workspace_path: Optional[Path] = typer.Option(
        None, "--workspace-path", help="Workspace to operate on. Defaults to the config value."
    ),
    branch: Optional[str] = typer.Option(
        None, "--branch", help="Branch name for the patch. Defaults to agent/<UTC timestamp>."
    ),
    file: list[Path] = typer.Option(
        [], "--file", help="Extra file to include in the code context. Repeatable."
    ),
    test_output: Optional[Path] = typer.Option(
        None,
        "--test-output",
        help="File with failing test output to show the roles in iteration 1.",
    ),
    push: bool = typer.Option(
        False, "--push", help="Push the branch to origin after all checks pass."
    ),
    pr: bool = typer.Option(
        False, "--pr", help="Push the branch and open a pull request with gh after all checks pass."
    ),
    allow_test_edits: bool = typer.Option(
        False,
        "--allow-test-edits",
        help="Allow edits to test files for this run, even when the config says false.",
    ),
    config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file."),
) -> None:
    settings = load_config(config)
    workspace = workspace_path or Path(settings.workflow.workspace_path)
    team = AgentTeam(config=settings, workspace_path=workspace)
    initial_output = ""
    if test_output:
        if not test_output.is_file():
            console.print(f"Test output file not found: {test_output}")
            raise typer.Exit(code=2)
        initial_output = test_output.read_text(encoding="utf-8", errors="replace")
    result = team.run(
        task,
        branch=branch,
        extra_files=file,
        initial_output=initial_output,
        push=push,
        open_pr=pr,
        allow_test_edits=True if allow_test_edits else None,
    )
    console.print(Panel.fit(result.report, title=f"Run result: {result.status}"))
    if result.last_test_output:
        console.print(Panel(result.last_test_output, title="Last output", expand=False))
    if result.status != "passed":
        raise typer.Exit(code=1)


@app.command()
def triage(
    report: list[Path] = typer.Option(
        [], "--report", help="Extra regression report to read. Repeatable."
    ),
    workspace_path: Optional[Path] = typer.Option(
        None, "--workspace-path", help="Workspace to read reports from. Defaults to the config value."
    ),
    config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file."),
) -> None:
    """Read nightly regression reports and ask the local model for a cause and next step."""
    settings = load_config(config)
    workspace = workspace_path or Path(settings.workflow.workspace_path)
    answer, reports = triage_regressions(settings, workspace, extra_reports=report)
    if not reports:
        console.print(Panel.fit(answer, title="Triage: nothing to read"))
        return
    names = ", ".join(str(r) for r in reports)
    console.print(Panel(answer, title=f"Triage: {len(reports)} report(s): {names}"))


if __name__ == "__main__":
    app()
