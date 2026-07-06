"""News fetching + AI sentiment scoring for a ticker over a recent window."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from src.ai import provider_chain
from src.ai.base import AIError
from src.ai.prompts import NEWS_SENTIMENT_PROMPT
from src.analysis.types import NewsVerdict, score_to_label

log = logging.getLogger(__name__)

# Labels the sentiment model is allowed to return (see NEWS_SENTIMENT_PROMPT).
_VALID_LABELS = {"Strong Buy", "Buy", "Hold", "Sell", "Strong Sell"}


def _google_news_url(ticker: str) -> str:
    """Google News RSS search URL scoped to Indian NSE stock coverage."""
    query = f"{ticker} stock NSE".replace(" ", "+")
    return f"https://news.google.com/rss/search?q={query}&hl=en-IN&gl=IN&ceid=IN:en"


def _entry_datetime(entry: Any) -> datetime | None:
    """Best-effort UTC datetime from a feedparser entry, or None if unavailable."""
    parsed = getattr(entry, "published_parsed", None) or entry.get("published_parsed")
    if not parsed:
        return None
    try:
        return datetime(*parsed[:6], tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def fetch_headlines(
    ticker: str, settings, *, hours: int | None = None
) -> list[dict]:
    """Fetch recent headlines for ``ticker`` from Google News RSS.

    Filters to entries published within the lookback window (keeping any with
    missing/unparseable dates), dedupes by title, and caps the count. Never
    raises: on any fetch error returns ``[]`` and logs a warning.
    """
    import feedparser

    if hours is None:
        hours = int(settings.get("news", "hours_lookback", default=24))
    max_headlines = int(settings.get("news", "max_headlines_per_stock", default=8))
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

    headlines: list[dict] = []
    seen: set[str] = set()
    try:
        feed = feedparser.parse(_google_news_url(ticker))
        for entry in getattr(feed, "entries", []) or []:
            title = (entry.get("title") or "").strip()
            if not title or title in seen:
                continue
            published_dt = _entry_datetime(entry)
            if published_dt is not None and published_dt < cutoff:
                continue
            seen.add(title)
            source = ""
            src = entry.get("source")
            if isinstance(src, dict):
                source = src.get("title", "") or ""
            headlines.append(
                {
                    "title": title,
                    "source": source or "Google News",
                    "published": entry.get("published", ""),
                    "url": entry.get("link", ""),
                }
            )
            if len(headlines) >= max_headlines:
                break
    except Exception as exc:  # noqa: BLE001 — fetch must never raise
        log.warning("failed to fetch headlines for %s: %s", ticker, exc)
        return []

    return headlines


def analyze_news(ticker: str, settings, *, prefer: str = "auto") -> NewsVerdict:
    """Fetch recent headlines and score their sentiment via the AI provider chain.

    Returns a neutral Hold verdict when there is no news, and a Hold verdict with
    ``error`` set when the AI call fails or returns malformed JSON. Never raises.
    """
    headlines = fetch_headlines(ticker, settings)
    if not headlines:
        return NewsVerdict(
            score=0.0,
            label="Hold",
            drivers=["No recent news"],
            provider_used="none",
            headlines=[],
            error=None,
        )

    titles = [h["title"] for h in headlines]
    prompt = NEWS_SENTIMENT_PROMPT.format(
        ticker=ticker, headlines=json.dumps(titles, ensure_ascii=False)
    )

    try:
        data, provider = provider_chain.complete_json(prompt, settings, prefer=prefer)
    except AIError as exc:
        log.warning("news sentiment AI failed for %s: %s", ticker, exc)
        return NewsVerdict(
            score=0.0,
            label="Hold",
            drivers=[],
            provider_used="none",
            headlines=headlines,
            error=str(exc),
        )

    try:
        score = max(-1.0, min(1.0, float(data.get("score", 0.0))))
        label = data.get("label")
        if label not in _VALID_LABELS:
            label = score_to_label(score, settings.get("verdict_thresholds"))
        drivers = [str(d) for d in (data.get("drivers") or [])][:3]
    except (TypeError, ValueError) as exc:
        log.warning("malformed news sentiment response for %s: %s", ticker, exc)
        return NewsVerdict(
            score=0.0,
            label="Hold",
            drivers=[],
            provider_used="none",
            headlines=headlines,
            error=str(exc),
        )

    return NewsVerdict(
        score=score,
        label=label,
        drivers=drivers,
        provider_used=provider,
        headlines=headlines,
        error=None,
    )
