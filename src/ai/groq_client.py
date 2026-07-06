"""Groq provider client."""

from __future__ import annotations

import os

from src.ai.base import AIError

_DEFAULT_MODEL = "llama-3.3-70b-versatile"


class GroqClient:
    """LLMClient backed by the `groq` SDK."""

    name = "groq"

    def __init__(self, settings=None) -> None:
        env = getattr(settings, "env", None) or os.environ
        self._api_key = env.get("GROQ_API_KEY") or ""
        self._model = env.get("GROQ_MODEL") or _DEFAULT_MODEL

    def available(self) -> bool:
        """True when an API key is configured."""
        return bool(self._api_key)

    def complete(self, prompt: str, *, temperature: float = 0.2, json_mode: bool = False) -> str:
        """Return Groq's text completion. Raises AIError on any failure.

        When json_mode is True, uses Groq's JSON response format so the model
        returns a valid JSON object.
        """
        if not self.available():
            raise AIError("groq: GROQ_API_KEY not set")
        try:
            from groq import Groq

            client = Groq(api_key=self._api_key)
            kwargs: dict = {
                "model": self._model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": temperature,
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            resp = client.chat.completions.create(**kwargs)
            text = resp.choices[0].message.content
            if not text:
                raise AIError("groq: empty response")
            return text
        except AIError:
            raise
        except Exception as exc:  # noqa: BLE001 - wrap all SDK/network errors
            raise AIError(f"groq: {exc}") from exc
