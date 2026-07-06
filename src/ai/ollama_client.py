"""Ollama provider client (local models)."""

from __future__ import annotations

import os

from src.ai.base import AIError

_DEFAULT_HOST = "http://localhost:11434"
_DEFAULT_MODEL = "llama3"


class OllamaClient:
    """LLMClient backed by a local `ollama` server."""

    name = "ollama"

    def __init__(self, settings=None) -> None:
        env = getattr(settings, "env", None) or os.environ
        self._host = env.get("OLLAMA_HOST") or _DEFAULT_HOST
        self._model = env.get("OLLAMA_MODEL") or _DEFAULT_MODEL

    def available(self) -> bool:
        """Lenient: assume reachable if a host is configured."""
        return bool(self._host)

    def complete(self, prompt: str, *, temperature: float = 0.2, json_mode: bool = False) -> str:
        """Return Ollama's text completion. Raises AIError on any failure.

        When json_mode is True, sets Ollama's structured JSON output format.
        """
        try:
            from ollama import Client

            client = Client(host=self._host)
            kwargs: dict = {
                "model": self._model,
                "messages": [{"role": "user", "content": prompt}],
                "options": {"temperature": temperature},
            }
            if json_mode:
                kwargs["format"] = "json"
            resp = client.chat(**kwargs)
            text = resp.get("message", {}).get("content") if isinstance(resp, dict) else None
            if text is None:
                text = getattr(getattr(resp, "message", None), "content", None)
            if not text:
                raise AIError("ollama: empty response")
            return text
        except AIError:
            raise
        except Exception as exc:  # noqa: BLE001 - wrap all SDK/network errors
            raise AIError(f"ollama: {exc}") from exc
