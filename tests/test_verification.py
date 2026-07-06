"""Offline unit tests for the trade-verification module.

Covers the three pieces that can be tested without a browser or network:
  - html_parser.parse_html  (reads the Trade_picker HTML format)
  - thresholds.judge_all / aggregate  (indicator support/contradict logic)
  - verifier.verify_trades / _match / _combine  (price match + overall verdict)

The chart_scraper (Playwright/TradingView) is intentionally not tested here —
it requires a live browser + login and is validated manually.
"""

from __future__ import annotations

from datetime import date

import pandas as pd
import pytest

from src.verification import verifier
from src.verification.html_parser import parse_html
from src.verification.strategy_registry import IndicatorSpec, StrategySpec
from src.verification.thresholds import aggregate, judge_all
from src.verification.types import IndicatorJudgment, Trade


# --------------------------------------------------------------------------- #
# Helpers                                                                      #
# --------------------------------------------------------------------------- #

# The exact header set html_parser requires (after normalization).
_HEADERS = ["Strategy", "Symbol", "Signal", "Sig Date", "Entry Date", "Entry", "Exit Date", "Exit", "Result"]


def _write_html(tmp_path, rows, headers=_HEADERS):
    thead = "".join(f"<th>{h}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    html = (
        f"<html><body><table>"
        f"<thead><tr>{thead}</tr></thead><tbody>{body}</tbody>"
        f"</table></body></html>"
    )
    path = tmp_path / "trades.html"
    path.write_text(html, encoding="utf-8")
    return path


def _ohlc(closes, start="2026-01-01"):
    idx = pd.date_range(start, periods=len(closes), freq="D")
    return pd.DataFrame(
        {
            "Open": closes,
            "High": [c * 1.01 for c in closes],
            "Low": [c * 0.99 for c in closes],
            "Close": closes,
            "Volume": [1_000] * len(closes),
        },
        index=idx,
    )


# --------------------------------------------------------------------------- #
# html_parser                                                                  #
# --------------------------------------------------------------------------- #

def test_parse_basic_rows(tmp_path):
    rows = [
        ["CCI_VWAP", "RELIANCE", "buy", "2026-06-01", "2026-06-02", "₹2,500.50", "2026-06-10", "₹2,600.00", "WIN"],
        ["RSI_BB", "TCS", "sell", "2026-06-03", "2026-06-04", "3,100.00", "2026-06-09", "3,000.00", "LOSS"],
    ]
    trades = parse_html(_write_html(tmp_path, rows))
    assert len(trades) == 2

    t = trades[0]
    assert t.strategy == "CCI_VWAP"
    assert t.symbol == "RELIANCE"
    assert t.signal == "BUY"                      # normalized to upper
    assert t.sig_date == date(2026, 6, 1)
    assert t.entry_date == date(2026, 6, 2)
    assert t.entry_price == pytest.approx(2500.50)  # ₹ and comma stripped
    assert t.exit_price == pytest.approx(2600.00)
    assert trades[1].signal == "SELL"


def test_parse_missing_required_column_raises(tmp_path):
    headers = ["Strategy", "Symbol", "Sig Date", "Entry Date", "Entry", "Exit Date", "Exit", "Result"]  # no Signal
    rows = [["CCI_VWAP", "RELIANCE", "2026-06-01", "2026-06-02", "2500", "2026-06-10", "2600", "WIN"]]
    with pytest.raises(ValueError, match="missing expected columns"):
        parse_html(_write_html(tmp_path, rows, headers=headers))


def test_parse_skips_malformed_row(tmp_path):
    rows = [
        ["CCI_VWAP", "RELIANCE", "buy", "2026-06-01", "2026-06-02", "2500", "2026-06-10", "2600", "WIN"],
        ["CCI_VWAP", "TCS", "buy", "not-a-date", "2026-06-02", "2500", "2026-06-10", "2600", "WIN"],
    ]
    trades = parse_html(_write_html(tmp_path, rows))
    assert len(trades) == 1          # bad-date row skipped, no crash
    assert trades[0].symbol == "RELIANCE"


def test_parse_accepts_dd_mm_yyyy_dates(tmp_path):
    rows = [["CCI_VWAP", "RELIANCE", "buy", "01-06-2026", "02-06-2026", "2500", "10-06-2026", "2600", "WIN"]]
    trades = parse_html(_write_html(tmp_path, rows))
    assert trades[0].sig_date == date(2026, 6, 1)


