"""Optional integration tests using the frontend's installed TypeScript compiler."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
CHECK = ROOT / "examples/gaming/check.cjs"
DEPS = Path(os.environ.get("QA_DEPS", ROOT.parent / "dorey-htpc/frontend/node_modules"))
pytestmark = pytest.mark.skipif(
    not shutil.which("node") or not (DEPS / "typescript").is_dir(),
    reason="requires Node and theDorey frontend dependencies",
)


def check(tmp_path, role, source, code=""):
    return subprocess.run(
        ["node", str(CHECK)], cwd=tmp_path, text=True, capture_output=True,
        env={**os.environ, "NODE_PATH": str(DEPS.resolve())},
        input=json.dumps({"role": role, "files": {"app.ts": source}, "addition": code}),
    )


def test_duplicate_method_body_is_rejected(tmp_path):
    source = """
    class TwitchComponent {
      ngOnInit() {}
      loadStatus() { this.status.set(status); if (status) void this.loadTopGames(); }
      const status = await this.bridge.twitchStatus();
      this.status.set(status);
      }
    }
    """
    result = check(tmp_path, "implementer", source)
    assert result.returncode != 0
    assert "duplicate method body" in result.stderr


@pytest.mark.parametrize("wrapped", [False, True])
def test_minting_contract_is_independent_of_connection(tmp_path, wrapped):
    tests = """
      it('pending', async () => {
        await build({twitchStatus: vi.fn().mockResolvedValue(status({
          configured:true, canMint:false, connected:false, needsAuthorization:true
        }))});
        expect(bridge.twitchTopGames).not.toHaveBeenCalled();
      });
      it('mint', async () => {
        await build({twitchStatus: vi.fn().mockResolvedValue(status({
          configured:true, canMint:true, connected:false, needsAuthorization:false
        }))});
        expect(bridge.twitchTopGames).toHaveBeenCalledWith(12);
      });
    """
    if wrapped:
        tests = "describe('startup', () => {\n" + tests + "\n});"
    wrong = tests.replace("toHaveBeenCalledWith(12)", "not.toHaveBeenCalled()")
    rejected = check(tmp_path, "qa", wrong, wrong)
    assert rejected.returncode != 0
    assert "Wrong expectation for canMint=true" in rejected.stderr
    approved = check(tmp_path, "qa", tests, tests)
    assert approved.returncode == 0, approved.stderr
