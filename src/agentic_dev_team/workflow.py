from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import subprocess
from typing import Sequence

from .config import AppConfig, load_config


@dataclass(slots=True)
class LoopResult:
    task: str
    iterations: int
    status: str
    report: str
    last_test_output: str = ""


class AgentTeam:
    def __init__(self, config: AppConfig | None = None, workspace_path: Path | str = Path(".")):
        self.config = config or load_config()
        self.workspace_path = Path(workspace_path).resolve()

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

    def run(self, task: str) -> LoopResult:
        report_lines: list[str] = [f"Task: {task}"]
        last_test_output = ""

        for iteration in range(1, self.config.workflow.max_iterations + 1):
            report_lines.append(f"Iteration {iteration}: run tests -> review -> fix if needed")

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
