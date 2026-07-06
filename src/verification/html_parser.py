"""Parse a Trade_picker dashboard HTML and extract every trade row.

Trade_picker reports embed the trades as JSON in a <script> (`const D = {..., "all_trades":[...]}`)
and render the table client-side, so the static HTML has no data rows. We prefer
that embedded JSON and fall back to scraping a static <table> for older formats.
"""

from __future__ import annotations

import json
import logging
import math
import re
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup

from src.verification.types import Trade

log = logging.getLogger(__name__)


def parse_html(path: Path) -> list[Trade]:
    with open(path, encoding="utf-8") as f:
        raw = f.read()
    soup = BeautifulSoup(raw, "html.parser")

    json_trades = _parse_embedded_json(soup)
    if json_trades is not None:
        log.info("parsed %d trades from embedded JSON in %s", len(json_trades), path)
        return json_trades

    table = _find_trades_table(soup)
    if table is None:
        raise ValueError(f"could not locate trades table or embedded JSON in {path}")

    headers = _extract_headers(table)
    col_index = _build_column_index(headers)
    _require_columns(col_index, headers)

    trades: list[Trade] = []
    for row in table.find_all("tr"):
        cells = row.find_all(["td"])
        if not cells:
            continue
        try:
            trade = _row_to_trade(cells, col_index)
        except Exception as exc:
            log.warning("skipping malformed row: %s", exc)
            continue
        trades.append(trade)

    log.info("parsed %d trades from %s", len(trades), path)
    return trades


# --- Embedded-JSON path (current Trade_picker format) ----------------------- #