def test_parse_embedded_json(tmp_path):
    # Current Trade_picker format: trades embedded as JSON in a <script>, table rendered client-side.
    payload = (
        'const D = {"strategy": "RSI_BB", "generated_at": "x", "all_trades": ['
        '{"strategy": "RSI_BB", "symbol": "reliance", "signal": "BUY",'
        ' "signal_date": "2026-03-03", "entry_date": "2026-03-06", "entry_price": 14.07,'
        ' "exit_date": "2026-03-10", "exit_price": 15.30, "exit_reason": "TP_Hit",'
        ' "pnl_pct": 8.7, "hold_days": 4.0},'
        '{"strategy": "RSI_BB", "symbol": "TCS", "signal": "SELL",'
        ' "signal_date": "2026-04-01", "entry_date": "2026-04-02", "entry_price": 3100.0,'
        ' "exit_date": "2026-04-05", "exit_price": 3200.0, "exit_reason": "SL_Hit",'
        ' "pnl_pct": -3.2, "hold_days": 3.0}'
        ']};'
        '\nfunction render(){ /* builds <td> rows client-side */ }'
    )
    html = f"<html><body><table><thead><tr><th>Symbol</th></tr></thead><tbody></tbody></table>" \
           f"<script>{payload}</script></body></html>"
    path = tmp_path / "backtest.html"
    path.write_text(html, encoding="utf-8")

    trades = parse_html(path)
    assert len(trades) == 2
    assert trades[0].symbol == "RELIANCE"           # upper-cased
    assert trades[0].signal == "BUY"
    assert trades[0].sig_date == date(2026, 3, 3)   # from signal_date
    assert trades[0].entry_price == pytest.approx(14.07)
    assert trades[0].exit_price == pytest.approx(15.30)
    assert trades[0].reason == "TP_Hit"             # from exit_reason
    assert trades[0].result == "WIN"                # derived from pnl_pct > 0
    assert trades[1].result == "LOSS"               # pnl_pct < 0
    assert trades[1].days == 3


def test_parse_embedded_json_paper_eod_all_closed(tmp_path):
    # Paper EOD reports use `all_closed` with reason/pnl/hold_mins field names.
    payload = (
        'const D = {"generated_at": "x", "all_closed": ['
        '{"strategy": "CCI_VWAP", "symbol": "INFY", "signal": "buy",'
        ' "signal_date": "2026-06-01", "entry_date": "2026-06-02", "entry_price": 1500.0,'
        ' "exit_date": "2026-06-03", "exit_price": 1560.0, "reason": "TP_Hit",'
        ' "pnl": 4.0, "pnl_abs": 6000.0, "hold_mins": 2880}'
        ']};'
    )
    html = f"<html><body><script>{payload}</script></body></html>"
    path = tmp_path / "paper_eod.html"
    path.write_text(html, encoding="utf-8")

    trades = parse_html(path)
    assert len(trades) == 1
    t = trades[0]
    assert t.symbol == "INFY"
    assert t.signal == "BUY"
    assert t.reason == "TP_Hit"          # from `reason`
    assert t.pnl_pct == pytest.approx(4.0)   # from `pnl`
    assert t.result == "WIN"
    assert t.days == 2                    # hold_mins 2880 / 1440


# --------------------------------------------------------------------------- #
# thresholds.aggregate                                                         #
# --------------------------------------------------------------------------- #

def _j(judgment):
    return IndicatorJudgment(name="X", value=1.0, judgment=judgment, reasoning="")


def test_aggregate_all_supports():
    assert aggregate([_j("supports"), _j("supports")]) == "supports"


def test_aggregate_contradicts_only():
    assert aggregate([_j("contradicts"), _j("no_data")]) == "contradicts"


def test_aggregate_supports_with_one_contradict_is_mixed():
    assert aggregate([_j("supports"), _j("supports"), _j("contradicts")]) == "mixed"


def test_aggregate_tie_is_indistinct():
    assert aggregate([_j("supports"), _j("contradicts")]) == "indistinct"


def test_aggregate_empty_and_all_nodata():
    assert aggregate([]) == "no_data"
    assert aggregate([_j("no_data"), _j("no_data")]) == "no_data"


# --------------------------------------------------------------------------- #
# thresholds.judge_all                                                         #
# --------------------------------------------------------------------------- #

def test_judge_unknown_key_returns_no_data():
    df = _ohlc([100.0] * 30)
    out = judge_all(df, 29, [IndicatorSpec(tv_name="Foo", judge_key="NOPE", params={})], "BUY")
    assert len(out) == 1
    assert out[0].judgment == "no_data"


