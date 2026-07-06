# Implementation Plan — Realtime Trade Checker

A phased, checklist-style guide for building the system. Each phase ends with a concrete **Verify** step you can run before moving on.

---

## Phase 0 — Scaffold & Spec  *(Day 1)*

- [x] Create folder structure (`src/`, `config/`, `reports/`, `logs/`, `tests/`)
- [x] Write `REQUIREMENTS.md` (functional spec)
- [x] Write `IMPLEMENTATION_PLAN.md` (this file)
- [x] Write `README.md` (quickstart)
- [x] Write `requirements.txt`
- [x] Write `.env.example`
- [x] Write `config/settings.yaml` (indicators, weights, output)
- [x] Write `config/watchlist.yaml` (sample tickers)
- [x] Write `src/utils/nifty50.py` (constant ticker list)
- [x] Write `src/utils/config.py` (YAML + dotenv loader)
- [x] Write `src/utils/logging.py` (rich logger)
- [x] Write `src/main.py` (CLI skeleton, argparse, module wiring stubs)
- [x] Write `.gitignore`

**Verify Phase 0:**
```bash
cd /Users/venkateshparasa/Documents/Realtime_trade_checker
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
python -m src.main --help          # prints CLI usage
```
Expected: clean install, help text appears, no import errors.

---

## Phase 1 — Data Layer  *(Days 2–4)*

### 1A. API fallback path (build first — simpler)
- [x] `src/data/api_fetcher.py` — `fetch_ohlc(ticker, days=200)` using `yfinance.download()`
- [x] `src/data/api_fetcher.py` — `fetch_quote(ticker)` for last close + change
- [x] `src/data/indicator_engine.py` — compute all 10 indicators from OHLC DataFrame using `pandas-ta`
- [x] `src/data/indicator_engine.py` — `apply_thresholds(name, reading) → signal` per `settings.yaml`
- [x] Unit test: `tests/test_indicators.py` with synthetic oversold / trending / sideways fixtures

### 1B. Browser primary path
- [x] `src/data/tradingview_scraper.py` — chose Path A (technicals page) over chart-add-and-read; same `StockIndicators` contract
- [x] Cookie persistence (`.tradingview_state.json`) so login runs once
- [x] Indicators not on technicals page (BollingerBands, Supertrend, OBV, ATR_Momentum) emit `N/A` — dispatcher backfills from API
- [x] `TRADINGVIEW_HEADLESS=false` env var to watch the browser / solve 2FA visually

### 1C. Source dispatcher
- [x] `src/data/dispatcher.py` — `get_indicators(ticker, source, settings) -> StockIndicators`
- [x] Auto mode: TradingView primary → API fallback on any failure → backfill N/As from API on TV success
- [x] Skips TradingView entirely if credentials are absent
- [x] CLI smoke mode wired in `src/main.py` (`--smoke`)

**Verify Phase 1:**
```bash
python -c "from src.data.api_fetcher import fetch_ohlc; print(fetch_ohlc('RELIANCE.NS').tail())"
python -c "from src.data.dispatcher import get_indicators; print(get_indicators('RELIANCE', 'api'))"
pytest tests/test_indicators.py
```
Expected: OHLC DataFrame prints, indicator dict has 10 keys, tests pass.

---

## Phase 2 — Technical Signal Aggregation  *(Day 5)*

- [x] `src/analysis/types.py` — verdict dataclasses (`TechnicalVerdict`, `FundamentalVerdict`, `NewsVerdict`, `FinalVerdict`, `RunResult`) + `score_to_label`
- [x] `src/analysis/technical.py` — `aggregate(indicators, settings) → TechnicalVerdict` (weighted mean of -2..+2, normalized to [-1,1])
- [x] `src/analysis/technical.py` — `summarize_drivers(readings, top_n=3) → top reasons[str]`
- [x] `tests/test_technical.py`

**Verify Phase 2:**
```bash
pytest tests/test_indicators.py -k aggregation
```

---

## Phase 3 — AI Fundamental Analysis  *(Days 6–7)*

