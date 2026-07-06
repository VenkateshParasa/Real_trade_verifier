"""Source dispatcher: try TradingView first, fall back to API. Backfills indicators TradingView can't surface."""

from __future__ import annotations

import logging
from typing import Literal

from src.data.api_fetcher import fetch_ohlc
from src.data.indicator_engine import compute_indicators
from src.data.tradingview_scraper import (
    TradingViewLoginError,
    TradingViewScrapeError,
    scrape_indicators,
)
from src.data.types import StockIndicators
from src.utils.config import Settings

log = logging.getLogger(__name__)

Source = Literal["tradingview", "api", "auto"]


def get_indicators(ticker: str, source: Source, settings: Settings) -> StockIndicators:
    enabled = _enabled_indicator_names(settings)

    if source == "api":
        return _api_path(ticker, enabled, settings)

    if source == "tradingview":
        return scrape_indicators(ticker, enabled, settings)

    # auto: TradingView primary, API for fallback + backfill
    if not _tradingview_credentials_present(settings):
        log.info("%s: no TradingView credentials, using API path", ticker)
        return _api_path(ticker, enabled, settings)

    try:
        tv_result = scrape_indicators(ticker, enabled, settings)
    except (TradingViewLoginError, TradingViewScrapeError) as exc:
        log.warning("%s: TradingView failed (%s) — falling back to API", ticker, exc)
        return _api_path(ticker, enabled, settings)
    except Exception as exc:
        log.warning("%s: unexpected TradingView error (%s) — falling back to API", ticker, exc)
        return _api_path(ticker, enabled, settings)

    return _backfill_from_api(tv_result, settings)


def _enabled_indicator_names(settings: Settings) -> list[str]:
    return [
        i["name"]
        for i in (settings.get("indicators") or [])
        if i.get("enabled", True)
    ]


def _tradingview_credentials_present(settings: Settings) -> bool:
    return bool(settings.env.get("TRADINGVIEW_USER")) and bool(
        settings.env.get("TRADINGVIEW_PASSWORD")
    )


def _api_path(ticker: str, indicators: list[str], settings: Settings) -> StockIndicators:
    try:
        df = fetch_ohlc(ticker)
    except Exception as exc:
        log.error("%s: API OHLC fetch failed: %s", ticker, exc)
        return StockIndicators(ticker=ticker, readings=[], source="api", errors=[f"fetch_ohlc: {exc}"])

    result = compute_indicators(ticker, df, settings)
    requested = set(indicators)
    if requested != {r.name for r in result.readings}:
        result.readings = [r for r in result.readings if r.name in requested]
    return result


def _backfill_from_api(tv_result: StockIndicators, settings: Settings) -> StockIndicators:
    na_names = [r.name for r in tv_result.readings if r.signal == "N/A"]
    if not na_names:
        return tv_result

    log.info("%s: backfilling %d indicator(s) from API: %s", tv_result.ticker, len(na_names), na_names)
    api_fill = _api_path(tv_result.ticker, na_names, settings)
    api_by_name = {r.name: r for r in api_fill.readings}

    merged = [
        api_by_name[r.name] if r.signal == "N/A" and r.name in api_by_name else r
        for r in tv_result.readings
    ]
    tv_result.readings = merged
    if api_fill.errors:
        tv_result.errors.extend(f"backfill: {e}" for e in api_fill.errors)
    return tv_result
