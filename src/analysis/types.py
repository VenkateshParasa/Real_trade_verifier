"""Shared result types for the analysis + verdict layers.

Every per-dimension verdict normalizes its score to [-1, +1] so the final
weighted combination (see config `verdict_weights`) also lands in [-1, +1] and
maps cleanly onto `verdict_thresholds`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from src.data.types import Signal, StockIndicators


def score_to_label(score: float, thresholds: dict[str, float] | None = None) -> Signal:
    """Map a normalized score in [-1, +1] to a Signal label using verdict thresholds."""
    t = thresholds or {}
    strong_buy = float(t.get("strong_buy", 0.6))
    buy = float(t.get("buy", 0.2))
    sell = float(t.get("sell", -0.2))
    strong_sell = float(t.get("strong_sell", -0.6))
    if score >= strong_buy:
        return "Strong Buy"
    if score >= buy:
        return "Buy"
    if score <= strong_sell:
        return "Strong Sell"
    if score <= sell:
        return "Sell"
    return "Hold"


@dataclass
class TechnicalVerdict:
    """Aggregated technical signal across all indicators."""

    score: float  # normalized to [-1, +1]
    label: Signal
    drivers: list[str] = field(default_factory=list)  # top human-readable reasons
    raw_score: float = 0.0  # weighted mean on the -2..+2 indicator scale


@dataclass
class FundamentalVerdict:
    """AI-derived fundamental assessment."""

    score: float  # normalized to [-1, +1]
    label: Signal
    drivers: list[str] = field(default_factory=list)
    provider_used: str = "none"
    metrics: dict[str, Any] = field(default_factory=dict)  # raw financials used
    error: str | None = None


@dataclass
class NewsVerdict:
    """AI-scored news sentiment over a recent lookback window."""

    score: float  # normalized to [-1, +1]
    label: Signal
    drivers: list[str] = field(default_factory=list)
    provider_used: str = "none"
    headlines: list[dict[str, Any]] = field(default_factory=list)  # {title, source, published, url}
    error: str | None = None


@dataclass
class FinalVerdict:
    """Weighted combination of technical, fundamental, and news verdicts."""

    score: float  # normalized weighted score in [-1, +1]
    label: Signal
    drivers: list[str] = field(default_factory=list)
    weights_used: dict[str, float] = field(default_factory=dict)


@dataclass
class RunResult:
    """Everything computed for one ticker in a run — the row the Excel writer consumes."""

    ticker: str
    indicators: StockIndicators
    technical: TechnicalVerdict | None = None
    fundamental: FundamentalVerdict | None = None
    news: NewsVerdict | None = None
    final: FinalVerdict | None = None
    quote: dict[str, Any] | None = None  # {price, change_pct}
    errors: list[str] = field(default_factory=list)
