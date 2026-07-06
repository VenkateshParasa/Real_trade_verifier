# Realtime Trade Checker

A Python CLI + Streamlit dashboard that analyzes a list of NSE stocks across
**technical**, **fundamental**, and **news** dimensions, then produces a single
Excel workbook with a weighted Buy/Sell/Hold verdict per stock.

- **Technical** — TradingView (browser automation, primary) → yfinance + `pandas-ta` (fallback). 10 indicators.
- **Fundamental** — AI-assessed financials via a **Gemini → Groq → Ollama** fallback chain (`google-genai` SDK).
- **News** — recent headlines from **Google News RSS**, sentiment-scored by the same AI chain.
- **Verdict** — weighted combination (technical 0.4 / fundamental 0.4 / news 0.2), mapped to Strong Buy … Strong Sell.
- **Output** — `reports/trade_check_<timestamp>.xlsx` (5 sheets, color-coded).

---

## Quickstart

### macOS / Linux

```bash
cd /path/to/Realtime_trade_checker

python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium          # only needed for the TradingView path

cp .env.example .env                 # then fill in keys (see Configuration)

python -m src.main --source api --report-name today
open reports/today.xlsx
```

### Windows (PowerShell)

```powershell
cd C:\path\to\Realtime_trade_checker

py -3.11 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium

Copy-Item .env.example .env          # then fill in keys

python -m src.main --source api --report-name today
start reports\today.xlsx
```

---

## Configuration

### `.env` (secrets — never committed)

| Variable | Required for | Notes |
|---|---|---|
| `TRADINGVIEW_USER` / `TRADINGVIEW_PASSWORD` | `--source tradingview`/`auto` | Your TradingView login |
| `GEMINI_API_KEY` | Fundamental + news AI | Free at https://aistudio.google.com/app/apikey |
| `GROQ_API_KEY` | AI fallback | Free at https://console.groq.com/keys |
| `OLLAMA_HOST` | Local AI fallback | Optional, defaults to `http://localhost:11434` |
| `GEMINI_MODEL` | override | Defaults to `gemini-2.0-flash` |
| `GROQ_MODEL` | override | Defaults to `llama-3.3-70b-versatile` |
| `OLLAMA_MODEL` | override | Defaults to `llama3` |

> The AI chain degrades gracefully: whichever providers have valid keys are used
> in order (Gemini → Groq → Ollama). Transient errors (503/overload/timeout) are
> retried with backoff before falling through.

### `config/` (behavior — checked in)

- `settings.yaml` — indicators & thresholds, verdict weights/thresholds, news lookback.
- `watchlist.yaml` — tickers to analyze (empty → defaults to Nifty 50).
- `strategies.yaml` — strategy registry used by the trade-verification tool.

---

## Usage

```
python -m src.main [--source {tradingview,api,auto}]
                   [--ai-provider {auto,gemini,groq,ollama}]
                   [--watchlist PATH]
                   [--report-name NAME]
                   [--smoke] [--check-ai]
```

| Flag | Purpose |
|---|---|
| `--source auto` (default) | Try TradingView first, fall back to API |
| `--source api` | Skip TradingView entirely (recommended for first runs) |
| `--ai-provider auto` (default) | Gemini → Groq → Ollama chain |
| `--ai-provider gemini` | Force a single provider (useful for debugging) |
| `--watchlist PATH` | Custom watchlist YAML (default `config/watchlist.yaml`) |
| `--report-name NAME` | Excel filename stem |
| `--smoke` | Data layer only, first ticker, prints indicators, no Excel |
| `--check-ai` | Probe the AI chain: run fundamental + news on the first ticker and print output |

**Examples**

```bash
python -m src.main --source api --report-name today          # full run → Excel
python -m src.main --smoke --source api                      # data-layer smoke test
python -m src.main --check-ai --ai-provider gemini           # verify AI works
```

---

## Interactive dashboard

For live, on-demand analysis (pick a ticker, see the chart + indicator table immediately):

```bash
streamlit run src/dashboard.py
```

Opens at `http://localhost:8501`. The sidebar lets you choose any Nifty 50 ticker
(or type a custom NSE symbol) and pick the data source; the main pane renders the
candlestick + EMA 20/50 overlays plus a color-coded indicator table refreshed from
live data on each click.

