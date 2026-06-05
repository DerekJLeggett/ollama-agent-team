from __future__ import annotations

from typing import Any

from langchain_ollama import ChatOllama

from .config import AppConfig


class ModelRouter:
    def __init__(self, config: AppConfig):
        self.config = config

    def chat_model(self, role: str, temperature: float = 0.2) -> ChatOllama:
        model_name = self.config.ollama.models.get(role)
        if not model_name:
            raise KeyError(f"No model configured for role: {role}")
        return ChatOllama(model=model_name, base_url=self.config.ollama.base_url, temperature=temperature)

    def invoke(
        self,
        role: str,
        prompt: str,
        *,
        temperature: float = 0.2,
        retries: int = 1,
        request_timeout: int = 60,
    ) -> str:
        model = self.chat_model(role=role, temperature=temperature)
        attempts = retries + 1
        last_error: Exception | None = None

        for _ in range(attempts):
            try:
                response = model.invoke(prompt, request_timeout=request_timeout)
                content = self._extract_content(response).strip()
                if not content:
                    raise ValueError(f"Empty response from role '{role}'")
                return content
            except Exception as exc:  # noqa: BLE001
                last_error = exc

        if last_error is None:
            raise RuntimeError(f"Ollama call failed for role '{role}' with unknown error")
        raise RuntimeError(f"Ollama call failed for role '{role}' after {attempts} attempt(s): {last_error}") from last_error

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
