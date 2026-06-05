# Second Delivery Task: Developer Experience and Reliability Hardening

## Goal

Harden local developer workflow so validation commands are consistent between host and Docker runs, with zero manual dependency steps.

## Scope

- Ensure test tooling is available in the Docker runtime path used by CI-equivalent local commands.
- Add a dedicated command path for running tests in container without ad-hoc package installs.
- Improve error messaging for common runtime failures:
  - missing model
  - Ollama connectivity timeout
  - invalid base URL
- Keep existing branch/PR governance flow unchanged.

## Acceptance Criteria

- `docker compose run --rm agent-team python -m pytest -q` works without manual `pip install` steps.
- `agent-team run --task "..."` reports actionable guidance for connectivity/model errors.
- Existing tests pass, and at least one new test covers improved error messaging.
- CI remains green on PR.

## Suggested Implementation Plan

1. Update packaging/build config to include required dev test tooling for containerized validation path.
2. Add/adjust task definitions for container test command parity.
3. Refine exceptions and user-facing report text in workflow/model router.
4. Add tests for improved diagnostics.
5. Update README troubleshooting section.

## Validation Commands

```bash
python -m pytest -q
docker compose run --rm agent-team python -m pytest -q
docker compose run --rm agent-team agent-team doctor
agent-team run --task "Validate hardened developer workflow"
```
