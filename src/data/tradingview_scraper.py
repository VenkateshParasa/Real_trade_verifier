"""Playwright-based scraper for TradingView's per-symbol Technicals page (Path A)."""

from __future__ import annotations

import logging
import re
from typing import TYPE_CHECKING

from tenacity import retry, stop_after_attempt, wait_exponential

from src.data.types import SIGNAL_TO_SCORE, IndicatorReading, Signal, StockIndicators
from src.utils.config import PROJECT_ROOT, Settings

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Page

log = logging.getLogger(__name__)

STATE_FILE = PROJECT_ROOT / ".tradingview_state.json"
SIGNIN_URL = "https://www.tradingview.com/accounts/signin/"
TECHNICALS_URL = "https://www.tradingview.com/symbols/NSE-{ticker}/technicals/"
CHART_PROBE_URL = "https://www.tradingview.com/chart/"

LOGIN_TIMEOUT_MS = 180_000
NAV_TIMEOUT_MS = 30_000
ROW_WAIT_TIMEOUT_MS = 15_000

# WHY: TradingView's Technicals page lists every oscillator/MA row by its display name.
# We map our internal indicator keys to one or more row labels we need to read.
# Composite indicators (EMA crosses) need multiple rows combined; see _resolve_composite.
_OSCILLATOR_ROW_LABELS: dict[str, str] = {
    "RSI": "Relative Strength Index (14)",
    "Stochastic": "Stochastic %K (14, 3, 3)",
    "MACD": "MACD Level (12, 26)",
    "ADX": "Average Directional Index (14)",
}

_MA_ROW_LABELS: dict[str, str] = {
    "EMA20": "Exponential Moving Average (20)",
    "EMA50": "Exponential Moving Average (50)",
    "EMA200": "Exponential Moving Average (200)",
}

# WHY: indicators that the public Technicals page does not surface as discrete rows.
# We emit N/A for these and let the dispatcher fall back to the API path.
_UNAVAILABLE_ON_TECHNICALS: set[str] = {
    "BollingerBands",
    "Supertrend",
    "OBV",
    "ATR_Momentum",
}

_VERDICT_MAP: dict[str, Signal] = {
    "strong buy": "Strong Buy",
    "buy": "Buy",
    "neutral": "Hold",
    "sell": "Sell",
    "strong sell": "Strong Sell",
}


class TradingViewLoginError(RuntimeError):
    pass


class TradingViewScrapeError(RuntimeError):
    pass


def scrape_indicators(
    ticker: str,
    indicators: list[str],
    settings: Settings,
) -> StockIndicators:
    from playwright.sync_api import sync_playwright

    headless = _resolve_headless(settings)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        try:
            context = _build_context(browser, settings)
            try:
                _ensure_logged_in(context, settings)
                page = context.new_page()
                try:
                    return _scrape_one(page, ticker, indicators)
                finally:
                    page.close()
            finally:
                _save_state(context)
                context.close()
        finally:
            browser.close()


def scrape_many(
    tickers: list[str],
    indicators: list[str],
    settings: Settings,
) -> list[StockIndicators]:
    from playwright.sync_api import sync_playwright

    headless = _resolve_headless(settings)
    results: list[StockIndicators] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless)
        try:
            context = _build_context(browser, settings)
            try:
                _ensure_logged_in(context, settings)
                page = context.new_page()
                try:
                    for ticker in tickers:
                        try:
                            results.append(_scrape_one(page, ticker, indicators))
                        except TradingViewScrapeError as e:
                            log.warning("scrape failed for %s: %s", ticker, e)
                            results.append(
                                StockIndicators(
                                    ticker=ticker,
                                    readings=[],
                                    source="tradingview",
                                    errors=[f"scrape failed: {e}"],
                                )
                            )
                finally:
                    page.close()
            finally:
                _save_state(context)
                context.close()
        finally:
            browser.close()
    return results


def _resolve_headless(settings: Settings) -> bool:
    raw = settings.env.get("TRADINGVIEW_HEADLESS", "true").strip().lower()
    return raw not in {"false", "0", "no"}


