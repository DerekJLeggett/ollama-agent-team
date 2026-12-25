from __future__ import annotations

import json
from pathlib import Path
import time
from typing import Optional

import typer
from rich.console import Console
from rich.panel import Panel

from .config import load_config, role_model_chain
from .diagnostics import fetch_ollama_models, missing_models, workspace_git_state
from .drive_agent import (
    compare_drive_reports,
    play_drive,
    recommend_drive,
    report_to_dict as drive_report_to_dict,
    report_to_markdown as drive_report_to_markdown,
)
from .drive_model_player import (
    DEFAULT_ROOM_URL,
    model_report_to_dict,
    model_report_to_markdown,
    play_from_config as play_model_from_config,
    specs_from_options,
)
from .drive_multiplayer import (
    multiplayer_report_to_dict,
    multiplayer_report_to_markdown,
    play_drive_multiplayer,
    recommend_drive_multiplayer,
)
from .github_issues import (
    fetch_issue,
    fetch_issues,
    github_token,
    is_bug_issue,
    issue_task,
    prioritise_issues,
    remote_url,
    repo_from_remote,
    triage_issues,
)
from .ops import ops_ok, ops_report, run_ops
from .qa_agent import (
    advice_items as qa_advice_items,
    recommend_qa,
    report_to_dict as qa_report_to_dict,
    report_to_markdown as qa_report_to_markdown,
    run_qa,
    scenario_names as qa_scenario_names,
)
from .explore import (
    compare_reports,
    explore_site,
    merge_reports,
    parse_viewport,
    recommend_explore,
    report_to_dict,
    report_to_markdown,
)
from .retro import review_runs
from .scaffold import starter_config
from .triage import triage_regressions
from .workflow import AgentTeam

app = typer.Typer(add_completion=False, help="Run a local Ollama-based agent team.")
console = Console()


