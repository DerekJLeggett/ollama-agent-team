from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlparse

from langchain_ollama import ChatOllama

from .config import AppConfig


class ModelRouter:
    def __init__(self, config: AppConfig):
        self.config = config

    def chat_model(self, role: str, temperature: float = 0.2, request_timeout: int = 60) -> ChatOllama:
        model_name = self.config.ollama.models.get(role)
        if not model_name:
            raise KeyError(f"No model configured for role: {role}")
        return ChatOllama(
            model=model_name,
            base_url=self.config.ollama.base_url,
            temperature=temperature,
            reasoning=False,
            num_ctx=self.config.ollama.num_ctx,
            num_predict=self.config.ollama.num_predict,
            client_kwargs={"timeout": request_timeout},
        )

    def invoke(
        self,
        role: str,
        prompt: str,
        *,
        temperature: float = 0.2,
        retries: int = 1,
        request_timeout: int = 60,
    ) -> str:
        self._validate_base_url(self.config.ollama.base_url)
        try:
            model = self.chat_model(role=role, temperature=temperature, request_timeout=request_timeout)
        except KeyError as exc:
            raise RuntimeError(
                f"Missing model configuration for role '{role}'. "
                "Set the role model in config/defaults.yaml under ollama.models."
            ) from exc

        attempts = retries + 1
        last_error: Exception | None = None
        last_message = ""

        for _ in range(attempts):
            try:
                response = model.invoke(prompt)
                content = self._extract_content(response).strip()
                if not content:
                    raise ValueError(f"Empty response from role '{role}'")
                return content
            except Exception as exc:  # noqa: BLE001
                last_error = exc
                last_message = self._diagnose_error(exc=exc, role=role)

        if last_error is None:
            raise RuntimeError(f"Ollama call failed for role '{role}' with unknown error")
        raise RuntimeError(
            f"{last_message} (attempts={attempts}, base_url={self.config.ollama.base_url})"
        ) from last_error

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
