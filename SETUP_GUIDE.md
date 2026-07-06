# Setup & Verification Runbook

Step-by-step commands to set up the Realtime Trade Checker after a fresh clone, then verify every layer works. Each step has an **expected output** — if you don't see it, stop and check the troubleshooting section at the bottom rather than pressing on.

> macOS / Linux uses `bash` or `zsh`. Windows uses PowerShell (`pwsh`). Where commands differ, both are shown.

---

## 0. Prerequisites

- Python 3.11 or 3.12 installed (`python3 --version`)
- TradingView account with username + password
- Free Gemini API key from https://aistudio.google.com/app/apikey
- Free Groq API key from https://console.groq.com/keys

---

## 1. One-time setup

### 1a. Create virtualenv and install dependencies

**macOS / Linux**
```bash
cd ~/Documents/Realtime_trade_checker
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
```

**Windows (PowerShell)**
```powershell
cd C:\path\to\Realtime_trade_checker
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
```

**Expected:** Last line of `pip install` is `Successfully installed ...`. `playwright install chromium` downloads ~150 MB and exits cleanly.

### 1b. Configure secrets

**macOS / Linux**
```bash
cp .env.example .env
chmod 600 .env
$EDITOR .env
```

**Windows (PowerShell)**
```powershell
Copy-Item .env.example .env
notepad .env
```

Fill in (at minimum):
- `TRADINGVIEW_USER` — your TV username/email
- `TRADINGVIEW_PASSWORD` — your TV password
- `GEMINI_API_KEY` — from Google AI Studio
- `GROQ_API_KEY` — from Groq console

### 1c. Verify .env is correctly filled (does NOT print values)

**macOS / Linux**
```bash
grep -v "^#" .env | grep "=" | sed 's/=.*/=***/'
```

**Windows (PowerShell)**
```powershell
Get-Content .env | Where-Object { $_ -notmatch '^#' -and $_ -match '=' } | ForEach-Object { ($_ -split '=')[0] + '=***' }
```

**Expected:** 5–7 lines like `TRADINGVIEW_USER=***`, `GEMINI_API_KEY=***`. If any key shows nothing after `=`, fix it before continuing.

---

## 2. Verification flow

Run each step in order. **Do not skip ahead** — each unlocks the next.

### Step 2.1 — Dependencies load cleanly

```bash
python -c "import playwright, yfinance, pandas_ta, streamlit, bs4; from google import genai; print('deps OK')"
```

**Expected:** `deps OK`. Any `ModuleNotFoundError` means re-run `pip install -r requirements.txt`.

---

### Step 2.2 — API-only smoke (no browser, no TradingView)

```bash
python -m src.main --source api --smoke
```

**Expected output (abridged):**
```
[HH:MM:SS] INFO  === SMOKE TEST: RELIANCE via source=api ===
           INFO  Source used: api
           INFO  Indicators (10):
           INFO    RSI              <Buy/Sell/Hold>  reading=XX.XX  score=...
           INFO    MACD             ...
           ... 8 more rows ...
```

**Confirms:** yfinance fetches OHLC, all 10 indicators compute correctly. No credentials touched.

---

### Step 2.3 — First TradingView login (visible browser)

**macOS / Linux**
```bash
TRADINGVIEW_HEADLESS=false python -m src.main --source tradingview --smoke
```

**Windows (PowerShell)**
```powershell
$env:TRADINGVIEW_HEADLESS="false"; python -m src.main --source tradingview --smoke
```

**Watch for, in order:**
1. Chromium window opens
2. Console: `logging in to TradingView as <your-username>`
3. Browser fills email + password
4. Console: `ticked 'Remember me' for longer session` ← critical for ~30-day cookies
5. **If 2FA / captcha appears: solve it manually in the browser within 180 seconds**
6. Console: `TradingView login succeeded`
7. Browser navigates to technicals page, scrapes ~6 indicators
8. Browser closes

**If step 4 logs `'Remember me' checkbox not found`:** cookies will expire in 1–2 days instead of ~30. Tell Claude; selectors need updating.

---

### Step 2.4 — Session cookie was saved

**macOS / Linux**
```bash
ls -la .tradingview_state.json
```

**Windows (PowerShell)**
```powershell
Get-Item .tradingview_state.json | Format-List Name, Length, LastWriteTime
```

**Expected:** File exists, ~5–20 KB, dated within the last minute. If missing, step 2.3 exited too early; retry it.

---

### Step 2.5 — Cookie reuse (no re-login)

```bash
python -m src.main --source tradingview --smoke
```

**Note:** No `TRADINGVIEW_HEADLESS=false` this time — runs headless.

**Expected:** Console skips the login flow entirely and jumps to `scraping technicals for RELIANCE`. This proves cookies are reused. For the next ~30 days, this is your normal command — no browser visible, no password reads.

---

### Step 2.6 — Interactive dashboard

```bash
streamlit run src/dashboard.py
```

