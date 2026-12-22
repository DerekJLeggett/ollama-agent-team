from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Sequence

SKIP_DIRS = {
    "node_modules",
    ".git",
    "dist",
    "target",
    "coverage",
    ".angular",
    "build",
    ".venv",
    "__pycache__",
    "out",
    "test-results",
    "playwright-report",
    "parity-out",
    "lineup-out",
    "explore-out",
}

TEXT_SUFFIXES = {
    ".ts",
    ".tsx",
    ".js",
    ".mjs",
    ".cjs",
    ".json",
    ".css",
    ".scss",
    ".html",
    ".rs",
    ".py",
    ".sh",
    ".md",
    ".yaml",
    ".yml",
    ".toml",
    ".txt",
    ".cfg",
}

STOP_WORDS = {
    "the",
    "and",
    "for",
    "with",
    "that",
    "this",
    "from",
    "into",
    "when",
    "then",
    "should",
    "where",
    "what",
    "will",
    "have",
    "does",
    "not",
    "but",
    "are",
    "was",
    "were",
    "test",
    "tests",
    "fix",
    "change",
    "make",
    "add",
    "update",
    "file",
    "files",
    "code",
    "app",
}

TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,}")

# Large single-file components are common (drive.component.ts is ~400 KB).
# The per-file output budget still trims what the model sees.
MAX_FILE_BYTES = 600_000
MAX_SCANNED_FILES = 3000


@dataclass(slots=True)
class CodeContext:
    text: str
    files: list[Path]


def task_terms(task: str) -> list[str]:
    terms: list[str] = []
    for raw in TOKEN_RE.findall(task):
        token = raw.strip(".-_").lower()
        if len(token) < 3 or token in STOP_WORDS:
            continue
        if token not in terms:
            terms.append(token)
    return terms


def _iter_files(workspace: Path, target_paths: Sequence[str]) -> list[Path]:
    files: list[Path] = []
    seen: set[Path] = set()
    for rel in target_paths or ["."]:
        root = (workspace / rel).resolve()
        if not root.is_relative_to(workspace):
            continue
        if root.is_file():
            candidates = [root]
        elif root.is_dir():
            candidates = sorted(root.rglob("*"))
        else:
            continue
        for path in candidates:
            if not path.is_file() or path in seen:
                continue
            if not path.is_relative_to(workspace):
                continue
            parts = path.relative_to(workspace).parts
            if any(part in SKIP_DIRS for part in parts[:-1]):
                continue
            if path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            try:
                if path.stat().st_size > MAX_FILE_BYTES:
                    continue
            except OSError:
                continue
            seen.add(path)
            files.append(path)
            if len(files) >= MAX_SCANNED_FILES:
                return files
    return files


def gather_context(
    workspace: Path | str,
    task: str,
    *,
    target_paths: Sequence[str] = (),
    extra_files: Sequence[Path | str] = (),
    max_files: int = 5,
    max_chars: int = 12000,
    focus: dict[str, list[str]] | None = None,
) -> CodeContext:
    """Pick the files most related to the task and include their text."""
    root = Path(workspace).resolve()
    chosen: list[Path] = []
    seen: set[Path] = set()

    for item in extra_files:
        candidate = Path(item)
        if not candidate.is_absolute():
            candidate = root / candidate
        candidate = candidate.resolve()
        if not candidate.is_file() or not candidate.is_relative_to(root) or candidate in seen:
            continue
        seen.add(candidate)
        chosen.append(candidate)
        if len(chosen) >= max_files:
            break

    terms = task_terms(task)
    if not terms and len(chosen) < max_files:
        return CodeContext(
            text=(
                "No matching files found in the workspace. "
                "The task has no searchable words because all words are short or common words. "
                "Add a file name or a specific term to the task, or pass the file with --file."
            ),
            files=[],
        )
    if terms and len(chosen) < max_files:
        scored: list[tuple[int, Path, str]] = []
        for path in _iter_files(root, target_paths):
            if path in seen:
                continue
            try:
                content = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            lowered = content.lower()
            rel = path.relative_to(root).as_posix().lower()
            score = 0
            for term in terms:
                score += lowered.count(term)
                if term in rel:
                    score += 20
            if score > 0:
                scored.append((score, path, content))
        scored.sort(key=lambda item: (-item[0], str(item[1])))
        for _, path, content in scored:
            if len(chosen) >= max_files:
                break
            seen.add(path)
            chosen.append(path)
        # Keep chosen content lookup simple: re-read below in display order.
        _ = scored

    if not chosen:
        return CodeContext(
            text=(
                f"No matching files found in the workspace for: {', '.join(terms)}. "
                "Add a file name or a specific term to the task, or pass the file with --file."
            ),
            files=[],
        )

    entries: list[tuple[Path, str, str]] = []
    for path in chosen:
        rel = path.relative_to(root).as_posix()
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        anchors = (focus or {}).get(rel, [])
        if anchors:
            lines = content.splitlines()
            selected: set[int] = set()
            for anchor in anchors:
                hit = next((i for i, line in enumerate(lines) if anchor in line), None)
                if hit is not None:
                    selected.update(range(max(0, hit - 2), min(len(lines), hit + 12)))
            if selected:
                content = "\n".join(
                    ("... \n" if i and i - 1 not in selected else "") + lines[i]
                    for i in sorted(selected)
                )
        entries.append((path, f"--- {rel} ---\n", content))
    if not entries:
        return CodeContext(text="No matching files found in the workspace.", files=[])

    # Split the budget across files so one large file cannot hide the rest.
    share = max(1, max_chars // len(entries))
    taken: list[int] = []
    used = 0
    for _, header, content in entries:
        room = max(0, share - len(header))
        take = min(len(content), room)
        taken.append(take)
        used += len(header) + take + 2

    leftover = max_chars - used
    if leftover > 0:
        for index, (_, header, content) in enumerate(entries):
            if leftover <= 0:
                break
            if taken[index] < len(content):
                extra = min(leftover, len(content) - taken[index])
                taken[index] += extra
                leftover -= extra

    blocks: list[str] = []
    included: list[Path] = []
    for (path, header, content), take in zip(entries, taken):
        if take < len(content):
            body = content[:take].rstrip() + "\n... (truncated)"
        else:
            body = content
        blocks.append(header + body)
        included.append(path)

    return CodeContext(text="\n\n".join(blocks), files=included)
