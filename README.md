# Ollama Agent Team

A local agentic software development workspace that uses Ollama for model inference and a small role-based workflow to plan, patch, review, test, fix, and deploy changes iteratively.

It is a separate repo. It drives a target checkout from outside; it does not live inside the target repo.

## What this starter includes

- Role loop over Ollama: planner, implementer, reviewer, fixer
- Code context: files under `target_paths` that match words from the task, plus optional `--file` picks
- Patch step: the implementer and fixer return JSON edits (`find`/`replace`), tested before they are applied
- Git branch flow: the loop needs a clean tree, creates `agent/<UTC timestamp>`, applies and commits each patch
- Test step: runs theDorey's `scripts/ci-local.sh`; a failed test goes back to the fixer for the next iteration
- A low-risk `triage` command that reads theDorey nightly regression reports
- Docker Compose for running the agent runtime while using host Ollama
- Basic test scaffolding

## Recommended hardware profile

This starter is tuned for an NVIDIA GPU with 8 GB VRAM and 16 GB system RAM. Start with 7B or smaller instruct models for the coder/reviewer loop.

Do not use a `-base` model for the role models. Base models do not stop on their own. Do not use a thinking model unless thinking is off; the client sets `reasoning=False`.

## Quick start

1. Install Python 3.11+
2. Install Docker Desktop or Docker Engine
3. Install Ollama locally and make sure it is running
4. Install dependencies:

```bash
pip install -e ".[dev]"
```

5. Copy `.env.example` to `.env` if you want to override defaults
6. Validate Ollama is reachable:

```bash
ollama list
```

7. Run the agent CLI against theDorey (the default `workspace_path` is `../dorey-htpc`):

```bash
agent-team doctor                     # Ollama, models, workspace state
agent-team plan --task "..."           # plan only: no branch, no edits, no tests
agent-team triage
agent-team test-agent --report run1.log --report run2.log   # process advice
agent-team explore --url http://192.168.1.238:8780 --max-pages 12 --screenshots
agent-team explore --url http://192.168.1.238:8780 --click --clicks-per-page 3
agent-team explore --url http://192.168.1.238:8780/feeds --content-selector .rss-reader --viewport 1280x720
agent-team explore-compare --old old/report.json --new new/report.json
agent-team play-drive --url http://192.168.1.238:8780/drive --city Phoenix --seconds 45 --screenshots
agent-team play-drive-multi --url http://192.168.1.238:8780/drive --city Phoenix --players 2 --seconds 40 --screenshots
agent-team play-drive-model --room ws://192.168.1.238:8782 --players 2 --modes drive,fly --controllers model,script --seconds 30

agent-team drive-compare --old old/drive-report.json --new new/drive-report.json
agent-team run --task "Describe the change to make in theDorey"
agent-team run --task "..." --file frontend/src/app/app.ts
agent-team run --task "Fix the failing test" --test-output failing.log
agent-team run --task "..." --push        # push the branch after checks pass
agent-team run --task "..." --pr          # push and open a PR with gh
agent-team run --task "..." --allow-test-edits   # allow edits to test files for this run
```

The `run` command exits 0 only when the run status is `passed`.

8. Run tests in Docker (parity path):

```bash
docker compose run --rm agent-team python -m pytest -q
```

## Doctor and plan

`agent-team doctor` checks the Ollama URL, lists any configured role model that is not installed, and shows the workspace state (`clean`, `dirty (uncommitted changes)`, `not a git repo` or `missing`).

`agent-team plan --task "..."` gathers the same code context as `run`, asks only the planner, and prints the context file names and the plan. It works on a dirty tree and changes nothing: no branch, no edit, no test.

## TheDorey targeting

`config/defaults.yaml` points at the sibling `dorey-htpc` checkout:

| Setting | Value |
|---|---|
| `workspace_path` | `../dorey-htpc` (override with `WORKSPACE_PATH`) |
| `target_paths` | `frontend/src`, `frontend/src-tauri/src`, `scripts` |
| `test_commands` | `bash scripts/ci-local.sh` |
| `smoke_commands` | `curl -fsS -o /dev/null http://192.168.1.238:8780/` |
| `deploy_commands` | empty by default |

The loop calls theDorey's own scripts. It does not copy them.

Deploy to `minime` is off until the edit loop is trusted. To let the loop deploy
after its checks pass, add this under `workflow` in `config/defaults.yaml`:

```yaml
  deploy_commands:
    - THEDOREY_DEPLOY_HOST=minime THEDOREY_DEPLOY_DIR=dorey-htpc THEDOREY_DEPLOY_PACKAGE=server bash scripts/deploy-headless.sh
```

## How a run works

For each iteration:

1. Gather code context. The loop scans files under `target_paths`, skips build and dependency folders, and picks up to 5 files whose path or text matches task words. `--file` paths are added first. The text budget is 12,000 characters.
2. `planner` writes a short plan.
3. `implementer` (iteration 1) or `fixer` (later iterations, with the last test output) returns JSON edits. `--test-output <file>` seeds the last test output for iteration 1:

   ```json
   {"summary": "one sentence", "edits": [{"path": "frontend/src/app/x.ts", "find": "exact text", "replace": "new text"}]}
   ```

4. The loop checks each edit: path inside `target_paths`, file exists, `find` matches exactly once, at most `max_files_per_patch` files. It also refuses edits to test files (`test_*`, `*_test.py`, `*.spec.*`, `*.test.*`, or files under `tests/`, `e2e/`, `spec/`, `specs/`) unless `allow_test_edits: true` (`ALLOW_TEST_EDITS=1`) or you pass `--allow-test-edits`. Then it writes the files, keeping their line endings. If the JSON is bad or an edit does not apply, the builder is asked again with the error text (`patch_retries`, default 1 extra try). Nothing is written until every edit passes the checks.
5. The loop commits the changed files on the branch. It adds a fallback git identity only when the repo has no `user.email`.
6. `reviewer` reads the edits, their summary, and the committed diff (first and last 3,000 characters), and reports risks. It does not edit. Long test output is cut to 4,000 characters, keeping both the start and the end so the failure lines stay visible.
7. The loop runs `test_commands`. On pass it runs `deploy_commands` then `smoke_commands`, and returns `passed`. On fail it saves the output for the next iteration.

The planner and builder prompts tell the model to fix the root cause and not to change test expectations to match wrong output unless the task asks for it.

The loop does not push or open a PR unless you pass `--push` or `--pr`. `--pr` needs the `gh` command and an authenticated GitHub login; it opens the PR against the repo's default branch. The default models use `llama3.1:8b` for `implementer` and `fixer`, `qwen3.5:4b` for `planner`, `reviewer` and `test_agent`, and `llama3.2:3b` for `triage`. It stops with these statuses on failure:
`not_a_git_repo`, `dirty_workspace`, `branch_failed`, `git_failed`, `llm_failed`, `patch_failed`, `no_patch`, `deploy_failed`, `smoke_failed`, `push_failed`, `pr_failed`, `failed`.

The loop needs a clean working tree. It refuses to run when there are uncommitted changes, so its patch never mixes with your own work.

## Exploratory browser tester

`agent-team explore --url <start>` opens the running app in headless Chromium (Playwright). It follows same-origin links from the start page up to `--max-pages` and `--max-depth`, measures each page, and writes a report. By default it clicks nothing, skips asset links, external links and link paths with `logout`, `delete`, `remove`, `reset` or `drop`.

With `--click`, it also presses up to `--clicks-per-page` visible controls that only change what is shown: `role="tab"`, `<summary>` (details) and `[aria-expanded]`. It skips `aria-haspopup` controls (dialogs and menus) and labels with `logout`, `delete`, `remove`, `reset` or `drop`. It never presses other buttons. For each press it records the label, URL change, text/button change, and any new console errors or failed requests. A press that navigates ends presses on that page. If the browser cannot click a control, that is a `warn` `click-failed` finding, not an app error; page console/page errors after a successful click are `error` `click-error` findings.

For each page it records: status, title, load time, console errors, page errors, failed requests (HTTP 400+ or failed), button count, buttons with no name/`aria-label`/`title` (from `textContent`, so hidden buttons with text count as named), images without `alt`, sideways overflow, page height against the viewport, and a short text sample. `--viewport WIDTHxHEIGHT` sets the browser size (default `1280x720`).

`--viewports 1280x720,390x844` runs the crawl once per size and writes one report with every page. The page table shows each page's size, and when there is more than one size each finding message ends with `(at WIDTHxHEIGHT)`. Screenshots are named `screens/page-WIDTHxHEIGHT-NN.png`.

Layout usage findings:

- `layout-scrolls-y` (warn): page height is more than the viewport plus 16 px, so content below the fold needs scrolling.
- With `--content-selector <css>`, the explorer measures the first element that matches on each page: `content-missing` (warn) if none matches, `content-overflow` (warn) if its box goes past the right or bottom edge of the viewport, and `content-underuse` (warn) if its box covers less than 50% of the viewport area.

Rule findings (`error` / `warn`) are written next to the page table. The `explorer` model (`qwen3.5:4b`) then gives up to 5 recommendations from those facts. Output goes to `explore-out/<UTC stamp>/report.json` and `report.md`; `--screenshots` adds `screens/page-NN.png` (or `page-WIDTHxHEIGHT-NN.png` with `--viewports`) and a Screenshots section with relative image links in `report.md`. `--no-model` skips the model call. The command exits 1 when any `error` finding exists, 0 otherwise.

`agent-team explore-compare --old <report.json> --new <report.json>` lists findings that are new in the newer report, findings that are fixed since the older report, and pages added or gone. Findings match on kind, URL and message. Exit 1 when a new `error` finding exists. `--out <file>` writes the diff as JSON.

### Game-playing drive agent

`agent-team play-drive --url <drive page>` plays the Street drive game (`/drive`) as a player in headless Chromium. It reads the Controls sheet if present, picks `--city` (default `Phoenix`) and presses `#drive-start-solo-drive` (`--mode fly` presses `#drive-start-solo-fly`), waits for `#drive-hud` and `.drive-page--immersive`, then holds the default keys through a fixed script (W accelerate, W+A/W+D steer, S brake, J jump, Space fire) for `--seconds` (default 45). It presses only those keys and Escape to close the controls sheet.

Every 250 ms it samples the HUD: speed (`mph`, reverse reads `R`), heading, altitude, slip, collision, the over-limit warning, crash impact speed, action notes (`Paintball fired`, `Hop!`, `Hop needs N mph`), coordinates, HUD text, and the browser frame rate from `requestAnimationFrame`. `--screenshots` saves `screens/drive-01-start.png`, `drive-02-mid.png` and `drive-03-end.png`. It writes `drive-report.json` and `drive-report.md` to `explore-out/<UTC stamp>/`, with metrics (max/avg speed, distance, heading change, altitude range, slip, collisions, over-limit samples, max impact speed, action notes, headless fps), input-segment results, a timeline, HUD and controls text, findings and screenshots.

Findings: `drive-start-failed`, `drive-console-error`, `drive-page-error` (error); `drive-failed-request`, `drive-slow-start` (over 15 s), `drive-no-movement`, `drive-steering-no-effect`, `drive-braking-no-effect` (warn). Aborted requests (`net::ERR_ABORTED`) are ignored. The `explorer` model then gives up to 8 recommendations for playability, fun, mechanics, graphics, immersion, controls and HUD; it is told the frame rate comes from headless software rendering and must not be treated as GPU speed. `--no-model` skips the call. Exit 1 when any error finding exists.

`agent-team play-drive-multi --url <drive page>` tests the multiplayer room. It opens `--players` separate headless browser contexts (default 2) with a mix of rides: by default player 1 drives and player 2 flies (player 3 drives, player 4 flies, and so on). `--modes drive,fly` sets the rides per player. Player 1 picks the city and joins from the landing card, and starts a solo drive or solo flight first only if the room has no street; the other players press `#drive-start-melee-drive` or `#drive-start-melee-fly` from the landing card. After every scoreboard lists all joined players, driving pages hold the car script and flying pages hold the plane script (descend to the 12 m floor, fly, fire) for `--seconds` (default 45). It samples each HUD, the room status, scoreboard names, rides and points, and paintball hit feed, records speed, distance, collisions, impact speed, over-limit warnings, scoreboard player counts, the gap between players 0 and 1, and cross-mode hits (a Pilot and a Driver in one hit-feed row), and saves three screenshots per player with `--screenshots`. At the end, unless `--no-leave-check` is given, the last player clicks `Leave room` and the agent checks that the remaining scoreboard drops that player. It writes `drive-multiplayer-report.json` and `drive-multiplayer-report.md` to `explore-out/<UTC stamp>/`, including room metrics, per-player metrics, input segments, the combined timeline, room/HUD/scoreboard text, findings and model recommendations. Findings include `drive-mp-no-cross-mode-hits`, `drive-mp-no-points` and `drive-mp-mode-mismatch` in a mixed room. Exit 1 when an error finding exists.