**Expected:**
- Browser opens to `http://localhost:8501`
- Sidebar: ticker dropdown (RELIANCE selected), source radio, days slider, **Run analysis** button
- Click **Run analysis** → within ~10 sec:
  - Top metrics row populated (Last ₹, change %, source used, Buy/Sell/Hold counts)
  - Candlestick chart with EMA 20 / EMA 50 overlays renders
  - Indicator table with 10 color-coded rows appears

Press `Ctrl+C` in the terminal to stop the server.

---

### Step 2.7 — Trade verification (fast path, no screenshots)

Replace the path with your actual Trade_picker HTML file.

```bash
python -m src.verify \
  --input ~/Documents/Trade_picker/data/output/signals/<date>/<file>.html \
  --limit 5 \
  --no-screenshots
```

**Expected console:**
```
[HH:MM:SS] INFO  parsed N trades from <path>
           INFO  verifying 5 trades after filters
           INFO  loaded 7 strategies from config/strategies.yaml
           INFO  report → reports/verification/verification_YYYYMMDD_HHMM.html
```

**Open the report:**

**macOS**
```bash
open reports/verification/verification_*.html
```

**Linux**
```bash
xdg-open reports/verification/verification_*.html
```

**Windows (PowerShell)**
```powershell
Invoke-Item (Get-ChildItem reports\verification\verification_*.html | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName
```

**Verify in the report:**
- Stat cards at the top: Trades verified / Overall correctness % / Mismatches
- Three dashboard charts populated (per-strategy correctness bar, verdict donut, P&L bars)
- Trade table — every row has values in the new `SIGNAL VERDICT`, `ENTRY MATCH`, `EXIT MATCH`, `OVERALL` columns
- If any column shows `—` everywhere, that's the unverifiable case — check the Mismatches section for the `errors` list

---

### Step 2.8 — Full verification with screenshots (slow)

```bash
TRADINGVIEW_HEADLESS=false python -m src.verify \
  --input <same html path as above> \
  --strategies CCI_VWAP \
  --limit 10
```

**Expected:**
- Browser opens (because `HEADLESS=false`)
- For each unique symbol: chart loads → timeframe set to 1D → CCI + VWAP added → navigates to sig_date → screenshot
- Console: `captured 10 screenshots into screenshots/YYYYMMDD_HHMM/`
- Report opens — mismatches section now embeds the chart screenshots inline

Once this works once, you can drop `TRADINGVIEW_HEADLESS=false` for subsequent runs — they'll run headless using cached cookies.

---

## 3. Daily usage (after first-time setup)

| Task | Command |
|---|---|
| Today's indicator snapshot on RELIANCE | `python -m src.main --source auto --smoke` |
| Interactive exploration | `streamlit run src/dashboard.py` |
| Verify all trades from today's Trade_picker run | `python -m src.verify --input <today's html>` |
| Verify only CCI_VWAP trades | `python -m src.verify --input <html> --strategies CCI_VWAP` |
| Quick iteration on the first 20 | `python -m src.verify --input <html> --limit 20 --no-screenshots` |

---

## 4. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `ModuleNotFoundError: <name>` | venv not activated, or deps not installed | `source .venv/bin/activate` (or PowerShell equivalent), then `pip install -r requirements.txt` |
| `playwright._impl._api_types.Error: Executable doesn't exist` | Chromium not installed | `playwright install chromium` |
| Login hangs forever | 2FA / captcha not solved | Run with `TRADINGVIEW_HEADLESS=false` and solve in the visible browser |
| `TRADINGVIEW_USER / TRADINGVIEW_PASSWORD not set` | Cookie expired AND password blank in .env | Re-add password to .env, re-run; the new cookie gets cached so you only do this once a month |
| `quota exceeded` on Gemini | Free-tier limit (15 req/min) | Wait 60s; fallback to Groq kicks in automatically when AI phases are wired |
| `yfinance returned empty OHLC` | Wrong ticker, market holiday, network | Try a different ticker; check yfinance directly with `python -c "import yfinance as yf; print(yf.download('RELIANCE.NS', period='5d'))"` |
| Verification report shows all `—` columns | Strategy name in HTML not in `config/strategies.yaml` | Open the YAML, add an entry for the new strategy with its indicators + timeframe |
| Verification price match always shows ✗ | Price tolerance too tight, OR HTML uses different currency format | Open `src/verification/verifier.py:24`, change `PRICE_TOLERANCE_PCT` |
| Streamlit dashboard never loads | Port 8501 in use | `streamlit run src/dashboard.py --server.port 8502` |
| TradingView screenshots are blank | Chart didn't finish rendering before screenshot | Edit `src/verification/chart_scraper.py`, increase the wait after `_goto_date` (currently ~2 sec) |

---

## 5. What to share when reporting a problem

When something breaks, paste:

1. **Which step** (e.g., "Step 2.3 fails")
2. **Full console output** of that step
3. **Latest log file**: `cat logs/$(ls -t logs/ | head -1)` (macOS/Linux) or `Get-Content (Get-ChildItem logs\* | Sort-Object LastWriteTime -Descending | Select-Object -First 1).FullName` (Windows)

That's enough to diagnose without back-and-forth.
