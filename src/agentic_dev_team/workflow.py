from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
import time
from typing import Sequence

from .config import AppConfig, load_config
from .context import CodeContext, gather_context
from .llm import ModelRouter
from .patches import PatchEdit, PatchError, apply_edits, parse_edits

REPORT_TEST_CHARS = 4000
PROMPT_TEST_CHARS = 4000
REVIEW_DIFF_CHARS = 3000

EDIT_JSON_RULE = (
    "Return ONLY a JSON object, no prose and no markdown fences:\n"
    '{"summary": "<one short sentence>", "edits": [{"path": "<relative path>", '
    '"find": "<exact existing text>", "replace": "<new text>"}]}\n'
    "Rules: each 'find' must be an exact copy of text that appears once in the file. "
    "Use the smallest find text that is unique. Do not edit more than "
    "MAX_FILES file(s). Before you answer, check that each 'replace' text keeps valid "
    "syntax, with correct indentation and no duplicated lines or arguments. "
    "Fix the root cause; do not change test expectations to match "
    "wrong output unless the task explicitly asks for that. "
    "If no change is needed, return an empty edits list.\n"
)


@dataclass(slots=True)
class LoopResult:
    task: str
    iterations: int
    status: str
    report: str
    last_test_output: str = ""


class AgentTeam:
    def __init__(
        self,
        config: AppConfig | None = None,
        workspace_path: Path | str = Path("."),
        model_router: ModelRouter | None = None,
    ):
        self.config = config or load_config()
        self.workspace_path = Path(workspace_path).resolve()
        self.model_router = model_router or ModelRouter(self.config)

    def run_command(self, command: str) -> tuple[int, str]:
        completed = subprocess.run(
            command,
            cwd=self.workspace_path,
            shell=True,
            text=True,
            capture_output=True,
            check=False,
        )
        output = "\n".join(part for part in [completed.stdout, completed.stderr] if part)
        return completed.returncode, output.strip()

    def run_commands(self, commands: Sequence[str]) -> tuple[int, str]:
        last_output = ""
        last_code = 0
        for command in commands:
            last_code, last_output = self.run_command(command)
            if last_code != 0:
                return last_code, last_output
        return last_code, last_output

    def _git(self, *args: str) -> subprocess.CompletedProcess[str]:
        command = ["git", *args]
        if args and args[0] == "commit":
            identity = subprocess.run(
                ["git", "config", "user.email"],
                cwd=self.workspace_path,
                text=True,
                capture_output=True,
                check=False,
            ).stdout.strip()
            if not identity:
                command = [
                    "git",
                    "-c",
                    "user.name=ollama-agent-team",
                    "-c",
                    "user.email=agent-team@localhost",
                    *args,
                ]
        return subprocess.run(
            command,
            cwd=self.workspace_path,
            text=True,
            capture_output=True,
            check=False,
        )

    @staticmethod
    def _summarize(text: str, max_chars: int = 220) -> str:
        collapsed = " ".join(text.split())
        if len(collapsed) <= max_chars:
            return collapsed
        return f"{collapsed[:max_chars].rstrip()}..."

    @staticmethod
    def _truncate(text: str, max_chars: int) -> str:
        """Keep the start and the end. Failures usually sit at the end."""
        if len(text) <= max_chars:
            return text
        head_chars = max_chars // 2
        tail_chars = max_chars - head_chars
        omitted = len(text) - max_chars
        return f"{text[:head_chars]}\n... ({omitted} chars omitted) ...\n{text[-tail_chars:]}"

    def _role_prompt(
        self,
        role: str,
        task: str,
        iteration: int,
        previous_test_output: str,
        context: CodeContext,
    ) -> str:
        guidance = {
            "planner": (
                "Create a short, concrete plan for the change. Name files and functions. "
                "Find the root cause. Do not propose changing test expectations to match "
                "wrong output unless the task explicitly asks for that."
            ),
            "implementer": "Return the smallest set of exact edits that implements the plan.",
            "reviewer": "Identify risks, regressions, and missing tests in the edits. Do not edit.",
            "fixer": "Return exact edits that fix the failing tests without breaking the rest.",
        }
        role_guidance = guidance.get(role, "Provide useful implementation guidance.")
        target_paths = ", ".join(self.config.workflow.target_paths) or "<not set>"
        parts = [
            f"Role: {role}",
            f"Task: {task}",
            f"Iteration: {iteration}",
            f"Focus paths: {target_paths}",
            f"Max files per patch: {self.config.workflow.max_files_per_patch}",
        ]
        if role in {"implementer", "fixer"}:
            parts.append(EDIT_JSON_RULE.replace("MAX_FILES", str(self.config.workflow.max_files_per_patch)))
        else:
            parts.append(f"Instruction: {role_guidance}\nReturn plain text with actionable bullets.")
        if previous_test_output:
            parts.append(
                "Last test output:\n" + self._truncate(previous_test_output, PROMPT_TEST_CHARS)
            )
        parts.append("Code context:\n" + context.text)
        return "\n\n".join(parts)

    def _require_llm(self, role: str, prompt: str) -> str:
        return self.model_router.invoke(
            role=role,
            prompt=prompt,
            retries=1,
            request_timeout=180,
        )

    def plan(self, task: str, *, extra_files: Sequence[Path | str] = ()) -> tuple[str, CodeContext]:
        """Ask the planner for a plan only. No branch, no edits, no tests."""
        context = gather_context(
            self.workspace_path,
            task,
            target_paths=self.config.workflow.target_paths,
            extra_files=extra_files,
        )
        prompt = self._role_prompt("planner", task, 1, "", context)
        return self._require_llm("planner", prompt), context

    def _report_files(self, context: CodeContext) -> str:
        if not context.files:
            return "none"
        return ", ".join(p.relative_to(self.workspace_path).as_posix() for p in context.files)

    def run(
        self,
        task: str,
        *,
        branch: str | None = None,
        extra_files: Sequence[Path | str] = (),
        initial_output: str = "",
        push: bool = False,
        open_pr: bool = False,
        allow_test_edits: bool | None = None,
    ) -> LoopResult:
        report_lines: list[str] = [f"Task: {task}"]

        inside = self._git("rev-parse", "--is-inside-work-tree")
        if inside.returncode != 0 or inside.stdout.strip() != "true":
            report_lines.append("Workspace is not a git repository. The loop patches on a branch, so git is required.")
            return LoopResult(task, 0, "not_a_git_repo", "\n".join(report_lines))

        status = self._git("status", "--porcelain")
        if status.returncode != 0:
            report_lines.append(f"git status failed: {status.stderr.strip()}")
            return LoopResult(task, 0, "git_failed", "\n".join(report_lines))
        if status.stdout.strip():
            report_lines.append(
                "Working tree has uncommitted changes. Commit or stash them first so the loop "
                "does not mix its edits with yours."
            )
            dirty = status.stdout.strip().splitlines()
            report_lines.extend(f"  {line}" for line in dirty[:20])
            return LoopResult(task, 0, "dirty_workspace", "\n".join(report_lines))

        branch_name = branch or f"agent/{time.strftime('%Y%m%d-%H%M%S', time.gmtime())}"
        created = self._git("checkout", "-b", branch_name)
        if created.returncode != 0:
            report_lines.append(f"Could not create branch {branch_name}: {created.stderr.strip()}")
            return LoopResult(task, 0, "branch_failed", "\n".join(report_lines))
        report_lines.append(f"Branch: {branch_name}")

        last_test_output = initial_output
        if initial_output:
            report_lines.append(
                f"Seeded test output: {len(initial_output)} char(s) shown to the roles in iteration 1"
            )
        test_edits_allowed = (
            self.config.workflow.allow_test_edits if allow_test_edits is None else allow_test_edits
        )
        if allow_test_edits is True and not self.config.workflow.allow_test_edits:
            report_lines.append("Test edits: allowed for this run")

        for iteration in range(1, self.config.workflow.max_iterations + 1):
            report_lines.append(f"Iteration {iteration}: plan -> patch -> review -> tests -> deploy/smoke")

            context = gather_context(
                self.workspace_path,
                task,
                target_paths=self.config.workflow.target_paths,
                extra_files=extra_files,
            )
            report_lines.append(f"Context files: {self._report_files(context)}")

            try:
                plan = self._require_llm(
                    "planner",
                    self._role_prompt("planner", task, iteration, last_test_output, context),
                )
            except Exception as exc:  # noqa: BLE001
                return self._llm_failed(task, iteration, report_lines, exc, last_test_output)
            report_lines.append(f"planner: {self._summarize(plan)}")

            builder = "implementer" if iteration == 1 else "fixer"
            builder_prompt = self._role_prompt(builder, task, iteration, last_test_output, context)
            summary = ""
            edits: list[PatchEdit] = []
            touched: list[Path] = []
            attempts = max(0, self.config.workflow.patch_retries) + 1
            patch_error = ""
            for attempt in range(1, attempts + 1):
                try:
                    raw_edits = self._require_llm(builder, builder_prompt)
                except Exception as exc:  # noqa: BLE001
                    return self._llm_failed(task, iteration, report_lines, exc, last_test_output)

                try:
                    summary, edits = parse_edits(raw_edits, self.config.workflow.max_files_per_patch)
                    touched = apply_edits(
                        self.workspace_path,
                        edits,
                        self.config.workflow.target_paths,
                        allow_test_edits=test_edits_allowed,
                    )
                    patch_error = ""
                    break
                except PatchError as exc:
                    patch_error = str(exc)
                    report_lines.append(f"{builder} attempt {attempt}/{attempts}: {patch_error}")
                    if attempt < attempts:
                        builder_prompt = (
                            self._role_prompt(builder, task, iteration, last_test_output, context)
                            + f"\n\nYour previous reply could not be applied: {patch_error}\n"
                            + "Return corrected JSON only. Copy 'find' text exactly from the code context."
                        )

            if patch_error:
                report_lines.append(f"{builder}: could not apply edits: {patch_error}")
                return LoopResult(task, iteration, "patch_failed", "\n".join(report_lines), last_test_output)

            if not edits:
                report_lines.append(f"{builder}: no edits returned ({summary or 'no summary'})")
                return LoopResult(task, iteration, "no_patch", "\n".join(report_lines), last_test_output)

            relative_touched = [p.relative_to(self.workspace_path).as_posix() for p in touched]
            report_lines.append(
                f"{builder}: {summary or 'no summary'} "
                f"({len(edits)} edit(s) in {len(touched)} file(s))"
            )
            report_lines.extend(f"  changed: {path}" for path in relative_touched)

            commit = self._git(
                "commit",
                "-m",
                f"agent: {summary or task[:72]}",
                "--",
                *relative_touched,
            )
            if commit.returncode != 0:
                report_lines.append(f"git commit failed: {commit.stderr.strip()}")
            else:
                report_lines.append(f"Committed on {branch_name}: {commit.stdout.strip().splitlines()[0]}")

            review_prompt = self._role_prompt("reviewer", task, iteration, last_test_output, context)
            review_prompt += "\n\nEdits applied:\n" + "\n".join(
                f"- {edit.path}: {self._summarize(edit.replace, 120)}" for edit in edits
            )
            diff = self._git("show", "--format=", "HEAD")
            if diff.returncode == 0 and diff.stdout.strip():
                review_prompt += "\n\nDiff:\n" + self._truncate(diff.stdout, REVIEW_DIFF_CHARS)
            try:
                review = self._require_llm("reviewer", review_prompt)
            except Exception as exc:  # noqa: BLE001
                return self._llm_failed(task, iteration, report_lines, exc, last_test_output)
            report_lines.append(f"reviewer: {self._summarize(review)}")

            test_code, test_output = self.run_commands(self.config.workflow.test_commands)
            if test_code != 0 and not test_output:
                test_output = f"Tests failed with exit code {test_code} and no output."
            last_test_output = test_output
            if test_code == 0:
                deploy_code, deploy_output = self.run_commands(self.config.workflow.deploy_commands)
                if deploy_code != 0:
                    report_lines.append("Deploy failed:")
                    report_lines.append(self._truncate(deploy_output, REPORT_TEST_CHARS))
                    return LoopResult(task, iteration, "deploy_failed", "\n".join(report_lines), deploy_output)

                smoke_code, smoke_output = self.run_commands(self.config.workflow.smoke_commands)
                if smoke_code != 0:
                    report_lines.append("Smoke test failed:")
                    report_lines.append(self._truncate(smoke_output, REPORT_TEST_CHARS))
                    return LoopResult(task, iteration, "smoke_failed", "\n".join(report_lines), smoke_output)

                report_lines.append("All checks passed.")
                if push or open_pr:
                    failure_status = self._publish(branch_name, task, report_lines, open_pr)
                    if failure_status:
                        return LoopResult(
                            task, iteration, failure_status, "\n".join(report_lines), smoke_output
                        )
                return LoopResult(task, iteration, "passed", "\n".join(report_lines), smoke_output)

            report_lines.append("Test failure:")
            report_lines.append(self._truncate(test_output, REPORT_TEST_CHARS))
            report_lines.append("Retrying with fix guidance in the next iteration.")

        return LoopResult(
            task,
            self.config.workflow.max_iterations,
            "failed",
            "\n".join(report_lines),
            last_test_output,
        )

    def _publish(self, branch_name: str, task: str, report_lines: list[str], open_pr: bool) -> str | None:
        """Push the branch and optionally open a PR. Return a failure status, or None."""
        pushed = self._git("push", "-u", "origin", branch_name)
        if pushed.returncode != 0:
            report_lines.append(f"git push failed: {pushed.stderr.strip()}")
            return "push_failed"
        report_lines.append(f"Pushed {branch_name} to origin")
        if not open_pr:
            return None

        base = "main"
        remote_head = self._git("symbolic-ref", "refs/remotes/origin/HEAD")
        if remote_head.returncode == 0 and remote_head.stdout.strip():
            base = remote_head.stdout.strip().rsplit("/", 1)[-1]
        body = self._truncate("\n".join(report_lines), REPORT_TEST_CHARS)
        gh = subprocess.run(
            [
                "gh",
                "pr",
                "create",
                "--base",
                base,
                "--head",
                branch_name,
                "--title",
                f"agent: {task[:72]}",
                "--body",
                body,
            ],
            cwd=self.workspace_path,
            text=True,
            capture_output=True,
            check=False,
        )
        if gh.returncode != 0:
            detail = gh.stderr.strip() or gh.stdout.strip()
            report_lines.append(f"gh pr create failed: {detail}")
            return "pr_failed"
        url = gh.stdout.strip().splitlines()[-1] if gh.stdout.strip() else ""
        report_lines.append(f"Pull request: {url}")
        return None

    @staticmethod
    def _llm_failed(
        task: str,
        iteration: int,
        report_lines: list[str],
        exc: Exception,
        last_test_output: str,
    ) -> LoopResult:
        report_lines.append("LLM failure:")
        report_lines.append(str(exc))
        report_lines.append(
            "Verify OLLAMA_BASE_URL, ensure Ollama is reachable, and confirm configured models are installed."
        )
        return LoopResult(task, iteration, "llm_failed", "\n".join(report_lines), last_test_output)
