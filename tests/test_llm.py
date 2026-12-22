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
    monkeypatch.setattr(router, "chat_model", lambda role, temperature=0.2, request_timeout=60: model)

    output = router.invoke(role="planner", prompt="test", retries=1)

    assert output == "hello from model"
    assert model.calls == 2


def test_invoke_handles_list_content(monkeypatch) -> None:
    router = _router()
    monkeypatch.setattr(
        router, "chat_model", lambda role, temperature=0.2, request_timeout=60: ListContentModel()
    )

    output = router.invoke(role="planner", prompt="test")

    assert "line one" in output
    assert "line two" in output


def test_invoke_reports_missing_model_in_ollama(monkeypatch) -> None:
    router = _router()
    monkeypatch.setattr(
        router, "chat_model", lambda role, temperature=0.2, request_timeout=60: ErrorModel("model not found")
    )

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


def test_timeout_is_passed_to_client_not_chat_kwarg() -> None:
    router = _router()
    model = router.chat_model(role="planner", request_timeout=42)

    assert model.client_kwargs == {"timeout": 42}


def test_chat_model_caps_context_and_reply_length() -> None:
    router = _router()

    model = router.chat_model(role="planner")

    assert model.num_ctx == 8192
    assert model.num_predict == 1024
    assert model.reasoning is False


def test_request_timeout_type_error_is_not_called_a_timeout() -> None:
    message = ModelRouter._diagnose_error(
        TypeError("Client.chat() got an unexpected keyword argument 'request_timeout'"),
        "triage",
    )

    assert "Timed out" not in message
    assert "request_timeout" in message


def test_builders_use_a_patch_schema_with_verbatim_edits():
    router = _router()
    for role in ("implementer", "fixer"):
        router.config.ollama.models[role] = "local"
        schema = router.chat_model(role).format
        assert schema["required"] == ["summary", "edits"]
        assert schema["$defs"]["SourceEdit"]["required"] == ["path", "find", "replace"]
    assert router.chat_model("planner").format is None


class FixedModel:
    def __init__(self, content: str) -> None:
        self.content = content
        self.calls = 0

    def invoke(self, prompt: str, request_timeout: int = 60, **options) -> SimpleNamespace:
        self.calls += 1
        return SimpleNamespace(content=self.content)


def test_invoke_switches_to_fallback_model_after_primary_error(monkeypatch) -> None:
    router = _router()
    router.config.ollama.fallbacks["planner"] = ["fallback:latest"]
    fallback = FixedModel("fallback answer")
    created: list[str] = []

    monkeypatch.setattr(
        router,
        "chat_model",
        lambda role, temperature=0.2, request_timeout=60: ErrorModel("model not found"),
    )

    def fake_create(role, model_name, temperature, request_timeout):
        created.append(model_name)
        return fallback

    monkeypatch.setattr(router, "_create_chat_model", fake_create)

    output = router.invoke(role="planner", prompt="test", retries=0)

    assert output == "fallback answer"
    assert created == ["fallback:latest"]
    events = router.drain_events()
    assert any(
        event["event"] == "switch"
        and event["from"] == "qwen3.5:latest"
        and event["to"] == "fallback:latest"
        for event in events
    )
    assert router.drain_events() == []


def test_invoke_switches_model_when_validation_fails(monkeypatch) -> None:
    from agentic_dev_team.quality import Review

    router = _router()
    router.config.ollama.models["reviewer"] = "primary:latest"
    router.config.ollama.fallbacks["reviewer"] = ["fallback:latest"]
    primary = FixedModel("not json")
    fallback = FixedModel(
        '{"decision": "approve", "coverage": "approve", "feedback": "ok"}'
    )
    monkeypatch.setattr(
        router,
        "chat_model",
        lambda role, temperature=0.2, request_timeout=60: primary,
    )
    monkeypatch.setattr(
        router,
        "_create_chat_model",
        lambda role, model_name, temperature, request_timeout: fallback,
    )

    output = router.invoke(
        role="reviewer", prompt="review", retries=1, validate=Review.model_validate_json
    )

    assert "approve" in output
    assert primary.calls == 2
    assert fallback.calls == 1
    assert any(event["event"] == "switch" for event in router.drain_events())


def test_model_chain_keeps_order_and_skips_duplicates() -> None:
    router = _router()
    router.config.ollama.models["planner"] = "primary:latest"
    router.config.ollama.fallbacks["planner"] = ["primary:latest", "b:latest", "c:latest", "b:latest"]

    assert router.model_chain("planner") == ["primary:latest", "b:latest", "c:latest"]
    assert router.model_chain("missing") == []


def test_invoke_uses_configured_role_temperature(monkeypatch) -> None:
    router = _router()
    router.config.ollama.temperatures["planner"] = 0.7
    seen: list[float] = []

    def fake_chat(role, temperature=0.2, request_timeout=60):
        seen.append(temperature)
        return FixedModel("ok")

    monkeypatch.setattr(router, "chat_model", fake_chat)

    assert router.invoke(role="planner", prompt="test") == "ok"
    assert seen == [0.7]
