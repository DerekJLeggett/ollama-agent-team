import json
from pathlib import Path

import pytest

from agentic_dev_team.patches import PatchError, apply_edits, is_test_path, parse_edits


def _payload(edits: list[dict[str, str]], summary: str = "change") -> str:
    return json.dumps({"summary": summary, "edits": edits})


def test_parse_edits_reads_json_inside_code_fence() -> None:
    text = "```json\n" + _payload([{"path": "app/a.py", "find": "old", "replace": "new"}]) + "\n```"

    summary, edits = parse_edits(text, max_files=2)

    assert summary == "change"
    assert len(edits) == 1
    assert edits[0].path == "app/a.py"
    assert edits[0].find == "old"
    assert edits[0].replace == "new"


def test_parse_edits_rejects_missing_edits() -> None:
    with pytest.raises(PatchError):
        parse_edits(json.dumps({"summary": "x", "edits": []}), max_files=2)
    with pytest.raises(PatchError):
        parse_edits("plain prose", max_files=2)


def test_parse_edits_enforces_file_limit() -> None:
    text = _payload(
        [
            {"path": "app/a.py", "find": "a", "replace": "b"},
            {"path": "app/b.py", "find": "a", "replace": "b"},
        ]
    )

    with pytest.raises(PatchError, match="limit"):
        parse_edits(text, max_files=1)


def test_apply_edits_writes_only_matching_text(tmp_path: Path) -> None:
    target = tmp_path / "app" / "a.py"
    target.parent.mkdir()
    target.write_text("value = 'old'\n", encoding="utf-8")
    _, edits = parse_edits(_payload([{"path": "app/a.py", "find": "'old'", "replace": "'new'"}]), 2)

    touched = apply_edits(tmp_path, edits, ["app"])

    assert touched == [target]
    assert target.read_text(encoding="utf-8") == "value = 'new'\n"


def test_apply_edits_keeps_crlf_line_endings(tmp_path: Path) -> None:
    target = tmp_path / "app" / "a.py"
    target.parent.mkdir()
    target.write_bytes(b"one\r\ntwo\r\n")
    _, edits = parse_edits(_payload([{"path": "app/a.py", "find": "one\ntwo", "replace": "one\nthree"}]), 2)

    apply_edits(tmp_path, edits, ["app"])

    assert target.read_bytes() == b"one\r\nthree\r\n"


def test_apply_edits_rejects_ambiguous_or_missing_find(tmp_path: Path) -> None:
    target = tmp_path / "app" / "a.py"
    target.parent.mkdir()
    target.write_text("dup dup\n", encoding="utf-8")

    _, ambiguous = parse_edits(_payload([{"path": "app/a.py", "find": "dup", "replace": "x"}]), 2)
    _, missing = parse_edits(_payload([{"path": "app/a.py", "find": "zzz", "replace": "x"}]), 2)

    with pytest.raises(PatchError, match="matched 2 time"):
        apply_edits(tmp_path, ambiguous, ["app"])
    with pytest.raises(PatchError, match="matched 0 time"):
        apply_edits(tmp_path, missing, ["app"])
    assert target.read_text(encoding="utf-8") == "dup dup\n"


def test_is_test_path_matches_common_test_layouts() -> None:
    assert is_test_path("frontend/src/app/x.spec.ts")
    assert is_test_path("frontend/src/app/x.test.ts")
    assert is_test_path("scripts/test_explore_history.py")
    assert is_test_path("e2e/app/home.spec.ts")
    assert is_test_path("tests/helpers.py")
    assert not is_test_path("scripts/sync-app-version.sh")
    assert not is_test_path("frontend/src/app/app.ts")


def test_apply_edits_blocks_test_files_unless_allowed(tmp_path: Path) -> None:
    target = tmp_path / "app" / "test_a.py"
    target.parent.mkdir()
    target.write_text("old\n", encoding="utf-8")
    _, edits = parse_edits(_payload([{"path": "app/test_a.py", "find": "old", "replace": "new"}]), 2)

    with pytest.raises(PatchError, match="touches a test file"):
        apply_edits(tmp_path, edits, ["app"])
    assert target.read_text(encoding="utf-8") == "old\n"

    apply_edits(tmp_path, edits, ["app"], allow_test_edits=True)
    assert target.read_text(encoding="utf-8") == "new\n"


def test_apply_edits_rejects_paths_outside_targets(tmp_path: Path) -> None:
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "a.py").write_text("old", encoding="utf-8")
    (tmp_path / "outside.py").write_text("old", encoding="utf-8")

    _, outside = parse_edits(_payload([{"path": "outside.py", "find": "old", "replace": "new"}]), 2)
    _, traversal = parse_edits(_payload([{"path": "../x.py", "find": "old", "replace": "new"}]), 2)

    with pytest.raises(PatchError, match="outside target_paths"):
        apply_edits(tmp_path, outside, ["app"])
    with pytest.raises(PatchError, match="leaves the workspace"):
        apply_edits(tmp_path, traversal, ["app"])
    assert (tmp_path / "outside.py").read_text(encoding="utf-8") == "old"


@pytest.mark.parametrize("find", ["call();", "call();\n", "    call();", "    call();\n"])
def test_whole_typescript_statement_removal_preserves_next_indent(tmp_path, find):
    target = tmp_path / "app.ts"
    target.write_bytes(b"function f() {\r\n    call();\r\n    next();\r\n}\r\n")
    _, edits = parse_edits(_payload([{"path": "app.ts", "find": find, "replace": ""}]), 1)
    apply_edits(tmp_path, edits)
    assert target.read_bytes() == b"function f() {\r\n    next();\r\n}\r\n"


def test_inline_removal_leaves_surrounding_code(tmp_path):
    target = tmp_path / "app.ts"
    target.write_text("if (ok) { call(); next(); }\n")
    _, edits = parse_edits(_payload([{"path": "app.ts", "find": "call(); ", "replace": ""}]), 1)
    apply_edits(tmp_path, edits)
    assert target.read_text() == "if (ok) { next(); }\n"
