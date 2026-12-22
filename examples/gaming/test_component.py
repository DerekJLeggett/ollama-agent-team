"""Run the focused Angular component suite in both the baseline and candidate."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def main() -> int:
    os.environ.update(NG_CLI_ANALYTICS="false", NG_BUILD_MAX_WORKERS="2", NO_COLOR="1")
    os.chdir("frontend")
    if not Path("node_modules").exists():
        deps = Path(os.environ["QA_DEPS"]).resolve(strict=True)
        if os.name == "nt":
            subprocess.run(
                ["powershell.exe", "-NoProfile", "-Command",
                 "New-Item -ItemType Junction -Path node_modules -Target $env:QA_DEPS -ErrorAction Stop | Out-Null"],
                check=True,
            )
        else:
            Path("node_modules").symlink_to(deps, target_is_directory=True)
    spec = "src/app/components/twitch/twitch.component.spec.ts"
    with tempfile.NamedTemporaryFile(mode="w", suffix=".json", dir=".", delete=False) as config:
        json.dump({"extends": "./tsconfig.spec.json", "include": [
            "src/**/*.d.ts", spec, "src/test-setup.ts"
        ]}, config)
    try:
        result = subprocess.run([
            "node", "node_modules/@angular/cli/bin/ng.js", "test", "--watch=false",
            "--include=" + spec, "--ts-config=" + Path(config.name).name,
        ], stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if os.getenv("QA_LOG"):
            with Path(os.environ["QA_LOG"]).open("ab") as log:
                log.write((str(Path.cwd()) + "\n").encode() + result.stdout)
        sys.stdout.buffer.write(result.stdout)
        return result.returncode
    finally:
        Path(config.name).unlink()


if __name__ == "__main__":
    sys.exit(main())
