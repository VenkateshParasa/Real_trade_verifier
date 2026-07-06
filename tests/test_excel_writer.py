"""Tests for the Phase 6 Excel writer."""

from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook

from src.analysis.types import (
    FinalVerdict,
    FundamentalVerdict,
    NewsVerdict,
    RunResult,
    TechnicalVerdict,
)
from src.data.types import IndicatorReading, StockIndicators
from src.output.excel_writer import write_report

EXPECTED_SHEETS = [
    "Summary",
    "Technical Detail",
    "Fundamental Detail",
    "News & Sentiment",
    "Run Metadata",
]


def _full_result(ticker: str) -> RunResult:
    indicators = StockIndicators(
        ticker=ticker,
        readings=[
            IndicatorReading(
                name="RSI",
                reading=28.5,
                signal="Buy",
                score=1.0,
                reasoning="Oversold bounce",
            ),
            IndicatorReading(
                name="MACD",
                reading="bullish cross",
                signal="Strong Buy",
                score=2.0,
                reasoning="Momentum turning up",
            ),
        ],
        source="api",
        errors=[],
    )
    return RunResult(
        ticker=ticker,
        indicators=indicators,
        technical=TechnicalVerdict(score=0.7, label="Buy", drivers=["RSI oversold"]),
        fundamental=FundamentalVerdict(
            score=0.5,
            label="Buy",
            drivers=["Strong earnings"],
            provider_used="gemini",
            metrics={"pe": 22.1, "roe": 0.18},
        ),
        news=NewsVerdict(
            score=0.3,
            label="Hold",
            drivers=["Mixed coverage"],
            provider_used="groq",
            headlines=[
                {
                    "title": "Company beats estimates",
                    "source": "Reuters",
                    "published": "2026-06-30",
                    "url": "http://example.com/a",
                }
            ],
        ),
        final=FinalVerdict(
            score=0.55,
            label="Buy",
            drivers=["RSI oversold", "Strong earnings"],
            weights_used={"technical": 0.4, "fundamental": 0.4, "news": 0.2},
        ),
        quote={"price": 1234.5, "change_pct": 1.8},
    )


def _empty_result(ticker: str) -> RunResult:
    indicators = StockIndicators(ticker=ticker, readings=[], source="api", errors=["no data"])
    return RunResult(ticker=ticker, indicators=indicators)


def test_write_report_creates_five_sheets(tmp_path: Path) -> None:
    results = [_full_result("TCS"), _full_result("INFY")]
    out = tmp_path / "nested" / "report.xlsx"

    written = write_report(
        results,
        out,
        run_meta={
            "generated_at": "2026-07-01T10:00:00",
            "data_source": "api",
            "ai_provider": "gemini",
            "weights": {"technical": 0.4, "fundamental": 0.4, "news": 0.2},
        },
    )

    assert written == out
    assert out.exists()

    wb = load_workbook(out)
    assert wb.sheetnames == EXPECTED_SHEETS


def test_summary_has_ticker_rows(tmp_path: Path) -> None:
    results = [_full_result("TCS"), _full_result("INFY")]
    out = tmp_path / "report.xlsx"
    write_report(results, out)

    wb = load_workbook(out)
    ws = wb["Summary"]
    # Row 1 is the header; expect one data row per ticker.
    tickers = [ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)]
    assert tickers == ["TCS", "INFY"]
    # Header is frozen.
    assert ws.freeze_panes == "A2"


def test_technical_detail_rows_per_indicator(tmp_path: Path) -> None:
    out = tmp_path / "report.xlsx"
    write_report([_full_result("TCS")], out)

    wb = load_workbook(out)
    ws = wb["Technical Detail"]
    # Header + 2 indicator rows.
    assert ws.max_row == 3
    assert ws.cell(row=2, column=2).value == "RSI"


def test_metadata_uses_run_meta_generated_at(tmp_path: Path) -> None:
    out = tmp_path / "report.xlsx"
    write_report(
        [_full_result("TCS")],
        out,
        run_meta={"generated_at": "2026-07-01T10:00:00", "ticker_count": 1},
    )

    wb = load_workbook(out)
    ws = wb["Run Metadata"]
    kv = {ws.cell(row=r, column=1).value: ws.cell(row=r, column=2).value for r in range(2, ws.max_row + 1)}
    assert kv["generated_at"] == "2026-07-01T10:00:00"
    assert kv["ticker_count"] == 1


def test_all_none_verdicts_does_not_crash(tmp_path: Path) -> None:
    out = tmp_path / "report.xlsx"
    written = write_report([_empty_result("XYZ")], out)

    wb = load_workbook(written)
    assert wb.sheetnames == EXPECTED_SHEETS
    ws = wb["Summary"]
    # Ticker present, verdict cells blank.
    assert ws.cell(row=2, column=1).value == "XYZ"
    assert ws.cell(row=2, column=7).value in (None, "")
