import json
import subprocess
import sys
from pathlib import Path

import pytest

from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.workflow import AgentTeam

TEST_COMMAND = (
    f'"{sys.executable}" -c "import pathlib,sys; '
    "sys.exit(0 if 'world' in pathlib.Path('app/hello.py').read_text() else 1)\""
)


APPROVED = json.dumps({"decision": "approve", "coverage": "approve", "feedback": "Looks fine."})
QA = json.dumps({"scenario": "Verify the greeting", "path": "", "code": "assert greeting == 'world'"})


class FakeRouter:
    def __init__(self, replies: dict[str, object]) -> None:
        self.replies = {"qa": QA, **replies}
        self.calls: list[tuple[str, str]] = []

    def invoke(self, role: str, prompt: str, **_: object) -> str:
        self.calls.append((role, prompt))
        reply = self.replies[role]
        return reply(prompt) if callable(reply) else str(reply)


class FailingRouter:
    def invoke(self, role: str, prompt: str, **_: object) -> str:
        raise RuntimeError("connection refused")


def _config(max_iterations: int = 1) -> AppConfig:
    return AppConfig(
        ollama=OllamaSettings(
            base_url="http://localhost:11434",
            models={
                "planner": "planner",
                "implementer": "implementer",
                "reviewer": "reviewer",
                "qa": "qa",
                "fixer": "fixer",
            },
        ),
        workflow=WorkflowSettings(
            max_iterations=max_iterations,
            max_files_per_patch=2,
            target_paths=["app"],
            test_commands=[TEST_COMMAND],
            smoke_commands=[],
            deploy_commands=[],
        ),
    )


def _init_repo(path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=path, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=path, check=True)
    (path / "app").mkdir()
    (path / "app" / "hello.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=path, check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=path, check=True)


def _edits(path: str, find: str, replace: str, summary: str = "change") -> str:
    return json.dumps(
        {
            "summary": summary,
            "edits": [{"path": path, "find": find, "replace": replace}],
        }
    )


def _git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, text=True, capture_output=True, check=True
    ).stdout.strip()


def test_run_requires_clean_workspace(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "notes.txt").write_text("wip", encoding="utf-8")
    router = FakeRouter({})

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run("demo task")

    assert result.status == "dirty_workspace"
    assert "notes.txt" in result.report
    assert router.calls == []


def test_run_applies_edits_commits_on_branch_and_runs_tests(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Change the greeting to world.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": APPROVED,
            "fixer": "not needed",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world", branch="agent/test"
    )

    assert result.status == "passed"
    assert "All checks passed." in result.report
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('world')\n"
    assert _git(tmp_path, "rev-parse", "--abbrev-ref", "HEAD") == "agent/test"
    assert _git(tmp_path, "status", "--porcelain") == ""
    log = _git(tmp_path, "log", "-1", "--pretty=%s")
    assert log == "agent: greet world"

    planner_prompt = dict(router.calls)["planner"]
    assert "app/hello.py" in planner_prompt
    assert "print('hello')" in planner_prompt
    implementer_prompt = [p for r, p in router.calls if r == "implementer"][0]
    assert "Return ONLY a JSON object" in implementer_prompt
    assert [r for r, _ in router.calls] == ["planner", "implementer", "qa", "reviewer"]


