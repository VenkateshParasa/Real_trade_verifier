# Testing Guide — Realtime Trade Checker

Phase-by-phase commands to test the system. Run everything from the project root
(`/Users/venkateshparasa/Documents/Realtime_trade_checker`) with the virtualenv
activated (`source .venv/bin/activate` — prompt shows `(.venv)`).

> **Network note:** `pytest` steps run fully offline. Any `--source api`, `--check-ai`,
> or live-fetch step needs outbound network + valid keys in `.env`.

---

## Setup (one-time)

```bash
pip install -r requirements.txt
playwright install chromium
# ensure .env has real keys (GEMINI_API_KEY, optionally GROQ_API_KEY, OLLAMA_HOST)

python -m src.main --help          # CLI loads, no import errors
```

---

## Phase 1 — Data Layer (indicators, API/TradingView fetch)

```bash
pytest tests/test_indicators.py -v

# live API fetch (needs network)
python -c "from src.data.api_fetcher import fetch_ohlc; print(fetch_ohlc('RELIANCE').tail())"

# data-layer smoke on the first watchlist ticker (prints all 10 indicators)
python -m src.main --smoke --source api
```
Expect: tests pass, an OHLC table, ~10 indicator rows with signals/scores.

---

## Phase 2 — Technical Aggregation

```bash
pytest tests/test_technical.py -v
```
Expect: bullish set → positive score/Buy, bearish → negative, N/A readings excluded.

---

## Phase 3 — AI Fundamental Analysis

```bash
pytest tests/test_fundamental.py -v            # offline (mocked AI)

# live AI probe: available providers + real Gemini output
python -m src.main --check-ai --ai-provider gemini
```
Expect: tests pass; live check prints `provider=gemini` with score/label/drivers.
(Transient 503s auto-retry with backoff.)

---

## Phase 4 — News & Sentiment

```bash
pytest tests/test_news.py -v                   # offline (mocked feed + AI)

# live headline fetch (Google News RSS, no AI involved)
python -c "from src.utils.config import load_settings; from src.analysis.news import fetch_headlines; print(fetch_headlines('RELIANCE', load_settings()))"
```
Expect: tests pass; a list of recent headlines. AI sentiment scoring is also
exercised under `--- News & Sentiment ---` in the `--check-ai` run above.

---

## Phase 5 — Final Verdict

```bash
pytest tests/test_verdict.py -v
```
Expect: weights re-normalize when a dimension is missing; all-missing → Hold.

---

## Phase 6 — Excel Output + full end-to-end

```bash
pytest tests/test_excel_writer.py -v

# full pipeline for the whole watchlist → writes an Excel report
python -m src.main --source api --ai-provider gemini --report-name test_run
open reports/test_run.xlsx
```
Expect: a 5-sheet workbook (Summary, Technical Detail, Fundamental Detail,
News & Sentiment, Run Metadata) with color-coded verdicts.

---

## Trade Verification (bonus tool)

Validates signals you generated (a Trade_picker HTML dashboard) against real data.

```bash
pytest tests/test_verification.py -v          # offline (parser + thresholds + verifier)

# verify signals, no browser (local indicator recompute + price match only)
python -m src.verify --input path/to/trades.html --no-screenshots

# full run: also enables the strategy's indicators on TradingView + screenshots
python -m src.verify --input path/to/trades.html --output reports/verification.html
```
Expect: tests pass; the HTML report shows per-trade `correct/partial/incorrect/unverifiable`.
Note: the pass/fail verdict is computed locally from yfinance data; TradingView is used
for the chart screenshots (visual evidence). Screenshot capture needs `.env` TradingView
creds + network.

---

## Everything at once

```bash
pytest -q                          # full suite (56 passing)
streamlit run src/dashboard.py     # interactive dashboard
```

---

## Quick reference

| Command | Validates |
|---|---|
| `pytest -q` | All 56 unit tests (pipeline + verification) |
| `python -m src.main --smoke --source api` | Live data layer end-to-end |
| `python -m src.main --check-ai --ai-provider gemini` | Live AI chain (fundamental + news) |
| `python -m src.main --source api --report-name test_run` | **Full pipeline → Excel** |
| `streamlit run src/dashboard.py` | Live dashboard UI |

---

## CLI flags reference

| Flag | Values | Purpose |
|---|---|---|
| `--source` | `tradingview` \| `api` \| `auto` | Indicator data source (default `auto`) |
| `--ai-provider` | `auto` \| `gemini` \| `groq` \| `ollama` | AI provider / fallback preference |
| `--watchlist` | path to YAML | Custom watchlist (default `config/watchlist.yaml` → Nifty 50) |
| `--report-name` | string | Excel filename stem (default `trade_check_<timestamp>`) |
| `--smoke` | flag | Data layer only, first ticker, no Excel |
| `--check-ai` | flag | Probe AI chain: fundamental + news on first ticker |
