"""Unit tests for the technical signal aggregator."""

from __future__ import annotations

from src.analysis.technical import aggregate, summarize_drivers
from src.data.types import SIGNAL_TO_SCORE, IndicatorReading, Signal, StockIndicators
from src.utils.config import Settings


def _settings() -> Settings:
    return Settings(
        raw={
            "verdict_thresholds": {
                "strong_buy": 0.6,
                "buy": 0.2,
                "sell": -0.2,
                "strong_sell": -0.6,
            }
        },
        env={},
    )


def _reading(name: str, signal: Signal, reasoning: str = "") -> IndicatorReading:
    return IndicatorReading(
        name=name,
        reading=None,
        signal=signal,
        score=SIGNAL_TO_SCORE[signal],
        reasoning=reasoning or f"{name} → {signal}",
    )


def _indicators(readings: list[IndicatorReading]) -> StockIndicators:
    return StockIndicators(ticker="TEST", readings=readings, source="api", errors=[])


def test_bullish_set_positive_buy() -> None:
    readings = [
        _reading("RSI", "Buy"),
        _reading("MACD", "Strong Buy"),
        _reading("EMA_20_50", "Buy"),
    ]
    verdict = aggregate(_indicators(readings), _settings())
    assert verdict.score > 0
    assert verdict.label in ("Buy", "Strong Buy")
    assert -2.0 <= verdict.raw_score <= 2.0
    assert -1.0 <= verdict.score <= 1.0


def test_bearish_set_negative_sell() -> None:
    readings = [
        _reading("RSI", "Sell"),
        _reading("MACD", "Strong Sell"),
        _reading("Supertrend", "Sell"),
    ]
    verdict = aggregate(_indicators(readings), _settings())
    assert verdict.score < 0
    assert verdict.label in ("Sell", "Strong Sell")


def test_mixed_set_hold() -> None:
    readings = [
        _reading("RSI", "Buy"),
        _reading("MACD", "Sell"),
        _reading("EMA_20_50", "Hold"),
    ]
    verdict = aggregate(_indicators(readings), _settings())
    assert abs(verdict.score) < 0.2
    assert verdict.label == "Hold"


def test_empty_set_hold() -> None:
    verdict = aggregate(_indicators([]), _settings())
    assert verdict.score == 0.0
    assert verdict.raw_score == 0.0
    assert verdict.label == "Hold"
    assert verdict.drivers == ["No usable technical signals"]


def test_na_and_no_trade_excluded() -> None:
    # Two strong bullish signals plus non-directional readings that must not
    # dilute the mean. If N/A / No Trade were counted (score 0.0), the mean
    # would drop below the Strong Buy threshold.
    readings = [
        _reading("RSI", "Strong Buy"),
        _reading("MACD", "Strong Buy"),
        _reading("ADX", "No Trade"),
        _reading("OBV", "N/A"),
    ]
    verdict = aggregate(_indicators(readings), _settings())
    # Mean of the two usable readings = 2.0 → normalized 1.0 → Strong Buy.
    assert verdict.raw_score == 2.0
    assert verdict.score == 1.0
    assert verdict.label == "Strong Buy"
    # Excluded readings never appear as drivers.
    assert all("No Trade" not in d and "N/A" not in d for d in verdict.drivers)


def test_all_na_is_hold() -> None:
    readings = [
        _reading("RSI", "N/A"),
        _reading("ADX", "No Trade"),
    ]
    verdict = aggregate(_indicators(readings), _settings())
    assert verdict.label == "Hold"
    assert verdict.drivers == ["No usable technical signals"]


def test_drivers_returns_strongest_reasons() -> None:
    readings = [
        _reading("RSI", "Hold", reasoning="rsi neutral"),
        _reading("MACD", "Strong Sell", reasoning="macd strong sell"),
        _reading("EMA_20_50", "Buy", reasoning="ema buy"),
        _reading("Supertrend", "Strong Buy", reasoning="supertrend strong buy"),
    ]
    verdict = aggregate(_indicators(readings), _settings())
    # Top 3 by |score|: two "strong" (2.0) then one of the 1.0 readings.
    assert len(verdict.drivers) == 3
    assert "macd strong sell" in verdict.drivers
    assert "supertrend strong buy" in verdict.drivers
    assert "rsi neutral" not in verdict.drivers  # weakest, dropped


def test_summarize_drivers_ordering_and_limit() -> None:
    readings = [
        _reading("A", "Buy", reasoning="a"),
        _reading("B", "Strong Sell", reasoning="b"),
        _reading("C", "Hold", reasoning="c"),
    ]
    drivers = summarize_drivers(readings, top_n=2)
    assert drivers == ["b", "a"]
