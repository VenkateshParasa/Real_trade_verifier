# Realtime Trade Checker — Requirements

## 1. Purpose

A command-line tool that, on demand, performs technical, fundamental, and news-driven analysis of a list of NSE-listed stocks (user watchlist or Nifty 50) and produces a single Excel workbook with per-stock signals, AI-generated reasoning, and a final weighted verdict.

## 2. Users & Use Case

- **User:** A retail investor / hobbyist analyst who wants a one-shot "is this stock interesting today?" view without watching multiple screens.
- **Trigger:** User runs `python -m src.main` from the terminal. There is no UI, scheduler, or live order placement in v1.
- **Output:** `reports/trade_check_<timestamp>.xlsx` with five sheets (see §7).

## 3. Inputs

| Input | Source | Required | Notes |
|---|---|---|---|
| Watchlist | `config/watchlist.yaml` | No | If empty/missing, defaults to Nifty 50. |
| Indicator list & thresholds | `config/settings.yaml` | Yes | Defaults shipped. |
| Verdict weights | `config/settings.yaml` | Yes | Defaults: tech 40 / fund 40 / news 20. |
| TradingView credentials | `.env` | Conditional | Only if data source = `tradingview`. |
| Gemini API key | `.env` | Recommended | First in AI fallback chain. |
| Groq API key | `.env` | Recommended | Second in AI fallback chain. |
| Ollama host | `.env` | Optional | Third in AI fallback chain; defaults to `http://localhost:11434`. |

## 4. Functional Requirements

