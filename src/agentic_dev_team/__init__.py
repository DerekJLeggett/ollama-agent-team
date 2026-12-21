"""Ollama-based local agentic development team starter."""

from .config import AppConfig, load_config
from .context import CodeContext, gather_context
from .diagnostics import fetch_ollama_models, missing_models, workspace_git_state
from .retro import review_runs
from .patches import PatchEdit, PatchError, apply_edits, parse_edits
from .triage import triage_regressions
from .workflow import AgentTeam, LoopResult

__all__ = [
    "AppConfig",
    "AgentTeam",
    "CodeContext",
    "LoopResult",
    "PatchEdit",
    "PatchError",
    "apply_edits",
    "fetch_ollama_models",
    "gather_context",
    "load_config",
    "missing_models",
    "parse_edits",
    "review_runs",
    "triage_regressions",
    "workspace_git_state",
]