def test_judge_rsi_oversold_supports_buy_contradicts_sell():
    # Monotonic decline → RSI near 0 → oversold.
    df = _ohlc([100.0 - i for i in range(60)])
    spec = [IndicatorSpec(tv_name="RSI", judge_key="RSI", params={"length": 14})]

    buy = judge_all(df, 59, spec, "BUY")[0]
    assert buy.judgment == "supports"

    sell = judge_all(df, 59, spec, "SELL")[0]
    assert sell.judgment == "contradicts"


# --------------------------------------------------------------------------- #
# verifier — price match helpers                                               #
# --------------------------------------------------------------------------- #

def test_match_within_and_outside_tolerance():
    assert verifier._match(100.5, 100.0) == "match"   # 0.5% == tolerance
    assert verifier._match(101.0, 100.0) == "off"     # 1% > tolerance
    assert verifier._match(100.0, 0.0) == "no_data"


def test_combine_prices_match_no_signal_is_partial():
    assert verifier._combine("no_data", "match", "match") == "partial"


def test_combine_supports_and_prices_match_is_correct():
    assert verifier._combine("supports", "match", "match") == "correct"


def test_combine_contradicts_is_incorrect():
    assert verifier._combine("contradicts", "match", "match") == "incorrect"


# --------------------------------------------------------------------------- #
# verifier — end-to-end with a stubbed OHLC feed (no network)                  #
# --------------------------------------------------------------------------- #

def _trade(**over):
    base = dict(
        strategy="CCI_VWAP", symbol="RELIANCE", signal="BUY",
        sig_date=date(2026, 1, 5), entry_date=date(2026, 1, 6),
        entry_price=100.0, exit_date=date(2026, 1, 12), exit_price=110.0,
        reason="", pnl_pct=0.0, days=6, result="WIN",
    )
    base.update(over)
    return Trade(**base)


def test_verify_prices_match(monkeypatch):
    # Build 20 days; set the entry/exit closes to known values.
    closes = [100.0] * 20
    df = _ohlc(closes)
    df.loc[pd.Timestamp("2026-01-06"), "Close"] = 100.0   # entry
    df.loc[pd.Timestamp("2026-01-12"), "Close"] = 110.0   # exit
    monkeypatch.setattr(verifier, "fetch_ohlc", lambda symbol, days=400: df)

    out = verifier.verify_trades([_trade()], registry={})   # empty registry → no indicator check
    assert len(out) == 1
    v = out[0]
    assert v.entry_match == "match"
    assert v.exit_match == "match"
    assert v.overall == "partial"       # prices match but signal not checked


def test_verify_price_off(monkeypatch):
    df = _ohlc([100.0] * 20)
    df.loc[pd.Timestamp("2026-01-06"), "Close"] = 100.0
    df.loc[pd.Timestamp("2026-01-12"), "Close"] = 110.0
    monkeypatch.setattr(verifier, "fetch_ohlc", lambda symbol, days=400: df)

    out = verifier.verify_trades([_trade(exit_price=130.0)], registry={})  # claimed exit far off
    assert out[0].exit_match == "off"


def test_verify_no_ohlc_is_unverifiable(monkeypatch):
    def _boom(symbol, days=400):
        raise RuntimeError("network down")
    monkeypatch.setattr(verifier, "fetch_ohlc", _boom)

    out = verifier.verify_trades([_trade()], registry={})
    assert out[0].overall == "unverifiable"
    assert any("no OHLC" in e for e in out[0].errors)


def test_verify_indicator_supports_makes_correct(monkeypatch):
    # Declining prices → RSI oversold → supports a BUY at sig_date.
    closes = [200.0 - i for i in range(40)]
    df = _ohlc(closes)
    # Pin entry/exit closes to match the trade's claimed prices exactly.
    entry_close = float(df.loc[pd.Timestamp("2026-01-06"), "Close"])
    exit_close = float(df.loc[pd.Timestamp("2026-01-12"), "Close"])
    monkeypatch.setattr(verifier, "fetch_ohlc", lambda symbol, days=400: df)

    registry = {
        "CCI_VWAP": StrategySpec(
            name="CCI_VWAP", description="", timeframe="1D",
            indicators=[IndicatorSpec(tv_name="RSI", judge_key="RSI", params={"length": 14})],
        )
    }
    trade = _trade(entry_price=entry_close, exit_price=exit_close)
    v = verifier.verify_trades([trade], registry=registry)[0]
    assert v.signal_verdict == "supports"
    assert v.entry_match == "match"
    assert v.overall == "correct"
