# Project Status & Completion Plan — Realtime Trade Checker

_Assessment date: 2026-07-01 · Updated after Phases 2–6 implementation._

> **Update:** Phases 2–6 are now implemented and unit-tested (37 tests passing).
> The full `data → technical → fundamental → news → verdict → Excel` pipeline is
> wired in `src/main.py` and verified end-to-end (produces a valid 5-sheet workbook,
> with graceful degradation when data/AI is unavailable). Only Phase 7 (live
> validation against real market data + threshold tuning + shipping a sample
> workbook) remains — it needs outbound network + API keys, which the build
> sandbox blocks.

This document audits the current state of the project, lists what is **completed**,
what is **pending**, and gives a concrete **plan** to finish the remaining work.

---

## 1. What the Project Is

**Realtime Trade Checker** is a Python CLI + Streamlit tool that analyzes NSE stocks
across three dimensions and produces an Excel report + interactive dashboard:

1. **Technical** — 10 indicators (RSI, MACD, Bollinger Bands, Stochastic, ADX,
   EMA 20/50, EMA 50/200, Supertrend, OBV, ATR Momentum).
2. **Fundamental** — AI-analyzed financials via a Gemini → Groq → Ollama fallback chain.
3. **News & Sentiment** — Google News + Moneycontrol RSS, AI-scored.

Data comes from **TradingView** (Playwright automation, primary) with a **yfinance +
pandas-ta** fallback. A separate **verification module** (bonus, beyond the original spec)
validates historical `Trade_picker` trades against live chart data.

The build is organized into phases 0–7 in `IMPLEMENTATION_PLAN.md`.

---

## 2. Completion Summary

| Phase | Area | Status |
|------|------|--------|
| 0 | Scaffold & Spec | ✅ Complete |
| 1 | Data Layer (API, indicators, TradingView, dispatcher) | ✅ Complete |
| — | Streamlit dashboard | ✅ Complete (working) |
| — | Trade verification module (bonus) | ✅ Complete (working) |
| 2 | Technical Signal Aggregation | ✅ Complete |
| 3 | AI Fundamental Analysis | ✅ Complete |
| 4 | News & Sentiment | ✅ Complete |
| 5 | Final Verdict | ✅ Complete |
| 6 | Excel Output + end-to-end wiring | ✅ Complete |
| 7 | Validation, Hardening, Docs | 🟡 Partial (needs live data) |

**All code phases (0–6) are implemented and unit-tested (37 passing).** The
end-to-end `python -m src.main` run now executes the full pipeline and writes an
Excel report. Phase 7 (live full-Nifty run, threshold tuning against real moves,
shipping `sample_output.xlsx`, documenting prompt iterations) requires outbound
network + AI keys and is the only remaining work.

---

## 3. ✅ Completed

### Phase 0 — Scaffold & Spec
- Folder structure (`src/`, `config/`, `tests/`), `.gitignore`, `requirements.txt`, `.env.example`.
- Docs: `README.md`, `REQUIREMENTS.md`, `IMPLEMENTATION_PLAN.md`, `SETUP_GUIDE.md`.
- Config: `settings.yaml` (indicators, weights, thresholds), `watchlist.yaml`, `strategies.yaml`.
- Utilities: `config.py` (YAML + dotenv loader), `logging.py` (Rich logger), `nifty50.py` (ticker list).
- `src/main.py` CLI skeleton (argparse: `--source`, `--ai-provider`, `--watchlist`, `--report-name`, `--smoke`).

### Phase 1 — Data Layer
- `src/data/api_fetcher.py` — `fetch_ohlc()` + `fetch_quote()` via yfinance with retries.
- `src/data/indicator_engine.py` — all 10 indicators via pandas-ta, per-indicator error handling.
- `src/data/tradingview_scraper.py` — Playwright technicals-page scraper, session persistence, 2FA support.
- `src/data/dispatcher.py` — TradingView primary → API fallback → backfill N/A indicators.
- `src/data/types.py` — `Signal`, `IndicatorReading`, `StockIndicators` dataclasses.
- `tests/test_indicators.py` — unit tests on synthetic fixtures (RSI, MACD, Supertrend, OBV, ATR, error handling). Passing.

### Working extras (beyond spec)
- **`src/dashboard.py`** — Streamlit dashboard: candlestick + EMA overlays, color-coded 10-indicator table.
- **`src/verification/`** + **`src/verify.py`** — full trade-verification pipeline:
  HTML parser, strategy registry, threshold interpreter, per-trade verifier,
  Playwright chart screenshotter, standalone HTML report.

---

## 4. ❌ Pending

### Phase 2 — Technical Signal Aggregation  *(`src/analysis/technical.py`)*
- `Signal` dataclass with `name/reading/signal/score/reasoning`.
- `aggregate(signals) → tech_score` (weighted mean, −2..+2).
- `summarize_drivers(signals) → top_3_reasons`.
- `src/analysis/` is currently an empty package.

### Phase 3 — AI Fundamental Analysis  *(`src/ai/`, `src/analysis/fundamental.py`)*
- `prompts.py` — `FUNDAMENTAL_PROMPT` (strict-JSON contract).
- `gemini_client.py`, `groq_client.py`, `ollama_client.py` — each `.complete(prompt) → str`.
- `provider_chain.py` — retry + fall-through Gemini → Groq → Ollama.
- `analysis/fundamental.py` — pull `yfinance.Ticker().info`, build prompt, call chain, parse JSON.
- `src/ai/` is currently an empty package. Dependencies (`google-generativeai`, `groq`, `ollama`) are in `requirements.txt` but unused.

