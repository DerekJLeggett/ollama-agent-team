# Ollama Agent Team

A local agentic software development workspace that uses Ollama for model inference and a small role-based workflow to plan, implement, test, fix, and deploy changes iteratively.

## What this starter includes

- LangGraph-ready orchestration scaffold
- Ollama model routing config for a lightweight local GPU setup
- Iterative test/fix loop with task limits
- Docker Compose for running the agent runtime while using host Ollama
- Basic test scaffolding

## Recommended hardware profile

This starter is tuned for an NVIDIA GPU with 8 GB VRAM and 16 GB system RAM. Start with 7B or smaller quantized models for the coder/reviewer loop.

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

7. Run the agent CLI:

```bash
agent-team run --task "Work on api and thedoreyclient in the parent RSS folder" --workspace-path ..
```

8. Run tests in Docker (parity path):

```bash
docker compose run --rm agent-team python -m pytest -q
```

## Ollama base URL notes

- Host execution (recommended for local dev): `http://localhost:11434`
- Docker Compose execution: `http://host.docker.internal:11434`

The included `docker-compose.yml` is configured for host Ollama and does not start an Ollama container.
The container mounts the parent RSS repo at `/rss` so the agent can target `api` and `thedoreyclient`.

## Troubleshooting

- Invalid base URL: set `OLLAMA_BASE_URL` to a full URL like `http://localhost:11434`.
- Connectivity errors/timeouts: verify Ollama is running and reachable from your execution environment.
- Model not found: run `ollama list` and update `config/defaults.yaml` to installed model IDs.

## Project layout

- `src/agentic_dev_team/` core orchestration code
- `config/defaults.yaml` model and workflow defaults
- `tests/` starter tests
- `docker-compose.yml` local service stack

## RSS Targeting

- Default workflow focus paths are `api` and `thedoreyclient`.
- Host run target: use `--workspace-path ..` from `ollama-agent-team`.
- Docker run target: use `--workspace-path /rss`.

## Next steps

- Wire your real repo into the `workspace_path` setting
- Replace the example deploy/test commands in `config/defaults.yaml`
- Expand the review and fixer prompts with your repo-specific rules
