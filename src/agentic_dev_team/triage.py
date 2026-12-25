from __future__ import annotations

from pathlib import Path
from typing import Sequence

from .config import AppConfig
from .llm import ModelRouter

# Folders that never hold regression reports.
SKIP_REPORT_DIRS = {
    "node_modules",
    ".git",
    ".venv",
    "venv",
    "build",
    "dist",
    "target",
    "model-runs",
}
# When the config has no `triage.report_paths`, read every regressions.md.
DEFAULT_REPORT_PATTERNS = ("**/regressions.md",)
MAX_REPORT_CHARS = 12000


def find_reports(
    workspace: Path,
    extra: Sequence[Path | str] = (),
    patterns: Sequence[str] | None = None,
) -> list[Path]:
    root = workspace
    reports: list[Path] = []
    seen: set[Path] = set()

    def add(candidate: Path) -> None:
        if candidate.is_file() and candidate not in seen:
            seen.add(candidate)
            reports.append(candidate)

    for pattern in patterns or DEFAULT_REPORT_PATTERNS:
        try:
            matches = sorted(root.glob(pattern))
        except (ValueError, NotImplementedError):
            matches = []
        for candidate in matches:
            parts = candidate.relative_to(root).parts[:-1]
            if any(part in SKIP_REPORT_DIRS for part in parts):
                continue
            add(candidate)

    for item in extra:
        candidate = Path(item)
        if not candidate.is_absolute():
            # A relative path is taken from the folder the command runs in first,
            # then from the workspace.
            from_cwd = candidate.resolve()
            if from_cwd.is_file():
                candidate = from_cwd
            else:
                candidate = (root / candidate).resolve()
        else:
            candidate = candidate.resolve()
        add(candidate)

    return reports


def triage_regressions(
    config: AppConfig,
    workspace: Path | str,
    *,
    extra_reports: Sequence[Path | str] = (),
    router: ModelRouter | None = None,
) -> tuple[str, list[Path]]:
    """Ask the triage model for a cause and next step for each regression report."""
    root = Path(workspace).resolve()
    patterns = config.triage.report_paths or None
    reports = find_reports(root, extra_reports, patterns=patterns)
    if not reports:
        return (
            f"No regression reports found under {root}. "
            "Run a test sweep or pass a report with --report.",
            [],
        )

    chunks: list[str] = []
    for report in reports:
        rel = report.relative_to(root) if report.is_relative_to(root) else report
        text = report.read_text(encoding="utf-8", errors="replace")
        chunks.append(f"--- {rel} ---\n{text}")
    body = "\n\n".join(chunks)
    if len(body) > MAX_REPORT_CHARS:
        body = body[:MAX_REPORT_CHARS].rstrip() + "\n... (truncated)"

    prompt = (
        "Role: triage\n"
        "Task: Read the regression reports below from the workspace's test sweeps.\n"
        "For each new failure, name the likely cause, the files to inspect, "
        "and a small first fix.\n"
        "Do not ask for deploy access. Do not edit files.\n"
        "Return plain text with one short section per failure.\n\n"
        f"Reports:\n{body}\n"
    )

    model_router = router or ModelRouter(config)
    answer = model_router.invoke(
        role="triage",
        prompt=prompt,
        retries=1,
        request_timeout=180,
    )
    return answer, reports
