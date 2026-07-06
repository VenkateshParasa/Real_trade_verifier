"""Playwright-based chart scraper that screenshots a TradingView chart at a trade's sig_date."""

from __future__ import annotations

import logging
import os
from collections import defaultdict
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

from tenacity import retry, stop_after_attempt, wait_exponential

from src.data.tradingview_scraper import (
    TradingViewLoginError,
    TradingViewScrapeError,
    _build_context,
    _ensure_logged_in,
    _resolve_headless,
    _save_state,
)
from src.utils.config import Settings
from src.verification.strategy_registry import IndicatorSpec, StrategySpec
from src.verification.types import Trade

if TYPE_CHECKING:
    from playwright.sync_api import Page

log = logging.getLogger(__name__)

CHART_URL = "https://www.tradingview.com/chart/?symbol=NSE:{symbol}"

NAV_TIMEOUT_MS = 45_000
CHART_READY_TIMEOUT_MS = 30_000
DIALOG_TIMEOUT_MS = 15_000
INDICATOR_RESULT_TIMEOUT_MS = 12_000
REDRAW_PAUSE_MS = 2_000
# Deliberate settle time between major steps — this is a verification tool, so we
# favour reliability over speed and let the UI fully react before the next action.
STEP_PAUSE_MS = 3_000
# An indicator can take 10-15s to compute + draw after being added; wait this long.
INDICATOR_LOAD_MS = 20_000

ScreenshotKey = tuple[str, str, str]


def _slowmo_ms(settings: Settings) -> float:
    """Per-action slow-motion delay (ms) from TRADINGVIEW_SLOWMO. 0 = off (default).

    Set e.g. TRADINGVIEW_SLOWMO=500 to make every Playwright action pause 0.5s —
    handy for watching the verification flow step by step.
    """
    raw = settings.env.get("TRADINGVIEW_SLOWMO", "0").strip()
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 0.0


def _dump_dom(page: Page, label: str) -> None:
    """Save the live rendered HTML + a screenshot when a step can't find its target.

    Controlled by TRADINGVIEW_DEBUG_DOM=1. Files land in ./debug_dom/ so the exact
    selectors TradingView is currently using can be inspected.
    """
    if os.environ.get("TRADINGVIEW_DEBUG_DOM", "").strip() not in ("1", "true", "yes"):
        return
    try:
        out_dir = Path("debug_dom")
        out_dir.mkdir(parents=True, exist_ok=True)
        safe = "".join(c if c.isalnum() or c in "-_." else "_" for c in label)
        html_path = out_dir / f"{safe}.html"
        html_path.write_text(page.content(), encoding="utf-8")
        page.screenshot(path=str(out_dir / f"{safe}.png"))
        log.warning("DOM dumped for '%s' -> %s", label, html_path)
    except Exception as e:
        log.debug("DOM dump failed for %s: %s", label, e)


def capture_screenshots(
    trades: list[Trade],
    registry: dict[str, StrategySpec],
    settings: Settings,
    output_dir: Path,
) -> dict[ScreenshotKey, Path]:
    from playwright.sync_api import sync_playwright

    output_dir.mkdir(parents=True, exist_ok=True)
    headless = _resolve_headless(settings)
    slow_mo = _slowmo_ms(settings)
    results: dict[ScreenshotKey, Path] = {}

    groups: dict[tuple[str, str], list[Trade]] = defaultdict(list)
    for t in trades:
        if t.strategy.upper() not in registry:
            log.warning("skipping trade for unknown strategy %s (%s %s)", t.strategy, t.symbol, t.sig_date)
            continue
        groups[(t.strategy.upper(), t.symbol.upper())].append(t)

    if not groups:
        log.info("no trades to screenshot")
        return results

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, slow_mo=slow_mo)
        try:
            context = _build_context(browser, settings)
            try:
                _ensure_logged_in(context, settings)
                page = context.new_page()
                try:
                    for (strategy, symbol), group in groups.items():
                        spec = registry[strategy]
                        try:
                            _setup_chart(page, symbol, spec)
                        except Exception as e:
                            log.warning("chart setup failed for %s/%s: %s — skipping %d trades",
                                        strategy, symbol, e, len(group))
                            continue
                        for trade in group:
                            path = _screenshot_trade(page, trade, output_dir)
                            if path is not None:
                                results[(strategy, symbol, trade.sig_date.isoformat())] = path
                        # TradingView caps free charts at 2 indicators, and studies
                        # persist across symbol changes in the same session — remove
                        # them once this group is verified so the next group starts clean.
                        _remove_all_indicators(page)
                finally:
                    page.close()
            finally:
                _save_state(context)
                context.close()
        finally:
            browser.close()
    return results


