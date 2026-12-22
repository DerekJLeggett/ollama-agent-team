from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Callable, Sequence


class PatchError(Exception):
    """The model's edits are malformed or unsafe to apply."""


TEST_DIR_NAMES = {"tests", "test", "__tests__", "e2e", "spec", "specs"}


def is_test_path(rel_path: str) -> bool:
    parts = Path(rel_path.replace("\\", "/")).parts
    if not parts:
        return False
    name = parts[-1].lower()
    if any(part.lower() in TEST_DIR_NAMES for part in parts[:-1]):
        return True
    if name.startswith("test_") or name.endswith("_test.py"):
        return True
    return ".spec." in name or ".test." in name


@dataclass(slots=True)
class PatchEdit:
    path: str
    find: str
    replace: str


def _extract_json(text: str) -> object:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        stripped = "\n".join(lines).strip()
    try:
        return json.loads(stripped)
    except json.JSONDecodeError:
        start = stripped.find("{")
        end = stripped.rfind("}")
        if start >= 0 and end > start:
            try:
                return json.loads(stripped[start : end + 1])
            except json.JSONDecodeError:
                pass
    excerpt = " ".join(text.split())[:160]
    raise PatchError(f"Model did not return valid JSON: {excerpt}")


def parse_edits(text: str, max_files: int) -> tuple[str, list[PatchEdit]]:
    payload = _extract_json(text)
    if not isinstance(payload, dict):
        raise PatchError("Model JSON must be an object with an 'edits' list")
    raw_edits = payload.get("edits")
    summary = payload.get("summary", "")
    summary = summary.strip() if isinstance(summary, str) else ""
    if not isinstance(raw_edits, list) or not raw_edits:
        raise PatchError("Model returned no edits")

    edits: list[PatchEdit] = []
    files: set[str] = set()
    for index, item in enumerate(raw_edits):
        if not isinstance(item, dict):
            raise PatchError(f"Edit {index} is not an object")
        path = item.get("path")
        find = item.get("find")
        replace = item.get("replace")
        if not isinstance(path, str) or not path.strip():
            raise PatchError(f"Edit {index} has no path")
        if not isinstance(find, str) or not find:
            raise PatchError(f"Edit {index} has no 'find' text")
        if not isinstance(replace, str):
            raise PatchError(f"Edit {index} has no 'replace' text")
        files.add(path.strip())
        edits.append(PatchEdit(path=path.strip(), find=find, replace=replace))

    if len(files) > max_files:
        raise PatchError(f"Model edited {len(files)} files; the limit is {max_files}")
    return summary, edits


def _resolve_target(root: Path, rel_path: str, allowed_roots: Sequence[Path]) -> Path:
    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise PatchError(f"Edit path must be relative: {rel_path}")
    resolved = (root / candidate).resolve()
    if not resolved.is_relative_to(root):
        raise PatchError(f"Edit path leaves the workspace: {rel_path}")
    if allowed_roots and not any(
        resolved == allowed or resolved.is_relative_to(allowed) for allowed in allowed_roots
    ):
        raise PatchError(f"Edit path is outside target_paths: {rel_path}")
    if not resolved.is_file():
        raise PatchError(f"Edit path is not a file: {rel_path}")
    return resolved


def _adapt_newlines(text: str, raw: str) -> str:
    if "\r\n" in raw and "\r\n" not in text:
        return text.replace("\n", "\r\n")
    if "\r\n" not in raw and "\r\n" in text:
        return text.replace("\r\n", "\n")
    return text


def apply_edits(
    workspace: Path | str,
    edits: Sequence[PatchEdit],
    target_paths: Sequence[str] = (),
    allow_test_edits: bool = False,
    validate: Callable[[dict[Path, str]], None] | None = None,
) -> list[Path]:
    """Validate every edit, then write the changed files. Keep line endings."""
    root = Path(workspace).resolve()
    allowed = []
    for rel in target_paths:
        allowed.append((root / rel).resolve())
    if allowed and any(not a.is_relative_to(root) for a in allowed):
        raise PatchError("target_paths must stay inside the workspace")

    buffers: dict[Path, str] = {}
    originals: dict[Path, str] = {}
    for index, edit in enumerate(edits):
        if not allow_test_edits and is_test_path(edit.path):
            raise PatchError(
                f"Edit {index} touches a test file ({edit.path}); "
                "test edits are off (set allow_test_edits: true to allow them)"
            )
        resolved = _resolve_target(root, edit.path, allowed)
        if not allow_test_edits and is_test_path(resolved.relative_to(root).as_posix()):
            raise PatchError(f"Edit {index} resolves to a protected test file")
        if resolved not in buffers:
            raw = resolved.read_bytes().decode("utf-8")
            originals[resolved] = raw
            buffers[resolved] = raw
        current = buffers[resolved]
        find = _adapt_newlines(edit.find, current)
        replace = _adapt_newlines(edit.replace, current)
        count = current.count(find)
        if count != 1:
            raise PatchError(
                f"Edit {index} in {edit.path}: 'find' text matched {count} time(s), expected 1"
            )
        if not replace and find.strip() and resolved.suffix in {".ts", ".tsx", ".js", ".jsx"}:
            # Small models often omit the indentation or newline in a statement deletion.
            start = current.index(find)
            end = start + len(find.rstrip("\r\n"))
            left = current.rfind("\n", 0, start) + 1
            right = current.find("\n", end)
            right = len(current) if right < 0 else right + 1
            if ("\n" not in find.rstrip("\r\n") and start + len(find) <= right
                    and not current[left:start].strip() and not current[end:right].strip()):
                buffers[resolved] = current[:left] + current[right:]
                continue
        buffers[resolved] = current.replace(find, replace, 1)

    if validate:
        validate(buffers)
    for path, text in buffers.items():
        path.write_bytes(text.encode("utf-8"))
    return list(buffers)
