"""Prompt templates for AI analysis. Use str.format() with the placeholders."""

from __future__ import annotations

FUNDAMENTAL_PROMPT = """You are an equity research analyst. Assess the fundamentals \
of the stock {ticker} using the financial metrics below.

Metrics:
{metrics}

Return ONLY a single JSON object, no prose, no markdown fences, with exactly these keys:
{{
  "score": <float between -1.0 and 1.0, where negative is bearish and positive is bullish>,
  "label": <one of "Strong Buy", "Buy", "Hold", "Sell", "Strong Sell">,
  "drivers": [<up to 3 short strings explaining the key reasons>]
}}
Respond with ONLY the JSON object."""

NEWS_SENTIMENT_PROMPT = """You are a financial news sentiment analyst. Assess the \
market sentiment for the stock {ticker} based on the recent headlines below.

Headlines:
{headlines}

Return ONLY a single JSON object, no prose, no markdown fences, with exactly these keys:
{{
  "score": <float between -1.0 and 1.0, where negative is bearish and positive is bullish>,
  "label": <one of "Strong Buy", "Buy", "Hold", "Sell", "Strong Sell">,
  "drivers": [<up to 3 short strings explaining the key reasons>]
}}
Respond with ONLY the JSON object."""