def capture_one(
    trade: Trade,
    spec: StrategySpec,
    settings: Settings,
    output_dir: Path,
) -> Path | None:
    from playwright.sync_api import sync_playwright

    output_dir.mkdir(parents=True, exist_ok=True)
    headless = _resolve_headless(settings)
    slow_mo = _slowmo_ms(settings)

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, slow_mo=slow_mo)
        try:
            context = _build_context(browser, settings)
            try:
                _ensure_logged_in(context, settings)
                page = context.new_page()
                try:
                    _setup_chart(page, trade.symbol.upper(), spec)
                    return _screenshot_trade(page, trade, output_dir)
                finally:
                    page.close()
            finally:
                _save_state(context)
                context.close()
        finally:
            browser.close()


def _setup_chart(page: Page, symbol: str, spec: StrategySpec) -> None:
    url = CHART_URL.format(symbol=symbol)
    log.info("%s: loading chart -> %s", symbol, url)
    _goto_with_retry(page, url)
    _wait_for_chart_ready(page)
    _focus_chart(page)
    page.wait_for_timeout(STEP_PAUSE_MS)
    _set_timeframe(page, spec.timeframe)
    page.wait_for_timeout(STEP_PAUSE_MS)
    # Reconcile indicators: keep the ones already enabled that we need, remove the
    # rest, and add only the missing ones — so we never blow past the 2-indicator cap.
    _reconcile_indicators(page, spec)
    # Each added indicator already waited for its own load inside _add_one_indicator;
    # a short final settle before the screenshot step is enough here.
    page.wait_for_timeout(STEP_PAUSE_MS)


def _norm_title(text: str) -> str:
    return " ".join((text or "").split()).strip().lower()


def _list_studies(page: Page) -> list[dict]:
    """Return [{title, entity_id}] for every study currently on the chart.

    `title` is the study's full name (from the legend source-title's title attr,
    e.g. "Relative Strength Index"); entity_id is the row's data-entity-id.
    """
    _expand_legend(page)
    studies: list[dict] = []
    rows = page.locator('div[data-qa-id="legend-source-item"]')
    for i in range(rows.count()):
        row = rows.nth(i)
        title = ""
        try:
            tw = row.locator('[data-qa-id="title-wrapper legend-source-title"]').first
            if tw.count():
                title = (tw.get_attribute("title") or "").strip()
            if not title:
                title = (row.locator(".title-YTFIJ62h").first.inner_text(timeout=1_000) or "").strip()
        except Exception:
            pass
        studies.append({"title": title, "entity_id": row.get_attribute("data-entity-id") or ""})
    return studies


def _expand_legend(page: Page) -> None:
    """Reveal each pane's legend so per-study action buttons render.

    When several studies are present TradingView collapses the legend; hovering
    the pane (moving the physical mouse over it) expands it and shows the row
    action buttons. Clicking the toggler would instead HIDE the legend, so we
    only hover here.
    """
    try:
        panes = page.locator('div[data-qa-id="pane"]')
        for i in range(panes.count()):
            box = panes.nth(i).bounding_box()
            if box:
                # Hover near the top-left where the legend lives.
                page.mouse.move(box["x"] + 60, box["y"] + 20)
                page.wait_for_timeout(250)
    except Exception:
        pass


def _reconcile_indicators(page: Page, spec: StrategySpec) -> None:
    required = [i.tv_name for i in spec.indicators]
    required_norm = {_norm_title(n) for n in required}

    studies = _list_studies(page)
    present_norm = {_norm_title(s["title"]) for s in studies if s["title"]}

    # 1-2. Remove studies we don't need; keep the ones we do.
    for s in studies:
        if _norm_title(s["title"]) in required_norm:
            log.info("keeping already-enabled indicator: %s", s["title"])
        else:
            if _remove_study_by_title(page, s["title"]):
                log.info("removed not-needed indicator: %s", s["title"] or "(untitled)")
            else:
                log.warning("could not remove indicator: %s", s["title"] or "(untitled)")

    # 3. Add only the required indicators that aren't already present.
    for ind in spec.indicators:
        if _norm_title(ind.tv_name) in present_norm:
            log.info("indicator already present, not re-adding: %s", ind.tv_name)
            continue
        try:
            _add_one_indicator(page, ind.tv_name)
            log.info("indicator added: %s", ind.tv_name)
        except Exception as e:
            log.warning("could not add indicator %s: %s", ind.tv_name, e)


