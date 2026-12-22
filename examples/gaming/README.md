# Gaming startup regression

This example targets theDorey at commit `71275dd`. It uses a task-specific acceptance contract. A public Twitch client awaiting authorization must skip the startup call. A confidential client can mint a token and must fetch 12 games even without an existing connection. The backend implements this distinction in `frontend/src-tauri/src/twitch.rs`.

Use a clean clone with no remotes and matching dependencies installed or linked at `frontend/node_modules`. Start from the agent-team repository with the editable Python package installed, Playwright Chromium available, and local Ollama running. The default models are Llama 3.1 8B for implementation and Qwen 3.5 4B for planning, QA, review and alternate patch attempts.

```powershell
python examples/gaming/run.py build/dorey-auto examples/gaming/test_component.py
```

The runner starts a local branch and disables deployment, publishing and live smoke checks. It checks candidate syntax and test assertions before writing, then type-checks production changes against the Angular application configuration. The QA check expects two Vitest cases using the existing build helper. It accepts a single optional describe wrapper. Equivalent test styles can require a different checker.

The component runner links installed dependencies into temporary baseline clones and limits Angular compilation to the Twitch spec and setup files. This avoids unrelated test compilation errors. The clone isolates tracked files, not operating-system access. Run trusted projects only. Test logs go beside the clone in a file ending in `.tests.log`.

After a passing run, build locally and check the browser route with simulated LAN responses.

```powershell
Push-Location build/dorey-auto/frontend
node node_modules/@angular/cli/bin/ng.js build --configuration development --source-map=false
Pop-Location
python examples/gaming/browser.py build/dorey-auto
```

The browser check uses intercepted requests for a local build. It covers a client awaiting authorization, a client that can mint tokens, an authorized client, missing configuration and an unavailable status lookup on desktop and mobile.
