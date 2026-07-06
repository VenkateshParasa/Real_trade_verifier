"""Shared interface for AI (LLM) providers.

Concrete clients (Gemini, Groq, Ollama) implement `LLMClient`. `provider_chain`
tries them in order and falls through on failure. Analysis modules should depend
on `provider_chain`, never on a specific client.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Protocol, runtime_checkable


class AIError(Exception):
    """Raised when a provider fails (missing key, quota, network, bad response)."""


@dataclass
class LLMResult:
    text: str
    provider: str


@runtime_checkable
class LLMClient(Protocol):
    """Minimal contract every provider client must satisfy."""

    name: str

    def available(self) -> bool:
        """True if the client is configured (key present / host reachable)."""
        ...

    def complete(self, prompt: str, *, temperature: float = 0.2) -> str:
        """Return the model's raw text completion. Raise AIError on failure."""
        ...


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def extract_json(text: str) -> dict:
    """Best-effort extraction of a JSON object from an LLM response.

    Handles markdown code fences and surrounding prose. Raises AIError if no
    valid JSON object can be recovered.
    """
    if not text:
        raise AIError("empty response")

    candidates: list[str] = []
    fenced = _FENCE_RE.search(text)
    if fenced:
        candidates.append(fenced.group(1))
    # Fall back to the first {...} span.
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end != -1 and end > start:
        candidates.append(text[start : end + 1])
    candidates.append(text)

    for candidate in candidates:
        try:
            obj = json.loads(candidate)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, TypeError):
            continue
    raise AIError(f"could not parse JSON from response: {text[:200]!r}")
