"""Run the Gaming regression in a clean, remote-free checkout. No publish or deploy."""
from pathlib import Path
import os
import subprocess
import sys

from agentic_dev_team.config import load_config
from agentic_dev_team.llm import ModelRouter
from agentic_dev_team.workflow import AgentTeam


class Trace(ModelRouter):
    def invoke(self, role, prompt, **kwargs):
        print(f"Calling {role}", flush=True)
        response = super().invoke(role, prompt, **kwargs)
        print(response[:1300], flush=True)
        return response


def run(checkout: Path, test_runner: Path) -> None:
    checkout = checkout.resolve()
    if subprocess.check_output(["git", "remote"], cwd=checkout).strip():
        raise RuntimeError("Use an isolated clone with no remotes")
    os.environ["QA_DEPS"] = str((checkout / "frontend/node_modules").resolve(strict=True))
    config = load_config()
    config.ollama.base_url = "http://127.0.0.1:11434"
    config.ollama.models["patch_retry"] = config.ollama.models["planner"]
    os.environ['QA_LOG'] = str(checkout.with_suffix('.tests.log'))
    workflow = config.workflow
    source = "frontend/src/app/components/twitch/twitch.component.ts"
    spec = source.removesuffix(".ts") + ".spec.ts"
    workflow.target_paths = [source, spec]
    workflow.test_commands = [f'"{sys.executable}" "{test_runner.resolve(strict=True)}"']
    workflow.deploy_commands = []
    workflow.smoke_commands = []
    workflow.max_iterations = 3
    workflow.patch_retries = 3
    workflow.candidate_checks = [
        ["node", str(Path(__file__).resolve().with_name("check.cjs"))],
        ["node", str(Path(__file__).resolve().parents[1] / "check-typescript.cjs"),
         "frontend/tsconfig.app.json"],
    ]
    workflow.context_focus = {
        source: ["ngOnInit():", "private async loadStatus()", "private async loadTopGames()"],
        spec: ["function status(", "async function build(", "twitchTopGames:", "await created.whenStable()"],
    }
    workflow.qa_insert_before = {spec: "/// The library is the account's OWN"}
    workflow.qa_instructions = (
        "You are adding two Vitest it() blocks INSIDE the existing TwitchComponent suite. "
        "No imports. One describe wrapper is optional. The build, status and bridge helpers are in scope. "
        "Each async test must have exactly two statements: "
        "await build({ twitchStatus: vi.fn().mockResolvedValue(status({ configured: true, "
        "canMint: false, connected: false, needsAuthorization: true })) }); "
        "then expect(bridge.twitchTopGames).not.toHaveBeenCalled(); "
        "For the second case use canMint:true, connected:false, configured:true, needsAuthorization:false. "
        "It CAN mint a token so expect(bridge.twitchTopGames).toHaveBeenCalledWith(12); "
        "Both cases are required. Use one short sentence for scenario."
    )
    task = (
        f"Fix Gaming startup HTTP 500 in {source}. Do not request top games until Twitch status "
        "is available. twitchStatus returns TwitchStatus | null, use optional chaining. Request once if configured and not needsAuthorization, even if connected "
        "is false (a confidential client can mint its own token). Keep all other startup behavior. "
        "Use two exact line edits: remove the entire unconditional loadTopGames line including four "
        "leading spaces and newline. Extend only the status.set statement with a conditional call. "
        "Do not replace function signatures. Use the condition status?.configured && !status.needsAuthorization on its own line in loadStatus after this.status.set(status);"
    )
    team = AgentTeam(config, checkout, Trace(config))
    result = team.run(task, branch=None, extra_files=[source, spec],
                      allow_test_edits=True, push=False, open_pr=False)
    print(result.report, result.status, flush=True)
    if result.status != "passed":
        raise SystemExit(1)


if __name__ == "__main__":
    os.environ["PYTHONUTF8"] = "1"
    run(Path(sys.argv[1]), Path(sys.argv[2]))
