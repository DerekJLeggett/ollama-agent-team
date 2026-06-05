from __future__ import annotations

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
