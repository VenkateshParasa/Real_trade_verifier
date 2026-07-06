# TradingView Playwright recordings

Drop your recorded Playwright scripts here. These are **reference recordings** — we
read the real, current TradingView selectors out of them and fold those into the
production scraper. The app itself does not import these files at runtime.

## Where the selectors end up

| Recorded action | Production function |
|---|---|
| Open Indicators dialog → search → click first result | `_add_one_indicator` / `_open_indicators_dialog` in `src/verification/chart_scraper.py` |
| Change the chart interval | `_set_timeframe` in `src/verification/chart_scraper.py` |
| Jump the chart to a date | `_goto_date` in `src/verification/chart_scraper.py` |

## How to record (Playwright codegen)

Record against a logged-in session so the selectors match what you actually see:

```bash
# from the project root, with the venv active
playwright codegen --target python -o recordings/tradingview.py \
  "https://www.tradingview.com/chart/?symbol=NSE:RELIANCE"
```

Do the steps in this order while recording, then close the browser:

1. Set the timeframe (e.g. to 1D)
2. Open the Indicators dialog, search an indicator name, click the **first** result
3. Open Go-to-date, type a date, confirm

## Naming

Use a descriptive name so recordings stay reusable, e.g.:

- `add_indicator.py`
- `set_timeframe.py`
- `goto_date.py`
- or one combined `tradingview_flow.py`

Python or JavaScript codegen output both work — only the selectors and action
order are needed.