def _remove_study_row(page: Page, row) -> bool:
    """Remove a single study given its legend row locator.

    Reveals the pane's legend (hover), moves the mouse onto the row so its
    action buttons render, then clicks Remove with a NORMAL click (Playwright
    waits for actionability). Falls back to selecting the row + pressing Delete.
    """
    _expand_legend(page)
    # Primary: move mouse onto the row, then normal-click its Remove button.
    try:
        row.scroll_into_view_if_needed(timeout=2_000)
        box = row.bounding_box()
        if box:
            page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
            page.wait_for_timeout(350)
        row.get_by_label("Remove", exact=True).first.click(timeout=4_000)
        page.wait_for_timeout(800)
        return True
    except Exception as e:
        log.debug("legend Remove click failed: %s", e)
    # Fallback: click the study title to select it, then press Delete.
    try:
        title = row.locator(".title-YTFIJ62h").first
        title.scroll_into_view_if_needed(timeout=2_000)
        title.click(timeout=2_000)
        page.wait_for_timeout(300)
        page.keyboard.press("Delete")
        page.wait_for_timeout(800)
        return True
    except Exception as e:
        log.debug("select+Delete fallback failed: %s", e)
    _dump_dom(page, "indicator-remove-failed")
    return False


def _remove_study_by_title(page: Page, full_title: str) -> bool:
    """Remove the study whose full name matches `full_title`. Re-finds the row
    each call (the legend re-renders after each removal)."""
    target = _norm_title(full_title)
    for _ in range(3):
        rows = page.locator('div[data-qa-id="legend-source-item"]')
        match = None
        for i in range(rows.count()):
            row = rows.nth(i)
            t = ""
            try:
                tw = row.locator('[data-qa-id="title-wrapper legend-source-title"]').first
                if tw.count():
                    t = tw.get_attribute("title") or ""
                if not t:
                    t = row.locator(".title-YTFIJ62h").first.inner_text(timeout=1_000) or ""
            except Exception:
                pass
            if _norm_title(t) == target:
                match = row
                break
        if match is None:
            return True  # no longer present → treat as removed
        if not _remove_study_row(page, match):
            return False
    # Confirm it's gone.
    return True


def _remove_all_indicators(page: Page) -> None:
    """Remove every study from the chart (overlay or separate-pane)."""
    _expand_legend(page)
    all_sources_sel = 'div[data-qa-id="legend-source-item"]'
    start = page.locator(all_sources_sel).count()
    if start == 0:
        return
    removed = 0
    for _ in range(start + 6):  # bounded; retries tolerate a transient miss
        rows = page.locator(all_sources_sel)
        if rows.count() == 0:
            break
        if _remove_study_row(page, rows.first):
            removed += 1
        else:
            page.wait_for_timeout(400)
    remaining = page.locator(all_sources_sel).count()
    log.info("removed %d indicator(s) from chart (%d legend source(s) remain)", removed, remaining)
    if remaining:
        log.warning("chart still has %d indicator(s) after cleanup", remaining)


@retry(stop=stop_after_attempt(2), wait=wait_exponential(multiplier=1, min=2, max=8))
def _goto_with_retry(page: Page, url: str) -> None:
    page.goto(url, timeout=NAV_TIMEOUT_MS, wait_until="domcontentloaded")


def _wait_for_chart_ready(page: Page) -> None:
    # WHY: the chart canvas/markup-table is the load gate — DOM-content alone fires before bars draw.
    try:
        page.wait_for_selector(
            'div[class*="chart-markup-table"], canvas[data-name="pane-canvas"]',
            timeout=CHART_READY_TIMEOUT_MS,
        )
    except Exception as e:
        raise TradingViewScrapeError(f"chart did not render: {e}") from e
    # Toolbars/buttons stay hidden until the chart finishes initializing — give it
    # extra settle time before we try to drive it via keyboard shortcuts.
    page.wait_for_timeout(REDRAW_PAUSE_MS * 2)


