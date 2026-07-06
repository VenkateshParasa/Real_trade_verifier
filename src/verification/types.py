"""Shared types for the trade-verification pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Literal, Optional

Signal = Literal["BUY", "SELL"]
PriceMatchVerdict = Literal["match", "off", "no_data"]
SignalVerdict = Literal["supports", "contradicts", "mixed", "indistinct", "no_data"]
OverallVerdict = Literal["correct", "partial", "incorrect", "unverifiable"]


@dataclass
class Trade:
    strategy: str
    symbol: str
    signal: Signal
    sig_date: date
    entry_date: date
    entry_price: float
    exit_date: date
    exit_price: float
    reason: str
    pnl_pct: float
    days: int
    result: str


@dataclass
class IndicatorJudgment:
    name: str
    value: float | None
    judgment: Literal["supports", "contradicts", "indistinct", "no_data"]
    reasoning: str


@dataclass
class TradeVerification:
    trade: Trade
    indicator_judgments: list[IndicatorJudgment] = field(default_factory=list)
    signal_verdict: SignalVerdict = "no_data"
    entry_match: PriceMatchVerdict = "no_data"
    entry_actual: float | None = None
    exit_match: PriceMatchVerdict = "no_data"
    exit_actual: float | None = None
    overall: OverallVerdict = "unverifiable"
    screenshot_path: Optional[Path] = None
    errors: list[str] = field(default_factory=list)
