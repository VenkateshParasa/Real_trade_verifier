"""Per-trade verifier: fetches OHLC, judges indicators at sig_date, checks entry/exit prices."""

from __future__ import annotations

import logging
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import pandas as pd

from src.data.api_fetcher import fetch_ohlc
from src.verification.strategy_registry import StrategySpec
from src.verification.thresholds import aggregate, judge_all
from src.verification.types import (
    OverallVerdict,
    PriceMatchVerdict,
    Trade,
    TradeVerification,
)

log = logging.getLogger(__name__)

PRICE_TOLERANCE_PCT = 0.5


def verify_trades(
    trades: list[Trade],
    registry: dict[str, StrategySpec],
    screenshots: dict[tuple[str, str, str], Path] | None = None,
) -> list[TradeVerification]:
    screenshots = screenshots or {}
    ohlc_cache: dict[str, pd.DataFrame] = {}
    verifications: list[TradeVerification] = []

    by_symbol: dict[str, list[Trade]] = defaultdict(list)
    for t in trades:
        by_symbol[t.symbol].append(t)

    for symbol, symbol_trades in by_symbol.items():
        df = _load_ohlc(symbol, symbol_trades, ohlc_cache)
        for trade in symbol_trades:
            verification = _verify_one(trade, registry, df, screenshots)
            verifications.append(verification)

    return verifications


def _load_ohlc(symbol: str, trades: list[Trade], cache: dict[str, pd.DataFrame]) -> pd.DataFrame | None:
    if symbol in cache:
        return cache[symbol]
    earliest_sig = min(t.sig_date for t in trades)
    today = date.today()
    days_needed = max(400, (today - earliest_sig).days + 60)
    try:
        df = fetch_ohlc(symbol, days=days_needed)
    except Exception as exc:
        log.warning("could not fetch OHLC for %s: %s — skipping symbol", symbol, exc)
        cache[symbol] = None  # type: ignore[assignment]
        return None
    cache[symbol] = df
    return df


def _verify_one(
    trade: Trade,
    registry: dict[str, StrategySpec],
    df: pd.DataFrame | None,
    screenshots: dict[tuple[str, str, str], Path],
) -> TradeVerification:
    v = TradeVerification(trade=trade)
    screenshot_key = (trade.strategy.upper(), trade.symbol.upper(), trade.sig_date.isoformat())
    v.screenshot_path = screenshots.get(screenshot_key)

    if df is None:
        v.errors.append(f"no OHLC data for {trade.symbol}")
        v.overall = "unverifiable"
        return v

    spec = registry.get(trade.strategy.upper())
    if spec is None:
        v.errors.append(f"strategy {trade.strategy} not in registry — indicator check skipped")

    sig_iloc = _find_row(df, trade.sig_date)
    entry_iloc = _find_row(df, trade.entry_date)
    exit_iloc = _find_row(df, trade.exit_date)

    if spec is not None and sig_iloc is not None:
        v.indicator_judgments = judge_all(df, sig_iloc, spec.indicators, trade.signal)
        v.signal_verdict = aggregate(v.indicator_judgments)
    elif sig_iloc is None:
        v.errors.append(f"sig_date {trade.sig_date} not found in OHLC index")

    if entry_iloc is not None:
        v.entry_actual = float(df["Close"].iloc[entry_iloc])
        v.entry_match = _match(trade.entry_price, v.entry_actual)
    else:
        v.errors.append(f"entry_date {trade.entry_date} not found in OHLC index")

    if exit_iloc is not None:
        v.exit_actual = float(df["Close"].iloc[exit_iloc])
        v.exit_match = _match(trade.exit_price, v.exit_actual)
    else:
        v.errors.append(f"exit_date {trade.exit_date} not found in OHLC index")

    v.overall = _combine(v.signal_verdict, v.entry_match, v.exit_match)
    return v


def _find_row(df: pd.DataFrame, target: date) -> int | None:
    target_ts = pd.Timestamp(target)
    if target_ts in df.index:
        return int(df.index.get_loc(target_ts))
    for offset in (-1, 1, -2, 2, -3, 3):
        candidate = target_ts + pd.Timedelta(days=offset)
        if candidate in df.index:
            return int(df.index.get_loc(candidate))
    return None


def _match(claimed: float, actual: float) -> PriceMatchVerdict:
    if actual == 0:
        return "no_data"
    diff_pct = abs(claimed - actual) / actual * 100.0
    return "match" if diff_pct <= PRICE_TOLERANCE_PCT else "off"


def _combine(signal: str, entry: PriceMatchVerdict, exit_: PriceMatchVerdict) -> OverallVerdict:
    has_signal = signal not in ("no_data",)
    has_prices = entry != "no_data" and exit_ != "no_data"
    if not has_signal and not has_prices:
        return "unverifiable"

    signal_ok = signal == "supports"
    signal_bad = signal == "contradicts"
    prices_ok = entry == "match" and exit_ == "match"
    prices_bad = entry == "off" or exit_ == "off"

    if signal_ok and prices_ok:
        return "correct"
    if signal_bad or (prices_bad and signal_ok):
        return "incorrect" if signal_bad else "partial"
    if signal_bad and prices_bad:
        return "incorrect"
    return "partial"
