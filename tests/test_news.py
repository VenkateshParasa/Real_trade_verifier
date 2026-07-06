"""Unit tests for news fetching + AI sentiment scoring.

Both the RSS fetch (feedparser) and the AI provider chain are monkeypatched so
tests never hit the network.
"""

from __future__ import annotations

import sys
import types
from typing import Any

import pytest

from src.ai.base import AIError
from src.analysis import news
from src.utils.config import Settings


def _make_settings() -> Settings:
    return Settings(
        raw={
            "news": {"hours_lookback": 24, "max_headlines_per_stock": 8},
            "verdict_thresholds": {
                "strong_buy": 0.6,
                "buy": 0.2,
                "sell": -0.2,
                "strong_sell": -0.6,
            },
        },
        env={},
    )


class _FakeFeed:
    def __init__(self, entries: list[dict[str, Any]]) -> None:
        self.entries = entries


def _install_fake_feedparser(monkeypatch: pytest.MonkeyPatch, entries: list[dict]) -> None:
    """Register a stub `feedparser` module returning ``entries`` on parse()."""
    module = types.ModuleType("feedparser")
    module.parse = lambda url: _FakeFeed(entries)  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "feedparser", module)


def test_fetch_headlines_dedupes_and_caps(monkeypatch: pytest.MonkeyPatch) -> None:
    entries = [{"title": "Dup headline", "link": "u0", "published": ""}]
    entries += [{"title": "Dup headline", "link": "u_dup", "published": ""}]  # duplicate
    entries += [
        {"title": f"Headline {i}", "link": f"u{i}", "published": ""} for i in range(12)
    ]
    _install_fake_feedparser(monkeypatch, entries)

    result = news.fetch_headlines("INFY", _make_settings())

    # Capped at max_headlines_per_stock (8).
    assert len(result) == 8
    # Deduped: only one "Dup headline".
    titles = [h["title"] for h in result]
    assert titles.count("Dup headline") == 1
    # Shape of each headline dict.
    assert set(result[0].keys()) == {"title", "source", "published", "url"}


def test_fetch_headlines_fetch_error_returns_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    module = types.ModuleType("feedparser")

    def _boom(url):
        raise RuntimeError("network down")

    module.parse = _boom  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "feedparser", module)

    assert news.fetch_headlines("INFY", _make_settings()) == []


def test_analyze_news_happy_path(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_feedparser(
        monkeypatch, [{"title": "Company beats earnings", "link": "u1", "published": ""}]
    )

    def _fake_complete_json(prompt, settings, *, prefer="auto"):
        return (
            {"score": 0.7, "label": "Strong Buy", "drivers": ["earnings beat", "upgrades"]},
            "gemini",
        )

    monkeypatch.setattr(news.provider_chain, "complete_json", _fake_complete_json)

    verdict = news.analyze_news("INFY", _make_settings())

    assert verdict.score == 0.7
    assert verdict.label == "Strong Buy"
    assert verdict.drivers == ["earnings beat", "upgrades"]
    assert verdict.provider_used == "gemini"
    assert len(verdict.headlines) == 1
    assert verdict.error is None


def test_analyze_news_invalid_label_derived_from_score(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_feedparser(
        monkeypatch, [{"title": "Some news", "link": "u1", "published": ""}]
    )

    def _fake_complete_json(prompt, settings, *, prefer="auto"):
        return ({"score": -0.5, "label": "GARBAGE", "drivers": []}, "groq")

    monkeypatch.setattr(news.provider_chain, "complete_json", _fake_complete_json)

    verdict = news.analyze_news("INFY", _make_settings())

    assert verdict.score == -0.5
    assert verdict.label == "Sell"  # derived via score_to_label
    assert verdict.error is None


def test_analyze_news_no_headlines(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_feedparser(monkeypatch, [])

    # complete_json must not be called when there is no news.
    def _fail(*args, **kwargs):
        raise AssertionError("complete_json should not be called with no headlines")

    monkeypatch.setattr(news.provider_chain, "complete_json", _fail)

    verdict = news.analyze_news("INFY", _make_settings())

    assert verdict.score == 0.0
    assert verdict.label == "Hold"
    assert verdict.drivers == ["No recent news"]
    assert verdict.provider_used == "none"
    assert verdict.headlines == []
    assert verdict.error is None


def test_analyze_news_ai_failure_sets_error(monkeypatch: pytest.MonkeyPatch) -> None:
    _install_fake_feedparser(
        monkeypatch, [{"title": "A headline", "link": "u1", "published": ""}]
    )

    def _fake_complete_json(prompt, settings, *, prefer="auto"):
        raise AIError("all providers failed")

    monkeypatch.setattr(news.provider_chain, "complete_json", _fake_complete_json)

    verdict = news.analyze_news("INFY", _make_settings())

    assert verdict.score == 0.0
    assert verdict.label == "Hold"
    assert verdict.provider_used == "none"
    assert verdict.error == "all providers failed"
    assert len(verdict.headlines) == 1  # fetched headlines preserved
