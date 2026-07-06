"""CLI: verify Trade_picker trades against live charts + computed indicators."""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path

from src.utils.config import PROJECT_ROOT, load_settings
from src.utils.logging import setup_logging
from src.verification.html_parser import parse_html
from src.verification.html_report import render
from src.verification.strategy_registry import load_strategy_registry
from src.verification.verifier import verify_trades

log = logging.getLogger("verify")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="verify",
        description="Verify Trade_picker simulated trades against real chart data; emit HTML report.",
    )
    p.add_argument("--input", type=Path, required=True, help="Path to the Trade_picker HTML dashboard.")
    p.add_argument("--output", type=Path, default=None, help="Output HTML path. Default: reports/verification/verification_<timestamp>.html")
    p.add_argument("--strategies", nargs="*", default=None, help="Only verify these strategies (case-insensitive).")
    p.add_argument("--symbols", nargs="*", default=None, help="Only verify these symbols.")
    p.add_argument("--limit", type=int, default=None, help="Cap total trades verified (useful for iteration).")
    p.add_argument("--no-screenshots", action="store_true", help="Skip TradingView screenshot capture (faster, no browser).")
    p.add_argument(
        "--include-unregistered",
        action="store_true",
        help="Also verify trades whose strategy is NOT in config/strategies.yaml "
        "(price-match only, no indicator/chart check). Default: skip them.",
    )
    return p.parse_args(argv)


def _report_unregistered(unregistered: list) -> None:
    """Log the strategies present in the input but missing from the registry."""
    if not unregistered:
        return
    from collections import Counter

    counts = Counter(t.strategy for t in unregistered)
    log.warning(
        "%d trade(s) skipped — strategy not in config/strategies.yaml (%d distinct):",
        len(unregistered), len(counts),
    )
    for name, n in counts.most_common():
        log.warning("    %-42s %d trade(s)", name, n)
    log.warning("Add these to config/strategies.yaml to verify them (or pass --include-unregistered for price-only).")


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    settings = load_settings()

    # Expand a leading '~' (the shell does not expand it inside quotes).
    args.input = args.input.expanduser()
    if args.output is not None:
        args.output = args.output.expanduser()

    log_dir = PROJECT_ROOT / settings.get("log_dir", default="logs")
    setup_logging(log_dir, run_name="verify")

    if not args.input.exists():
        log.error("input path not found: %s", args.input)
        return 2

    if args.input.is_dir():
        htmls = sorted(args.input.glob("*.html"))
        log.error("input is a directory, not an HTML file: %s", args.input)
        if htmls:
            log.error("pass one of the HTML files inside it, e.g.:")
            for h in htmls[:10]:
                log.error("  %s", h)
        else:
            log.error("(no .html files found in that directory)")
        return 2

    try:
        trades = parse_html(args.input)
    except ValueError as exc:
        log.error("could not parse trades from %s: %s", args.input, exc)
        return 2
    log.info("parsed %d trades", len(trades))

    registry = load_strategy_registry()

    if args.strategies:
        wanted = {s.upper() for s in args.strategies}
        trades = [t for t in trades if t.strategy.upper() in wanted]
    if args.symbols:
        wanted_sym = {s.upper() for s in args.symbols}
        trades = [t for t in trades if t.symbol.upper() in wanted_sym]

    # Partition by registry membership so we verify what we can and report the rest.
    registered = [t for t in trades if t.strategy.upper() in registry]
    unregistered = [t for t in trades if t.strategy.upper() not in registry]
    _report_unregistered(unregistered)

    selected = registered + unregistered if args.include_unregistered else registered
    if not selected:
        log.error(
            "no trades to verify — none of the %d parsed trades use a registered strategy. "
            "Registered: %s. Use --include-unregistered to price-check the rest.",
            len(trades), ", ".join(sorted(registry)) or "(none)",
        )
        return 1

    if args.limit:
        selected = selected[: args.limit]
    trades = selected
    log.info(
        "verifying %d trades (%d registered%s)",
        len(trades), len(registered),
        f", {len(unregistered)} unregistered included" if args.include_unregistered else "",
    )

    screenshots: dict[tuple[str, str, str], Path] = {}
    if not args.no_screenshots:
        try:
            from src.verification.chart_scraper import capture_screenshots
            screenshot_dir = PROJECT_ROOT / "screenshots" / datetime.now().strftime("%Y%m%d_%H%M")
            screenshots = capture_screenshots(trades, registry, settings, screenshot_dir)
            log.info("captured %d screenshots into %s", len(screenshots), screenshot_dir)
        except Exception as exc:
            log.warning("screenshot capture failed (%s) — continuing without screenshots", exc)

    verifications = verify_trades(trades, registry, screenshots=screenshots)

    output_path = args.output
    if output_path is None:
        out_dir = PROJECT_ROOT / "reports" / "verification"
        out_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M")
        output_path = out_dir / f"verification_{stamp}.html"

    generated_at = datetime.now().isoformat(timespec="seconds")
    render(verifications, output_path, input_html_path=args.input, generated_at=generated_at)
    log.info("report → %s", output_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
