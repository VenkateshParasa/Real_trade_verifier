"""Unit tests for the Phase 5 final-verdict combiner."""

from __future__ import annotations

import pytest

from src.analysis.types import FundamentalVerdict, NewsVerdict, TechnicalVerdict
from src.analysis.verdict import combine
from src.utils.config import load_settings


@pytest.fixture
def settings():
    return load_settings()


def test_all_present_bullish(settings) -> None:
    tech = TechnicalVerdict(score=0.8, label="Strong Buy", drivers=["RSI oversold bounce"])
    fund = FundamentalVerdict(score=0.7, label="Buy", drivers=["Strong earnings growth"])
    news = NewsVerdict(score=0.6, label="Buy", drivers=["Positive coverage"])
    result = combine(tech, fund, news, settings)
    assert result.score > 0.2
    assert result.label in ("Buy", "Strong Buy")
    assert pytest.approx(sum(result.weights_used.values()), abs=1e-9) == 1.0
    assert len(result.drivers) <= 3


def test_news_missing_renormalizes(settings) -> None:
    tech = TechnicalVerdict(score=0.5, label="Buy", drivers=["Uptrend"])
    fund = FundamentalVerdict(score=0.5, label="Buy", drivers=["Healthy margins"])
    result = combine(tech, fund, None, settings)
    assert "news" not in result.weights_used
    assert pytest.approx(sum(result.weights_used.values()), abs=1e-9) == 1.0
    # Surviving weights are the config technical/fundamental weights, renormalized.
    w = settings.get("verdict_weights") or {}
    wt, wf = float(w.get("technical", 0.4)), float(w.get("fundamental", 0.4))
    total = wt + wf
    assert pytest.approx(result.weights_used["technical"], abs=1e-9) == wt / total
    assert pytest.approx(result.weights_used["fundamental"], abs=1e-9) == wf / total


def test_errored_dimension_excluded(settings) -> None:
    tech = TechnicalVerdict(score=0.5, label="Buy", drivers=["Uptrend"])
    fund = FundamentalVerdict(
        score=0.0, label="Hold", drivers=[], error="provider unavailable"
    )
    result = combine(tech, fund, None, settings)
    assert result.weights_used == {"technical": 1.0}
    assert result.score == pytest.approx(0.5)


def test_conflicting_signals_hold(settings) -> None:
    tech = TechnicalVerdict(score=0.6, label="Strong Buy", drivers=["Momentum up"])
    fund = FundamentalVerdict(score=-0.6, label="Strong Sell", drivers=["Overvalued"])
    news = NewsVerdict(score=0.0, label="Hold", drivers=["Mixed news"])
    result = combine(tech, fund, news, settings)
    assert abs(result.score) < 0.2
    assert result.label == "Hold"


def test_all_missing_hold(settings) -> None:
    result = combine(None, None, None, settings)
    assert result.score == 0.0
    assert result.label == "Hold"
    assert result.drivers == ["No data available"]
    assert result.weights_used == {}