### Phase 4 — News & Sentiment  *(`src/analysis/news.py`)*
- `fetch_headlines(ticker, hours=24)` via feedparser (Google News + Moneycontrol).
- `NEWS_SENTIMENT_PROMPT` + `score_headlines() → NewsVerdict` via provider chain.
- `feedparser` imported in requirements but unused.

### Phase 5 — Final Verdict  *(`src/analysis/verdict.py`)*
- `combine(tech, fundamental, news, weights) → FinalVerdict`.
- Score → label mapping (Strong Buy / Buy / Hold / Sell / Strong Sell).
- Top-3-driver reasoning string.

### Phase 6 — Excel Output  *(`src/output/excel_writer.py`)*
- `write_report(run_results, path)` — 5-sheet workbook (Summary, Technical Detail,
  Fundamental Detail, News & Sentiment, Run Metadata).
- Conditional formatting (green/red/yellow), auto-widths, frozen header.
- Wire the full loop end-to-end in `src/main.py` (replace the "not implemented" warning).
- `src/output/` is currently an empty package.

### Phase 7 — Validation, Hardening, Docs
- Full Nifty 50 end-to-end run on the API path.
- Tune indicator thresholds against 3 known moves (bullish / bearish / sideways).
- Ship `reports/sample_output.xlsx`.
- Document AI prompt iterations in `REQUIREMENTS.md` §8; refresh `README.md` status.

### Cross-cutting gaps
- No tests for aggregation, verdict, or Excel writer (`test_verdict.py` referenced but absent).
- `main.py` never iterates the full watchlist or invokes analysis/output stages.
- No sample output artifacts shipped.

---

## 5. Plan to Complete

Work strictly in phase order — each phase's output feeds the next, and each has a
`Verify` gate in `IMPLEMENTATION_PLAN.md`. Suggested sequencing:

### Step 1 — Phase 2: Technical Aggregation *(smallest, unblocks the pipeline)*
1. Create `src/analysis/technical.py` with `Signal`, `aggregate()`, `summarize_drivers()`.
2. Reuse `StockIndicators.readings` (already carry `score` and `reasoning`).
3. Add `tests/test_technical.py` covering weighted-mean math and driver ranking.
4. **Verify:** `pytest -k aggregation`.

### Step 2 — Phase 3: AI Fundamental *(highest external-dependency risk — do early)*
1. Build the three thin clients behind one `.complete(prompt) → str` interface.
2. `provider_chain.py`: try in order, catch quota/network errors, fall through, record `provider_used`.
3. `prompts.py`: strict-JSON `FUNDAMENTAL_PROMPT`; parse defensively (json-mode or regex-extract).
4. `analysis/fundamental.py`: fetch `yfinance.info`, call chain, return `FundamentalVerdict`.
5. **Verify:** run with Gemini key, then unset it and confirm Groq takes over.
   - _Note:_ validate API keys in `.env` early; add graceful degradation if all providers fail.

### Step 3 — Phase 4: News & Sentiment *(depends on Step 2's provider chain)*
1. `analysis/news.py`: `fetch_headlines()` (feedparser, 24h window, dedupe, cap at 8).
2. `NEWS_SENTIMENT_PROMPT` + `score_headlines()` reusing the provider chain.
3. **Verify:** `analyze_news('RELIANCE')` returns a `NewsVerdict` with sources.

### Step 4 — Phase 5: Final Verdict *(pure logic — fast)*
1. `analysis/verdict.py`: `combine()` using `settings.yaml` weights (tech 0.4 / fund 0.4 / news 0.2).
2. Score → label mapping + top-3 drivers.
3. Add `tests/test_verdict.py`.
4. **Verify:** `pytest tests/test_verdict.py`.

### Step 5 — Phase 6: Excel Output + End-to-End Wiring
1. `src/output/excel_writer.py`: 5-sheet workbook with formatting (openpyxl/xlsxwriter — both available).
2. Rewrite `main.main()`: loop the watchlist → dispatcher → aggregate → fundamental → news →
   verdict → collect results → `write_report()`. Remove the "not implemented" warning.
3. Add per-ticker error isolation (one failure shouldn't abort the batch).
4. **Verify:** `python -m src.main --source api --report-name smoke` → open `reports/smoke.xlsx`.

### Step 6 — Phase 7: Validation & Hardening
1. Full Nifty 50 run on API path; capture timing and failures.
2. Tune thresholds against known bullish/bearish/sideways cases.
3. Save `reports/sample_output.xlsx`; update `README.md` status and `REQUIREMENTS.md` §8.
4. **Verify:** clean `logs/`, coherent 5-sheet sample, no tracebacks.

### Recommended order rationale
- Phases 2 and 5 are pure logic — quick wins.
- Phase 3 carries the most external risk (API keys, quotas, JSON parsing) → tackle right after 2.
- Phase 6 is the integration capstone; do it once 2–5 return real objects.
- Keep each change small and behind its phase's Verify gate, per the project's Daily Working Loop.

---

## 6. Immediate Next Actions

1. **Environment sanity:** create `.venv`, `pip install -r requirements.txt`,
   `playwright install chromium`, copy `.env.example` → `.env` and fill keys.
   _(Note: the Bash shell in this session was erroring on init — verify the local
   shell/venv works before implementing.)_
2. Confirm Phase 1 still passes: `pytest tests/test_indicators.py` and
   `python -m src.main --smoke --source api`.
3. Start **Phase 2** (`src/analysis/technical.py`) — the smallest step that unblocks the rest.