### 4.1 Data Layer
- **FR-D1** Primary data source is **TradingView via Playwright** (browser automation against the user's logged-in session).
- **FR-D2** Fallback data source is **yfinance + NSE public endpoints**, with indicators computed locally via `pandas-ta`.
- **FR-D3** On any failure of the primary source (login fail, network, timeout, missing element, ToS lockout), the system MUST automatically fall back to the API path and continue. The Excel report MUST record which source was used per stock.
- **FR-D4** All indicator readings are normalized to one of: `Strong Buy`, `Buy`, `Hold/Neutral`, `Sell`, `Strong Sell`, `No Trade`.

### 4.2 Technical Indicators (v1 set)
The system supports at least these 10 indicators. Each can be enabled/disabled in `settings.yaml`.

| Indicator | Buy threshold | Sell threshold | Hold otherwise |
|---|---|---|---|
| RSI (14) | < 30 | > 70 | 30–70 |
| MACD | line crosses above signal | line crosses below signal | within 1 ATR of signal |
| Bollinger Bands (20, 2) | close < lower band | close > upper band | within bands |
| Stochastic (14,3,3) | %K < 20 and rising | %K > 80 and falling | else |
| ADX (14) | ADX > 25 + DI+ > DI- | ADX > 25 + DI- > DI+ | ADX < 20 = No Trade |
| EMA 20/50 cross | 20 crosses above 50 | 20 crosses below 50 | else Hold |
| EMA 50/200 (golden/death cross) | 50 above 200 | 50 below 200 | within 1% |
| Supertrend (10, 3) | close above line | close below line | n/a |
| OBV | rising 5 sessions | falling 5 sessions | flat |
| ATR-normalized momentum | 10-day return > 1.5×ATR | < -1.5×ATR | between |

### 4.3 Fundamental Analysis (AI)
- **FR-F1** Pull financial snapshot per stock via `yfinance.Ticker(...).info` (P/E, P/B, EPS, ROE, debt-to-equity, revenue growth, profit margin, market cap, sector).
- **FR-F2** Send to AI provider with a structured prompt that requires a JSON response: `{verdict, confidence, reasons[3], risks[2..3]}`.
- **FR-F3** Provider chain is **Gemini → Groq → Ollama** with exponential-backoff retries (3 tries) per provider before falling through.
- **FR-F4** Excel records which provider produced each verdict in an `AI Provider` column.

### 4.4 News & Sentiment
- **FR-N1** Fetch headlines for each stock from Google News RSS and Moneycontrol RSS (last 24h).
- **FR-N2** For each headline, AI (same fallback chain) returns sentiment in `{positive, neutral, negative}` plus a one-line impact rationale.
- **FR-N3** Per-stock news score = `(positives − negatives) / total`. Bounded to [-1, +1].
- **FR-N4** Skip headlines clearly off-topic (e.g., unrelated company name match) — prompt instructs the AI to flag and the system filters.

### 4.5 Final Verdict
- **FR-V1** Weighted score = `0.4·tech + 0.4·fundamental + 0.2·news` (configurable).
- **FR-V2** Score-to-verdict map: `≥ 0.6 Strong Buy`, `0.2..0.6 Buy`, `-0.2..0.2 Hold`, `-0.6..-0.2 Sell`, `≤ -0.6 Strong Sell`.
- **FR-V3** Reasoning string concatenates the top 3 contributing drivers across all three layers in plain English.

### 4.6 Output (Excel)
- **FR-O1** Workbook saved to `reports/trade_check_<YYYYMMDD_HHMM>.xlsx`.
- **FR-O2** Five sheets: `Summary`, `Technical Detail`, `Fundamental Detail`, `News & Sentiment`, `Run Metadata`.
- **FR-O3** Conditional formatting: green for Buy variants, red for Sell variants, yellow for Hold.
- **FR-O4** `Summary` is the human-readable headline view; one row per stock.
- **FR-O5** `Run Metadata` captures timestamp, config snapshot, per-stock errors, providers used.

## 5. Non-Functional Requirements

| ID | Requirement |
|---|---|
| NFR-1 | A run on 10 stocks completes in under 6 minutes on the API path. TradingView path may take up to 15 minutes due to indicator-toggle latency. |
| NFR-2 | No secrets in source. All credentials in `.env` (gitignored). |
| NFR-3 | Failures on one stock MUST NOT abort the run. Partial Excel is always produced. |
| NFR-4 | All external calls use `tenacity` retry with backoff. |
| NFR-5 | Logs persisted to `logs/trade_check_<timestamp>.log`. |
| NFR-6 | Code is type-hinted and runs on Python 3.11+. |

## 6. Error Handling

| Scenario | Behavior |
|---|---|
| TradingView login fails | Log warning, switch entire run to API path, continue. |
| Specific indicator scrape fails | Skip that indicator for that stock, mark as `N/A` in Excel. |
| Gemini quota exceeded | Fall through to Groq. Log the swap. |
| All AI providers fail | Skip fundamental and news AI for that stock. Tech-only verdict produced with `(tech-only)` flag. |
| `yfinance` returns empty | Skip stock; log to `Run Metadata` sheet. |
| Empty watchlist | Use Nifty 50. |
| Network offline | Abort with clear error message. |

## 7. Excel Schema

### Sheet: Summary
`Ticker | Final Verdict | Score | Top Reason | Tech Score | Fund Verdict | News Score | AI Provider | Data Source | Errors`

### Sheet: Technical Detail
`Ticker | Indicator | Reading | Signal | Reasoning`

### Sheet: Fundamental Detail
`Ticker | Verdict | Confidence | Reason 1 | Reason 2 | Reason 3 | Risk 1 | Risk 2 | AI Provider`

### Sheet: News & Sentiment
`Ticker | Headline | Source | Published | Sentiment | Impact Reason | AI Provider`

### Sheet: Run Metadata
`Run Timestamp | Watchlist Source | Stocks Analyzed | TradingView Used | API Used | Indicator Set | Weights | Errors`

## 8. AI Prompt Contracts

### Fundamental prompt — required JSON shape
```json
{
  "verdict": "Buy|Sell|Hold",
  "confidence": 0-100,
  "reasons": ["...", "...", "..."],
  "risks": ["...", "..."]
}
```

### News-sentiment prompt — required JSON shape
```json
{
  "sentiment": "positive|neutral|negative",
  "impact": "one-line reason",
  "off_topic": true|false
}
```

Prompts MUST instruct the model to return strict JSON, no prose. Parsing failures trigger a single retry with a "your previous response was not valid JSON" reminder before falling through to the next provider.

## 9. Out of Scope (v1)

- Order placement (paper or real)
- Live tick / intraday streaming
- Portfolio P&L tracking
- Backtesting harness
- Web UI / dashboard (v2 candidate: Streamlit)
- Options / derivatives analytics
- Non-NSE markets

## 10. Open Risks

- TradingView ToS prohibits automation of logged-in sessions; usage is at user's discretion. The API fallback is the legally clean path.
- Free TradingView accounts limit indicators per chart — scraper adds-then-removes one indicator at a time.
- Free-tier rate limits on Gemini (~15 req/min) and Groq are absorbed by the fallback chain.
- News RSS quality varies; off-topic filter is best-effort.