def test_run_reports_patch_failed_for_bad_json(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": "I would change the greeting.",
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run("demo task")

    assert result.status == "patch_failed"
    assert "not return valid JSON" in result.report
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('hello')\n"


def test_fixer_retries_after_test_failure(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "there", "wrong word"),
            "reviewer": APPROVED,
            "fixer": _edits("app/hello.py", "there", "world", "use world"),
        }
    )

    result = AgentTeam(config=_config(max_iterations=2), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    assert result.status == "passed"
    assert result.iterations == 2
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('world')\n"
    fixer_prompt = [p for r, p in router.calls if r == "fixer"][0]
    assert "Last test output" in fixer_prompt
    assert "Current plan:\nPlan." in fixer_prompt
    assert "Previous review:\nLooks fine." in fixer_prompt


def test_implementer_retries_once_with_the_apply_error(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    replies = [
        _edits("app/hello.py", "not in the file", "world", "bad find"),
        _edits("app/hello.py", "hello", "world", "greet world"),
    ]

    def implementer(prompt: str) -> str:
        return replies.pop(0)

    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": implementer,
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    assert result.status == "passed"
    assert "attempt 1/2: Edit 0 in app/hello.py" in result.report
    implementer_prompts = [p for r, p in router.calls if r == "implementer"]
    assert len(implementer_prompts) == 2
    assert all("Current plan:\nPlan." in prompt for prompt in implementer_prompts)
    assert "Your previous reply could not be applied" in implementer_prompts[1]
    assert "matched 0 time" in implementer_prompts[1]
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('world')\n"


def test_run_stops_after_last_patch_retry(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "not in the file", "world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run("demo task")

    assert result.status == "patch_failed"
    assert len([r for r, _ in router.calls if r == "implementer"]) == 2
    assert (tmp_path / "app" / "hello.py").read_text(encoding="utf-8") == "print('hello')\n"


def test_truncate_keeps_head_and_tail() -> None:
    text = "START" + ("x" * 500) + "FAIL_AT_END"

    short = AgentTeam._truncate(text, 80)

    assert short.startswith("START")
    assert short.endswith("FAIL_AT_END")
    assert "chars omitted" in short
    assert len(short) <= 130


def test_reviewer_receives_the_committed_diff(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    reviewer_prompt = [p for r, p in router.calls if r == "reviewer"][0]
    assert "Diff:" in reviewer_prompt
    assert "-print('hello')" in reviewer_prompt
    assert "+print('world')" in reviewer_prompt


def test_initial_output_is_shown_in_iteration_one(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world",
        initial_output="FAILED app/test_x.py::test_greeting - expected world",
    )

    assert result.status == "passed"
    assert "Seeded test output" in result.report
    implementer_prompt = [p for r, p in router.calls if r == "implementer"][0]
    assert "FAILED app/test_x.py::test_greeting" in implementer_prompt


def test_run_blocks_test_edits_by_default(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "app" / "test_hello.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "add test"], cwd=tmp_path, check=True)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/test_hello.py", "hello", "world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world"
    )

    assert result.status == "patch_failed"
    assert "touches a test file" in result.report
    assert (tmp_path / "app" / "test_hello.py").read_text(encoding="utf-8") == "print('hello')\n"
    assert len([r for r, _ in router.calls if r == "implementer"]) == 2


def test_run_flag_reserves_tests_for_qa(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    (tmp_path / "app" / "test_hello.py").write_text("print('hello')\n", encoding="utf-8")
    subprocess.run(["git", "add", "."], cwd=tmp_path, check=True)
    subprocess.run(["git", "commit", "-qm", "add test"], cwd=tmp_path, check=True)
    config = _config()
    config.workflow.test_commands = [
        f'"{sys.executable}" -c "import pathlib,sys; '
        "sys.exit(0 if 'world' in pathlib.Path('app/test_hello.py').read_text() else 1)\""
    ]
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/test_hello.py", "hello", "world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=config, workspace_path=tmp_path, model_router=router).run(
        "Change the hello greeting to world", allow_test_edits=True
    )

    assert result.status == "patch_failed"
    assert "Test edits: allowed for this run" in result.report
    assert (tmp_path / "app" / "test_hello.py").read_text(encoding="utf-8") == "print('hello')\n"
    assert config.workflow.allow_test_edits is False


def test_commit_failure_stops_before_review_checks_and_push(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = FakeRouter({
        "planner": "Plan.",
        "implementer": _edits("app/hello.py", "hello", "world"),
    })
    team = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router)
    # Reject the commit with a missing signing program after branch creation.
    _git(tmp_path, "config", "commit.gpgsign", "true")
    _git(tmp_path, "config", "gpg.program", "missing-test-signer")
    result = team.run("Change hello to world", push=True)
    assert result.status == "commit_failed"
    assert [role for role, _ in router.calls] == ["planner", "implementer"]
    assert _git(tmp_path, "rev-list", "--count", "HEAD").strip() == "1"
    assert "world" in (tmp_path / "app/hello.py").read_text()


def test_push_publishes_the_branch_to_origin(tmp_path: Path) -> None:
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "--bare", "-q", str(origin)], check=True)
    repo = tmp_path / "repo"
    repo.mkdir()
    _init_repo(repo)
    subprocess.run(["git", "remote", "add", "origin", str(origin)], cwd=repo, check=True)
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world", "greet world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=repo, model_router=router).run(
        "Change the hello greeting to world", branch="agent/push-test", push=True
    )

    assert result.status == "passed", result.report
    assert "Pushed agent/push-test to origin" in result.report
    refs = subprocess.run(
        ["git", "ls-remote", "--heads", str(origin), "agent/push-test"],
        text=True,
        capture_output=True,
        check=True,
    ).stdout
    assert "agent/push-test" in refs


def test_run_returns_llm_failed_on_ollama_error(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    team = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=FailingRouter())

    result = team.run("demo task")

    assert result.status == "llm_failed"
    assert "connection refused" in result.report


REJECTED = json.dumps({"decision": "request_changes", "coverage": "approve", "feedback": "Use the correct greeting"})


@pytest.mark.parametrize(("reply", "status"), [
    (REJECTED, "review_rejected"),
    ("Looks fine", "review_invalid"),
    ('{"decision":"approve","feedback":" "}', "review_invalid"),
])
def test_review_blocks_checks_and_publication(tmp_path, monkeypatch, reply, status):
    _init_repo(tmp_path)
    router = FakeRouter({"planner": "Plan", "implementer": _edits("app/hello.py", "hello", "world"),
                         "reviewer": reply})
    team = AgentTeam(_config(), tmp_path, router)
    monkeypatch.setattr(team, "run_commands", lambda *_: pytest.fail("checks ran"))
    monkeypatch.setattr(team, "_publish", lambda *_: pytest.fail("published"))
    result = team.run("Change hello", open_pr=True)
    assert result.status == status
    assert "Proposed test (not applied)" in result.report


def test_review_rework_uses_cumulative_diff(tmp_path):
    _init_repo(tmp_path)
    decisions = iter([REJECTED, APPROVED])
    router = FakeRouter({"planner": "Plan", "implementer": _edits("app/hello.py", "hello", "there"),
                         "reviewer": lambda _: next(decisions),
                         "fixer": _edits("app/hello.py", "there", "world")})
    result = AgentTeam(_config(2), tmp_path, router).run("Change hello")
    assert result.status == "passed"
    assert "Use the correct greeting" in dict(router.calls)["fixer"]
    assert "-print('hello')" in dict(router.calls)["reviewer"]
    assert [r for r, _ in router.calls].count("qa") == 2


@pytest.mark.parametrize("enabled,target,status", [
    (False, "app/test_hello.py", "passed"),
    (True, "app/test_hello.py", "passed"),
    (True, "app/hello.py", "qa_failed"),
    (True, "app/tests/../hello.py", "qa_failed"),
])
def test_qa_append_is_scoped_and_reviewed(tmp_path, enabled, target, status):
    _init_repo(tmp_path)
    test = tmp_path / "app/test_hello.py"
    original = "# original test\n"
    test.write_text(original)
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "test fixture")
    code = "from pathlib import Path\nassert 'world' in Path('app/hello.py').read_text()"
    router = FakeRouter({"planner": "Plan", "implementer": _edits("app/hello.py", "hello", "world"),
                         "qa": json.dumps({"scenario": "check greeting", "path": target, "code": code}),
                         "reviewer": APPROVED})
    config = _config()
    config.workflow.test_commands = [f'"{sys.executable}" app/test_hello.py']
    result = AgentTeam(config, tmp_path, router).run("Change hello", allow_test_edits=enabled,
                                                     extra_files=["app/test_hello.py"])
    assert result.status == status, result.report
    assert (tmp_path / "app/hello.py").read_text() == "print('world')\n"
    if enabled and status == "passed":
        assert test.read_text().startswith(original)
        assert code in test.read_text()
        assert "+from pathlib import Path" in dict(router.calls)["reviewer"]
    else:
        assert test.read_text() == original
    assert not _git(tmp_path, "status", "--porcelain").strip()