---

## Trade verification (bonus tool)

`src/verify.py` validates historical trades from a `Trade_picker` HTML dashboard
against live chart data (entry/exit price match + indicator agreement), and renders
a standalone HTML report:

```bash
python -m src.verify --input path/to/trades.html --output reports/verification.html
```

---

## Project layout

```
config/           settings.yaml · watchlist.yaml · strategies.yaml
src/
  main.py         CLI entrypoint — runs the full pipeline
  dashboard.py    Streamlit dashboard
  verify.py       Trade-verification CLI (bonus)
  data/           api_fetcher · indicator_engine · tradingview_scraper · dispatcher · types
  analysis/       technical · fundamental · news · verdict · types
  ai/             base · gemini_client · groq_client · ollama_client · provider_chain · prompts
  output/         excel_writer
  verification/   parser · registry · thresholds · verifier · chart_scraper · html_report
  utils/          config · logging · nifty50
tests/            test_indicators · test_technical · test_fundamental · test_news · test_verdict · test_excel_writer
reports/          generated .xlsx (gitignored)
logs/             per-run logs (gitignored)
```

---

## Testing

```bash
pytest -q                          # full offline suite (37 tests)
```

See **`TESTING_GUIDE.md`** for phase-by-phase test commands (offline unit tests
plus live verification steps for each layer).

---

## How it works

For each ticker in the watchlist, `analyze_ticker()` runs, isolating failures so
one bad ticker never aborts the batch:

1. **Indicators** — `dispatcher.get_indicators()` (TradingView → API fallback, backfilling any N/A indicators).
2. **Technical** — `analysis.technical.aggregate()` → weighted score in [-1, +1].
3. **Fundamental** — `analysis.fundamental.analyze()` → AI verdict from yfinance financials.
4. **News** — `analysis.news.analyze_news()` → Google News headlines, AI sentiment.
5. **Verdict** — `analysis.verdict.combine()` → weighted blend; weights re-normalize when a dimension is missing.
6. **Excel** — `output.excel_writer.write_report()` → 5-sheet workbook.

---

## Status

Phases 0–6 are **complete**: the full pipeline runs end-to-end and is unit-tested
(37 passing). The Gemini client uses the current `google-genai` SDK. Phase 7 (live
full-Nifty validation + threshold tuning + shipping a sample workbook) remains — it
requires network + API keys. See `PROJECT_STATUS.md` and `IMPLEMENTATION_PLAN.md`.

**Documentation index**

| Doc | Purpose |
|---|---|
| `README.md` | This file — overview, setup, usage |
| `REQUIREMENTS.md` | Full functional spec |
| `IMPLEMENTATION_PLAN.md` | Phase-by-phase build checklist |
| `SETUP_GUIDE.md` | Detailed environment setup runbook |
| `TESTING_GUIDE.md` | Phase-by-phase test commands |
| `PROJECT_STATUS.md` | Completeness assessment |

---

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `Executable doesn't exist` (playwright) | Browser not installed | `playwright install chromium` |
| Run hangs at TradingView login | 2FA prompt waiting | Approve in browser; the script pauses for you |
| Gemini `404 ... model not found` | Retired/typo'd model name | Set `GEMINI_MODEL` to a current model (e.g. `gemini-2.0-flash`) |
| Gemini `429 RESOURCE_EXHAUSTED` (`limit: 0`) | Key has no free-tier quota | Enable billing, use another key, or switch provider |
| Gemini `503 UNAVAILABLE` | Model temporarily overloaded | Transient — auto-retried; just rerun, or try `gemini-2.5-flash` |
| Groq `401 Invalid API Key` | Placeholder/bad key | Put a real key in `GROQ_API_KEY` |
| `yfinance` returns empty DataFrame | Ticker format | Plain `RELIANCE` in watchlist; `.NS` is added automatically |
| Empty Excel | All stocks errored | Check `logs/` and the `Run Metadata` sheet |

---

## Disclaimer

This tool is for educational and personal-research purposes. It does not place
trades and is not investment advice. The TradingView automation path is used at
the user's own discretion with respect to TradingView's Terms of Service.
