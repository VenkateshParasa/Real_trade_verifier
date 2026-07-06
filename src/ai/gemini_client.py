"""Gemini provider client (Google Gen AI SDK — `google-genai`)."""

from __future__ import annotations

import os

from src.ai.base import AIError

# `gemini-1.5-flash` is deprecated; default to a current, widely-available model.
_DEFAULT_MODEL = "gemini-2.0-flash"


class GeminiClient:
    """LLMClient backed by Google's `google-genai` SDK.

    Migrated from the end-of-life `google-generativeai` package to the
    supported `google-genai` package (`from google import genai`).
    """

    name = "gemini"

    def __init__(self, settings=None) -> None:
        env = getattr(settings, "env", None) or os.environ
        self._api_key = env.get("GEMINI_API_KEY") or ""
        self._model = env.get("GEMINI_MODEL") or _DEFAULT_MODEL

    def available(self) -> bool:
        """True when an API key is configured."""
        return bool(self._api_key)

    def complete(self, prompt: str, *, temperature: float = 0.2, json_mode: bool = False) -> str:
        """Return Gemini's text completion. Raises AIError on any failure.

        When json_mode is True, requests an application/json response so the
        output is a bare JSON object rather than prose/markdown.
        """
        if not self.available():
            raise AIError("gemini: GEMINI_API_KEY not set")
        try:
            from google import genai

            client = genai.Client(api_key=self._api_key)
            config: dict = {"temperature": temperature}
            if json_mode:
                config["response_mime_type"] = "application/json"
            resp = client.models.generate_content(
                model=self._model,
                contents=prompt,
                config=config,
            )

            # `.text` returns None (or raises) when the candidate was blocked/empty.
            try:
                text = resp.text
            except Exception:  # noqa: BLE001
                raise AIError(f"gemini: no usable content ({_blocked_reason(resp)})")
            if not text:
                raise AIError(f"gemini: no usable content ({_blocked_reason(resp)})")
            return text
        except AIError:
            raise
        except Exception as exc:  # noqa: BLE001 - wrap all SDK/network errors
            raise AIError(f"gemini: {exc}") from exc


def _blocked_reason(resp) -> str:
    """Best-effort reason a Gemini response carried no text (safety block, etc.)."""
    try:
        fb = getattr(resp, "prompt_feedback", None)
        if fb and getattr(fb, "block_reason", None):
            return f"prompt blocked: {fb.block_reason}"
        candidates = getattr(resp, "candidates", None) or []
        if candidates:
            return f"finish_reason={getattr(candidates[0], 'finish_reason', 'unknown')}"
    except Exception:  # noqa: BLE001
        pass
    return "unknown"