def _focus_chart(page: Page) -> None:
    """Click the chart canvas so keyboard shortcuts (interval typing, '/', Alt+G) register.

    TradingView keeps toolbar buttons hidden until interaction and routes shortcuts to
    the focused chart pane — so focusing is what makes the hotkey approach reliable.
    """
    try:
        canvas = page.locator(
            'canvas[data-name="pane-canvas"], div[class*="chart-container"], div[class*="chart-markup-table"]'
        ).first
        canvas.wait_for(timeout=DIALOG_TIMEOUT_MS)
        box = canvas.bounding_box()
        if box:
            # Click a neutral area (upper-left quadrant) to avoid the crosshair value tooltip zone.
            page.mouse.click(box["x"] + box["width"] * 0.4, box["y"] + box["height"] * 0.4)
        page.wait_for_timeout(600)
    except Exception as e:
        log.debug("could not focus chart canvas: %s", e)



def _set_timeframe(page: Page, timeframe: str) -> None:
    tf = timeframe.strip().upper()
    # The header toolbar is rendered THREE times — two hidden "fake" copies
    # (data-is-fake-main-panel="true", aria-hidden) plus the real one. We scope to
    # the real toolbar by its stable id #header-toolbar-intervals. The interval
    # button shows the current value ("D" for daily) with aria-label "1 day".
    _TF_ALIASES = {"1D": "1 day", "1W": "1 week", "1M": "1 month", "D": "1 day", "W": "1 week"}
    label = _TF_ALIASES.get(tf, tf)
    try:
        btn = page.locator("#header-toolbar-intervals button").first
        btn.wait_for(state="visible", timeout=DIALOG_TIMEOUT_MS)
        current = (btn.get_attribute("aria-label") or "").strip().lower()
        if current == label.lower():
            log.info("timeframe already %s", label)
            return
        # Open the interval menu and pick the entry, then confirm via keyboard as backup.
        btn.click()
        page.wait_for_timeout(1_000)
        item = page.locator(
            f'div[data-name="menu-inner"] [data-value="{tf}"], '
            f'[role="menuitemradio"]:has-text("{label}"), '
            f'[role="option"]:has-text("{label}")'
        ).first
        item.wait_for(state="visible", timeout=5_000)
        item.click()
        page.wait_for_timeout(REDRAW_PAUSE_MS)
        log.info("timeframe set to %s", label)
    except Exception as e:
        log.warning("could not set timeframe %s (continuing with default): %s", tf, e)


def _add_indicators(page: Page, indicators: list[IndicatorSpec]) -> None:
    for spec in indicators:
        try:
            _add_one_indicator(page, spec.tv_name)
            log.info("indicator added: %s", spec.tv_name)
        except Exception as e:
            log.warning("could not add indicator %s: %s", spec.tv_name, e)


