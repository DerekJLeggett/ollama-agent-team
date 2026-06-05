from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Sequence

from .config import AppConfig, load_config
from .llm import ModelRouter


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

    @staticmethod
    def _summarize(text: str, max_chars: int = 220) -> str:
        collapsed = " ".join(text.split())
        if len(collapsed) <= max_chars:
            return collapsed
        return f"{collapsed[:max_chars].rstrip()}..."

    def _role_prompt(self, role: str, task: str, iteration: int, previous_test_output: str) -> str:
        guidance = {
            "planner": "Create a concise plan for this iteration.",
            "implementer": "Propose concrete implementation steps and patch strategy.",
            "reviewer": "Identify risks, regressions, and missing tests.",
            "fixer": "Suggest targeted fixes for the highest-priority issues.",
        }
        role_guidance = guidance.get(role, "Provide useful implementation guidance.")
        target_paths = ", ".join(self.config.workflow.target_paths) if self.config.workflow.target_paths else "<not set>"
        return (
            f"Role: {role}\n"
            f"Task: {task}\n"
            f"Iteration: {iteration}\n"
            f"Focus paths: {target_paths}\n"
            f"Max files per patch: {self.config.workflow.max_files_per_patch}\n"
            f"Last test output:\n{previous_test_output or '<none>'}\n\n"
            f"Instruction: {role_guidance}\n"
            "Return plain text with actionable bullets."
        )

    def run_role_loop(self, task: str, iteration: int, previous_test_output: str) -> dict[str, str]:
        outputs: dict[str, str] = {}
        for role in ("planner", "implementer", "reviewer", "fixer"):
            prompt = self._role_prompt(role=role, task=task, iteration=iteration, previous_test_output=previous_test_output)
            outputs[role] = self.model_router.invoke(
                role=role,
                prompt=prompt,
                retries=1,
                request_timeout=60,
            )
        return outputs

    def run(self, task: str) -> LoopResult:
        report_lines: list[str] = [f"Task: {task}"]
        last_test_output = ""

        for iteration in range(1, self.config.workflow.max_iterations + 1):
            report_lines.append(f"Iteration {iteration}: roles -> tests -> deploy/smoke")

            try:
                role_outputs = self.run_role_loop(
                    task=task,
                    iteration=iteration,
                    previous_test_output=last_test_output,
                )
            except Exception as exc:  # noqa: BLE001
                report_lines.append("LLM failure:")
                report_lines.append(str(exc))
                report_lines.append(
                    "Verify OLLAMA_BASE_URL, ensure Ollama is reachable, and confirm configured models are installed."
                )
                return LoopResult(task, iteration, "llm_failed", "\n".join(report_lines), last_test_output)

            for role in ("planner", "implementer", "reviewer", "fixer"):
                summary = self._summarize(role_outputs.get(role, ""))
                report_lines.append(f"{role}: {summary}")

            test_code, test_output = self.run_commands(self.config.workflow.test_commands)
            last_test_output = test_output
            if test_code == 0:
                deploy_code, deploy_output = self.run_commands(self.config.workflow.deploy_commands)
                if deploy_code != 0:
                    report_lines.append("Deploy failed:")
                    report_lines.append(deploy_output)
                    return LoopResult(task, iteration, "deploy_failed", "\n".join(report_lines), deploy_output)

                smoke_code, smoke_output = self.run_commands(self.config.workflow.smoke_commands)
                if smoke_code != 0:
                    report_lines.append("Smoke test failed:")
                    report_lines.append(smoke_output)
                    return LoopResult(task, iteration, "smoke_failed", "\n".join(report_lines), smoke_output)

                report_lines.append("All checks passed.")
                return LoopResult(task, iteration, "passed", "\n".join(report_lines), smoke_output)

            report_lines.append("Test failure:")
            report_lines.append(test_output)
            report_lines.append("Retrying with fix guidance in the next iteration.")

        return LoopResult(task, self.config.workflow.max_iterations, "failed", "\n".join(report_lines), last_test_output)
