from __future__ import annotations

from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel

from .config import load_config
from .diagnostics import fetch_ollama_models, missing_models, workspace_git_state
from .retro import review_runs
from .triage import triage_regressions
from .workflow import AgentTeam

app = typer.Typer(add_completion=False, help="Run a local Ollama-based agent team.")
console = Console()


@app.command()
def doctor(config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file.")) -> None:
    settings = load_config(config)
    installed, error = fetch_ollama_models(settings.ollama.base_url)
    if error:
        ollama_line = f"Ollama: unreachable ({error})"
    else:
        missing = missing_models(settings.ollama.models, installed or [])
        if missing:
            ollama_line = "Ollama: missing models: " + ", ".join(missing)
        else:
            ollama_line = "Ollama: reachable; all role models installed"
    workspace_line = (
        f"Workspace: {settings.workflow.workspace_path} "
        f"({workspace_git_state(settings.workflow.workspace_path)})"
    )
    console.print(Panel.fit(
        f"Ollama base URL: {settings.ollama.base_url}\n"
        f"{ollama_line}\n"
        f"{workspace_line}\n"
        f"Planner model: {settings.ollama.models.get('planner', 'unset')}\n"
        f"Triage model: {settings.ollama.models.get('triage', 'unset')}\n"
        f"Max iterations: {settings.workflow.max_iterations}\n"
        f"Test commands: {len(settings.workflow.test_commands)}\n"
        f"Deploy commands: {len(settings.workflow.deploy_commands)}\n"
        f"Allow test edits: {settings.workflow.allow_test_edits}",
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
def plan(
    task: str = typer.Option(..., "--task", "-t", help="Task to plan."),
    workspace_path: Optional[Path] = typer.Option(
        None, "--workspace-path", help="Workspace to read. Defaults to the config value."
    ),
    file: list[Path] = typer.Option(
        [], "--file", help="Extra file to include in the code context. Repeatable."
    ),
    config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file."),
) -> None:
    """Gather code context and ask the planner for a plan. Changes nothing."""
    settings = load_config(config)
    workspace = workspace_path or Path(settings.workflow.workspace_path)
    team = AgentTeam(config=settings, workspace_path=workspace)
    try:
        answer, context = team.plan(task, extra_files=file)
    except Exception as exc:  # noqa: BLE001
        console.print(Panel(str(exc), title="Plan failed"))
        raise typer.Exit(code=1)
    root = team.workspace_path
    names = ", ".join(p.relative_to(root).as_posix() for p in context.files) or "none"
    console.print(Panel.fit(f"Context files: {names}", title="Plan context"))
    console.print(Panel(answer, title="Plan"))


@app.command("test-agent")
def test_agent(
    report: list[Path] = typer.Option(
        [], "--report", help="Run report or log to review. Repeatable."
    ),
    config: Path = typer.Option(Path("config/defaults.yaml"), help="Path to config file."),
) -> None:
    """Ask the test agent for workflow improvements based on run logs."""
    settings = load_config(config)
    answer, files = review_runs(settings, report)
    if not files:
        console.print(Panel.fit(answer, title="Test agent: nothing to read"))
        return
    names = ", ".join(str(path) for path in files)
    console.print(Panel(answer, title=f"Test agent: {len(files)} report(s): {names}"))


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
