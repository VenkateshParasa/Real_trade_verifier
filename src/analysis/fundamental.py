"""AI-driven fundamental analysis: yfinance metrics -> provider chain -> verdict."""

from __future__ import annotations

import json
import logging
from typing import Any

from src.ai import provider_chain
from src.ai.base import AIError
from src.analysis.types import FundamentalVerdict, score_to_label

log = logging.getLogger(__name__)

# yfinance .info keys we surface to the model (compact, comparable ratios).
_METRIC_KEYS = [
    "trailingPE",
    "forwardPE",
    "priceToBook",
    "returnOnEquity",
    "debtToEquity",
    "profitMargins",
    "revenueGrowth",
    "earningsGrowth",
    "marketCap",
    "dividendYield",
]

# Labels the AI may legitimately return (subset of Signal usable as a verdict).
_VALID_LABELS = {"Strong Buy", "Buy", "Hold", "Sell", "Strong Sell"}


def _fetch_metrics(ticker: str) -> dict[str, Any]:
    """Fetch a compact fundamentals dict from yfinance for an NSE ticker."""
    import yfinance as yf  # lazy: heavy import, network-backed

    symbol = ticker if ticker.endswith(".NS") else f"{ticker}.NS"
    info = yf.Ticker(symbol).info or {}
    return {key: info.get(key) for key in _METRIC_KEYS}


def analyze(ticker: str, settings, *, prefer: str = "auto") -> FundamentalVerdict:
    """Assess a stock's fundamentals via the AI provider chain.

    Fetches key financial metrics from yfinance, asks the LLM to score them, and
    returns a normalized FundamentalVerdict. Never raises: any failure (yfinance,
    all providers down, malformed JSON) yields a neutral Hold verdict with the
    error recorded so a batch run can continue.
    """
    metrics: dict[str, Any] = {}
    try:
        metrics = _fetch_metrics(ticker)
    except Exception as exc:  # network / yfinance internals
        msg = f"fundamentals fetch failed for {ticker}: {exc}"
        log.warning(msg)
        return FundamentalVerdict(
            score=0.0, label="Hold", drivers=[], provider_used="none", metrics={}, error=msg
        )

    prompt = _build_prompt(ticker, metrics)

    try:
        data, provider = provider_chain.complete_json(prompt, settings, prefer=prefer)
    except AIError as exc:
        msg = f"AI fundamental analysis failed for {ticker}: {exc}"
        log.warning(msg)
        return FundamentalVerdict(
            score=0.0, label="Hold", drivers=[], provider_used="none", metrics=metrics, error=msg
        )

    try:
        score, label, drivers = _parse(data, settings)
    except (TypeError, ValueError, KeyError) as exc:
        msg = f"malformed AI response for {ticker}: {exc}"
        log.warning(msg)
        return FundamentalVerdict(
            score=0.0, label="Hold", drivers=[], provider_used=provider, metrics=metrics, error=msg
        )

    return FundamentalVerdict(
        score=score,
        label=label,
        drivers=drivers,
        provider_used=provider,
        metrics=metrics,
        error=None,
    )


def _build_prompt(ticker: str, metrics: dict[str, Any]) -> str:
    from src.ai.prompts import FUNDAMENTAL_PROMPT

    return FUNDAMENTAL_PROMPT.format(ticker=ticker, metrics=json.dumps(metrics, default=str))


def _parse(data: dict[str, Any], settings) -> tuple[float, str, list[str]]:
    """Normalize the raw AI JSON into (score in [-1,1], valid label, <=3 drivers)."""
    score = max(-1.0, min(1.0, float(data["score"])))

    label = data.get("label")
    if label not in _VALID_LABELS:
        label = score_to_label(score, settings.get("verdict_thresholds"))

    raw_drivers = data.get("drivers") or []
    drivers = [str(d) for d in raw_drivers][:3]

    return score, label, drivers