`agent-team play-drive-model --room <room websocket>` plays the room with no browser: each player is a websocket client that joins the room, reads the room snapshots, and sends room inputs. A `model` player asks the local Ollama model (default: the `explorer` role model, thinking off, 30-token cap, temperature 0) for the next key hold after each state. The state is one line of facts: `distance_to_target_m`, `speed_mph`, `altitude_m`, `target_altitude_m`, `can_hit` (yes when a ball arc can reach a target inside the 38 m range). The system prompt gives the key names and a short `Rule N: if ..., reply '...'` list for the ride: the car drives ahead from the start, brakes inside 38 m and lets its roof turret radar fire; the plane descends to 15 m or less, flies into 38 m and fires with Space. The agent does not pick the action; it asks the model and uses the reply. A reply that is not a valid key line is replaced by a safe `none` hold and counted as a fallback; with no other player in the room the player waits without a model call. Every reply is checked against the key whitelist and clamped to `--min-hold-ms` 150 to `--max-hold-ms` 3000. Keys are released after each hold, so the room coasts while the next model call runs (about 1 s). A `script` player sends the same key holds as the browser play script. Options: `--players`, `--modes drive,fly`, `--controllers model,script` (default all model), `--names`, `--seconds`, `--model`, `--ollama-url`, `--out`. It writes `drive-model-report.json` and `drive-model-report.md` with scores, hits, cross-ride hits, per-player decisions (state, reply, delay, speed and distance before and after) and findings `drive-model-not-joined` and `drive-model-player-error` (error); `drive-model-fallback`, `drive-model-no-cross-mode-hits` and `drive-model-no-points` (warn). Exit 1 when an error finding exists.

`drive-compare` also reads `drive-multiplayer-report.json` files. `agent-team drive-compare --old <drive-report.json> --new <drive-report.json>` lists metric changes and new or fixed findings. Exit 1 when a new error finding exists.

Playwright is an optional extra:

```bash
pip install -e ".[dev,explore]"
python -m playwright install chromium
```

## Test agent (process review)

`agent-team test-agent --report <log> [--report <log> ...]` reads one or more run logs or reports and asks the `test_agent` model for up to 5 concrete workflow improvements. Each item names the problem seen in the report, the recommendation, and where to change it (prompt, context, patch handling, test handling, model/config, or docs). It is read-only and sends at most 10,000 characters per report, keeping the start and end. It does not edit code or change config.

## Triage regressions

`agent-team triage` reads the reports that theDorey nightly sweeps write:

- `parity-out/regressions.md`
- `lineup-out/regressions.md`
- `frontend/explore-out/*/regressions.md` (skips `model-runs`)

It sends the text to the `triage` model and prints a likely cause and first fix
for each failure. Add extra reports with `--report <path>` (repeatable). It only
reads and suggests; it does not edit files or deploy.

## Current limits

- The roles only see the gathered files (budget 12,000 characters). They do not read the whole repo or run commands.
- Small models give generic advice. Check every patch before you use it.
- The loop retries a bad patch `patch_retries` times, then stops with `patch_failed`.
- `--push` and `--pr` publish to `origin`; check the branch before you use them.
- The loop commits on a local branch and does not push or open a PR.

## Ollama base URL notes

- Host execution (recommended for local dev): `http://localhost:11434`
- Docker Compose execution: `http://host.docker.internal:11434`

The included `docker-compose.yml` is configured for host Ollama and does not start an Ollama container.
The container mounts `../dorey-htpc` at `/work/dorey-htpc` and sets `WORKSPACE_PATH` to that path.

The client sets `num_ctx: 8192`, `num_predict: 1024`, and `reasoning=False` (thinking off). Each call has a 180-second timeout for cold model loads.

## Troubleshooting

- Invalid base URL: set `OLLAMA_BASE_URL` to a full URL like `http://localhost:11434`.
- Connectivity errors/timeouts: verify Ollama is running and reachable from your execution environment.
- Model not found: run `ollama list` and update `config/defaults.yaml` to installed model IDs.
- Empty response from a role: the model spent its tokens on hidden thinking. Keep `reasoning=False` or use a non-thinking model.
- Endless reply: you picked a `-base` model. Use an instruct model.

## Project layout

- `src/agentic_dev_team/` core orchestration code (`cli.py`, `config.py`, `context.py`, `diagnostics.py`, `explore.py`, `llm.py`, `patches.py`, `retro.py`, `triage.py`, `workflow.py`)
- `config/defaults.yaml` model and workflow defaults
- `tests/` starter tests
- `docker-compose.yml` local service stack