- [x] `src/ai/base.py` — `LLMClient` protocol, `LLMResult`, `AIError`, `extract_json`
- [x] `src/ai/prompts.py` — `FUNDAMENTAL_PROMPT` template (returns strict JSON)
- [x] `src/ai/gemini_client.py` — `GeminiClient.complete(prompt) → str`
- [x] `src/ai/groq_client.py` — `GroqClient.complete(prompt) → str`
- [x] `src/ai/ollama_client.py` — `OllamaClient.complete(prompt) → str`
- [x] `src/ai/provider_chain.py` — `complete()` / `complete_json()` with retry + fall-through (gemini → groq → ollama)
- [x] `src/analysis/fundamental.py` — pulls `yfinance.Ticker(...).info`, builds prompt, calls chain, parses JSON; never raises
- [x] `tests/test_fundamental.py`

**Verify Phase 3:**
```bash
python -c "from src.analysis.fundamental import analyze; print(analyze('RELIANCE'))"
# Then unset GEMINI_API_KEY and rerun — expect 'groq' provider.
```

---

## Phase 4 — News & Sentiment  *(Day 8)*

- [x] `src/analysis/news.py` — `fetch_headlines(ticker, hours=24)` via `feedparser` against Google News
- [x] `src/ai/prompts.py` — `NEWS_SENTIMENT_PROMPT` template
- [x] `src/analysis/news.py` — `analyze_news(ticker) → NewsVerdict` calling the provider chain; never raises
- [x] `tests/test_news.py`

**Verify Phase 4:**
```bash
python -c "from src.analysis.news import analyze_news; print(analyze_news('RELIANCE'))"
```

---

## Phase 5 — Final Verdict  *(Day 9)*

- [x] `src/analysis/verdict.py` — `combine(technical, fundamental, news, settings) → FinalVerdict` (re-normalizes weights when a dimension is missing)
- [x] Score-to-label mapping (Strong Buy / Buy / Hold / Sell / Strong Sell) via `score_to_label`
- [x] Top-3-driver reasoning (tagged by dimension)
- [x] `tests/test_verdict.py`

**Verify Phase 5:**
```bash
pytest tests/test_verdict.py
```

---

## Phase 6 — Excel Output  *(Day 10)*

- [x] `src/output/excel_writer.py` — `write_report(results, path, settings, run_meta)` builds 5-sheet workbook
- [x] Conditional formatting (green/red/amber) on verdict/signal cells
- [x] Column auto-widths, frozen + bold header row
- [x] Wire end-to-end in `src/main.py` (`analyze_ticker()` runs data → technical → fundamental → news → verdict; batch-safe error isolation)
- [x] `tests/test_excel_writer.py`

**Verify Phase 6:**
```bash
echo "RELIANCE\nTCS\nINFY" > config/watchlist.yaml
python -m src.main --source api --report-name smoke
open reports/smoke.xlsx
```
Expected: 5 sheets, 3 stocks per Summary row, colors visible.

---

## Phase 7 — Validation, Hardening, Docs  *(Day 11)*

- [ ] Run full Nifty 50 end-to-end on API path
- [ ] Tune indicator thresholds against 3 known recent moves (1 bullish, 1 bearish, 1 sideways)
- [ ] Add troubleshooting section to `README.md`
- [ ] Save sample Excel to `reports/sample_output.xlsx`
- [ ] Document AI prompt iterations in `REQUIREMENTS.md` §8

**Verify Phase 7:**
- Sample Excel reviewed manually for one bullish, one bearish stock
- All five sheets coherent
- No tracebacks in `logs/`

---

## Daily Working Loop

When working on any phase:

1. Pick the next unchecked item.
2. Implement in the smallest possible commit.
3. Run the **Verify** step for that phase.
4. Tick the box.
5. Commit.

Don't move to a later phase until the current phase's Verify passes.

---

## Quick Reference — Where Things Live

| What | Where |
|---|---|
| CLI entry | `src/main.py` |
| Indicator math | `src/data/indicator_engine.py` |
| TradingView scrape | `src/data/tradingview_scraper.py` |
| AI fallback chain | `src/ai/provider_chain.py` |
| Final scoring | `src/analysis/verdict.py` |
| Excel output | `src/output/excel_writer.py` |
| Config | `config/settings.yaml`, `config/watchlist.yaml` |
| Secrets | `.env` (never commit) |
| Reports | `reports/trade_check_<timestamp>.xlsx` |
| Logs | `logs/trade_check_<timestamp>.log` |
