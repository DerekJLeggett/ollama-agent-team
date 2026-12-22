from __future__ import annotations

from collections.abc import Callable
import re
import time
from typing import Any
from urllib.parse import urlparse

from langchain_ollama import ChatOllama

from .config import AppConfig, role_model_chain
from .quality import RegressionTest, Review, SourcePatch

ROLE_SCHEMAS = {
    "implementer": SourcePatch,
    "fixer": SourcePatch,
    "patch_retry": SourcePatch,
    "qa": RegressionTest,
    "reviewer": Review,
}


class ModelRouter:
    def __init__(self, config: AppConfig):
        self.config = config
        self.events: list[dict[str, Any]] = []

    def model_chain(self, role: str) -> list[str]:
        """Primary model for the role, then any fallback models in order."""
        return role_model_chain(
            self.config.ollama.models, self.config.ollama.fallbacks, role
        )

    def temperature_for(self, role: str) -> float:
        return self.config.ollama.temperatures.get(role, 0.2)

    def _create_chat_model(
        self,
        role: str,
        model_name: str,
        temperature: float,
        request_timeout: int,
    ) -> ChatOllama:
        schema = ROLE_SCHEMAS.get(role)
        return ChatOllama(
            format=schema.model_json_schema() if schema else None,
            model=model_name,
            base_url=self.config.ollama.base_url,
            temperature=temperature,
            reasoning=False,
            num_ctx=self.config.ollama.num_ctx,
            num_predict=self.config.ollama.num_predict,
            client_kwargs={"timeout": request_timeout},
        )

    def chat_model(self, role: str, temperature: float = 0.2, request_timeout: int = 60) -> ChatOllama:
        model_name = self.config.ollama.models.get(role)
        if not model_name:
            raise KeyError(f"No model configured for role: {role}")
        return self._create_chat_model(role, model_name, temperature, request_timeout)

    def drain_events(self) -> list[dict[str, Any]]:
        """Return model call events since the last drain and clear the list."""
        events = self.events
        self.events = []
        return events

    def invoke(
        self,
        role: str,
        prompt: str,
        *,
        temperature: float | None = None,
        retries: int = 1,
        request_timeout: int = 60,
        response_schema: dict[str, Any] | None = None,
        validate: Callable[[str], Any] | None = None,
    ) -> str:
        self._validate_base_url(self.config.ollama.base_url)
        chain = self.model_chain(role)
        if not chain:
            raise RuntimeError(
                f"Missing model configuration for role '{role}'. "
                "Set the role model in config/defaults.yaml under ollama.models."
            )
        resolved_temperature = (
            self.temperature_for(role) if temperature is None else temperature
        )

        attempts = retries + 1
        last_error: Exception | None = None
        last_message = ""
        total_attempts = 0

        for index, model_name in enumerate(chain):
            try:
                if index == 0:
                    model = self.chat_model(
                        role=role,
                        temperature=resolved_temperature,
                        request_timeout=request_timeout,
                    )
                else:
                    model = self._create_chat_model(
                        role, model_name, resolved_temperature, request_timeout
                    )
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                last_message = self._diagnose_error(exc=exc, role=role)
                self.events.append(
                    {
                        "role": role,
                        "model": model_name,
                        "event": "error",
                        "error": last_message,
                        "seconds": 0.0,
                    }
                )
                if index + 1 < len(chain):
                    self._record_switch(role, model_name, chain[index + 1], last_message)
                continue

            for _ in range(attempts):
                total_attempts += 1
                started = time.monotonic()
                try:
                    options = {"format": response_schema} if response_schema else {}
                    response = model.invoke(prompt, **options)
                    content = self._extract_content(response).strip()
                    if not content:
                        raise ValueError(f"Empty response from role '{role}'")
                    if validate is not None:
                        validate(content)
                    self.events.append(
                        {
                            "role": role,
                            "model": model_name,
                            "event": "ok",
                            "seconds": round(time.monotonic() - started, 2),
                        }
                    )
                    return content
                except Exception as exc:  # noqa: BLE001
                    last_error = exc
                    last_message = self._diagnose_error(exc=exc, role=role)
                    self.events.append(
                        {
                            "role": role,
                            "model": model_name,
                            "event": "error",
                            "error": last_message,
                            "seconds": round(time.monotonic() - started, 2),
                        }
                    )
            if index + 1 < len(chain):
                self._record_switch(role, model_name, chain[index + 1], last_message)

        if last_error is None:
            raise RuntimeError(f"Ollama call failed for role '{role}' with unknown error")
        raise RuntimeError(
            f"{last_message} (attempts={total_attempts}, base_url={self.config.ollama.base_url})"
        ) from last_error

    def _record_switch(self, role: str, old: str, new: str, reason: str) -> None:
        self.events.append(
            {
                "role": role,
                "event": "switch",
                "from": old,
                "to": new,
                "reason": reason,
            }
        )

    @staticmethod
    def _validate_base_url(base_url: str) -> None:
        parsed = urlparse(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise RuntimeError(
                f"Invalid OLLAMA_BASE_URL '{base_url}'. Expected format like http://localhost:11434"
            )

    @staticmethod
    def _diagnose_error(exc: Exception, role: str) -> str:
        message = str(exc)
        lowered = message.lower()

        if "model" in lowered and "not found" in lowered:
            return (
                f"Configured model for role '{role}' was not found in Ollama. "
                "Run 'ollama list' and update config/defaults.yaml to an installed model."
            )

        if re.search(r"timed out|\btimeout\b|readtimeout|connecttimeout", lowered):
            return (
                f"Timed out talking to Ollama for role '{role}'. "
                "Verify Ollama is running and OLLAMA_BASE_URL points to a reachable host/port."
            )

        connectivity_hints = (
            "connection refused",
            "failed to establish",
            "name or service not known",
            "nodename nor servname",
            "getaddrinfo",
            "connection error",
            "max retries exceeded",
        )
        if any(hint in lowered for hint in connectivity_hints):
            return (
                f"Unable to reach Ollama for role '{role}'. "
                "Check OLLAMA_BASE_URL and ensure Ollama is running and reachable from this environment."
            )

        return f"Ollama call failed for role '{role}': {message}"

    @staticmethod
    def _extract_content(response: Any) -> str:
        if isinstance(response, str):
            return response

        content = getattr(response, "content", None)
        if isinstance(content, str):
            return content

        if isinstance(content, list):
            parts: list[str] = []
            for item in content:
                if isinstance(item, str):
                    parts.append(item)
                    continue
                if isinstance(item, dict) and isinstance(item.get("text"), str):
                    parts.append(item["text"])
            return "\n".join(parts)

        return str(response)