def _parse_embedded_json(soup: BeautifulSoup) -> list[Trade] | None:
    """Extract trades from an embedded `... = { "all_trades": [...] }` script.

    Returns a list of Trades if such a payload is found (possibly empty), else
    None so the caller can fall back to static-table scraping.

    Handles both report formats:
      - backtest reports  → `all_trades`  (exit_reason, pnl_pct, hold_days)
      - paper EOD reports → `all_closed`  (reason, pnl, hold_mins)
    """
    decoder = json.JSONDecoder()
    for script in soup.find_all("script"):
        txt = script.string or script.get_text() or ""
        if not any(f'"{key}"' in txt for key in _TRADE_LIST_KEYS):
            continue
        # A script may hold several `const X = {...}` assignments; decode each
        # and use the first object that carries a recognized trade list.
        for match in re.finditer(r"(?:const|let|var)\s+\w+\s*=\s*\{", txt):
            start = txt.index("{", match.start())
            try:
                data, _ = decoder.raw_decode(txt[start:])
            except (json.JSONDecodeError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            rows = next((data[k] for k in _TRADE_LIST_KEYS if isinstance(data.get(k), list)), None)
            if rows is None:
                continue
            return [t for t in (_json_to_trade(o) for o in rows) if t is not None]
    return None


# Trade-list keys to look for, in priority order (completed trades first).
_TRADE_LIST_KEYS = ("all_trades", "all_closed")


def _num(value, default: float = 0.0) -> float:
    """Coerce a JSON value to float, mapping None/NaN/garbage to a default.

    Trade_picker sometimes emits `NaN` (which Python's json accepts) for
    fields like hold_mins — plain int()/float() on those would raise.
    """
    try:
        f = float(value)
    except (TypeError, ValueError):
        return default
    return default if math.isnan(f) or math.isinf(f) else f


def _json_to_trade(obj: dict) -> Trade | None:
    try:
        # Backtest uses pnl_pct; paper EOD uses pnl (already a percent).
        pnl_pct = obj.get("pnl_pct")
        if pnl_pct is None:
            pnl_pct = obj.get("pnl")
        pnl_pct = _num(pnl_pct)
        result = "WIN" if pnl_pct > 0 else "LOSS" if pnl_pct < 0 else "BREAKEVEN"

        # Backtest uses hold_days; paper EOD uses hold_mins.
        if obj.get("hold_days") is not None:
            days = int(_num(obj.get("hold_days")))
        else:
            days = int(_num(obj.get("hold_mins")) / (60 * 24))

        return Trade(
            strategy=str(obj.get("strategy", "")).strip(),
            symbol=str(obj.get("symbol", "")).strip().upper(),
            signal=str(obj.get("signal", "")).strip().upper(),
            sig_date=_parse_date(str(obj.get("signal_date", ""))),
            entry_date=_parse_date(str(obj.get("entry_date", ""))),
            entry_price=_num(obj.get("entry_price")),
            exit_date=_parse_date(str(obj.get("exit_date", ""))),
            exit_price=_num(obj.get("exit_price")),
            reason=str(obj.get("exit_reason") or obj.get("reason") or ""),
            pnl_pct=pnl_pct,
            days=days,
            result=result,
        )
    except Exception as exc:  # noqa: BLE001 — skip malformed entries, don't abort
        log.warning("skipping malformed trade json (%s): %s", exc, obj)
        return None


# --- Static-table path (legacy / fallback) ---------------------------------- #

def _find_trades_table(soup: BeautifulSoup):
    candidates = soup.find_all("table")
    for table in candidates:
        text = (table.get_text(" ", strip=True) or "").upper()
        if "STRATEGY" in text and "SYMBOL" in text and ("ENTRY" in text or "ENTRY DATE" in text):
            return table
    return candidates[0] if candidates else None


def _extract_headers(table) -> list[str]:
    head = table.find("thead")
    header_row = (head.find("tr") if head else None) or table.find("tr")
    if header_row is None:
        return []
    return [_clean(c.get_text()) for c in header_row.find_all(["th", "td"])]


def _build_column_index(headers: list[str]) -> dict[str, int]:
    return {_normalize(h): i for i, h in enumerate(headers)}


_REQUIRED = ["STRATEGY", "SYMBOL", "SIGNAL", "SIG_DATE", "ENTRY_DATE", "ENTRY", "EXIT_DATE", "EXIT", "RESULT"]


def _require_columns(col_index: dict[str, int], headers: list[str]) -> None:
    missing = [r for r in _REQUIRED if r not in col_index]
    if missing:
        raise ValueError(f"missing expected columns: {missing} (headers were: {headers})")


def _row_to_trade(cells, col_index: dict[str, int]) -> Trade:
    def cell(key: str) -> str:
        idx = col_index[key]
        return _clean(cells[idx].get_text())

    pnl = _parse_percent(cell("P&L_%")) if "P&L_%" in col_index else 0.0
    days = _parse_days(cell("DAYS")) if "DAYS" in col_index else 0

    return Trade(
        strategy=cell("STRATEGY"),
        symbol=cell("SYMBOL"),
        signal=cell("SIGNAL").upper(),
        sig_date=_parse_date(cell("SIG_DATE")),
        entry_date=_parse_date(cell("ENTRY_DATE")),
        entry_price=_parse_price(cell("ENTRY")),
        exit_date=_parse_date(cell("EXIT_DATE")),
        exit_price=_parse_price(cell("EXIT")),
        reason=cell("REASON") if "REASON" in col_index else "",
        pnl_pct=pnl,
        days=days,
        result=cell("RESULT"),
    )


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _normalize(header: str) -> str:
    text = re.sub(r"\s+", "_", header.strip().upper())
    text = text.replace("DATE", "DATE").replace("₹", "").replace("%", "")
    text = re.sub(r"_+", "_", text).strip("_")
    aliases = {
        "ENTRY_": "ENTRY",
        "EXIT_": "EXIT",
        "SIGDATE": "SIG_DATE",
        "ENTRYDATE": "ENTRY_DATE",
        "EXITDATE": "EXIT_DATE",
        "ENTRY": "ENTRY",
        "EXIT": "EXIT",
        "PL_": "P&L_",
        "P_L_": "P&L_",
    }
    return aliases.get(text, text)


_DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%m/%d/%Y")


def _parse_date(s: str) -> date:
    s = s.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unparseable date: {s!r}")


def _parse_price(s: str) -> float:
    cleaned = s.replace("₹", "").replace(",", "").strip()
    return float(cleaned)


def _parse_percent(s: str) -> float:
    cleaned = s.replace("%", "").replace("+", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return 0.0


def _parse_days(s: str) -> int:
    cleaned = re.sub(r"[^0-9]", "", s)
    return int(cleaned) if cleaned else 0
