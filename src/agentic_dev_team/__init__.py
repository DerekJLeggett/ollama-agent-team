"""Ollama-based local agentic development team starter."""

from .config import AppConfig, load_config
from .context import CodeContext, gather_context
from .diagnostics import fetch_ollama_models, missing_models, workspace_git_state
from .drive_agent import (
    DriveReport,
    DriveSample,
    DriveSegment,
    compare_drive_reports,
    play_drive,
    recommend_drive,
)
from .explore import (
    ClickReport,
    ExploreReport,
    Finding,
    PageReport,
    compare_reports,
    explore_site,
    findings_from_pages,
    merge_reports,
    parse_viewport,
    recommend_explore,
    report_to_dict,
    report_to_markdown,
)
from .retro import review_runs
from .patches import PatchEdit, PatchError, apply_edits, parse_edits
from .triage import triage_regressions
from .workflow import AgentTeam, LoopResult

__all__ = [
    "AppConfig",
    "AgentTeam",
    "ClickReport",
    "CodeContext",
    "DriveReport",
    "DriveSample",
    "DriveSegment",
    "ExploreReport",
    "Finding",
    "LoopResult",
    "PageReport",
    "PatchEdit",
    "PatchError",
    "apply_edits",
    "compare_drive_reports",
    "compare_reports",
    "explore_site",
    "fetch_ollama_models",
    "findings_from_pages",
    "merge_reports",
    "gather_context",
    "load_config",
    "missing_models",
    "parse_edits",
    "parse_viewport",
    "play_drive",
    "recommend_drive",
    "recommend_explore",
    "report_to_dict",
    "report_to_markdown",
    "review_runs",
    "triage_regressions",
    "workspace_git_state",
]