def _add_one_indicator(page: Page, tv_name: str) -> None:
    # Open the Indicators dialog. The toolbar button is often hidden until interaction,
    # so we use TradingView's "/" keyboard shortcut first (its own tooltip lists "/"),
    # and fall back to clicking the button if the dialog doesn't appear.
    if not _open_indicators_dialog(page):
        raise TradingViewScrapeError("could not open indicators dialog")

    # Type the indicator name into the dialog's search box. Click it first so it has
    # focus — otherwise keystrokes are dropped and the search stays empty.
    try:
        search = page.locator(
            '[data-name="indicators-dialog"] input[type="text"], '
            'div[role="dialog"] input[data-role="search"], '
            'div[role="dialog"] input[placeholder*="Search" i]'
        ).first
        search.wait_for(timeout=DIALOG_TIMEOUT_MS)
        search.click()
        page.wait_for_timeout(500)
        search.fill("")
        search.type(tv_name, delay=60)
    except Exception as e:
        page.keyboard.press("Escape")
        raise TradingViewScrapeError(f"indicator search input not found: {e}") from e

    # Let the result list populate (network-backed search).
    page.wait_for_timeout(STEP_PAUSE_MS)

    dialog = _indicators_dialog(page)

    # Count studies already on the chart so we can CONFIRM the add actually happened.
    legend = page.locator('div[data-qa-id="legend-source-item"]')
    try:
        before_count = legend.count()
    except Exception:
        before_count = -1

    # Result rows: <div data-role="list-item" data-title="Relative Strength Index">
    #                <span class="title-JfMvBaZB">…</span>
    # Per instruction, select the FIRST result row. Clicking its title span adds the study.
    first_row = page.locator('[data-name="indicators-dialog"] [data-role="list-item"]').first
    try:
        first_row.wait_for(state="visible", timeout=INDICATOR_RESULT_TIMEOUT_MS)
    except Exception:
        _dump_dom(page, f"indicator-no-results-{tv_name}")
        _close_dialog(page, dialog)
        raise TradingViewScrapeError(f"no results for indicator '{tv_name}'")

    picked = first_row.get_attribute("data-title") or tv_name
    title = first_row.locator("span.title-JfMvBaZB").first
    target = title if title.count() else first_row
    try:
        target.scroll_into_view_if_needed(timeout=3_000)
        target.click()
        page.wait_for_timeout(1_500)
        # If the study didn't attach, double-click the row (reliable add gesture).
        if before_count >= 0 and legend.count() <= before_count:
            target.dblclick()
            page.wait_for_timeout(1_500)
    except Exception as e:
        _dump_dom(page, f"indicator-click-failed-{tv_name}")
        _close_dialog(page, dialog)
        raise TradingViewScrapeError(f"could not click first result for '{tv_name}': {e}") from e
    log.info("selected first result '%s' for search '%s'", picked, tv_name)

    # ALWAYS close the dialog before moving on, else it stays on top of the chart.
    _close_dialog(page, dialog)

    # Wait for the study to compute + draw, then confirm it appears in the chart legend.
    page.wait_for_timeout(INDICATOR_LOAD_MS)
    if before_count >= 0:
        try:
            page.wait_for_function(
                "(n) => document.querySelectorAll('div[data-qa-id=\"legend-source-item\"]').length > n",
                arg=before_count,
                timeout=INDICATOR_RESULT_TIMEOUT_MS,
            )
            log.info("confirmed '%s' added to chart legend", picked)
        except Exception:
            log.warning("could not confirm '%s' in legend — it may not have been added", picked)


def _close_dialog(page: Page, dialog) -> None:
    """Close a TradingView dialog reliably. Escape often only clears the search box,
    so we click the dialog's close (X) button and confirm it detached.
    The indicators dialog's close button is <button data-qa-id="close">."""
    for attempt in range(4):
        try:
            if dialog.count() == 0 or not dialog.is_visible():
                return
        except Exception:
            return
        # Prefer the explicit close (X) button; fall back to Escape.
        try:
            close_btn = dialog.locator(
                'button[data-qa-id="close"], button[data-name="close"], '
                'button[aria-label*="Close" i]'
            ).first
            if close_btn.count():
                close_btn.click(timeout=3_000)
            else:
                page.keyboard.press("Escape")
        except Exception:
            page.keyboard.press("Escape")
        page.wait_for_timeout(800)
    log.warning("dialog may still be open after close attempts")


def _indicators_dialog(page: Page):
    return page.locator(
        '[data-name="indicators-dialog"], div[role="dialog"]:has(input[placeholder*="Search" i])'
    ).first


def _open_indicators_dialog(page: Page) -> bool:
    """Open the Indicators dialog by clicking the REAL toolbar button.

    The header toolbar is rendered three times — two hidden "fake" copies plus the
    real one. Scoping to #header-toolbar-indicators guarantees we click the visible
    button (a bare data-name selector matched a hidden fake → the old "resolved to
    hidden" failures). Falls back to the '/' hotkey.
    """
    # 1) Click the real toolbar's Indicators button.
    try:
        opener = page.locator("#header-toolbar-indicators button[data-name='open-indicators-dialog']").first
        opener.wait_for(state="visible", timeout=DIALOG_TIMEOUT_MS)
        opener.click(timeout=DIALOG_TIMEOUT_MS)
        _indicators_dialog(page).wait_for(state="visible", timeout=DIALOG_TIMEOUT_MS)
        return True
    except Exception as e:
        log.debug("indicators toolbar button failed (%s); trying '/' hotkey", e)
    # 2) Hotkey on the focused chart.
    try:
        _focus_chart(page)
        page.keyboard.press("/")
        _indicators_dialog(page).wait_for(state="visible", timeout=DIALOG_TIMEOUT_MS)
        return True
    except Exception as e:
        log.warning("could not open indicators dialog: %s", e)
        return False


def _safe_name(text: str) -> str:
    """Filesystem-safe token: keep alnum, collapse everything else to single underscores."""
    out = "".join(c if c.isalnum() else "_" for c in str(text))
    while "__" in out:
        out = out.replace("__", "_")
    return out.strip("_")