def test_middle_section_can_block_approval(tmp_path):
    _init_repo(tmp_path)
    decisions = iter([APPROVED, REJECTED])
    router = FakeRouter({"planner": "Plan", "reviewer": lambda _: next(decisions),
                         "implementer": _edits("app/hello.py", "hello", "a"*3500 + "middle" + "b"*3500)})
    result = AgentTeam(_config(), tmp_path, router).run("Change hello")
    assert result.status == "review_rejected"
    assert "middle" in dict(router.calls)["reviewer"]


def test_invalid_qa_stops_before_review(tmp_path):
    _init_repo(tmp_path)
    router = FakeRouter({"planner": "Plan", "qa": "{}", "implementer": _edits("app/hello.py", "hello", "world")})
    result = AgentTeam(_config(), tmp_path, router).run("Change hello")
    assert result.status == "qa_failed"
    assert "reviewer" not in dict(router.calls)


def _qa_run(tmp_path, qa, review=APPROVED, commands=None, iterations=1):
    _init_repo(tmp_path)
    test = tmp_path / "app/test_hello.py"
    test.write_text("assert 1 == 1\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "add fixture")
    router = FakeRouter({"planner": "Plan", "implementer": _edits("app/hello.py", "hello", "world"),
                         "qa": qa, "reviewer": review})
    config = _config(iterations)
    config.workflow.test_commands = commands if commands is not None else [f'"{sys.executable}" app/test_hello.py']
    result = AgentTeam(config, tmp_path, router).run(
        "Change hello", allow_test_edits=True, extra_files=["app/test_hello.py"])
    return result, router


def _proposal(code):
    return json.dumps({"scenario": "greet world", "path": "app/test_hello.py", "code": code})


REAL_TEST = _proposal("from pathlib import Path\nassert 'world' in Path('app/hello.py').read_text()")
CITED = json.dumps({"scenario": "already covered", "path": "", "code": "", "existing_test": "assert 1 == 1"})
NO_COVERAGE = json.dumps({"decision": "approve", "coverage": "request_changes", "feedback": "test greeting"})


@pytest.mark.parametrize("response", [QA, '{"scenario":"missing","path":"","code":""}',
                                       CITED.replace("assert 1 == 1", "invented")])
def test_qa_missing_code_or_fabricated_citation_blocks_review(tmp_path, response):
    result, router = _qa_run(tmp_path, response)
    assert result.status == "qa_failed"
    assert [role for role, _ in router.calls].count("qa") == 2
    assert "reviewer" not in dict(router.calls)


def test_coverage_rejection_goes_to_qa_only(tmp_path):
    proposals = iter([CITED, REAL_TEST])
    votes = iter([NO_COVERAGE, APPROVED])
    result, router = _qa_run(tmp_path, lambda _: next(proposals), lambda _: next(votes), iterations=2)
    assert result.status == "passed", result.report
    assert [r for r, _ in router.calls] == ["planner", "implementer", "qa", "reviewer", "qa", "reviewer"]
    assert "test greeting" in dict(router.calls)["qa"]
    assert "Regression confirmed" in result.report


@pytest.mark.parametrize(("review", "expected"), [
    (NO_COVERAGE, "review_rejected"),
    ('{"decision":"approve","feedback":"ok"}', "review_invalid"),
])
def test_coverage_vote_required(tmp_path, review, expected):
    result, _ = _qa_run(tmp_path, CITED, review)
    assert result.status == expected


@pytest.mark.parametrize(("commands","reason"), [
    (None, "did not fail"),
    ([], "No test commands"),
    ([TEST_COMMAND], "already fail"),
])
def test_baseline_must_pass_then_fail(tmp_path, commands, reason):
    result, _ = _qa_run(tmp_path, _proposal("assert True"), commands=commands)
    assert result.status == "regression_failed", result.report
    assert reason in result.report


def test_test_that_fails_on_both_versions_blocks_success(tmp_path):
    result, _ = _qa_run(tmp_path, _proposal("assert False"))
    assert result.status == "failed"
    assert "All checks passed" not in result.report


def test_checks_retry_only_the_responsible_role_before_writing(tmp_path):
    _init_repo(tmp_path)
    test = tmp_path / "app/test_hello.py"
    test.write_text("if True:\n    # suite end\n    pass\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "suite")
    check = """
import json, sys
p = json.load(sys.stdin)
for source in p['files'].values():
    compile(source, 'candidate', 'exec')
if 'not in' in p['addition']:
    sys.exit('wrong expectation')
"""
    config = _config()
    config.workflow.candidate_checks = [[sys.executable, "-c", check]]
    config.workflow.qa_insert_before = {"app/test_hello.py": "# suite end"}
    config.workflow.qa_instructions = "Check the new greeting"
    config.workflow.test_commands = [f'"{sys.executable}" app/test_hello.py']
    edits = iter([_edits("app/hello.py", "hello", "bad'("), _edits("app/hello.py", "hello", "world")])
    proposals = iter([REAL_TEST.replace(" in Path", " not in Path"), REAL_TEST])
    router = FakeRouter({"planner": "Plan", "implementer": lambda _: next(edits),
                         "qa": lambda _: next(proposals), "reviewer": APPROVED})
    result = AgentTeam(config, tmp_path, router).run("Change hello", allow_test_edits=True,
                                                     extra_files=["app/test_hello.py"])
    assert result.status == "passed", result.report
    assert [r for r, _ in router.calls] == ["planner", "implementer", "implementer", "qa", "qa", "reviewer"]
    assert "SyntaxError" in dict(router.calls)["implementer"]
    assert "wrong expectation" in dict(router.calls)["qa"]
    assert "Check the new greeting" in dict(router.calls)["qa"]
    assert "not in Path" not in test.read_text()
    assert "    from pathlib import Path" in test.read_text()
    assert _git(tmp_path, "rev-list", "--count", "HEAD").strip() == "4"


def test_candidate_check_exhaustion_leaves_original_untouched(tmp_path):
    _init_repo(tmp_path)
    config = _config()
    config.workflow.candidate_checks = [[sys.executable, "-c", "raise SystemExit('broken source')"]]
    router = FakeRouter({"planner": "Plan", "implementer": _edits("app/hello.py", "hello", "world")})
    result = AgentTeam(config, tmp_path, router).run("Change hello")
    assert result.status == "patch_failed"
    assert "broken source" in result.report
    assert not _git(tmp_path, "status", "--porcelain").strip()
    assert _git(tmp_path, "rev-list", "--count", "HEAD").strip() == "1"


@pytest.mark.parametrize("source", ["no marker", "# suite\n# suite", "x # suite"])
def test_qa_marker_requires_a_unique_line_start(tmp_path, source):
    config = _config()
    config.workflow.qa_insert_before = {"test.py": "# suite"}
    test = tmp_path / "test.py"
    test.write_text(source)
    from agentic_dev_team.patches import PatchError
    with pytest.raises(PatchError):
        AgentTeam(config, tmp_path)._test_candidate(test, "assert True", "test.py")
    assert test.read_text() == source


def test_retry_model_discards_bad_plan_after_repeated_failure(tmp_path):
    _init_repo(tmp_path)
    config = _config()
    config.workflow.patch_retries = 2
    config.ollama.models["patch_retry"] = "another-model"
    router = FakeRouter({"planner": "invented method", "implementer": _edits("app/hello.py", "missing", "world"),
                         "patch_retry": _edits("app/hello.py", "hello", "world"), "reviewer": APPROVED})
    result = AgentTeam(config, tmp_path, router).run("Change hello")
    assert result.status == "passed"
    prompt = dict(router.calls)["patch_retry"]
    assert "invented method" not in prompt
    assert "matched 0 time" in prompt
    assert "print('hello')" in prompt


def test_role_prompt_overrides_are_used(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    config = _config()
    config.ollama.prompts = {
        "planner": "Custom planner prompt",
        "reviewer": "Custom reviewer prompt",
        "qa": "Custom QA prompt",
    }
    router = FakeRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=config, workspace_path=tmp_path, model_router=router).run(
        "Change hello"
    )

    assert result.status == "passed", result.report
    by_role = dict(router.calls)
    assert by_role["planner"].startswith("Custom planner prompt") or "Custom planner prompt" in by_role["planner"]
    assert "Custom reviewer prompt" in by_role["reviewer"]
    assert "Custom QA prompt" in by_role["qa"]


class SwitchingRouter(FakeRouter):
    def __init__(self, replies: dict[str, object]) -> None:
        super().__init__(replies)
        self.pending = [
            {
                "role": "planner",
                "model": "old:latest",
                "event": "switch",
                "from": "old:latest",
                "to": "new:latest",
                "reason": "model not found",
            }
        ]

    def drain_events(self):
        events, self.pending = self.pending, []
        return events


def test_run_report_names_model_switches(tmp_path: Path) -> None:
    _init_repo(tmp_path)
    router = SwitchingRouter(
        {
            "planner": "Plan.",
            "implementer": _edits("app/hello.py", "hello", "world"),
            "reviewer": APPROVED,
            "fixer": "unused",
        }
    )

    result = AgentTeam(config=_config(), workspace_path=tmp_path, model_router=router).run(
        "Change hello"
    )

    assert result.status == "passed", result.report
    assert "model switch (planner): old:latest -> new:latest" in result.report
