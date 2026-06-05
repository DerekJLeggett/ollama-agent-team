from types import SimpleNamespace

from agentic_dev_team.config import AppConfig, OllamaSettings, WorkflowSettings
from agentic_dev_team.llm import ModelRouter


class FlakyModel:
    def __init__(self) -> None:
        self.calls = 0

    def invoke(self, prompt: str, request_timeout: int = 60) -> SimpleNamespace:
        self.calls += 1
        if self.calls == 1:
            raise RuntimeError("temporary failure")
        return SimpleNamespace(content="hello from model")


class ListContentModel:
    def invoke(self, prompt: str, request_timeout: int = 60) -> SimpleNamespace:
        return SimpleNamespace(content=[{"text": "line one"}, "line two"])


class ErrorModel:
    def __init__(self, message: str) -> None:
        self.message = message

    def invoke(self, prompt: str, request_timeout: int = 60) -> SimpleNamespace:
        raise RuntimeError(self.message)


def _router() -> ModelRouter:
    config = AppConfig(
        ollama=OllamaSettings(
            base_url="http://localhost:11434",
            models={"planner": "qwen3.5:latest"},
        ),
        workflow=WorkflowSettings(
            max_iterations=1,
            max_files_per_patch=1,
            test_commands=["python -c \"print('ok')\""],
            smoke_commands=["python -c \"print('ok')\""],
            deploy_commands=["python -c \"print('ok')\""],
        ),
    )
    return ModelRouter(config)


def test_invoke_retries_once(monkeypatch) -> None:
    router = _router()
    model = FlakyModel()
    monkeypatch.setattr(router, "chat_model", lambda role, temperature=0.2: model)

    output = router.invoke(role="planner", prompt="test", retries=1)

    assert output == "hello from model"
    assert model.calls == 2


def test_invoke_handles_list_content(monkeypatch) -> None:
    router = _router()
    monkeypatch.setattr(router, "chat_model", lambda role, temperature=0.2: ListContentModel())

    output = router.invoke(role="planner", prompt="test")

    assert "line one" in output
    assert "line two" in output


def test_invoke_reports_missing_model_in_ollama(monkeypatch) -> None:
    router = _router()
    monkeypatch.setattr(router, "chat_model", lambda role, temperature=0.2: ErrorModel("model not found"))

    try:
        router.invoke(role="planner", prompt="test")
    except RuntimeError as exc:
        assert "not found in Ollama" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError for missing model")


def test_invoke_rejects_invalid_base_url() -> None:
    router = _router()
    router.config.ollama.base_url = "localhost:11434"

    try:
        router.invoke(role="planner", prompt="test")
    except RuntimeError as exc:
        assert "Invalid OLLAMA_BASE_URL" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError for invalid base URL")
