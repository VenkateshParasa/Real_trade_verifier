"""Phase 6 Excel writer: renders a run's results into a 5-sheet .xlsx workbook.

Sheets: Summary, Technical Detail, Fundamental Detail, News & Sentiment, Run Metadata.
Consumes `RunResult` objects (see `src.analysis.types`) and writes with openpyxl.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.worksheet import Worksheet

from src.analysis.types import RunResult

log = logging.getLogger(__name__)

# Column-width cap (in characters) so a long reason string can't blow out a column.
_MAX_COL_WIDTH = 60
_MIN_COL_WIDTH = 10

_HEADER_FONT = Font(bold=True)
_HEADER_FILL = PatternFill(start_color="D9E1F2", end_color="D9E1F2", fill_type="solid")

# Label -> fill: green for buys, red for sells, amber for hold. Solid fills.
_LABEL_FILLS: dict[str, PatternFill] = {
    "Strong Buy": PatternFill(start_color="C6EFCE", end_color="C6EFCE", fill_type="solid"),
    "Buy": PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid"),
    "Hold": PatternFill(start_color="FFEB9C", end_color="FFEB9C", fill_type="solid"),
    "Sell": PatternFill(start_color="FCE4D6", end_color="FCE4D6", fill_type="solid"),
    "Strong Sell": PatternFill(start_color="FFC7CE", end_color="FFC7CE", fill_type="solid"),
}


def _fill_for_label(label: str | None) -> PatternFill | None:
    """Return the conditional PatternFill for a verdict label, or None."""
    if not label:
        return None
    return _LABEL_FILLS.get(label)


def _write_header(ws: Worksheet, headers: list[str]) -> None:
    """Write a bold, filled header row and freeze it."""
    for col, title in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=title)
        cell.font = _HEADER_FONT
        cell.fill = _HEADER_FILL
        cell.alignment = Alignment(vertical="center")
    ws.freeze_panes = "A2"


def _autosize(ws: Worksheet) -> None:
    """Approximate auto-fit: set each column width from its longest cell value (capped)."""
    for col_cells in ws.columns:
        longest = 0
        letter = get_column_letter(col_cells[0].column)
        for cell in col_cells:
            if cell.value is None:
                continue
            longest = max(longest, len(str(cell.value)))
        width = max(_MIN_COL_WIDTH, min(_MAX_COL_WIDTH, longest + 2))
        ws.column_dimensions[letter].width = width


def _label_and_score(verdict: Any) -> tuple[str, float | None]:
    """Extract (label, score) from a verdict-like object, tolerating None."""
    if verdict is None:
        return "", None
    return getattr(verdict, "label", "") or "", getattr(verdict, "score", None)


def _labeled(label: str, score: float | None) -> str:
    """Human-friendly 'Label (0.42)' cell text; blank when both missing."""
    if not label and score is None:
        return ""
    if score is None:
        return label
    return f"{label} ({score:.2f})"


def _summary_sheet(ws: Worksheet, results: list[RunResult]) -> None:
    headers = [
        "Ticker",
        "Last Price",
        "Change %",
        "Technical",
        "Fundamental",
        "News",
        "FINAL VERDICT",
        "Final Score",
        "Top Drivers",
    ]
    _write_header(ws, headers)

    for r in results:
        quote = r.quote or {}
        tech_label, tech_score = _label_and_score(r.technical)
        fund_label, fund_score = _label_and_score(r.fundamental)
        news_label, news_score = _label_and_score(r.news)
        final_label, final_score = _label_and_score(r.final)
        drivers = ", ".join(r.final.drivers) if r.final and r.final.drivers else ""

        row = [
            r.ticker,
            quote.get("price"),
            quote.get("change_pct"),
            _labeled(tech_label, tech_score),
            _labeled(fund_label, fund_score),
            _labeled(news_label, news_score),
            final_label,
            round(final_score, 4) if final_score is not None else None,
            drivers,
        ]
        ws.append(row)

        r_idx = ws.max_row
        # Conditional color on the per-dimension + final label cells (cols 4,5,6,7).
        for col, label in ((4, tech_label), (5, fund_label), (6, news_label), (7, final_label)):
            fill = _fill_for_label(label)
            if fill is not None:
                ws.cell(row=r_idx, column=col).fill = fill

    _autosize(ws)


def _technical_sheet(ws: Worksheet, results: list[RunResult]) -> None:
    headers = ["Ticker", "Indicator", "Reading", "Signal", "Score", "Reasoning"]
    _write_header(ws, headers)

    for r in results:
        readings = r.indicators.readings if r.indicators else []
        for reading in readings:
            ws.append(
                [
                    r.ticker,
                    reading.name,
                    reading.reading,
                    reading.signal,
                    reading.score,
                    reading.reasoning,
                ]
            )
            fill = _fill_for_label(reading.signal)
            if fill is not None:
                ws.cell(row=ws.max_row, column=4).fill = fill

    _autosize(ws)


def _fundamental_sheet(ws: Worksheet, results: list[RunResult]) -> None:
    # Discover the union of metric keys so every ticker shares the same columns.
    metric_keys: list[str] = []
    seen: set[str] = set()
    for r in results:
        if r.fundamental and r.fundamental.metrics:
            for k in r.fundamental.metrics:
                if k not in seen:
                    seen.add(k)
                    metric_keys.append(str(k))

    headers = ["Ticker", "Provider Used", "Score", "Label", "Drivers", *metric_keys, "Error"]
    _write_header(ws, headers)

    for r in results:
        fund = r.fundamental
        if fund is None:
            ws.append([r.ticker, "", None, "", "", *([None] * len(metric_keys)), ""])
            continue
        metrics = fund.metrics or {}
        row: list[Any] = [
            r.ticker,
            fund.provider_used,
            fund.score,
            fund.label,
            ", ".join(fund.drivers) if fund.drivers else "",
        ]
        row.extend(_coerce(metrics.get(k)) for k in metric_keys)
        row.append(fund.error or "")
        ws.append(row)

        fill = _fill_for_label(fund.label)
        if fill is not None:
            ws.cell(row=ws.max_row, column=4).fill = fill

    _autosize(ws)


def _news_sheet(ws: Worksheet, results: list[RunResult]) -> None:
    # One row per headline; ticker-level fields repeat. A ticker with no headlines
    # still gets a single summary row so it is not silently dropped.
    headers = [
        "Ticker",
        "Provider Used",
        "Score",
        "Label",
        "Drivers",
        "Headline",
        "Source",
        "Published",
        "URL",
    ]
    _write_header(ws, headers)

    for r in results:
        news = r.news
        if news is None:
            ws.append([r.ticker, "", None, "", "", "", "", "", ""])
            continue
        base = [
            r.ticker,
            news.provider_used,
            news.score,
            news.label,
            ", ".join(news.drivers) if news.drivers else "",
        ]
        headlines = news.headlines or []
        if not headlines:
            ws.append([*base, "", "", "", ""])
        else:
            for h in headlines:
                ws.append(
                    [
                        *base,
                        h.get("title", ""),
                        h.get("source", ""),
                        h.get("published", ""),
                        h.get("url", ""),
                    ]
                )
        # Color the Label cell (col 4) for every row just written for this ticker.
        fill = _fill_for_label(news.label)
        if fill is not None:
            written = max(1, len(headlines))
            for offset in range(written):
                ws.cell(row=ws.max_row - offset, column=4).fill = fill

    _autosize(ws)


def _metadata_sheet(
    ws: Worksheet,
    results: list[RunResult],
    settings: Any | None,
    run_meta: dict[str, Any] | None,
) -> None:
    _write_header(ws, ["Key", "Value"])
    meta = run_meta or {}

    def _from_settings(*keys: str, default: Any = None) -> Any:
        if settings is None or not hasattr(settings, "get"):
            return default
        return settings.get(*keys, default=default)

    weights = meta.get("weights")
    if weights is None:
        weights = _from_settings("verdict_weights", default={}) or {}

    rows: list[tuple[str, Any]] = [
        # generated_at comes from run_meta only — the writer never calls datetime.now.
        ("generated_at", meta.get("generated_at", "")),
        ("data_source", meta.get("data_source", _from_settings("data", "source", default=""))),
        ("ai_provider", meta.get("ai_provider", _from_settings("ai", "provider", default=""))),
        ("ticker_count", meta.get("ticker_count", len(results))),
    ]
    if isinstance(weights, dict):
        for k, v in weights.items():
            rows.append((f"weight.{k}", v))
    else:
        rows.append(("weights", str(weights)))

    # Surface any additional run_meta keys not already emitted.
    emitted = {"generated_at", "data_source", "ai_provider", "ticker_count", "weights"}
    for k, v in meta.items():
        if k not in emitted:
            rows.append((str(k), _coerce(v)))

    for key, value in rows:
        ws.append([key, value])

    _autosize(ws)


def _coerce(value: Any) -> Any:
    """Coerce a value to something openpyxl can store in a cell."""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


def write_report(
    results: list[RunResult],
    path: str | Path,
    settings: Any | None = None,
    run_meta: dict[str, Any] | None = None,
) -> Path:
    """Write `results` into a 5-sheet .xlsx workbook at `path` and return that Path.

    Sheets: Summary, Technical Detail, Fundamental Detail, News & Sentiment, Run Metadata.
    None verdicts render as blank cells rather than raising.
    """
    out = Path(path)
    out.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    summary = wb.active
    summary.title = "Summary"
    _summary_sheet(summary, results)
    _technical_sheet(wb.create_sheet("Technical Detail"), results)
    _fundamental_sheet(wb.create_sheet("Fundamental Detail"), results)
    _news_sheet(wb.create_sheet("News & Sentiment"), results)
    _metadata_sheet(wb.create_sheet("Run Metadata"), results, settings, run_meta)

    wb.save(out)
    log.info("Wrote Excel report with %d ticker(s) to %s", len(results), out)
    return out
