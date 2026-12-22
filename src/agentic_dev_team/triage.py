from __future__ import annotations

from pathlib import Path
from typing import Sequence

from .config import AppConfig
from .llm import ModelRouter

# Reports that the nightly sweeps write inside theDorey (see
# scripts/regression-issues.mjs).
FIXED_REPORTS = ("parity-out/regressions.md", "lineup-out/regressions.md")
EXPLORE_DIR = "frontend/explore-out"
MAX_REPORT_CHARS = 12000


def find_reports(workspace: Path, extra: Sequence[Path | str] = ()) -> list[Path]:
    reports: list[Path] = []
    for rel in FIXED_REPORTS:
        candidate = workspace / rel
        if candidate.is_file():
            reports.append(candidate)

    explore = workspace / EXPLORE_DIR
    if explore.is_dir():
        for child in sorted(explore.iterdir()):
            if child.is_dir() and child.name != "model-runs":
                candidate = child / "regressions.md"
                if candidate.is_file():
                    reports.append(candidate)

    for item in extra:
        candidate = Path(item)
        if not candidate.is_absolute():
            # A relative path is taken from the folder the command runs in first,
            # then from the workspace.
            from_cwd = candidate.resolve()
            if from_cwd.is_file():
                candidate = from_cwd
            else:
                candidate = (workspace / candidate).resolve()
        else:
            candidate = candidate.resolve()
        if candidate.is_file() and candidate not in reports:
            reports.append(candidate)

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
    reports = find_reports(root, extra_reports)
    if not reports:
        return (
            f"No regression reports found under {root}. "
            "Run the nightly parity, lineup or explore sweep first.",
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
        "Task: Read the regression reports below from theDorey test sweeps.\n"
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
