from __future__ import annotations

from pathlib import Path
from typing import Sequence

from .config import AppConfig
from .llm import ModelRouter

MAX_INPUT_CHARS = 10000


def _clip(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    head = max_chars // 2
    tail = max_chars - head
    omitted = len(text) - max_chars
    return f"{text[:head]}\n... ({omitted} chars omitted) ...\n{text[-tail:]}"


def review_runs(
    config: AppConfig,
    reports: Sequence[Path | str],
    *,
    router: ModelRouter | None = None,
) -> tuple[str, list[Path]]:
    """Ask the test agent for process improvements based on run logs."""
    files: list[Path] = []
    chunks: list[str] = []
    for item in reports:
        path = Path(item)
        if not path.is_file():
            continue
        files.append(path)
        text = path.read_text(encoding="utf-8", errors="replace")
        chunks.append(f"--- {path.name} ---\n{text}")
    if not files:
        return (
            "No run report files found. Pass one or more logs with --report <path>.",
            [],
        )

    share = max(1000, MAX_INPUT_CHARS // len(chunks))
    body = "\n\n".join(_clip(chunk, share) for chunk in chunks)

    workflow = config.workflow
    models = ", ".join(f"{role}={model}" for role, model in config.ollama.models.items())
    prompt = (
        "Role: test_agent\n"
        "You are the test agent for the ollama-agent-team workflow. The workflow runs\n"
        "planner -> patch -> review -> tests in a target repo and prints a run report.\n"
        "Read the run report(s) below and recommend concrete improvements to the workflow itself.\n\n"
        "Workflow facts:\n"
        f"- Models: {models}\n"
        f"- Loop: max_iterations={workflow.max_iterations}, max_files_per_patch={workflow.max_files_per_patch}, "
        f"patch_retries={workflow.patch_retries}, allow_test_edits={workflow.allow_test_edits}\n"
        "- Context: scans target_paths files up to 600 KB, picks up to 5 files by task-word score, "
        "and splits 12,000 characters across them; --file picks are added first.\n"
        "- Patch: implementer/fixer return JSON find/replace edits; each 'find' must match once; "
        "edits to test files are refused unless allowed; each patch is committed on an "
        "agent/<stamp> branch; a bad patch retries patch_retries times.\n"
        "- Checks: test_commands run after each patch; on pass deploy_commands and smoke_commands run. "
        "--push and --pr are opt-in.\n"
        "- Commands: run, plan (read-only), triage (nightly regression reports), test-agent (this), doctor.\n\n"
        "Rules:\n"
        "- Base every point on what the report shows. Do not invent facts.\n"
        "- Recommend workflow improvements, not the code fix for the task in the report.\n"
        "- Do not give advice that only fits this one task (for example 'always add encoding=utf-8').\n"
        "- Give at most 5 items, most important first.\n"
        "- For each item give: Problem (what the report shows), Recommendation, Where to change\n"
        "  (prompt, context selection, patch handling, test handling, model/config, or docs).\n"
        "- Suggestions about model settings or config are welcome; do not ask for secrets or\n"
        "  deploy access.\n\n"
        f"Reports:\n{body}\n"
    )

    model_router = router or ModelRouter(config)
    answer = model_router.invoke(
        role="test_agent",
        prompt=prompt,
        retries=1,
        request_timeout=180,
    )
    return answer, files