@app.command()
def doctor(
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    settings = load_config(config)
    installed, error = fetch_ollama_models(settings.ollama.base_url)
    chains = {
        role: role_model_chain(settings.ollama.models, settings.ollama.fallbacks, role)
        for role in settings.ollama.models
    }
    if error:
        ollama_line = f"Ollama: unreachable ({error})"
    else:
        missing = missing_models(chains, installed or [])
        if missing:
            ollama_line = "Ollama: missing models: " + ", ".join(missing)
        else:
            ollama_line = "Ollama: reachable; all role models installed"
    workspace_line = (
        f"Workspace: {settings.workflow.workspace_path} "
        f"({workspace_git_state(settings.workflow.workspace_path)})"
    )
    chain_lines = "\n".join(
        f"  {role}: {' -> '.join(chain)}" for role, chain in chains.items()
    )
    overrides = ", ".join(sorted(settings.ollama.prompts)) or "none"
    console.print(Panel.fit(
        f"Ollama base URL: {settings.ollama.base_url}\n"
        f"{ollama_line}\n"
        f"{workspace_line}\n"
        f"Role model chains (primary -> fallbacks):\n{chain_lines}\n"
        f"Prompt overrides: {overrides}\n"
        f"Max iterations: {settings.workflow.max_iterations}\n"
        f"Test commands: {len(settings.workflow.test_commands)}\n"
        f"Deploy commands: {len(settings.workflow.deploy_commands)}\n"
        f"Allow test edits: {settings.workflow.allow_test_edits}",
        title="Agent Team Config",
    ))


@app.command()
def init(
    workspace_path: Optional[Path] = typer.Option(
        None,
        "--workspace-path",
        help="Project folder to configure. Default: the folder you run from.",
    ),
    out: Optional[Path] = typer.Option(
        None,
        "--out",
        help="Config file to write. Default: config/projects/<folder name>.yaml.",
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite an existing config file."),
) -> None:
    """Write a starter config for a project folder. Changes no project files."""
    workspace = (workspace_path or Path.cwd()).resolve()
    if not workspace.is_dir():
        console.print(Panel(f"Workspace not found: {workspace}", title="Init failed"))
        raise typer.Exit(code=2)
    out_path = out or Path("config") / "projects" / f"{workspace.name}.yaml"
    if out_path.exists() and not force:
        console.print(Panel(f"Config already exists: {out_path} (use --force to overwrite)", title="Init failed"))
        raise typer.Exit(code=1)
    defaults_path = Path("config/defaults.yaml")
    if not defaults_path.is_file():
        console.print(
            Panel(
                f"Run init from the agent-team folder so {defaults_path} can be found.",
                title="Init failed",
            )
        )
        raise typer.Exit(code=2)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        starter_config(workspace, out_path=out_path, defaults_path=defaults_path),
        encoding="utf-8",
    )
    console.print(Panel.fit(
        f"Workspace: {workspace}\n"
        f"Config: {out_path}\n"
        f"Next: agent-team doctor --config {out_path}\n"
        f"      agent-team plan --config {out_path} --task \"...\"",
        title="Init result",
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
        help="Allow QA to append and verify regression tests in existing test files.",
    ),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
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
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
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


@app.command()
def explore(
    url: str = typer.Option(..., "--url", "-u", help="Start URL to explore."),
    max_pages: int = typer.Option(12, "--max-pages", help="Maximum pages to visit."),
    max_depth: int = typer.Option(2, "--max-depth", help="Maximum link depth from the start URL."),
    settle_ms: int = typer.Option(1000, "--settle-ms", help="Wait after load before measuring."),
    out: Path = typer.Option(Path("explore-out"), "--out", help="Folder for the JSON, Markdown and screenshots."),
    screenshots: bool = typer.Option(False, "--screenshots", help="Save one screenshot per page."),
    click: bool = typer.Option(
        False,
        "--click",
        help="Also press tabs, summary/details, aria-expanded controls and safe buttons once each.",
    ),
    clicks_per_page: int = typer.Option(3, "--clicks-per-page", help="Max safe controls to press per page."),
    viewport: str = typer.Option("1280x720", "--viewport", help="Viewport size as WIDTHxHEIGHT."),
    viewports: Optional[str] = typer.Option(
        None,
        "--viewports",
        help="Comma-separated viewport sizes, e.g. 1280x720,390x844. Overrides --viewport.",
    ),
    content_selector: Optional[str] = typer.Option(
        None,
        "--content-selector",
        help="CSS selector for the main content box; warn if it is missing, too small or off-screen.",
    ),
    no_model: bool = typer.Option(False, "--no-model", help="Skip model recommendations."),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Explore a running web app in headless Chromium and suggest improvements."""
    settings = load_config(config)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = out / stamp
    shots = out_dir / "screens" if screenshots else None
    try:
        sizes = [parse_viewport(part.strip()) for part in viewports.split(",") if part.strip()] if viewports else []
        if not sizes:
            sizes = [parse_viewport(viewport)]
        sizes = list(dict.fromkeys(sizes))
    except ValueError as exc:
        console.print(Panel(str(exc), title="Explore failed"))
        raise typer.Exit(code=2)
    try:
        per_viewport = [
            explore_site(
                url,
                max_pages=max_pages,
                max_depth=max_depth,
                settle_ms=settle_ms,
                screenshot_dir=shots,
                click_controls=click,
                clicks_per_page=clicks_per_page,
                viewport=(width, height),
                content_selector=content_selector,
                screenshot_prefix=f"page-{width}x{height}" if len(sizes) > 1 else "page",
            )
            for width, height in sizes
        ]
        report = merge_reports(per_viewport)
    except RuntimeError as exc:
        console.print(Panel(str(exc), title="Explore failed"))
        raise typer.Exit(code=2)

    if no_model:
        recommendations = "Model recommendations skipped (--no-model)."
    else:
        try:
            recommendations = recommend_explore(settings, report)
        except Exception as exc:  # noqa: BLE001
            recommendations = f"Model recommendations failed: {exc}"

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "report.json"
    md_path = out_dir / "report.md"
    json_path.write_text(
        json.dumps(report_to_dict(report, recommendations), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(report_to_markdown(report, recommendations), encoding="utf-8")

    errors = sum(1 for finding in report.findings if finding.severity == "error")
    warns = sum(1 for finding in report.findings if finding.severity == "warn")
    console.print(Panel.fit(
        f"Start URL: {report.start_url}\n"
        f"Viewports: {', '.join(f'{w}x{h}' for w, h in sizes)}\n"
        f"Pages visited: {len(report.pages)}\n"
        f"Findings: {len(report.findings)} ({errors} error, {warns} warn)\n"
        f"Files: {json_path} , {md_path}\n"
        f"Screenshots: {shots if shots else 'off'}",
        title="Explore result",
    ))
    if report.findings:
        lines = [
            f"[{f.severity}] {f.kind} {f.url}: {f.message}" for f in report.findings[:25]
        ]
        if len(report.findings) > 25:
            lines.append(f"... and {len(report.findings) - 25} more in {md_path}")
        console.print(Panel("\n".join(lines), title="Findings"))
    console.print(Panel(recommendations, title="Recommendations"))
    if errors:
        raise typer.Exit(code=1)


@app.command()
def qa(
    url: str = typer.Option(..., "--url", "-u", help="Start URL of the running app."),
    settle_ms: int = typer.Option(2000, "--settle-ms", help="Wait after load before acting."),
    out: Path = typer.Option(Path("explore-out"), "--out", help="Folder for the JSON, Markdown and screenshots."),
    screenshots: bool = typer.Option(False, "--screenshots", help="Save one screenshot per scenario."),
    only: Optional[str] = typer.Option(
        None,
        "--only",
        help=f"Comma-separated scenario names to run. Choices: {', '.join(qa_scenario_names())}.",
    ),
    viewport: str = typer.Option("1280x720", "--viewport", help="Viewport size as WIDTHxHEIGHT."),
    headed: bool = typer.Option(
        True,
        "--headed/--headless",
        help="Show a real browser window (default), or run headless.",
    ),
    browser_channel: str = typer.Option(
        "",
        "--browser-channel",
        help="Installed browser channel, e.g. msedge or chrome. Empty uses bundled Chromium.",
    ),
    box_ssh: Optional[str] = typer.Option(
        None,
        "--box-ssh",
        help="SSH host of the app box, e.g. my-server. Lets QA check and clean recording files on the box.",
    ),
    no_model: bool = typer.Option(False, "--no-model", help="Skip model recommendations."),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Take real actions in the app's own profile, verify each result, and restore the state."""
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = out / stamp
    shots = out_dir / "screens" if screenshots else None
    try:
        width, height = parse_viewport(viewport)
        names = [part.strip() for part in only.split(",") if part.strip()] if only else None
        report = run_qa(
            url,
            screenshot_dir=shots,
            settle_ms=settle_ms,
            viewport=(width, height),
            scenario_names=names,
            headless=not headed,
            browser_channel=browser_channel or None,
            box_ssh=box_ssh,
        )
    except (ValueError, RuntimeError) as exc:
        console.print(Panel(str(exc), title="QA failed"))
        raise typer.Exit(code=2)
    recommendations: Optional[str] = None
    if not no_model:
        try:
            recommendations = recommend_qa(load_config(config), report)
        except Exception as exc:  # noqa: BLE001
            recommendations = f"Model recommendations failed: {exc}"
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "qa-report.json"
    md_path = out_dir / "qa-report.md"
    json_path.write_text(
        json.dumps(qa_report_to_dict(report, recommendations), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(qa_report_to_markdown(report, recommendations), encoding="utf-8")
    passed = sum(1 for scenario in report.scenarios if scenario.ok)
    failed = len(report.scenarios) - passed
    lines: list[str] = []
    for scenario in report.scenarios:
        lines.append(f"[{'PASS' if scenario.ok else 'FAIL'}] {scenario.name}")
        for check in scenario.checks:
            if not check.ok:
                detail = f" — {check.detail}" if check.detail else ""
                lines.append(f"    failed: {check.name}{detail}")
        if scenario.error:
            lines.append(f"    error: {scenario.error}")
    console.print(Panel.fit(
        f"Start URL: {report.start_url}\n"
        f"QA profile: {report.profile_name} (id {report.profile_id})\n"
        f"Browser: {report.browser or 'unknown'}\n"
        f"Scenarios: {passed} passed, {failed} failed\n"
        f"Files: {json_path} , {md_path}\n"
        f"Screenshots: {shots if shots else 'off'}",
        title="QA result",
    ))
    if lines:
        console.print(Panel("\n".join(lines[:90]), title="Scenarios"))
    console.print(Panel("\n".join(qa_advice_items(report)[:20]), title="Advice"))
    if recommendations:
        console.print(Panel(recommendations, title="Recommendations"))
    if failed:
        raise typer.Exit(code=1)


@app.command("play-drive")
def play_drive_cmd(
    url: str = typer.Option(
        "http://localhost:8780/drive",
        "--url",
        "-u",
        help="Drive game page URL (the /drive route).",
    ),
    city: str = typer.Option("Phoenix", "--city", help="Landing city chip to press."),
    mode: str = typer.Option("drive", "--mode", help="Game mode: drive or fly."),
    seconds: float = typer.Option(45.0, "--seconds", help="Seconds of scripted play."),
    start_timeout: int = typer.Option(
        60, "--start-timeout", help="Seconds to wait for the landing and the HUD."
    ),
    out: Path = typer.Option(Path("explore-out"), "--out", help="Folder for reports and screenshots."),
    screenshots: bool = typer.Option(False, "--screenshots", help="Save start, middle and end screenshots."),
    no_model: bool = typer.Option(False, "--no-model", help="Skip model recommendations."),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Play the Street drive game with real keys, measure it, and suggest improvements."""
    settings = load_config(config)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = out / stamp
    shots = out_dir / "screens" if screenshots else None
    try:
        report = play_drive(
            url,
            city=city,
            mode=mode,
            seconds=seconds,
            start_timeout_ms=start_timeout * 1000,
            screenshot_dir=shots,
        )
    except RuntimeError as exc:
        console.print(Panel(str(exc), title="Drive play failed"))
        raise typer.Exit(code=2)

    if no_model:
        recommendations = "Model recommendations skipped (--no-model)."
    else:
        try:
            recommendations = recommend_drive(settings, report)
        except Exception as exc:  # noqa: BLE001
            recommendations = f"Model recommendations failed: {exc}"

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "drive-report.json"
    md_path = out_dir / "drive-report.md"
    json_path.write_text(
        json.dumps(drive_report_to_dict(report, recommendations), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(drive_report_to_markdown(report, recommendations), encoding="utf-8")

    errors = sum(1 for finding in report.findings if finding.severity == "error")
    warns = sum(1 for finding in report.findings if finding.severity == "warn")
    console.print(Panel.fit(
        f"Game: {report.start_url} ({report.city}, solo {report.mode})\n"
        f"Started: {report.started} ({report.start_ms} ms)\n"
        f"Played: {report.played_seconds:.1f} s\n"
        f"Findings: {len(report.findings)} ({errors} error, {warns} warn)\n"
        f"Files: {json_path} , {md_path}\n"
        f"Screenshots: {shots if shots else 'off'}",
        title="Drive play result",
    ))
    if report.findings:
        console.print(
            Panel(
                "\n".join(
                    f"[{f.severity}] {f.kind}: {f.message}" for f in report.findings[:25]
                ),
                title="Findings",
            )
        )
    console.print(Panel(recommendations, title="Recommendations"))
    if errors:
        raise typer.Exit(code=1)


@app.command("play-drive-multi")
def play_drive_multi_cmd(
    url: str = typer.Option(
        "http://localhost:8780/drive",
        "--url",
        "-u",
        help="Drive game page URL (the /drive route).",
    ),
    city: str = typer.Option("Phoenix", "--city", help="Landing city chip to press."),
    players: int = typer.Option(2, "--players", help="Number of browser players to join the room."),
    modes: str = typer.Option(
        "",
        "--modes",
        help="Comma list of rides per player (drive,fly). Default alternates drive and fly.",
    ),
    seconds: float = typer.Option(45.0, "--seconds", help="Seconds of scripted play."),
    start_timeout: int = typer.Option(
        60, "--start-timeout", help="Seconds to wait for the landing, the HUD and the room."
    ),
    out: Path = typer.Option(Path("explore-out"), "--out", help="Folder for reports and screenshots."),
    screenshots: bool = typer.Option(False, "--screenshots", help="Save start, middle and end screenshots per player."),
    leave_check: bool = typer.Option(True, "--leave-check/--no-leave-check", help="Test one player leaving the room at the end."),
    no_model: bool = typer.Option(False, "--no-model", help="Skip model recommendations."),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Play the Street drive multiplayer room with several players and suggest improvements."""
    settings = load_config(config)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = out / stamp
    shots = out_dir / "screens" if screenshots else None
    try:
        chosen_modes = [part.strip() for part in modes.split(",") if part.strip()] or None
        report = play_drive_multiplayer(
            url,
            city=city,
            player_count=players,
            modes=chosen_modes,
            seconds=seconds,
            start_timeout_ms=start_timeout * 1000,
            screenshot_dir=shots,
            leave_check=leave_check,
        )
    except RuntimeError as exc:
        console.print(Panel(str(exc), title="Multiplayer play failed"))
        raise typer.Exit(code=2)

    if no_model:
        recommendations = "Model recommendations skipped (--no-model)."
    else:
        try:
            recommendations = recommend_drive_multiplayer(settings, report)
        except Exception as exc:  # noqa: BLE001
            recommendations = f"Model recommendations failed: {exc}"

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "drive-multiplayer-report.json"
    md_path = out_dir / "drive-multiplayer-report.md"
    json_path.write_text(
        json.dumps(multiplayer_report_to_dict(report, recommendations), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(multiplayer_report_to_markdown(report, recommendations), encoding="utf-8")

    errors = sum(1 for finding in report.findings if finding.severity == "error")
    warns = sum(1 for finding in report.findings if finding.severity == "warn")
    console.print(Panel.fit(
        f"Game: {report.start_url} ({report.city}, multiplayer room, {report.player_count} players)\n"
        f"Rides: {', '.join(f'{p.index + 1}={p.mode}' for p in report.players)}\n"
        f"Started: {report.started} ({report.start_ms} ms)\n"
        f"Played: {report.played_seconds:.1f} s\n"
        f"Joined: {report.metrics.get('players_joined', 0)}/{report.player_count}\n"
        f"Findings: {len(report.findings)} ({errors} error, {warns} warn)\n"
        f"Files: {json_path} , {md_path}\n"
        f"Screenshots: {shots if shots else 'off'}",
        title="Drive multiplayer play result",
    ))
    if report.findings:
        console.print(
            Panel(
                "\n".join(
                    f"[{f.severity}] {f.kind}: {f.message}" for f in report.findings[:25]
                ),
                title="Findings",
            )
        )
    console.print(Panel(recommendations, title="Recommendations"))
    if errors:
        raise typer.Exit(code=1)


@app.command("play-drive-model")
def play_drive_model_cmd(
    room: str = typer.Option(DEFAULT_ROOM_URL, "--room", help="Room websocket URL."),
    players: int = typer.Option(2, "--players", help="Number of players to join the room."),
    modes: str = typer.Option(
        "",
        "--modes",
        help="Comma list of rides per player (drive,fly). Default alternates drive and fly.",
    ),
    controllers: str = typer.Option(
        "",
        "--controllers",
        help="Comma list per player: model or script. Default all model.",
    ),
    names: str = typer.Option("", "--names", help="Comma list of player names."),
    seconds: float = typer.Option(30.0, "--seconds", help="Seconds of live play."),
    model: str = typer.Option(
        "", "--model", help="Ollama model for model players. Default explorer role model."
    ),
    ollama_url: str = typer.Option(
        "", "--ollama-url", help="Ollama base URL. Default from config."
    ),
    max_hold_ms: int = typer.Option(
        3000, "--max-hold-ms", help="Longest key hold the model may ask for."
    ),
    out: Path = typer.Option(Path("explore-out"), "--out", help="Folder for reports."),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Play the Street drive room with model players over the websocket, no browser."""
    settings = load_config(config)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = out / stamp
    try:
        specs = specs_from_options(
            players,
            modes=[part.strip() for part in modes.split(",") if part.strip()] or None,
            controllers=[part.strip() for part in controllers.split(",") if part.strip()] or None,
            names=[part.strip() for part in names.split(",")] if names else None,
        )
        report = play_model_from_config(
            settings,
            room,
            specs,
            seconds=seconds,
            model=model or None,
            ollama_url=ollama_url or None,
            max_hold_ms=max_hold_ms,
        )
    except RuntimeError as exc:
        console.print(Panel(str(exc), title="Model play failed"))
        raise typer.Exit(code=2)

    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "drive-model-report.json"
    md_path = out_dir / "drive-model-report.md"
    json_path.write_text(
        json.dumps(model_report_to_dict(report), indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    md_path.write_text(model_report_to_markdown(report), encoding="utf-8")

    errors = sum(1 for finding in report.findings if finding.severity == "error")
    warns = sum(1 for finding in report.findings if finding.severity == "warn")
    scores_text = (
        ", ".join(f"{name} {score}" for name, score in report.scores.items()) or "none"
    )
    console.print(Panel.fit(
        f"Room: {report.room_url}\n"
        f"Model: {report.model}\n"
        f"Players: {report.metrics.get('players_joined', 0)}/{report.metrics.get('players', 0)} joined\n"
        f"Played: {report.played_seconds:.1f} s\n"
        f"Scores: {scores_text}\n"
        f"Hits: {len(report.hits)} ({len(report.cross_mode_hits)} cross-ride)\n"
        f"Findings: {len(report.findings)} ({errors} error, {warns} warn)\n"
        f"Files: {json_path} , {md_path}",
        title="Drive model play result",
    ))
    if report.hits:
        console.print(Panel("\n".join(report.hits[:30]), title="Hits"))
    if report.findings:
        console.print(
            Panel(
                "\n".join(
                    f"[{f.severity}] {f.kind}: {f.message}" for f in report.findings[:25]
                ),
                title="Findings",
            )
        )
    if errors:
        raise typer.Exit(code=1)


@app.command("drive-compare")
def drive_compare_cmd(
    old: Path = typer.Option(..., "--old", help="Earlier drive-report.json."),
    new: Path = typer.Option(..., "--new", help="Newer drive-report.json."),
    out: Optional[Path] = typer.Option(None, "--out", help="Optional path for the diff JSON."),
) -> None:
    """Show what changed between two drive play reports."""
    try:
        old_data = json.loads(old.read_text(encoding="utf-8"))
        new_data = json.loads(new.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        console.print(Panel(str(exc), title="Compare failed"))
        raise typer.Exit(code=2)
    diff = compare_drive_reports(old_data, new_data)
    if out:
        out.write_text(json.dumps(diff, indent=2, ensure_ascii=False), encoding="utf-8")
    lines: list[str] = []
    if diff["metrics"]:
        lines.append("Metric changes:")
        for item in diff["metrics"]:
            lines.append(
                f"  {item['metric']}: {item['old']} -> {item['new']} ({item['delta']:+})"
            )
    else:
        lines.append("Metric changes: none")
    if diff["new_findings"]:
        lines.append(f"New findings: {len(diff['new_findings'])}")
        for item in diff["new_findings"]:
            lines.append(f"  + [{item.get('severity')}] {item.get('kind')}: {item.get('message')}")
    else:
        lines.append("New findings: none")
    if diff["fixed_findings"]:
        lines.append(f"Fixed since old run: {len(diff['fixed_findings'])}")
        for item in diff["fixed_findings"]:
            lines.append(f"  - [{item.get('severity')}] {item.get('kind')}: {item.get('message')}")
    console.print(Panel("\n".join(lines), title="Drive diff"))
    if out:
        console.print(f"Diff written to {out}")
    if diff["new_error_count"]:
        raise typer.Exit(code=1)


@app.command("explore-compare")
def explore_compare(
    old: Path = typer.Option(..., "--old", help="Earlier report.json from explore."),
    new: Path = typer.Option(..., "--new", help="Newer report.json from explore."),
    out: Optional[Path] = typer.Option(None, "--out", help="Optional path for the diff JSON."),
) -> None:
    """Show only what changed between two explore reports."""
    try:
        old_data = json.loads(old.read_text(encoding="utf-8"))
        new_data = json.loads(new.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        console.print(Panel(str(exc), title="Compare failed"))
        raise typer.Exit(code=2)
    diff = compare_reports(old_data, new_data)
    if out:
        out.write_text(json.dumps(diff, indent=2, ensure_ascii=False), encoding="utf-8")

    lines: list[str] = []
    if diff["new_findings"]:
        lines.append(f"New findings: {len(diff['new_findings'])}")
        for item in diff["new_findings"]:
            lines.append(
                f"  + [{item.get('severity')}] {item.get('kind')} {item.get('url')}: {item.get('message')}"
            )
    else:
        lines.append("New findings: none")
    if diff["fixed_findings"]:
        lines.append(f"Fixed since old run: {len(diff['fixed_findings'])}")
        for item in diff["fixed_findings"]:
            lines.append(
                f"  - [{item.get('severity')}] {item.get('kind')} {item.get('url')}: {item.get('message')}"
            )
    if diff["new_pages"]:
        lines.append("New pages: " + ", ".join(diff["new_pages"]))
    if diff["gone_pages"]:
        lines.append("Gone pages: " + ", ".join(diff["gone_pages"]))
    console.print(Panel("\n".join(lines), title="Explore diff"))
    if out:
        console.print(f"Diff written to {out}")
    if diff["new_error_count"]:
        raise typer.Exit(code=1)


@app.command("test-agent")
def test_agent(
    report: list[Path] = typer.Option(
        [], "--report", help="Run report or log to review. Repeatable."
    ),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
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
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Read regression reports and ask the local model for a cause and next step."""
    settings = load_config(config)
    workspace = workspace_path or Path(settings.workflow.workspace_path)
    answer, reports = triage_regressions(settings, workspace, extra_reports=report)
    if not reports:
        console.print(Panel.fit(answer, title="Triage: nothing to read"))
        return
    names = ", ".join(str(r) for r in reports)
    console.print(Panel(answer, title=f"Triage: {len(reports)} report(s): {names}"))


@app.command()
def issues(
    repo: str = typer.Option(
        "", "--repo", help="GitHub repo as owner/name. Default: the workspace's origin remote."
    ),
    workspace_path: Optional[Path] = typer.Option(
        None, "--workspace-path", help="Workspace whose origin remote names the repo."
    ),
    limit: int = typer.Option(20, "--limit", help="Most issues to read."),
    no_model: bool = typer.Option(False, "--no-model", help="Skip model triage."),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """List open GitHub issues for the workspace repo and triage them. Read-only."""
    settings = load_config(config)
    workspace = workspace_path or Path(settings.workflow.workspace_path)
    name = repo.strip() or repo_from_remote(remote_url(workspace) or "") or ""
    if not name:
        console.print(
            Panel(
                f"Could not find a GitHub repo: pass --repo owner/name or add an origin remote in {workspace}.",
                title="Issues failed",
            )
        )
        raise typer.Exit(code=2)
    try:
        rows = prioritise_issues(fetch_issues(name, limit=limit, token=github_token()))
    except RuntimeError as exc:
        console.print(Panel(str(exc), title="Issues failed"))
        raise typer.Exit(code=2)
    if not rows:
        console.print(Panel.fit(f"No open issues in {name}.", title="GitHub issues"))
        return
    lines = []
    for issue in rows:
        tag = "[bug] " if is_bug_issue(issue) else ""
        labels = f" — {', '.join(issue.labels)}" if issue.labels else ""
        url = f" {issue.url}" if issue.url else ""
        lines.append(f"#{issue.number} {tag}{issue.title}{labels}{url}")
    console.print(Panel("\n".join(lines), title=f"{name}: {len(rows)} open issue(s), bugs first"))
    if no_model:
        triage = "Model triage skipped (--no-model)."
    else:
        try:
            triage, _ = triage_issues(settings, rows)
        except Exception as exc:  # noqa: BLE001
            triage = f"Model triage failed: {exc}"
    console.print(Panel(triage, title="Triage"))


@app.command("fix-issue")
def fix_issue(
    number: int = typer.Option(..., "--number", "-n", help="GitHub issue number to fix."),
    repo: str = typer.Option(
        "", "--repo", help="GitHub repo as owner/name. Default: the workspace's origin remote."
    ),
    workspace_path: Optional[Path] = typer.Option(
        None, "--workspace-path", help="Workspace to patch. Defaults to the config value."
    ),
    branch: Optional[str] = typer.Option(
        None, "--branch", help="Branch name for the patch. Defaults to agent/issue-<number>."
    ),
    push: bool = typer.Option(
        False, "--push", help="Push the branch to origin after all checks pass."
    ),
    pr: bool = typer.Option(
        False, "--pr", help="Push the branch and open a pull request that closes the issue (needs gh)."
    ),
    allow_test_edits: bool = typer.Option(
        False,
        "--allow-test-edits",
        help="Allow QA to append and verify regression tests in existing test files.",
    ),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Fix one GitHub issue with the agent loop: branch, patch, review, tests."""
    settings = load_config(config)
    workspace = workspace_path or Path(settings.workflow.workspace_path)
    name = repo.strip() or repo_from_remote(remote_url(workspace) or "") or ""
    if not name:
        console.print(
            Panel(
                f"Could not find a GitHub repo: pass --repo owner/name or add an origin remote in {workspace}.",
                title="Fix issue failed",
            )
        )
        raise typer.Exit(code=2)
    try:
        issue = fetch_issue(name, number, token=github_token())
    except RuntimeError as exc:
        console.print(Panel(str(exc), title="Fix issue failed"))
        raise typer.Exit(code=2)
    team = AgentTeam(config=settings, workspace_path=workspace)
    result = team.run(
        issue_task(issue),
        branch=branch or f"agent/issue-{issue.number}",
        push=push,
        open_pr=pr,
        allow_test_edits=True if allow_test_edits else None,
        issue_number=issue.number,
    )
    console.print(
        Panel.fit(result.report, title=f"Issue #{issue.number} ({name}): {result.status}")
    )
    if result.last_test_output and result.status != "passed":
        console.print(Panel(result.last_test_output, title="Last output", expand=False))
    if result.status != "passed":
        raise typer.Exit(code=1)


@app.command()
def ops(
    ssh_host: str = typer.Option(
        "", "--ssh-host", help="Host for the systemd unit checks. Default from config."
    ),
    config: Path = typer.Option(
        Path("config/defaults.yaml"),
        "--config",
        envvar="AGENT_TEAM_CONFIG",
        help="Path to config file. Default: AGENT_TEAM_CONFIG or config/defaults.yaml.",
    ),
) -> None:
    """Check the live services: HTTP endpoints and systemd units on the SSH host."""
    settings = load_config(config)
    checks = run_ops(settings, ssh_host=ssh_host if ssh_host else None)
    passed = sum(1 for check in checks if check.ok)
    console.print(Panel(ops_report(checks), title=f"Ops: {passed}/{len(checks)} ok"))
    if not ops_ok(checks):
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
