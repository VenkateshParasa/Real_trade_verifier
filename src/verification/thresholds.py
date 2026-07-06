"""Universal indicator interpretation. Given an indicator value (or set of values)
computed at sig_date and the trade's signal direction, judge whether the indicator
SUPPORTS or CONTRADICTS that signal, or is INDISTINCT.

Strategy-specific rules live in Trade_picker; here we apply only textbook
indicator thresholds so the verification is independent of the strategy logic.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from typing import Callable, Literal

import pandas as pd
import pandas_ta as ta

from src.verification.strategy_registry import IndicatorSpec
from src.verification.types import IndicatorJudgment

log = logging.getLogger(__name__)

Direction = Literal["BUY", "SELL"]
Judgment = Literal["supports", "contradicts", "indistinct", "no_data"]

_INDISTINCT = "indistinct"
_SUPPORTS = "supports"
_CONTRADICTS = "contradicts"


@dataclass
class _Context:
    df: pd.DataFrame
    row_idx: int


JudgeFn = Callable[[IndicatorSpec, _Context, Direction], IndicatorJudgment]


def judge_all(
    df: pd.DataFrame,
    sig_date_iloc: int,
    indicators: list[IndicatorSpec],
    direction: Direction,
) -> list[IndicatorJudgment]:
    ctx = _Context(df=df, row_idx=sig_date_iloc)
    results: list[IndicatorJudgment] = []
    for spec in indicators:
        fn = _JUDGES.get(spec.judge_key.upper())
        if fn is None:
            results.append(
                IndicatorJudgment(
                    name=spec.judge_key,
                    value=None,
                    judgment="no_data",
                    reasoning=f"no judge implemented for key {spec.judge_key}",
                )
            )
            continue
        try:
            results.append(fn(spec, ctx, direction))
        except Exception as exc:
            log.warning("indicator judge %s failed: %s", spec.judge_key, exc)
            results.append(
                IndicatorJudgment(
                    name=spec.judge_key,
                    value=None,
                    judgment="no_data",
                    reasoning=f"error: {exc}",
                )
            )
    return results


def _at(series: pd.Series, idx: int) -> float | None:
    if idx < 0 or idx >= len(series):
        return None
    val = series.iloc[idx]
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    return float(val)


def _judge_cci(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 20))
    cci = ctx.df.ta.cci(length=length)
    val = _at(cci, ctx.row_idx)
    if val is None:
        return IndicatorJudgment("CCI", None, "no_data", "CCI unavailable at sig_date")
    if direction == "BUY":
        if val < -100:
            return IndicatorJudgment("CCI", val, _SUPPORTS, f"CCI={val:.1f} < -100 (oversold) supports BUY")
        if val > 100:
            return IndicatorJudgment("CCI", val, _CONTRADICTS, f"CCI={val:.1f} > 100 (overbought) contradicts BUY")
    else:
        if val > 100:
            return IndicatorJudgment("CCI", val, _SUPPORTS, f"CCI={val:.1f} > 100 (overbought) supports SELL")
        if val < -100:
            return IndicatorJudgment("CCI", val, _CONTRADICTS, f"CCI={val:.1f} < -100 (oversold) contradicts SELL")
    return IndicatorJudgment("CCI", val, _INDISTINCT, f"CCI={val:.1f} in neutral zone (-100..100)")


def _judge_vwap(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    vwap = ctx.df.ta.vwap()
    close = ctx.df["Close"]
    v = _at(vwap, ctx.row_idx)
    c = _at(close, ctx.row_idx)
    if v is None or c is None:
        return IndicatorJudgment("VWAP", v, "no_data", "VWAP or Close unavailable at sig_date")
    above = c > v
    if direction == "BUY":
        verdict = _SUPPORTS if above else _CONTRADICTS
        reason = f"Close={c:.2f} {'above' if above else 'below'} VWAP={v:.2f} {'supports' if above else 'contradicts'} BUY"
    else:
        verdict = _CONTRADICTS if above else _SUPPORTS
        reason = f"Close={c:.2f} {'above' if above else 'below'} VWAP={v:.2f} {'contradicts' if above else 'supports'} SELL"
    return IndicatorJudgment("VWAP", v, verdict, reason)


def _judge_rsi(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 14))
    rsi = ctx.df.ta.rsi(length=length)
    val = _at(rsi, ctx.row_idx)
    if val is None:
        return IndicatorJudgment("RSI", None, "no_data", "RSI unavailable")
    if direction == "BUY":
        if val < 30:
            return IndicatorJudgment("RSI", val, _SUPPORTS, f"RSI={val:.1f} < 30 (oversold) supports BUY")
        if val > 70:
            return IndicatorJudgment("RSI", val, _CONTRADICTS, f"RSI={val:.1f} > 70 contradicts BUY")
    else:
        if val > 70:
            return IndicatorJudgment("RSI", val, _SUPPORTS, f"RSI={val:.1f} > 70 (overbought) supports SELL")
        if val < 30:
            return IndicatorJudgment("RSI", val, _CONTRADICTS, f"RSI={val:.1f} < 30 contradicts SELL")
    return IndicatorJudgment("RSI", val, _INDISTINCT, f"RSI={val:.1f} in 30-70 neutral zone")


def _judge_mfi(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 14))
    mfi = ctx.df.ta.mfi(length=length)
    val = _at(mfi, ctx.row_idx)
    if val is None:
        return IndicatorJudgment("MFI", None, "no_data", "MFI unavailable")
    if direction == "BUY":
        if val < 20:
            return IndicatorJudgment("MFI", val, _SUPPORTS, f"MFI={val:.1f} < 20 supports BUY")
        if val > 80:
            return IndicatorJudgment("MFI", val, _CONTRADICTS, f"MFI={val:.1f} > 80 contradicts BUY")
    else:
        if val > 80:
            return IndicatorJudgment("MFI", val, _SUPPORTS, f"MFI={val:.1f} > 80 supports SELL")
        if val < 20:
            return IndicatorJudgment("MFI", val, _CONTRADICTS, f"MFI={val:.1f} < 20 contradicts SELL")
    return IndicatorJudgment("MFI", val, _INDISTINCT, f"MFI={val:.1f} in 20-80 neutral zone")


def _judge_macd(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    fast = int(spec.params.get("fast", 12))
    slow = int(spec.params.get("slow", 26))
    sig = int(spec.params.get("signal", 9))
    macd_df = ctx.df.ta.macd(fast=fast, slow=slow, signal=sig)
    hist_col = next((c for c in macd_df.columns if c.startswith("MACDh_")), None)
    if hist_col is None:
        return IndicatorJudgment("MACD", None, "no_data", "MACD histogram column missing")
    hist_val = _at(macd_df[hist_col], ctx.row_idx)
    if hist_val is None:
        return IndicatorJudgment("MACD", None, "no_data", "MACD histogram NaN at sig_date")
    if direction == "BUY":
        verdict = _SUPPORTS if hist_val > 0 else _CONTRADICTS
        return IndicatorJudgment("MACD", hist_val, verdict, f"MACD hist={hist_val:.3f} {'>' if hist_val > 0 else '<='} 0")
    else:
        verdict = _SUPPORTS if hist_val < 0 else _CONTRADICTS
        return IndicatorJudgment("MACD", hist_val, verdict, f"MACD hist={hist_val:.3f} {'<' if hist_val < 0 else '>='} 0")


def _judge_ema_fast(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    return _judge_ema_relative(spec, ctx, direction, "EMA_FAST", relation_to="close")


def _judge_ema_slow(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    return _judge_ema_relative(spec, ctx, direction, "EMA_SLOW", relation_to="close")


def _judge_ema_relative(spec: IndicatorSpec, ctx: _Context, direction: Direction, label: str, relation_to: str) -> IndicatorJudgment:
    length = int(spec.params.get("length", 20))
    ema = ctx.df.ta.ema(length=length)
    e = _at(ema, ctx.row_idx)
    c = _at(ctx.df["Close"], ctx.row_idx)
    if e is None or c is None:
        return IndicatorJudgment(label, e, "no_data", f"{label} or Close unavailable")
    above = c > e
    if direction == "BUY":
        verdict = _SUPPORTS if above else _CONTRADICTS
    else:
        verdict = _CONTRADICTS if above else _SUPPORTS
    return IndicatorJudgment(label, e, verdict, f"Close={c:.2f} {'above' if above else 'below'} EMA{length}={e:.2f}")


def _judge_bbands(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 20))
    std = float(spec.params.get("std", 2))
    bb = ctx.df.ta.bbands(length=length, std=std)
    lower = next((c for c in bb.columns if c.startswith("BBL_")), None)
    upper = next((c for c in bb.columns if c.startswith("BBU_")), None)
    if lower is None or upper is None:
        return IndicatorJudgment("BBANDS", None, "no_data", "BBands columns missing")
    low = _at(bb[lower], ctx.row_idx)
    up = _at(bb[upper], ctx.row_idx)
    close = _at(ctx.df["Close"], ctx.row_idx)
    if low is None or up is None or close is None:
        return IndicatorJudgment("BBANDS", None, "no_data", "BBands or Close NaN")
    if direction == "BUY":
        if close <= low:
            return IndicatorJudgment("BBANDS", close, _SUPPORTS, f"Close={close:.2f} at/below lower band {low:.2f} supports BUY")
        if close >= up:
            return IndicatorJudgment("BBANDS", close, _CONTRADICTS, f"Close={close:.2f} at/above upper band {up:.2f} contradicts BUY")
    else:
        if close >= up:
            return IndicatorJudgment("BBANDS", close, _SUPPORTS, f"Close={close:.2f} at/above upper band {up:.2f} supports SELL")
        if close <= low:
            return IndicatorJudgment("BBANDS", close, _CONTRADICTS, f"Close={close:.2f} at/below lower band {low:.2f} contradicts SELL")
    return IndicatorJudgment("BBANDS", close, _INDISTINCT, f"Close={close:.2f} within bands [{low:.2f},{up:.2f}]")


def _judge_stoch_rsi(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 14))
    stoch = ctx.df.ta.stochrsi(length=length)
    k_col = next((c for c in stoch.columns if c.startswith("STOCHRSIk_")), None)
    if k_col is None:
        return IndicatorJudgment("STOCH_RSI", None, "no_data", "Stoch RSI %K column missing")
    val = _at(stoch[k_col], ctx.row_idx)
    if val is None:
        return IndicatorJudgment("STOCH_RSI", None, "no_data", "Stoch RSI %K NaN")
    if direction == "BUY":
        if val < 20:
            return IndicatorJudgment("STOCH_RSI", val, _SUPPORTS, f"%K={val:.1f} < 20 supports BUY")
        if val > 80:
            return IndicatorJudgment("STOCH_RSI", val, _CONTRADICTS, f"%K={val:.1f} > 80 contradicts BUY")
    else:
        if val > 80:
            return IndicatorJudgment("STOCH_RSI", val, _SUPPORTS, f"%K={val:.1f} > 80 supports SELL")
        if val < 20:
            return IndicatorJudgment("STOCH_RSI", val, _CONTRADICTS, f"%K={val:.1f} < 20 contradicts SELL")
    return IndicatorJudgment("STOCH_RSI", val, _INDISTINCT, f"%K={val:.1f} in neutral zone")


def _judge_supertrend(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 10))
    mult = float(spec.params.get("multiplier", 3))
    st = ctx.df.ta.supertrend(length=length, multiplier=mult)
    dir_col = next((c for c in st.columns if c.startswith("SUPERTd_")), None)
    if dir_col is None:
        return IndicatorJudgment("SUPERTREND", None, "no_data", "Supertrend direction column missing")
    val = _at(st[dir_col], ctx.row_idx)
    if val is None:
        return IndicatorJudgment("SUPERTREND", None, "no_data", "Supertrend direction NaN")
    bullish = val > 0
    if direction == "BUY":
        verdict = _SUPPORTS if bullish else _CONTRADICTS
    else:
        verdict = _SUPPORTS if not bullish else _CONTRADICTS
    return IndicatorJudgment("SUPERTREND", val, verdict, f"Supertrend direction={'bullish' if bullish else 'bearish'}")


def _judge_adx(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    length = int(spec.params.get("length", 14))
    adx_df = ctx.df.ta.adx(length=length)
    adx_col = next((c for c in adx_df.columns if c.startswith("ADX_")), None)
    dmp = next((c for c in adx_df.columns if c.startswith("DMP_")), None)
    dmn = next((c for c in adx_df.columns if c.startswith("DMN_")), None)
    if not all([adx_col, dmp, dmn]):
        return IndicatorJudgment("ADX", None, "no_data", "ADX columns missing")
    adx_val = _at(adx_df[adx_col], ctx.row_idx)
    p = _at(adx_df[dmp], ctx.row_idx)
    n = _at(adx_df[dmn], ctx.row_idx)
    if adx_val is None or p is None or n is None:
        return IndicatorJudgment("ADX", adx_val, "no_data", "ADX/DMP/DMN NaN")
    if adx_val < 20:
        return IndicatorJudgment("ADX", adx_val, _INDISTINCT, f"ADX={adx_val:.1f} < 20 (no trend)")
    bullish_trend = p > n
    if direction == "BUY":
        verdict = _SUPPORTS if bullish_trend else _CONTRADICTS
    else:
        verdict = _SUPPORTS if not bullish_trend else _CONTRADICTS
    return IndicatorJudgment("ADX", adx_val, verdict, f"ADX={adx_val:.1f}, DI+ {'>' if bullish_trend else '<='} DI-")


def _judge_obv(spec: IndicatorSpec, ctx: _Context, direction: Direction) -> IndicatorJudgment:
    lookback = int(spec.params.get("lookback_sessions", 5))
    obv = ctx.df.ta.obv()
    if ctx.row_idx < lookback:
        return IndicatorJudgment("OBV", None, "no_data", "insufficient OBV history")
    window = obv.iloc[ctx.row_idx - lookback : ctx.row_idx + 1]
    if window.isna().any():
        return IndicatorJudgment("OBV", None, "no_data", "OBV window contains NaN")
    rising = window.iloc[-1] > window.iloc[0]
    if direction == "BUY":
        verdict = _SUPPORTS if rising else _CONTRADICTS
    else:
        verdict = _SUPPORTS if not rising else _CONTRADICTS
    return IndicatorJudgment("OBV", float(window.iloc[-1]), verdict, f"OBV {'rising' if rising else 'falling'} over last {lookback} sessions")


_JUDGES: dict[str, JudgeFn] = {
    "CCI": _judge_cci,
    "VWAP": _judge_vwap,
    "RSI": _judge_rsi,
    "MFI": _judge_mfi,
    "MACD": _judge_macd,
    "EMA_FAST": _judge_ema_fast,
    "EMA_SLOW": _judge_ema_slow,
    "BBANDS": _judge_bbands,
    "STOCH_RSI": _judge_stoch_rsi,
    "SUPERTREND": _judge_supertrend,
    "ADX": _judge_adx,
    "OBV": _judge_obv,
}


def aggregate(judgments: list[IndicatorJudgment]) -> str:
    if not judgments:
        return "no_data"
    valid = [j for j in judgments if j.judgment != "no_data"]
    if not valid:
        return "no_data"
    supports = sum(1 for j in valid if j.judgment == _SUPPORTS)
    contradicts = sum(1 for j in valid if j.judgment == _CONTRADICTS)
    indistinct = sum(1 for j in valid if j.judgment == _INDISTINCT)
    if contradicts > 0 and supports == 0:
        return "contradicts"
    if supports > 0 and contradicts == 0 and indistinct == 0:
        return "supports"
    if supports > contradicts:
        return "supports" if contradicts == 0 else "mixed"
    if contradicts > supports:
        return "contradicts" if supports == 0 else "mixed"
    return "indistinct"
