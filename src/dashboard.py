"""Interactive Streamlit dashboard for live indicator analysis.

Run from the project root:
    streamlit run src/dashboard.py
"""

from __future__ import annotations

import logging

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.data.api_fetcher import fetch_ohlc, fetch_quote
from src.data.dispatcher import get_indicators
from src.data.types import IndicatorReading, StockIndicators
from src.utils.config import load_settings
from src.utils.nifty50 import NIFTY_50

logging.basicConfig(level=logging.INFO)


SIGNAL_COLORS = {
    "Strong Buy": "#0a7d24",
    "Buy": "#3cb371",
    "Hold": "#d4a017",
    "Sell": "#cc4444",
    "Strong Sell": "#8b0000",
    "No Trade": "#888888",
    "N/A": "#bbbbbb",
}


def main() -> None:
    st.set_page_config(page_title="Realtime Trade Checker", layout="wide")
    st.title("Realtime Trade Checker")
    st.caption("Live technical analysis on NSE stocks — TradingView primary, API fallback.")

    settings = load_settings()

    with st.sidebar:
        st.header("Inputs")
        ticker = st.selectbox(
            "Ticker (NSE)",
            options=NIFTY_50,
            index=NIFTY_50.index("RELIANCE") if "RELIANCE" in NIFTY_50 else 0,
            help="Pick a Nifty 50 stock or type any NSE symbol below.",
        )
        custom = st.text_input("...or custom ticker", value="").strip().upper()
        if custom:
            ticker = custom

        source = st.radio(
            "Data source",
            options=["auto", "api", "tradingview"],
            index=1,
            help="auto → TradingView with API fallback. api → yfinance only (no login).",
        )
        days = st.slider("Days of history", min_value=200, max_value=600, value=400, step=50)

        run = st.button("Run analysis", type="primary", use_container_width=True)

    if not run:
        st.info("Pick a ticker on the left and click **Run analysis**.")
        return

    with st.spinner(f"Fetching data for {ticker}..."):
        try:
            ohlc = fetch_ohlc(ticker, days=days)
        except Exception as exc:
            st.error(f"Could not fetch OHLC for {ticker}: {exc}")
            return
        try:
            quote = fetch_quote(ticker)
        except Exception:
            quote = None
        result = get_indicators(ticker, source, settings)

    _render_header(ticker, quote, result)
    _render_chart(ticker, ohlc)
    _render_indicators(result.readings)
    _render_errors(result.errors)


def _render_header(ticker: str, quote: dict | None, result: StockIndicators) -> None:
    counts = _count_signals(result.readings)
    cols = st.columns(6)
    cols[0].metric("Ticker", ticker)
    if quote:
        cols[1].metric("Last", f"₹{quote['last']:,.2f}", f"{quote['change_pct']:+.2f}%")
    else:
        cols[1].metric("Last", "n/a")
    cols[2].metric("Source used", result.source)
    cols[3].metric("Buys", counts["buys"])
    cols[4].metric("Sells", counts["sells"])
    cols[5].metric("Holds / N-T", counts["holds"])


def _render_chart(ticker: str, ohlc: pd.DataFrame) -> None:
    recent = ohlc.tail(180)
    fig = go.Figure()
    fig.add_trace(
        go.Candlestick(
            x=recent.index,
            open=recent["Open"], high=recent["High"],
            low=recent["Low"], close=recent["Close"],
            name="Price",
        )
    )
    ema20 = recent["Close"].ewm(span=20, adjust=False).mean()
    ema50 = recent["Close"].ewm(span=50, adjust=False).mean()
    fig.add_trace(go.Scatter(x=recent.index, y=ema20, mode="lines", name="EMA 20", line={"width": 1.2}))
    fig.add_trace(go.Scatter(x=recent.index, y=ema50, mode="lines", name="EMA 50", line={"width": 1.2}))
    fig.update_layout(
        title=f"{ticker} — last 180 trading days",
        xaxis_rangeslider_visible=False,
        height=420,
        margin={"l": 10, "r": 10, "t": 40, "b": 10},
    )
    st.plotly_chart(fig, use_container_width=True)


def _render_indicators(readings: list[IndicatorReading]) -> None:
    if not readings:
        st.warning("No indicator readings produced.")
        return
    rows = [
        {
            "Indicator": r.name,
            "Signal": r.signal,
            "Reading": r.reading,
            "Score": r.score,
            "Reasoning": r.reasoning,
        }
        for r in readings
    ]
    df = pd.DataFrame(rows)
    styled = df.style.apply(_style_signal_col, axis=1)
    st.subheader("Indicator readings")
    st.dataframe(styled, use_container_width=True, hide_index=True)


def _style_signal_col(row: pd.Series) -> list[str]:
    color = SIGNAL_COLORS.get(row["Signal"], "#ffffff")
    base = [""] * len(row)
    if "Signal" in row.index:
        base[row.index.get_loc("Signal")] = f"background-color: {color}; color: white; font-weight: 600"
    return base


def _render_errors(errors: list[str]) -> None:
    if not errors:
        return
    with st.expander(f"Errors ({len(errors)})", expanded=False):
        for e in errors:
            st.write(f"- {e}")


def _count_signals(readings: list[IndicatorReading]) -> dict[str, int]:
    buys = sum(1 for r in readings if r.signal in ("Buy", "Strong Buy"))
    sells = sum(1 for r in readings if r.signal in ("Sell", "Strong Sell"))
    holds = sum(1 for r in readings if r.signal in ("Hold", "No Trade", "N/A"))
    return {"buys": buys, "sells": sells, "holds": holds}


main()
