"""yfinance-backed OHLC and quote fetchers for the API data path."""

from __future__ import annotations

import logging

import pandas as pd
import yfinance as yf
from tenacity import retry, stop_after_attempt, wait_exponential

log = logging.getLogger(__name__)

_OHLC_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_ohlc(ticker: str, days: int = 400) -> pd.DataFrame:
    symbol = f"{ticker}.NS"
    df = yf.download(
        symbol,
        period=f"{days}d",
        progress=False,
        auto_adjust=False,
    )
    if df is None or df.empty:
        raise RuntimeError(f"yfinance returned empty OHLC for {symbol}")

    # yfinance >=0.2 may return a MultiIndex on columns when a single ticker is downloaded.
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    missing = [c for c in _OHLC_COLUMNS if c not in df.columns]
    if missing:
        raise RuntimeError(f"yfinance OHLC for {symbol} missing columns: {missing}")

    df = df[_OHLC_COLUMNS].dropna(how="all")
    if df.empty:
        raise RuntimeError(f"yfinance OHLC for {symbol} is all-NaN after cleaning")

    log.debug("fetched %d OHLC rows for %s", len(df), symbol)
    return df


@retry(stop=stop_after_attempt(3), wait=wait_exponential(multiplier=1, min=2, max=10))
def fetch_quote(ticker: str) -> dict:
    symbol = f"{ticker}.NS"
    info = yf.Ticker(symbol).fast_info
    last = float(info.last_price)
    prev = float(info.previous_close)
    if prev == 0:
        raise RuntimeError(f"yfinance previous_close is 0 for {symbol}")
    change_pct = (last - prev) / prev * 100.0
    return {"last": last, "change_pct": change_pct}
