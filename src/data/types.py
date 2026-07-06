"""Shared types for the data layer. Both TradingView and API paths return these."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Signal = Literal[
    "Strong Buy",
    "Buy",
    "Hold",
    "Sell",
    "Strong Sell",
    "No Trade",
    "N/A",
]

SIGNAL_TO_SCORE: dict[str, float] = {
    "Strong Buy": 2.0,
    "Buy": 1.0,
    "Hold": 0.0,
    "Sell": -1.0,
    "Strong Sell": -2.0,
    "No Trade": 0.0,
    "N/A": 0.0,
}


@dataclass
class IndicatorReading:
    name: str
    reading: float | str | None
    signal: Signal
    score: float
    reasoning: str


@dataclass
class StockIndicators:
    ticker: str
    readings: list[IndicatorReading]
    source: Literal["tradingview", "api"]
    errors: list[str]
