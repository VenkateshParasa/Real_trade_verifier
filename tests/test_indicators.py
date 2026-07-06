"""Unit tests for the indicator engine using deterministic synthetic OHLC fixtures."""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd
import pytest

from src.data.indicator_engine import compute_indicators
from src.data.types import StockIndicators
from src.utils.config import Settings, load_settings


def _ohlc_from_close(close: np.ndarray, vol_pattern: np.ndarray | None = None) -> pd.DataFrame:
    n = len(close)
    rng = np.random.default_rng(42)
    noise = rng.uniform(0.001, 0.005, size=n)
    high = close * (1 + noise)
    low = close * (1 - noise)
    open_ = np.concatenate([[close[0]], close[:-1]])
    if vol_pattern is None:
        vol_pattern = np.full(n, 1_000_000.0)
    idx = pd.date_range(end=pd.Timestamp("2025-01-01"), periods=n, freq="B")
    return pd.DataFrame(
        {
            "Open": open_,
            "High": high,
            "Low": low,
            "Close": close,
            "Volume": vol_pattern.astype(float),
        },
        index=idx,
    )


@pytest.fixture
def oversold_series() -> pd.DataFrame:
    n = 250
    base = np.full(n, 100.0)
    # gentle drift then a steep crash in the last 25 sessions
    base[:225] = 100.0 + np.linspace(0, 5, 225)
    base[225:] = np.linspace(105.0, 60.0, 25)
    return _ohlc_from_close(base)


@pytest.fixture
def overbought_series() -> pd.DataFrame:
    n = 250
    base = np.full(n, 100.0)
    base[:225] = 100.0 + np.linspace(0, 2, 225)
    base[225:] = np.linspace(102.0, 160.0, 25)
    return _ohlc_from_close(base)


@pytest.fixture
def trending_up() -> pd.DataFrame:
    n = 250
    close = np.linspace(50.0, 150.0, n)
    vol = np.linspace(500_000, 1_500_000, n)
    return _ohlc_from_close(close, vol)


@pytest.fixture
def trending_down() -> pd.DataFrame:
    n = 250
    close = np.linspace(150.0, 50.0, n)
    vol = np.linspace(1_500_000, 500_000, n)
    return _ohlc_from_close(close, vol)


@pytest.fixture
def sideways() -> pd.DataFrame:
    n = 250
    x = np.arange(n)
    close = 100.0 + 2.0 * np.sin(x / 5.0)
    return _ohlc_from_close(close)


@pytest.fixture
def macd_bullish_series() -> pd.DataFrame:
    n = 250
    # V-shape in the last 60 bars: flat baseline → sharp dip (drives histogram clearly
    # negative) → sharp recovery (creates the bullish cross). A pure linear decline
    # converges histogram to zero in steady state and never produces a real cross.
    seg1 = np.full(190, 100.0)
    seg2 = np.linspace(100.0, 70.0, 30)
    seg3 = np.linspace(70.0, 100.0, 30)
    close = np.concatenate([seg1, seg2, seg3])
    return _ohlc_from_close(close)


def _make_settings(indicators: list[dict[str, Any]]) -> Settings:
    return Settings(raw={"indicators": indicators}, env={})


def _by_name(result: StockIndicators, name: str):
    matches = [r for r in result.readings if r.name == name]
    assert matches, f"{name} not in result"
    return matches[0]


def test_rsi_oversold(oversold_series: pd.DataFrame) -> None:
    settings = _make_settings(
        [
            {
                "name": "RSI",
                "enabled": True,
                "params": {"length": 14},
                "thresholds": {"buy_below": 30, "sell_above": 70},
            }
        ]
    )
    result = compute_indicators("TEST", oversold_series, settings)
    assert _by_name(result, "RSI").signal == "Buy"


def test_rsi_overbought(overbought_series: pd.DataFrame) -> None:
    settings = _make_settings(
        [
            {
                "name": "RSI",
                "enabled": True,
                "params": {"length": 14},
                "thresholds": {"buy_below": 30, "sell_above": 70},
            }
        ]
    )
    result = compute_indicators("TEST", overbought_series, settings)
    assert _by_name(result, "RSI").signal == "Sell"


def test_macd_bullish_cross(macd_bullish_series: pd.DataFrame) -> None:
    settings = _make_settings(
        [
            {
                "name": "MACD",
                "enabled": True,
                "params": {"fast": 12, "slow": 26, "signal": 9},
            }
        ]
    )
    result = compute_indicators("TEST", macd_bullish_series, settings)
    assert _by_name(result, "MACD").signal == "Buy"


def test_supertrend_uptrend(trending_up: pd.DataFrame) -> None:
    settings = _make_settings(
        [
            {
                "name": "Supertrend",
                "enabled": True,
                "params": {"length": 10, "multiplier": 3},
            }
        ]
    )
    result = compute_indicators("TEST", trending_up, settings)
    assert _by_name(result, "Supertrend").signal == "Buy"


def test_obv_rising(trending_up: pd.DataFrame) -> None:
    settings = _make_settings(
        [
            {
                "name": "OBV",
                "enabled": True,
                "params": {"lookback_sessions": 5},
            }
        ]
    )
    result = compute_indicators("TEST", trending_up, settings)
    assert _by_name(result, "OBV").signal == "Buy"


def test_atr_momentum_strong_up(trending_up: pd.DataFrame) -> None:
    settings = _make_settings(
        [
            {
                "name": "ATR_Momentum",
                "enabled": True,
                "params": {"atr_length": 14, "return_lookback": 10, "multiplier": 1.5},
            }
        ]
    )
    result = compute_indicators("TEST", trending_up, settings)
    assert _by_name(result, "ATR_Momentum").signal == "Buy"


def test_compute_indicators_returns_all_enabled(trending_up: pd.DataFrame) -> None:
    settings = load_settings()
    enabled = [
        i for i in (settings.get("indicators", default=[]) or [])
        if i.get("enabled", True)
    ]
    result = compute_indicators("TEST", trending_up, settings)
    assert len(result.readings) == len(enabled)
    assert result.source == "api"
    assert result.ticker == "TEST"


def test_indicator_error_handled() -> None:
    settings = load_settings()
    # 5 rows is far too few for any of the indicators — every one must fail gracefully
    df = _ohlc_from_close(np.array([100.0, 101.0, 102.0, 101.5, 102.5]))
    result = compute_indicators("TEST", df, settings)
    assert len(result.readings) > 0
    assert all(r.signal == "N/A" for r in result.readings)
    assert all(r.score == 0.0 for r in result.readings)
    assert all(r.reading is None for r in result.readings)
    assert len(result.errors) == len(result.readings)