def _screenshot_trade(page: Page, trade: Trade, output_dir: Path) -> Path | None:
    sig_iso = trade.sig_date.isoformat()
    try:
        _goto_date(page, trade.sig_date)
    except Exception as e:
        log.warning("go-to-date failed for %s %s: %s", trade.symbol, sig_iso, e)
        return None

    # Descriptive, easy-to-scan name: SYMBOL_STRATEGY_SIGNAL_sigdate.png
    # e.g. HCLTECH_STOCH_RSI_BUY_2026-06-05.png
    filename = (
        f"{_safe_name(trade.symbol.upper())}"
        f"_{_safe_name(trade.strategy.upper())}"
        f"_{_safe_name(trade.signal.upper())}"
        f"_{sig_iso}.png"
    )
    out_path = output_dir / filename
    try:
        target = page.locator(
            'div[class*="chart-container"], div[class*="chart-markup-table"]'
        ).first
        target.wait_for(timeout=DIALOG_TIMEOUT_MS)
        target.screenshot(path=str(out_path))
    except Exception as e:
        log.warning("element screenshot failed for %s %s (%s) — falling back to page",
                    trade.symbol, sig_iso, e)
        try:
            page.screenshot(path=str(out_path), full_page=False)
        except Exception as e2:
            log.warning("page screenshot also failed for %s %s: %s", trade.symbol, sig_iso, e2)
            return None

    log.info("%s %s: screenshot saved -> %s", trade.symbol, sig_iso, out_path)
    return out_path


def _goto_date(page: Page, target: date) -> None:
    # The bottom chart toolbar has a real "Go to" button (data-name="go-to-date") —
    # far more reliable than the Alt+G shortcut. Close any leftover dialog first so the
    # date input locator can't accidentally match the indicators search box.
    _dismiss_any_dialog(page)

    # 1) Click the real Go-to-date button; fall back to the Alt+G shortcut.
    goto_dialog = page.locator(
        '[data-name="go-to-date-dialog"], div[role="dialog"]:has-text("Go to"):has(input)'
    ).first
    opened = False
    try:
        btn = page.locator('button[data-name="go-to-date"]').first
        btn.wait_for(state="visible", timeout=DIALOG_TIMEOUT_MS)
        btn.click(timeout=DIALOG_TIMEOUT_MS)
        goto_dialog.wait_for(state="visible", timeout=5_000)
        opened = True
    except Exception as e:
        log.debug("go-to-date button failed (%s); trying Alt+G", e)
    if not opened:
        _focus_chart(page)
        for combo in ("Alt+KeyG", "Alt+g", "Meta+Alt+KeyG"):
            try:
                page.keyboard.press(combo)
                goto_dialog.wait_for(state="visible", timeout=4_000)
                opened = True
                break
            except Exception:
                continue
    if not opened:
        _dump_dom(page, f"goto-date-no-dialog-{target.isoformat()}")
        raise TradingViewScrapeError("go-to-date dialog did not appear")

    # The date field is the first text input in the Go-to dialog. Click to focus, then type.
    dialog_input = goto_dialog.locator('input[type="text"], input').first
    page.wait_for_timeout(800)
    dialog_input.click()
    page.wait_for_timeout(400)
    dialog_input.fill("")
    dialog_input.type(target.isoformat(), delay=60)
    page.wait_for_timeout(500)
    # Confirm via the dialog's "Go to" button; fall back to Enter.
    try:
        goto_dialog.locator('button:has-text("Go to")').first.click(timeout=3_000)
    except Exception:
        page.keyboard.press("Enter")
    page.wait_for_timeout(REDRAW_PAUSE_MS)


def _dismiss_any_dialog(page: Page) -> None:
    """Close any open modal dialog (indicators, go-to, settings) before the next step."""
    try:
        dialogs = page.locator('div[role="dialog"], [data-name="indicators-dialog"]')
        for _ in range(3):
            if dialogs.count() == 0:
                return
            first = dialogs.first
            if not first.is_visible():
                return
            _close_dialog(page, first)
    except Exception as e:
        log.debug("dismiss-any-dialog: %s", e)


__all__ = [
    "capture_screenshots",
    "capture_one",
    "TradingViewLoginError",
    "TradingViewScrapeError",
]
