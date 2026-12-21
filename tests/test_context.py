import json
from pathlib import Path

from agentic_dev_team.context import gather_context, task_terms


def test_task_terms_drops_short_and_common_words() -> None:
    terms = task_terms("Fix the stop sign test in drive-police for theDorey")

    assert "stop" in terms
    assert "drive-police" in terms
    assert "the" not in terms
    assert "test" not in terms


def test_gather_context_picks_files_that_match_the_task(tmp_path: Path) -> None:
    app = tmp_path / "frontend" / "src" / "app"
    app.mkdir(parents=True)
    (app / "drive-police.spec.ts").write_text("expect(hud).toBe('Ran a stop sign')\n", encoding="utf-8")
    (app / "other.ts").write_text("export const x = 1;\n", encoding="utf-8")
    ignored = tmp_path / "frontend" / "src" / "node_modules"
    ignored.mkdir(parents=True)
    (ignored / "stop.ts").write_text("stop sign stop sign stop sign\n", encoding="utf-8")

    context = gather_context(
        tmp_path,
        "Diagnose the stop sign failure in drive-police",
        target_paths=["frontend/src"],
    )

    names = [p.name for p in context.files]
    assert names == ["drive-police.spec.ts"]
    assert "Ran a stop sign" in context.text
    assert "node_modules" not in context.text


def test_large_extra_file_does_not_crowd_out_matched_files(tmp_path: Path) -> None:
    app = tmp_path / "app"
    app.mkdir()
    (app / "stop-sign.ts").write_text("export const stopSign = 'Ran a stop sign';\n", encoding="utf-8")
    (app / "extra.ts").write_text("x" * 5000, encoding="utf-8")

    context = gather_context(
        tmp_path,
        "stop sign failure",
        target_paths=["app"],
        extra_files=["app/extra.ts"],
        max_files=2,
        max_chars=1200,
    )

    names = [p.name for p in context.files]
    assert names == ["extra.ts", "stop-sign.ts"]
    assert "Ran a stop sign" in context.text
    assert context.text.count("truncated") >= 1


def test_gather_context_includes_extra_files_first_and_respects_budget(tmp_path: Path) -> None:
    app = tmp_path / "app"
    app.mkdir()
    (app / "a.py").write_text("a" * 500, encoding="utf-8")
    (app / "b.py").write_text("b" * 500, encoding="utf-8")

    context = gather_context(
        tmp_path,
        "unrelated words here",
        target_paths=["app"],
        extra_files=["app/a.py"],
        max_files=1,
        max_chars=120,
    )

    assert [p.name for p in context.files] == ["a.py"]
    assert len(context.text) <= 140
    assert "truncated" in context.text
