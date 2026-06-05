# First Delivery Task: Real Ollama-Backed Agent Loop

## Goal

Replace placeholder workflow behavior with real Ollama-powered role execution while preserving the branch/PR governance flow.

## Scope

- Implement real model invocation in the workflow path for planner, implementer, reviewer, and fixer roles.
- Keep model routing configurable through `config/defaults.yaml`.
- Add guardrails for max iterations and graceful failure handling.
- Keep current CLI UX (`agent-team run`, `agent-team doctor`) stable.

## Acceptance Criteria

- `agent-team run --task "..."` performs at least one full role loop using live Ollama responses.
- Clear error output is shown if Ollama is unreachable or a model is missing.
- Existing tests pass, and at least one new test covers the live-call plumbing boundary (mocked transport).
- CI remains green on PR.

## Suggested Implementation Plan

1. Add an Ollama client adapter in the runtime layer.
2. Replace stub response generation in workflow steps with routed model calls.
3. Add retry/timeouts and response validation.
4. Add tests for routing and failure paths.
5. Update docs with troubleshooting and model prerequisites.

## Validation Commands

```bash
python -m pytest -q
docker compose run --rm agent-team agent-team doctor
agent-team run --task "Implement the first real Ollama-backed loop"
```