def _build_context(browser, settings: Settings) -> BrowserContext:
    kwargs: dict = {"viewport": {"width": 1440, "height": 900}}
    if STATE_FILE.exists():
        kwargs["storage_state"] = str(STATE_FILE)
        log.info("loading TradingView storage state from %s", STATE_FILE)
    return browser.new_context(**kwargs)


def _save_state(context: BrowserContext) -> None:
    try:
        context.storage_state(path=str(STATE_FILE))
    except Exception as e:
        log.warning("failed to persist TradingView storage state: %s", e)


def _ensure_logged_in(context: BrowserContext, settings: Settings) -> None:
    page = context.new_page()
    try:
        if _has_valid_session(page):
            log.info("TradingView session reused from storage state")
            return
        _perform_login(page, settings)
    finally:
        page.close()


def _is_logged_in(page: Page) -> bool:
    """True when the page shows an authenticated user (not guest mode).

    A chart page loads for guests too, so URL alone is not enough. The header's
    user-menu button carries an explicit state class:
        logged in  -> tv-header__user-menu-button--logged
        anonymous  -> tv-header__user-menu-button--anonymous
    We wait for that button, then read its class.
    """
    try:
        page.wait_for_selector(".js-header-user-menu-button, [data-qa-id='main-menu-button']", timeout=15_000)
    except Exception:
        pass
    try:
        return bool(page.evaluate(
            """() => {
                const btn = document.querySelector('.js-header-user-menu-button');
                if (btn) {
                    if (btn.classList.contains('tv-header__user-menu-button--logged')) return true;
                    if (btn.classList.contains('tv-header__user-menu-button--anonymous')) return false;
                }
                // Fallbacks for chart-page markup variants.
                const menu = document.querySelector('[data-qa-id="main-menu-button"]');
                const label = menu ? (menu.getAttribute('aria-label') || '') : '';
                if (label.toLowerCase().includes('logged in as')) return true;
                return false;
            }"""
        ))
    except Exception:
        return False


