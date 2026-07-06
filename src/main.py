"""CLI entrypoint. Runs the full pipeline: data → technical → fundamental → news → verdict → Excel."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from src.analysis import fundamental as fundamental_mod
from src.analysis import news as news_mod
from src.analysis import technical as technical_mod
from src.analysis import verdict as verdict_mod
from src.analysis.types import RunResult
from src.data.api_fetcher import fetch_quote
from src.data.dispatcher import get_indicators
from src.data.types import StockIndicators
from src.output.excel_writer import write_report
from src.utils.config import PROJECT_ROOT, Settings, load_settings, load_watchlist
from src.utils.logging import setup_logging

log = logging.getLogger("trade_checker")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="trade-checker",
        description="Analyze NSE stocks across technical, fundamental, and news dimensions; output Excel.",
    )
    p.add_argument(
        "--source",
        choices=["tradingview", "api", "auto"],
        default="auto",
        help="Data source for indicators. 'auto' tries TradingView, falls back to API.",
    )
    p.add_argument(
        "--ai-provider",
        choices=["auto", "gemini", "groq", "ollama"],
        default="auto",
        help="AI provider. 'auto' uses fallback chain Gemini -> Groq -> Ollama.",
    )
    p.add_argument(
        "--watchlist",
        type=Path,
        default=None,
        help="Path to watchlist YAML. Defaults to config/watchlist.yaml; falls back to Nifty 50.",
    )
    p.add_argument(
        "--report-name",
        default=None,
        help="Excel filename stem (default: trade_check_<timestamp>).",
    )
    p.add_argument(
        "--smoke",
        action="store_true",
        help="Run data layer only on the first watchlist ticker and print results. No Excel.",
    )
    p.add_argument(
        "--check-ai",
        action="store_true",
        help="Probe the AI provider chain: report which providers are configured, then run a "
        "real fundamental + news call on the first watchlist ticker and print the JSON output.",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    settings = load_settings()
    watchlist = load_watchlist(args.watchlist)

    log_dir = PROJECT_ROOT / settings.get("log_dir", default="logs")
    log_path = setup_logging(log_dir)

    output_dir = PROJECT_ROOT / settings.get("output_dir", default="reports")
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")
    report_stem = args.report_name or f"trade_check_{stamp}"
    report_path = output_dir / f"{report_stem}.xlsx"

    log.info("Realtime Trade Checker — starting run")
    log.info("Data source: %s | AI provider: %s", args.source, args.ai_provider)
    log.info("Watchlist: %d tickers", len(watchlist))
    log.info("Report → %s", report_path)
    log.info("Log    → %s", log_path)

    if args.smoke:
        return _run_smoke(watchlist[0], args.source, settings)

    if args.check_ai:
        return _run_ai_check(watchlist[0], args.ai_provider, settings)

    results: list[RunResult] = []
    for i, ticker in enumerate(watchlist, start=1):
        log.info("[%d/%d] Analyzing %s", i, len(watchlist), ticker)
        results.append(analyze_ticker(ticker, args.source, args.ai_provider, settings))

    run_meta = {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "data_source": args.source,
        "ai_provider": args.ai_provider,
        "ticker_count": len(results),
    }
    write_report(results, report_path, settings=settings, run_meta=run_meta)
    log.info("Report written → %s", report_path)

    _log_summary(results)
    return 0


def analyze_ticker(ticker: str, source: str, ai_provider: str, settings: Settings) -> RunResult:
    """Run the full analysis pipeline for one ticker. Isolates failures so a batch never aborts."""
    result = RunResult(
        ticker=ticker,
        indicators=StockIndicators(ticker=ticker, readings=[], source="api", errors=[]),
    )

    # 1. Indicators (data layer)
    try:
        result.indicators = get_indicators(ticker, source, settings)
    except Exception as exc:  # noqa: BLE001 — one ticker's failure must not abort the batch
        log.error("%s: indicator fetch failed: %s", ticker, exc)
        result.errors.append(f"indicators: {exc}")

    # 2. Technical aggregation
    try:
        result.technical = technical_mod.aggregate(result.indicators, settings)
    except Exception as exc:  # noqa: BLE001
        log.error("%s: technical aggregation failed: %s", ticker, exc)
        result.errors.append(f"technical: {exc}")

    # 3. Fundamental (AI) — analyze() never raises, but guard anyway
    try:
        result.fundamental = fundamental_mod.analyze(ticker, settings, prefer=ai_provider)
    except Exception as exc:  # noqa: BLE001
        log.error("%s: fundamental analysis failed: %s", ticker, exc)
        result.errors.append(f"fundamental: {exc}")

    # 4. News & sentiment (AI)
    try:
        result.news = news_mod.analyze_news(ticker, settings, prefer=ai_provider)
    except Exception as exc:  # noqa: BLE001
        log.error("%s: news analysis failed: %s", ticker, exc)
        result.errors.append(f"news: {exc}")

    # 5. Final weighted verdict
    try:
        result.final = verdict_mod.combine(result.technical, result.fundamental, result.news, settings)
    except Exception as exc:  # noqa: BLE001
        log.error("%s: verdict combination failed: %s", ticker, exc)
        result.errors.append(f"verdict: {exc}")

    # 6. Quote (best-effort; not critical)
    try:
        q = fetch_quote(ticker)
        result.quote = {"price": q.get("last"), "change_pct": q.get("change_pct")}
    except Exception as exc:  # noqa: BLE001
        log.debug("%s: quote fetch failed: %s", ticker, exc)

    return result


def _log_summary(results: list[RunResult]) -> None:
    log.info("=== RUN SUMMARY (%d tickers) ===", len(results))
    for r in results:
        label = r.final.label if r.final else "N/A"
        score = f"{r.final.score:+.2f}" if r.final else "  n/a"
        flag = f"  [{len(r.errors)} err]" if r.errors else ""
        log.info("  %-14s  %-11s  %s%s", r.ticker, label, score, flag)


def _run_ai_check(ticker: str, ai_provider: str, settings: Settings) -> int:
    """Probe the AI chain and print a real fundamental + news call for one ticker."""
    from src.ai import provider_chain

    log.info("=== AI CHECK: %s (provider preference=%s) ===", ticker, ai_provider)

    clients = provider_chain.build_clients(settings)
    if not clients:
        log.error(
            "No AI providers configured. Set GEMINI_API_KEY / GROQ_API_KEY in .env, "
            "or run a local Ollama server (OLLAMA_HOST)."
        )
        return 1
    log.info("Available providers (in fallback order): %s", ", ".join(c.name for c in clients))

    log.info("--- Fundamental ---")
    fund = fundamental_mod.analyze(ticker, settings, prefer=ai_provider)
    if fund.error:
        log.error("Fundamental call failed: %s", fund.error)
    else:
        log.info("provider=%s  score=%+.2f  label=%s", fund.provider_used, fund.score, fund.label)
        for d in fund.drivers:
            log.info("    • %s", d)

    log.info("--- News & Sentiment ---")
    news = news_mod.analyze_news(ticker, settings, prefer=ai_provider)
    if news.error:
        log.error("News call failed: %s", news.error)
    else:
        log.info(
            "provider=%s  score=%+.2f  label=%s  (%d headlines)",
            news.provider_used, news.score, news.label, len(news.headlines),
        )
        for d in news.drivers:
            log.info("    • %s", d)

    ok = not (fund.error and news.error)
    log.info("AI check %s", "PASSED" if ok else "FAILED (all calls errored)")
    return 0 if ok else 1


def _run_smoke(ticker: str, source: str, settings) -> int:
    log.info("=== SMOKE TEST: %s via source=%s ===", ticker, source)
    result: StockIndicators = get_indicators(ticker, source, settings)
    log.info("Source used: %s", result.source)
    log.info("Indicators (%d):", len(result.readings))
    for r in result.readings:
        log.info(
            "  %-15s  %-11s  reading=%s  score=%+.1f  | %s",
            r.name, r.signal, r.reading, r.score, r.reasoning,
        )
    if result.errors:
        log.warning("Errors: %s", result.errors)
    return 0


if __name__ == "__main__":
    sys.exit(main())
