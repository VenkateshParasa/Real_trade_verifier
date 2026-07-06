"""Compute the 10 v1 indicators from an OHLC DataFrame and emit normalized signals."""

from __future__ import annotations

import logging
from typing import Any, Callable

import numpy as np
import pandas as pd
import pandas_ta as ta  # noqa: F401  (registers the .ta accessor on DataFrame)

from src.data.types import (
    SIGNAL_TO_SCORE,
    IndicatorReading,
    Signal,
    StockIndicators,
)
from src.utils.config import Settings

log = logging.getLogger(__name__)


def _reading(name: str, reading: float | str | None, signal: Signal, reasoning: str) -> IndicatorReading:
    return IndicatorReading(
        name=name,
        reading=reading,
        signal=signal,
        score=SIGNAL_TO_SCORE[signal],
        reasoning=reasoning,
    )


def _last_finite(series: pd.Series) -> float:
    s = series.dropna()
    if s.empty:
        raise ValueError("series has no finite values")
    return float(s.iloc[-1])


def _round(x: float, n: int = 2) -> float:
    return float(np.round(x, n))


def _compute_rsi(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    length = int(params.get("length", 14))
    buy_below = float(thresholds.get("buy_below", 30))
    sell_above = float(thresholds.get("sell_above", 70))

    rsi_series = df.ta.rsi(length=length)
    if rsi_series is None:
        raise ValueError("pandas_ta returned no RSI series")
    val = _last_finite(rsi_series)

    if val < buy_below:
        sig: Signal = "Buy"
        why = f"RSI={_round(val)} < {buy_below} → oversold → Buy"
    elif val > sell_above:
        sig = "Sell"
        why = f"RSI={_round(val)} > {sell_above} → overbought → Sell"
    else:
        sig = "Hold"
        why = f"RSI={_round(val)} within {buy_below}-{sell_above} → Hold"
    return _reading("RSI", _round(val), sig, why)


def _compute_macd(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    fast = int(params.get("fast", 12))
    slow = int(params.get("slow", 26))
    signal_len = int(params.get("signal", 9))
    cross_lookback = int(params.get("cross_lookback", 30))

    macd_df = df.ta.macd(fast=fast, slow=slow, signal=signal_len)
    if macd_df is None or macd_df.empty:
        raise ValueError("pandas_ta returned no MACD frame")

    hist_col = next((c for c in macd_df.columns if c.startswith("MACDh_")), None)
    if hist_col is None:
        raise ValueError("MACD histogram column missing")
    hist = macd_df[hist_col].dropna()
    if len(hist) < cross_lookback + 1:
        raise ValueError("MACD histogram has insufficient values for cross detection")

    latest = float(hist.iloc[-1])
    window = hist.iloc[-(cross_lookback + 1):]
    sign = window.apply(lambda x: 1 if x > 0 else (-1 if x < 0 else 0))
    sign_changes = sign.diff().dropna()

    crossed_up_idx = sign_changes[sign_changes > 0].index
    crossed_down_idx = sign_changes[sign_changes < 0].index

    if latest > 0 and len(crossed_up_idx) > 0:
        bars_ago = len(window) - 1 - window.index.get_loc(crossed_up_idx[-1])
        sig: Signal = "Buy"
        why = f"MACD hist={_round(latest, 4)}, crossed up {bars_ago} bar(s) ago → Buy"
    elif latest < 0 and len(crossed_down_idx) > 0:
        bars_ago = len(window) - 1 - window.index.get_loc(crossed_down_idx[-1])
        sig = "Sell"
        why = f"MACD hist={_round(latest, 4)}, crossed down {bars_ago} bar(s) ago → Sell"
    else:
        sig = "Hold"
        why = f"MACD hist={_round(latest, 4)}, no cross in last {cross_lookback} bars → Hold"
    return _reading("MACD", _round(latest, 4), sig, why)


def _compute_bbands(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    length = int(params.get("length", 20))
    std = float(params.get("std", 2))

    bb = df.ta.bbands(length=length, std=std)
    if bb is None or bb.empty:
        raise ValueError("pandas_ta returned no BBands frame")
    lower_col = next((c for c in bb.columns if c.startswith("BBL_")), None)
    upper_col = next((c for c in bb.columns if c.startswith("BBU_")), None)
    middle_col = next((c for c in bb.columns if c.startswith("BBM_")), None)
    if not (lower_col and upper_col and middle_col):
        raise ValueError("BBands columns missing")

    close = float(df["Close"].iloc[-1])
    lower = float(bb[lower_col].iloc[-1])
    upper = float(bb[upper_col].iloc[-1])
    middle = float(bb[middle_col].iloc[-1])
    if not np.isfinite([lower, upper, middle]).all():
        raise ValueError("BBands values are NaN")

    width = upper - lower
    if width <= 0:
        raise ValueError("BBands width is zero")
    distance_pct = (close - middle) / (width / 2) * 100.0

    if close < lower:
        sig: Signal = "Buy"
        why = f"close={_round(close)} < lower band {_round(lower)} → Buy"
    elif close > upper:
        sig = "Sell"
        why = f"close={_round(close)} > upper band {_round(upper)} → Sell"
    else:
        sig = "Hold"
        why = f"close={_round(close)} within bands [{_round(lower)}, {_round(upper)}] → Hold"
    return _reading("BollingerBands", _round(distance_pct), sig, why)


def _compute_stochastic(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    k = int(params.get("k", 14))
    d = int(params.get("d", 3))
    smooth = int(params.get("smooth", 3))
    buy_below = float(thresholds.get("buy_below", 20))
    sell_above = float(thresholds.get("sell_above", 80))

    stoch = df.ta.stoch(k=k, d=d, smooth_k=smooth)
    if stoch is None or stoch.empty:
        raise ValueError("pandas_ta returned no Stochastic frame")
    k_col = next((c for c in stoch.columns if c.startswith("STOCHk_")), None)
    if k_col is None:
        raise ValueError("Stochastic %K column missing")
    k_series = stoch[k_col].dropna()
    if len(k_series) < 2:
        raise ValueError("Stochastic %K has fewer than 2 values")

    latest = float(k_series.iloc[-1])
    prev = float(k_series.iloc[-2])

    if latest < buy_below and latest > prev:
        sig: Signal = "Buy"
        why = f"%K={_round(latest)} < {buy_below} and rising → Buy"
    elif latest > sell_above and latest < prev:
        sig = "Sell"
        why = f"%K={_round(latest)} > {sell_above} and falling → Sell"
    else:
        sig = "Hold"
        why = f"%K={_round(latest)} (prev={_round(prev)}) → Hold"
    return _reading("Stochastic", _round(latest), sig, why)


def _compute_adx(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    length = int(params.get("length", 14))
    trend_min = float(thresholds.get("trend_min", 25))
    no_trade_below = float(thresholds.get("no_trade_below", 20))

    adx_df = df.ta.adx(length=length)
    if adx_df is None or adx_df.empty:
        raise ValueError("pandas_ta returned no ADX frame")
    adx_col = next((c for c in adx_df.columns if c.startswith("ADX_")), None)
    dmp_col = next((c for c in adx_df.columns if c.startswith("DMP_")), None)
    dmn_col = next((c for c in adx_df.columns if c.startswith("DMN_")), None)
    if not (adx_col and dmp_col and dmn_col):
        raise ValueError("ADX columns missing")

    adx_series = adx_df[adx_col].dropna()
    if len(adx_series) < 4:
        raise ValueError("ADX has fewer than 4 values")
    adx_now = float(adx_series.iloc[-1])
    adx_prev3 = float(adx_series.iloc[-4])
    dmp_now = float(adx_df[dmp_col].iloc[-1])
    dmn_now = float(adx_df[dmn_col].iloc[-1])

    rising = adx_now > adx_prev3
    if adx_now < no_trade_below:
        sig: Signal = "No Trade"
        why = f"ADX={_round(adx_now)} < {no_trade_below} → no trend → No Trade"
    elif adx_now > trend_min and dmp_now > dmn_now:
        sig = "Strong Buy" if rising else "Buy"
        why = (
            f"ADX={_round(adx_now)} > {trend_min}, DMP({_round(dmp_now)}) > DMN({_round(dmn_now)})"
            f"{' rising' if rising else ''} → {sig}"
        )
    elif adx_now > trend_min and dmn_now > dmp_now:
        sig = "Sell"
        why = (
            f"ADX={_round(adx_now)} > {trend_min}, DMN({_round(dmn_now)}) > DMP({_round(dmp_now)})"
            f" → Sell"
        )
    else:
        sig = "Hold"
        why = f"ADX={_round(adx_now)} between {no_trade_below} and {trend_min} → Hold"
    return _reading("ADX", _round(adx_now), sig, why)


def _ema_cross_signal(
    name: str,
    fast_series: pd.Series,
    slow_series: pd.Series,
    cross_lookback: int,
    hold_band_pct: float,
    strong_on_cross: bool,
) -> IndicatorReading:
    fast = fast_series.dropna()
    slow = slow_series.dropna()
    n = min(len(fast), len(slow))
    if n < cross_lookback + 1:
        raise ValueError(f"insufficient EMA history ({n} rows) for cross detection")
    fast = fast.iloc[-n:]
    slow = slow.iloc[-n:]

    diff = fast.values - slow.values
    crossed_up = False
    crossed_down = False
    for i in range(1, cross_lookback + 1):
        if diff[-i - 1] <= 0 < diff[-i]:
            crossed_up = True
            break
        if diff[-i - 1] >= 0 > diff[-i]:
            crossed_down = True
            break

    fast_now = float(fast.iloc[-1])
    slow_now = float(slow.iloc[-1])
    pct_diff = (fast_now - slow_now) / slow_now * 100.0
    flag = f"{int(round(fast_now))}>{int(round(slow_now))}" if fast_now > slow_now else f"{int(round(fast_now))}<{int(round(slow_now))}"

    if crossed_up:
        sig: Signal = "Strong Buy" if strong_on_cross else "Buy"
        why = f"{name}: fast crossed above slow within last {cross_lookback} sessions → {sig}"
    elif crossed_down:
        sig = "Strong Sell" if strong_on_cross else "Sell"
        why = f"{name}: fast crossed below slow within last {cross_lookback} sessions → {sig}"
    elif abs(pct_diff) <= hold_band_pct:
        sig = "Hold"
        why = f"{name}: |fast-slow|/slow={_round(abs(pct_diff))}% within ±{hold_band_pct}% → Hold"
    elif pct_diff > 0:
        sig = "Buy"
        why = f"{name}: fast above slow by {_round(pct_diff)}% → Buy"
    else:
        sig = "Sell"
        why = f"{name}: fast below slow by {_round(abs(pct_diff))}% → Sell"
    return _reading(name, flag, sig, why)


def _compute_ema_20_50(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    fast = int(params.get("fast", 20))
    slow = int(params.get("slow", 50))
    fast_series = df.ta.ema(length=fast)
    slow_series = df.ta.ema(length=slow)
    if fast_series is None or slow_series is None:
        raise ValueError("EMA series unavailable")
    return _ema_cross_signal(
        name="EMA_20_50",
        fast_series=fast_series,
        slow_series=slow_series,
        cross_lookback=2,
        hold_band_pct=0.0,
        strong_on_cross=False,
    )


def _compute_ema_50_200(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    fast = int(params.get("fast", 50))
    slow = int(params.get("slow", 200))
    fast_series = df.ta.ema(length=fast)
    slow_series = df.ta.ema(length=slow)
    if fast_series is None or slow_series is None:
        raise ValueError("EMA series unavailable")
    return _ema_cross_signal(
        name="EMA_50_200",
        fast_series=fast_series,
        slow_series=slow_series,
        cross_lookback=5,
        hold_band_pct=1.0,
        strong_on_cross=True,
    )


def _compute_supertrend(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    length = int(params.get("length", 10))
    multiplier = float(params.get("multiplier", 3))

    st = df.ta.supertrend(length=length, multiplier=multiplier)
    if st is None or st.empty:
        raise ValueError("pandas_ta returned no Supertrend frame")
    line_col = next((c for c in st.columns if c.startswith("SUPERT_")), None)
    dir_col = next((c for c in st.columns if c.startswith("SUPERTd_")), None)
    if line_col is None or dir_col is None:
        raise ValueError("Supertrend columns missing")

    line_val = float(st[line_col].dropna().iloc[-1])
    direction = float(st[dir_col].dropna().iloc[-1])
    close = float(df["Close"].iloc[-1])

    if close > line_val and direction > 0:
        sig: Signal = "Buy"
        why = f"close={_round(close)} above Supertrend line {_round(line_val)} → Buy"
    else:
        sig = "Sell"
        why = f"close={_round(close)} below Supertrend line {_round(line_val)} → Sell"
    return _reading("Supertrend", _round(line_val), sig, why)


def _compute_obv(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    lookback = int(params.get("lookback_sessions", 5))
    obv_series = df.ta.obv()
    if obv_series is None:
        raise ValueError("pandas_ta returned no OBV series")
    obv = obv_series.dropna()
    if len(obv) < lookback:
        raise ValueError(f"OBV has fewer than {lookback} values")
    last_n = obv.iloc[-lookback:].values.astype(float)
    x = np.arange(lookback, dtype=float)
    # least-squares slope; sign tells us trend direction over the lookback window
    slope = float(np.polyfit(x, last_n, 1)[0])
    scale = float(max(abs(last_n.mean()), 1.0))
    norm_slope = slope / scale

    if norm_slope > 1e-4:
        sig: Signal = "Buy"
        why = f"OBV rising over last {lookback} sessions (slope={_round(norm_slope, 6)}) → Buy"
    elif norm_slope < -1e-4:
        sig = "Sell"
        why = f"OBV falling over last {lookback} sessions (slope={_round(norm_slope, 6)}) → Sell"
    else:
        sig = "Hold"
        why = f"OBV flat over last {lookback} sessions → Hold"
    return _reading("OBV", _round(slope, 2), sig, why)


def _compute_atr_momentum(df: pd.DataFrame, params: dict, thresholds: dict) -> IndicatorReading:
    atr_length = int(params.get("atr_length", 14))
    return_lookback = int(params.get("return_lookback", 10))
    multiplier = float(params.get("multiplier", 1.5))

    atr_series = df.ta.atr(length=atr_length)
    if atr_series is None:
        raise ValueError("pandas_ta returned no ATR series")
    atr_now = _last_finite(atr_series)
    close = df["Close"].dropna()
    if len(close) < return_lookback + 1:
        raise ValueError(f"need {return_lookback + 1} closes for ATR momentum")
    ret = float(close.iloc[-1] - close.iloc[-return_lookback - 1])
    threshold = multiplier * atr_now
    ratio = ret / atr_now if atr_now > 0 else 0.0

    if ret > threshold:
        sig: Signal = "Buy"
        why = f"{return_lookback}d return={_round(ret)} > {multiplier}×ATR({_round(threshold)}) → Buy"
    elif ret < -threshold:
        sig = "Sell"
        why = f"{return_lookback}d return={_round(ret)} < -{multiplier}×ATR(-{_round(threshold)}) → Sell"
    else:
        sig = "Hold"
        why = f"{return_lookback}d return={_round(ret)} within ±{multiplier}×ATR ({_round(threshold)}) → Hold"
    return _reading("ATR_Momentum", _round(ratio), sig, why)


_DISPATCH: dict[str, Callable[[pd.DataFrame, dict, dict], IndicatorReading]] = {
    "RSI": _compute_rsi,
    "MACD": _compute_macd,
    "BollingerBands": _compute_bbands,
    "Stochastic": _compute_stochastic,
    "ADX": _compute_adx,
    "EMA_20_50": _compute_ema_20_50,
    "EMA_50_200": _compute_ema_50_200,
    "Supertrend": _compute_supertrend,
    "OBV": _compute_obv,
    "ATR_Momentum": _compute_atr_momentum,
}


def compute_indicators(ticker: str, df: pd.DataFrame, settings: Settings) -> StockIndicators:
    indicators_cfg: list[dict[str, Any]] = settings.get("indicators", default=[]) or []
    readings: list[IndicatorReading] = []
    errors: list[str] = []

    for cfg in indicators_cfg:
        if not cfg.get("enabled", True):
            continue
        name = cfg.get("name")
        if name not in _DISPATCH:
            msg = f"{name}: no compute function registered"
            errors.append(msg)
            log.warning("%s for %s", msg, ticker)
            readings.append(_reading(str(name), None, "N/A", f"error: {msg}"))
            continue
        params = cfg.get("params") or {}
        thresholds = cfg.get("thresholds") or {}
        try:
            readings.append(_DISPATCH[name](df, params, thresholds))
        except Exception as exc:  # noqa: BLE001 — per-indicator failures must not abort the stock
            msg = f"{name}: {exc}"
            errors.append(msg)
            log.warning("indicator failed for %s — %s", ticker, msg)
            readings.append(
                IndicatorReading(
                    name=name,
                    reading=None,
                    signal="N/A",
                    score=0.0,
                    reasoning=f"error: {exc}",
                )
            )

    return StockIndicators(ticker=ticker, readings=readings, source="api", errors=errors)