def _has_valid_session(page: Page) -> bool:
    if not STATE_FILE.exists():
        return False
    try:
        page.goto(CHART_PROBE_URL, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded")
    except Exception:
        return False
    if "/accounts/signin" in page.url:
        return False
    # A guest chart page does NOT redirect to signin, so verify a real logged-in marker.
    logged_in = _is_logged_in(page)
    if not logged_in:
        log.info("stored TradingView session is not authenticated (guest mode) — will log in")
    return logged_in


def _perform_login(page: Page, settings: Settings) -> None:
    user = settings.env.get("TRADINGVIEW_USER", "").strip()
    password = settings.env.get("TRADINGVIEW_PASSWORD", "").strip()
    if not user or not password:
        raise TradingViewLoginError(
            "TRADINGVIEW_USER / TRADINGVIEW_PASSWORD not set in environment"
        )

    log.info("logging in to TradingView as %s", user)
    try:
        page.goto(SIGNIN_URL, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded")
    except Exception as e:
        raise TradingViewLoginError(f"could not load signin page: {e}") from e

    # If the stored cookies were actually valid, the signin URL redirects into the
    # app / shows the account menu — don't try to re-enter credentials in that case.
    page.wait_for_timeout(2_000)
    if "/accounts/signin" not in page.url or _is_logged_in(page):
        log.info("already authenticated on TradingView — skipping credential entry")
        return

    try:
        email_btn = page.locator("button:has-text('Email')").first
        email_btn.wait_for(timeout=10_000)
        email_btn.click()
    except Exception:
        log.warning("Email signin button not found; assuming form is already visible")

    try:
        page.fill("input[name='id_username'], input[name='username']", user, timeout=10_000)
        page.fill("input[name='id_password'], input[name='password']", password, timeout=10_000)
        _check_remember_me(page)
        # The submit button has NO type="submit" — it's <button class="submitButton-…">
        # with the visible text "Sign in". Match by class/text, not by type.
        submit = page.locator(
            'button[class*="submitButton"], '
            'button:has-text("Sign in"):not(:has-text("Google")):not(:has-text("Apple"))'
        ).first
        submit.wait_for(state="visible", timeout=10_000)
        submit.click()
    except Exception as e:
        # Fallback: submitting the password field with Enter also triggers sign-in.
        try:
            page.locator("input[name='id_password'], input[name='password']").first.press("Enter")
        except Exception:
            raise TradingViewLoginError(f"could not submit credentials: {e}") from e

    # WHY: 2FA / captcha may interrupt; give the human up to 3 minutes to resolve it.
    try:
        page.wait_for_url(
            re.compile(r"https://www\.tradingview\.com/(?!accounts/signin).*"),
            timeout=LOGIN_TIMEOUT_MS,
        )
    except Exception as e:
        raise TradingViewLoginError(
            f"login did not complete within {LOGIN_TIMEOUT_MS // 1000}s "
            "(2FA / captcha not resolved?)"
        ) from e

    # Confirm we're actually authenticated (URL leaving signin isn't proof enough).
    try:
        page.goto(CHART_PROBE_URL, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded")
    except Exception:
        pass
    if not _is_logged_in(page):
        raise TradingViewLoginError("login appeared to submit but user is still not authenticated")

    log.info("TradingView login succeeded")


def _check_remember_me(page: Page) -> None:
    candidates = [
        'label:has-text("Remember me") input[type="checkbox"]',
        'input[data-qa-id="ui-lib-checkbox-input-input"]',
        "input[name='remember']",
        "input[type='checkbox'][name*='remember' i]",
    ]
    for selector in candidates:
        try:
            box = page.locator(selector).first
            if not box.count():
                continue
            if box.is_checked():
                log.info("'Remember me' already enabled")
                return
            box.check(timeout=2_000)
            log.info("ticked 'Remember me' for longer session")
            return
        except Exception:
            continue
    log.warning("'Remember me' checkbox not found — session cookie may expire faster")


def _scrape_one(page: Page, ticker: str, indicators: list[str]) -> StockIndicators:
    url = TECHNICALS_URL.format(ticker=ticker.upper())
    log.info("scraping technicals for %s -> %s", ticker, url)
    _goto_with_retry(page, url)

    try:
        page.wait_for_selector(
            "table tr, [class*='speedometerSignal'], button:has-text('1 day')",
            timeout=NAV_TIMEOUT_MS,
        )
    except Exception as e:
        raise TradingViewScrapeError(f"technicals page did not load for {ticker}: {e}") from e

    # WHY: TradingView defaults to "1 day" on this page, but we click it explicitly to
    # ensure we're never reading a stale or shorter timeframe.
    _select_one_day_timeframe(page)

    rows = _harvest_rows(page)
    log.info("harvested %d rows from technicals page for %s", len(rows), ticker)

    readings: list[IndicatorReading] = []
    errors: list[str] = []

    for indicator in indicators:
        if indicator in _UNAVAILABLE_ON_TECHNICALS:
            errors.append(f"{indicator}: not on TradingView technicals page")
            readings.append(
                IndicatorReading(
                    name=indicator,
                    reading=None,
                    signal="N/A",
                    score=SIGNAL_TO_SCORE["N/A"],
                    reasoning="not available on TradingView technicals page; use API fallback",
                )
            )
            continue

        if indicator in _OSCILLATOR_ROW_LABELS:
            label = _OSCILLATOR_ROW_LABELS[indicator]
            verdict_text = rows.get(_normalize_label(label))
            readings.append(_build_reading(indicator, verdict_text, errors))
            continue

        if indicator == "EMA_20_50":
            readings.append(_resolve_composite(indicator, ["EMA20", "EMA50"], rows, errors))
            continue
        if indicator == "EMA_50_200":
            readings.append(_resolve_composite(indicator, ["EMA50", "EMA200"], rows, errors))
            continue

        errors.append(f"{indicator}: unknown indicator key")
        readings.append(
            IndicatorReading(
                name=indicator,
                reading=None,
                signal="N/A",
                score=SIGNAL_TO_SCORE["N/A"],
                reasoning=f"unknown indicator key: {indicator}",
            )
        )

    return StockIndicators(
        ticker=ticker.upper(),
        readings=readings,
        source="tradingview",
        errors=errors,
    )


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8))
def _goto_with_retry(page: Page, url: str) -> None:
    page.goto(url, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded")


def _select_one_day_timeframe(page: Page) -> None:
    try:
        btn = page.locator("button:has-text('1 day')").first
        btn.wait_for(timeout=5_000)
        if btn.get_attribute("aria-pressed") != "true":
            btn.click()
            page.wait_for_timeout(750)
    except Exception:
        log.debug("could not explicitly select 1-day timeframe; relying on default")


def _harvest_rows(page: Page) -> dict[str, str]:
    """Return {normalized_label: verdict_text} for every indicator row on the page."""
    rows: dict[str, str] = {}
    # WHY: TradingView's table layout has changed several times — we accept any <tr>
    # whose first cell text matches a known label and whose row contains a verdict span.
    # Selectors deliberately broad so a class-name churn doesn't kill the scraper.
    locators = page.locator("table tr").all()
    for loc in locators:
        try:
            text = loc.inner_text(timeout=ROW_WAIT_TIMEOUT_MS).strip()
        except Exception:
            continue
        if not text:
            continue
        label, verdict = _split_row(text)
        if label and verdict:
            rows[_normalize_label(label)] = verdict
    return rows


def _split_row(text: str) -> tuple[str | None, str | None]:
    # WHY: rows render as e.g. "Relative Strength Index (14)\t52.31\tNeutral".
    # We split on whitespace runs / newlines and pull the trailing verdict token(s).
    parts = [p.strip() for p in re.split(r"[\n\t]+", text) if p.strip()]
    if len(parts) < 2:
        return None, None
    label = parts[0]
    tail = parts[-1].lower()
    for key in _VERDICT_MAP:
        if tail == key or tail.endswith(key):
            return label, _VERDICT_MAP[key]
    return None, None


def _normalize_label(label: str) -> str:
    return re.sub(r"\s+", " ", label).strip().lower()


def _build_reading(
    indicator: str,
    verdict_text: str | None,
    errors: list[str],
) -> IndicatorReading:
    if not verdict_text:
        errors.append(f"{indicator}: row not found on technicals page")
        return IndicatorReading(
            name=indicator,
            reading=None,
            signal="N/A",
            score=SIGNAL_TO_SCORE["N/A"],
            reasoning=f"{indicator} row not found on TradingView technicals page",
        )
    signal = _coerce_signal(verdict_text)
    return IndicatorReading(
        name=indicator,
        reading=verdict_text,
        signal=signal,
        score=SIGNAL_TO_SCORE[signal],
        reasoning=f"TradingView technicals: {verdict_text}",
    )


def _resolve_composite(
    indicator: str,
    component_keys: list[str],
    rows: dict[str, str],
    errors: list[str],
) -> IndicatorReading:
    """Combine two EMA rows: both Buy/Strong Buy -> Buy, both Sell/Strong Sell -> Sell, else Hold."""
    components: dict[str, str] = {}
    missing: list[str] = []
    for key in component_keys:
        label = _MA_ROW_LABELS[key]
        verdict = rows.get(_normalize_label(label))
        if verdict is None:
            missing.append(key)
        else:
            components[key] = verdict

    if missing:
        errors.append(f"{indicator}: missing rows {missing}")
        return IndicatorReading(
            name=indicator,
            reading=None,
            signal="N/A",
            score=SIGNAL_TO_SCORE["N/A"],
            reasoning=f"{indicator} missing component rows: {missing}",
        )

    signals = [_coerce_signal(v) for v in components.values()]
    if all(s in {"Buy", "Strong Buy"} for s in signals):
        combined: Signal = "Buy"
    elif all(s in {"Sell", "Strong Sell"} for s in signals):
        combined = "Sell"
    else:
        combined = "Hold"

    detail = ", ".join(f"{k}={v}" for k, v in components.items())
    return IndicatorReading(
        name=indicator,
        reading=detail,
        signal=combined,
        score=SIGNAL_TO_SCORE[combined],
        reasoning=f"TradingView technicals composite ({detail}) -> {combined}",
    )


def _coerce_signal(verdict_text: str) -> Signal:
    key = verdict_text.strip().lower()
    return _VERDICT_MAP.get(key, "N/A")
