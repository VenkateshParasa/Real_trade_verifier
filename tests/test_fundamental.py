"""Unit tests for the AI fundamental analysis module (no network access)."""

from __future__ import annotations

from typing import Any

import pytest

from src.ai.base import AIError
from src.analysis import fundamental
from src.utils.config import Settings

_METRICS = {
    "trailingPE": 22.5,
    "forwardPE": 19.0,
    "priceToBook": 3.1,
    "returnOnEquity": 0.18,
    "debtToEquity": 40.0,
    "profitMargins": 0.15,
    "revenueGrowth": 0.12,
    "earningsGrowth": 0.20,
    "marketCap": 1_000_000_000,
    "dividendYield": 0.01,
}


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


@pytest.fixture(autouse=True)
def _stub_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    """Avoid hitting yfinance/network; every test gets a fixed metrics dict."""
    monkeypatch.setattr(fundamental, "_fetch_metrics", lambda ticker: dict(_METRICS))


def test_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_complete_json(prompt: str, settings, *, prefer: str = "auto") -> tuple[dict, str]:
        return (
            {"score": 0.7, "label": "Strong Buy", "drivers": ["High ROE", "Strong growth"]},
            "gemini",
        )

    monkeypatch.setattr(fundamental.provider_chain, "complete_json", fake_complete_json)

    verdict = fundamental.analyze("RELIANCE", _settings())

    assert verdict.error is None
    assert verdict.provider_used == "gemini"
    assert verdict.score == 0.7
    assert verdict.label == "Strong Buy"
    assert verdict.drivers == ["High ROE", "Strong growth"]
    assert verdict.metrics == _METRICS


def test_score_clamped(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_complete_json(prompt: str, settings, *, prefer: str = "auto") -> tuple[dict, str]:
        return ({"score": 5.0, "label": "Strong Buy", "drivers": []}, "groq")

    monkeypatch.setattr(fundamental.provider_chain, "complete_json", fake_complete_json)

    verdict = fundamental.analyze("TCS", _settings())
    assert verdict.score == 1.0


def test_ai_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(prompt: str, settings, *, prefer: str = "auto") -> Any:
        raise AIError("all AI providers failed")

    monkeypatch.setattr(fundamental.provider_chain, "complete_json", boom)

    verdict = fundamental.analyze("INFY", _settings())

    assert verdict.error is not None
    assert verdict.label == "Hold"
    assert verdict.score == 0.0
    assert verdict.provider_used == "none"
    # metrics still populated even though the AI call failed
    assert verdict.metrics == _METRICS


def test_invalid_label_rederived(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_complete_json(prompt: str, settings, *, prefer: str = "auto") -> tuple[dict, str]:
        # bogus label + score 0.3 -> should re-derive to "Buy" via thresholds
        return ({"score": 0.3, "label": "Mega Bullish", "drivers": ["x"]}, "ollama")

    monkeypatch.setattr(fundamental.provider_chain, "complete_json", fake_complete_json)

    verdict = fundamental.analyze("HDFC", _settings())

    assert verdict.error is None
    assert verdict.score == 0.3
    assert verdict.label == "Buy"


def test_fetch_failure_returns_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(ticker: str) -> Any:
        raise RuntimeError("yfinance down")

    monkeypatch.setattr(fundamental, "_fetch_metrics", boom)

    verdict = fundamental.analyze("WIPRO", _settings())

    assert verdict.error is not None
    assert verdict.label == "Hold"
    assert verdict.score == 0.0
    assert verdict.provider_used == "none"
    assert verdict.metrics == {}
