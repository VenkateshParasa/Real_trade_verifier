"""Orchestrates the AI provider fallback chain: Gemini -> Groq -> Ollama."""

from __future__ import annotations

import logging
import time

from src.ai.base import AIError, LLMResult, extract_json
from src.ai.gemini_client import GeminiClient
from src.ai.groq_client import GroqClient
from src.ai.ollama_client import OllamaClient

log = logging.getLogger(__name__)

# Retry a provider a few times on transient (server-side / overload) errors
# before falling through to the next provider.
_MAX_ATTEMPTS = 3
_BACKOFF_BASE_SECS = 1.0

# Markers of a temporary failure worth retrying the SAME provider for.
# Deliberately excludes hard failures (401 auth, 404 model, invalid key) and
# 429 quota — a `limit: 0` daily quota won't recover by retrying.
_TRANSIENT_MARKERS = (
    "503",
    "unavailable",
    "overloaded",
    "high demand",
    "timeout",
    "timed out",
    "deadline",
    "temporarily",
    "connection reset",
    "502",
    "500 ",
)


def _is_transient(message: str) -> bool:
    msg = message.lower()
    return any(marker in msg for marker in _TRANSIENT_MARKERS)


def build_clients(settings) -> list:
    """Return available LLMClient instances in order: gemini, groq, ollama."""
    clients = [
        GeminiClient(settings),
        GroqClient(settings),
        OllamaClient(settings),
    ]
    return [c for c in clients if c.available()]


def _order_clients(clients: list, prefer: str) -> list:
    """Move the preferred provider (if named and present) to the front."""
    if prefer == "auto":
        return clients
    preferred = [c for c in clients if c.name == prefer]
    rest = [c for c in clients if c.name != prefer]
    return preferred + rest


def _complete_one(client, prompt: str, *, temperature: float, json_mode: bool) -> str:
    """Call one client, retrying on transient errors with exponential backoff."""
    last_exc: AIError | None = None
    for attempt in range(1, _MAX_ATTEMPTS + 1):
        try:
            return client.complete(prompt, temperature=temperature, json_mode=json_mode)
        except AIError as exc:
            last_exc = exc
            if attempt < _MAX_ATTEMPTS and _is_transient(str(exc)):
                delay = _BACKOFF_BASE_SECS * (2 ** (attempt - 1))
                log.warning(
                    "provider %s transient error (attempt %d/%d), retrying in %.1fs: %s",
                    client.name, attempt, _MAX_ATTEMPTS, delay, exc,
                )
                time.sleep(delay)
                continue
            raise
    assert last_exc is not None  # loop always sets it before raising
    raise last_exc


def complete(
    prompt: str,
    settings,
    *,
    prefer: str = "auto",
    temperature: float = 0.2,
    json_mode: bool = False,
) -> LLMResult:
    """Try each available client in order, falling through on AIError.

    Each provider is retried on transient (503/overload/timeout) errors before
    falling through. Raises AIError with a summary if every provider fails or
    none are available.
    """
    clients = _order_clients(build_clients(settings), prefer)
    if not clients:
        raise AIError("no AI providers available (check API keys / OLLAMA_HOST)")

    errors: list[str] = []
    for client in clients:
        try:
            text = _complete_one(client, prompt, temperature=temperature, json_mode=json_mode)
            return LLMResult(text=text, provider=client.name)
        except AIError as exc:
            log.warning("provider %s failed: %s", client.name, exc)
            errors.append(f"{client.name}: {exc}")

    raise AIError("all AI providers failed: " + "; ".join(errors))


def complete_json(
    prompt: str,
    settings,
    *,
    prefer: str = "auto",
) -> tuple[dict, str]:
    """Run complete() in JSON mode and parse the response as JSON.

    Returns (parsed_json_dict, provider_name). Raises AIError on failure.
    """
    result = complete(prompt, settings, prefer=prefer, json_mode=True)
    return extract_json(result.text), result.provider
