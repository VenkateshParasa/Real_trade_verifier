"""Render a TradeVerification list as a standalone dark-themed HTML report."""

from __future__ import annotations

import html
import json
import logging
from collections import defaultdict
from pathlib import Path
from statistics import mean

from src.verification.types import IndicatorJudgment, TradeVerification

log = logging.getLogger(__name__)

_CHART_JS_CDN = "https://cdn.jsdelivr.net/npm/chart.js@4.4.0"

_VERDICT_CLASS = {
    "correct": "pill-green",
    "supports": "pill-green",
    "partial": "pill-amber",
    "mixed": "pill-amber",
    "incorrect": "pill-red",
    "contradicts": "pill-red",
    "unverifiable": "pill-grey",
    "indistinct": "pill-grey",
    "no_data": "pill-grey",
}

_MATCH_GLYPH = {"match": ("checkmark", "match-yes"), "off": ("x", "match-no"), "no_data": ("dash", "match-na")}


def render(
    verifications: list[TradeVerification],
    output_path: Path,
    *,
    input_html_path: Path | None = None,
    generated_at: str | None = None,
) -> Path:
    """Writes the report HTML and returns the output path."""
    html_text = _build_document(verifications, input_html_path=input_html_path, generated_at=generated_at)
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(html_text, encoding="utf-8")
    log.info("report written to %s (%d trades)", output_path, len(verifications))
    return output_path


# ---------------------------------------------------------------------------
# Document assembly
# ---------------------------------------------------------------------------


def _build_document(
    verifications: list[TradeVerification],
    *,
    input_html_path: Path | None,
    generated_at: str | None,
) -> str:
    summary = _compute_summary(verifications)
    strategies = sorted({v.trade.strategy for v in verifications})
    chart_data = _build_chart_data(verifications)
    mismatches = [v for v in verifications if v.overall in ("partial", "incorrect")]

    subtitle_parts: list[str] = []
    if input_html_path is not None:
        subtitle_parts.append(f"Source: {html.escape(str(input_html_path))}")
    if generated_at:
        subtitle_parts.append(f"Generated: {html.escape(generated_at)}")
    subtitle = " &nbsp;&middot;&nbsp; ".join(subtitle_parts)

    return (
        "<!doctype html>\n"
        "<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        "<title>Trade Verification Report</title>"
        f"<style>{_CSS}</style>"
        "</head><body>"
        f"<header class=\"page-header\">"
        f"<h1>Trade Verification Report</h1>"
        f"<div class=\"subtitle\">{subtitle}</div>"
        f"</header>"
        f"{_render_summary_cards(summary)}"
        f"{_render_dashboard()}"
        f"{_render_filter_bar(strategies)}"
        f"{_render_trades_table(verifications)}"
        f"{_render_mismatches(mismatches)}"
        f"<script src=\"{_CHART_JS_CDN}\"></script>"
        f"<script>const CHART_DATA = {json.dumps(chart_data)};\n{_JS}</script>"
        "</body></html>"
    )


# ---------------------------------------------------------------------------
# Summary metrics
# ---------------------------------------------------------------------------


def _compute_summary(verifications: list[TradeVerification]) -> dict:
    total = len(verifications)
    correct = sum(1 for v in verifications if v.overall == "correct")
    mismatches = sum(1 for v in verifications if v.overall in ("partial", "incorrect"))
    pct = (correct / total * 100.0) if total else 0.0
    if pct > 75:
        tone = "good"
    elif pct >= 50:
        tone = "warn"
    else:
        tone = "bad"
    return {"total": total, "correct": correct, "pct": pct, "tone": tone, "mismatches": mismatches}


def _render_summary_cards(summary: dict) -> str:
    pct_class = {"good": "stat-good", "warn": "stat-warn", "bad": "stat-bad"}[summary["tone"]]
    return (
        "<section class=\"stat-row\">"
        f"<div class=\"stat-card\"><div class=\"stat-label\">Trades verified</div>"
        f"<div class=\"stat-value\">{summary['total']}</div></div>"
        f"<div class=\"stat-card\"><div class=\"stat-label\">Overall correctness</div>"
        f"<div class=\"stat-value {pct_class}\">{summary['pct']:.1f}%</div></div>"
        f"<div class=\"stat-card\"><div class=\"stat-label\">Mismatches</div>"
        f"<a class=\"stat-value stat-bad\" href=\"#mismatches\">{summary['mismatches']}</a></div>"
        "</section>"
    )


# ---------------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------------


def _render_dashboard() -> str:
    return (
        "<section class=\"dashboard\">"
        "<div class=\"chart-card\"><h3>Signal correctness by strategy</h3>"
        "<canvas id=\"chart-strategy\"></canvas></div>"
        "<div class=\"chart-card\"><h3>Overall verdict distribution</h3>"
        "<canvas id=\"chart-verdict\"></canvas></div>"
        "<div class=\"chart-card\"><h3>P&amp;L by correctness</h3>"
        "<canvas id=\"chart-pnl\"></canvas></div>"
        "</section>"
    )


def _build_chart_data(verifications: list[TradeVerification]) -> dict:
    by_strategy: dict[str, dict[str, int]] = defaultdict(lambda: {"supports": 0, "contradicts": 0, "other": 0})
    for v in verifications:
        bucket = by_strategy[v.trade.strategy]
        if v.signal_verdict == "supports":
            bucket["supports"] += 1
        elif v.signal_verdict == "contradicts":
            bucket["contradicts"] += 1
        else:
            bucket["other"] += 1

    strategies = sorted(by_strategy)
    strategy_chart = {
        "labels": strategies,
        "supports": [by_strategy[s]["supports"] for s in strategies],
        "contradicts": [by_strategy[s]["contradicts"] for s in strategies],
        "other": [by_strategy[s]["other"] for s in strategies],
    }

    verdict_counts = {k: 0 for k in ("correct", "partial", "incorrect", "unverifiable")}
    for v in verifications:
        verdict_counts[v.overall] = verdict_counts.get(v.overall, 0) + 1
    verdict_chart = {
        "labels": list(verdict_counts),
        "data": [verdict_counts[k] for k in verdict_counts],
    }

    pnl_buckets: dict[str, list[float]] = defaultdict(list)
    for v in verifications:
        pnl_buckets[v.overall].append(v.trade.pnl_pct)
    pnl_chart = {
        "labels": list(pnl_buckets),
        "sum": [round(sum(pnl_buckets[k]), 2) for k in pnl_buckets],
        "mean": [round(mean(pnl_buckets[k]), 2) if pnl_buckets[k] else 0.0 for k in pnl_buckets],
    }

    return {"strategy": strategy_chart, "verdict": verdict_chart, "pnl": pnl_chart}


# ---------------------------------------------------------------------------
# Filter bar
# ---------------------------------------------------------------------------


def _render_filter_bar(strategies: list[str]) -> str:
    strategy_options = "".join(f"<option value=\"{html.escape(s)}\">{html.escape(s)}</option>" for s in strategies)
    return (
        "<section class=\"filter-bar\">"
        "<label>Strategy "
        f"<select id=\"filter-strategy\"><option value=\"\">All</option>{strategy_options}</select>"
        "</label>"
        "<label>Signal "
        "<select id=\"filter-signal\"><option value=\"\">All</option>"
        "<option value=\"BUY\">BUY</option><option value=\"SELL\">SELL</option></select>"
        "</label>"
        "<label>Overall "
        "<select id=\"filter-overall\"><option value=\"\">All</option>"
        "<option value=\"correct\">correct</option>"
        "<option value=\"partial\">partial</option>"
        "<option value=\"incorrect\">incorrect</option>"
        "<option value=\"unverifiable\">unverifiable</option></select>"
        "</label>"
        "</section>"
    )


# ---------------------------------------------------------------------------
# Trades table
# ---------------------------------------------------------------------------


_COLUMNS = [
    "STRATEGY", "SYMBOL", "SIGNAL", "SIG DATE", "ENTRY DATE", "ENTRY ₹",
    "EXIT DATE", "EXIT ₹", "REASON", "P&L %", "DAYS", "RESULT",
    "SIGNAL VERDICT", "ENTRY MATCH", "EXIT MATCH", "OVERALL",
]


def _render_trades_table(verifications: list[TradeVerification]) -> str:
    header_cells = "".join(f"<th>{html.escape(c)}</th>" for c in _COLUMNS)
    rows = "".join(_render_trade_row(v) for v in verifications)
    return (
        "<section class=\"table-wrap\">"
        f"<table class=\"trades\"><thead><tr>{header_cells}</tr></thead>"
        f"<tbody>{rows}</tbody></table>"
        "</section>"
    )


def _render_trade_row(v: TradeVerification) -> str:
    t = v.trade
    signal_class = "pill-buy" if t.signal == "BUY" else "pill-sell"
    reason_class = _reason_pill_class(t.reason)
    pnl_class = "pnl-pos" if t.pnl_pct >= 0 else "pnl-neg"
    result_class = "pill-green" if t.result.lower().startswith("profit") else "pill-red"
    pnl_sign = "+" if t.pnl_pct >= 0 else ""

    return (
        f"<tr class=\"trade-row\" data-strategy=\"{html.escape(t.strategy)}\" "
        f"data-signal=\"{html.escape(t.signal)}\" data-overall=\"{html.escape(v.overall)}\">"
        f"<td>{html.escape(t.strategy)}</td>"
        f"<td class=\"mono\">{html.escape(t.symbol)}</td>"
        f"<td><span class=\"pill {signal_class}\">{html.escape(t.signal)}</span></td>"
        f"<td class=\"mono\">{t.sig_date.isoformat()}</td>"
        f"<td class=\"mono\">{t.entry_date.isoformat()}</td>"
        f"<td class=\"mono\">&#8377;{t.entry_price:,.2f}</td>"
        f"<td class=\"mono\">{t.exit_date.isoformat()}</td>"
        f"<td class=\"mono\">&#8377;{t.exit_price:,.2f}</td>"
        f"<td><span class=\"pill {reason_class}\">{html.escape(t.reason) if t.reason else '-'}</span></td>"
        f"<td class=\"mono {pnl_class}\">{pnl_sign}{t.pnl_pct:.2f}%</td>"
        f"<td class=\"mono\">{t.days}</td>"
        f"<td><span class=\"pill {result_class}\">{html.escape(t.result)}</span></td>"
        f"<td>{_verdict_pill(v.signal_verdict)}</td>"
        f"<td>{_match_cell(v.entry_match)}</td>"
        f"<td>{_match_cell(v.exit_match)}</td>"
        f"<td>{_verdict_pill(v.overall)}</td>"
        f"</tr>"
    )


def _reason_pill_class(reason: str) -> str:
    text = (reason or "").lower()
    if "tp" in text:
        return "pill-green"
    if "sl" in text:
        return "pill-red"
    return "pill-grey"


def _verdict_pill(verdict: str) -> str:
    cls = _VERDICT_CLASS.get(verdict, "pill-grey")
    return f"<span class=\"pill {cls}\">{html.escape(verdict)}</span>"


def _match_cell(verdict: str) -> str:
    glyph_map = {"match": ("&#10003;", "match-yes"), "off": ("&#10007;", "match-no"), "no_data": ("&mdash;", "match-na")}
    glyph, cls = glyph_map.get(verdict, ("&mdash;", "match-na"))
    return f"<span class=\"match {cls}\">{glyph}</span>"


# ---------------------------------------------------------------------------
# Mismatches section
# ---------------------------------------------------------------------------


def _render_mismatches(mismatches: list[TradeVerification]) -> str:
    if not mismatches:
        return (
            "<section id=\"mismatches\" class=\"mismatches\">"
            "<h2>Mismatches</h2><p class=\"muted\">No partial or incorrect trades.</p>"
            "</section>"
        )
    cards = "".join(_render_mismatch_card(v) for v in mismatches)
    return (
        "<section id=\"mismatches\" class=\"mismatches\">"
        f"<details open><summary><h2 class=\"inline\">Mismatches ({len(mismatches)})</h2></summary>"
        f"<div class=\"mismatch-list\">{cards}</div>"
        "</details></section>"
    )


def _render_mismatch_card(v: TradeVerification) -> str:
    t = v.trade
    signal_class = "pill-buy" if t.signal == "BUY" else "pill-sell"
    header = (
        f"<div class=\"mismatch-header\">"
        f"<span class=\"mh-strategy\">{html.escape(t.strategy)}</span>"
        f" &middot; <span class=\"mh-symbol mono\">{html.escape(t.symbol)}</span>"
        f" &middot; <span class=\"pill {signal_class}\">{html.escape(t.signal)}</span>"
        f" @ <span class=\"mono\">{t.sig_date.isoformat()}</span>"
        f" &mdash; Overall: {_verdict_pill(v.overall)}"
        f"</div>"
    )

    if v.screenshot_path is not None:
        abs_path = Path(v.screenshot_path).resolve()
        screenshot = f"<img src=\"{html.escape(abs_path.as_uri())}\" alt=\"chart screenshot\">"
    else:
        screenshot = "<div class=\"no-shot\">No screenshot</div>"

    judgments_html = _render_judgments(v.indicator_judgments)
    price_details = _render_price_details(v)
    errors_html = _render_errors(v.errors)

    return (
        f"<article class=\"mismatch-card\">{header}"
        "<div class=\"mismatch-body\">"
        f"<div class=\"mismatch-shot\">{screenshot}</div>"
        f"<div class=\"mismatch-info\">{price_details}{judgments_html}{errors_html}</div>"
        "</div></article>"
    )


def _render_judgments(judgments: list[IndicatorJudgment]) -> str:
    if not judgments:
        return "<div class=\"muted\">No indicator judgments.</div>"
    items = []
    for j in judgments:
        cls = _VERDICT_CLASS.get(j.judgment, "pill-grey")
        value_str = f" ({j.value:.4f})" if isinstance(j.value, (int, float)) else ""
        items.append(
            f"<li><span class=\"pill {cls}\">{html.escape(j.judgment)}</span> "
            f"<strong>{html.escape(j.name)}</strong>{html.escape(value_str)}: "
            f"{html.escape(j.reasoning)}</li>"
        )
    return "<h4>Indicator judgments</h4><ul class=\"judgments\">" + "".join(items) + "</ul>"


def _render_price_details(v: TradeVerification) -> str:
    t = v.trade
    entry_actual = f"&#8377;{v.entry_actual:,.2f}" if v.entry_actual is not None else "n/a"
    exit_actual = f"&#8377;{v.exit_actual:,.2f}" if v.exit_actual is not None else "n/a"
    return (
        "<h4>Price match</h4>"
        "<ul class=\"prices\">"
        f"<li>Entry: <span class=\"mono\">&#8377;{t.entry_price:,.2f}</span> claimed vs "
        f"<span class=\"mono\">{entry_actual}</span> actual &mdash; {_verdict_pill(v.entry_match)}</li>"
        f"<li>Exit: <span class=\"mono\">&#8377;{t.exit_price:,.2f}</span> claimed vs "
        f"<span class=\"mono\">{exit_actual}</span> actual &mdash; {_verdict_pill(v.exit_match)}</li>"
        "</ul>"
    )


def _render_errors(errors: list[str]) -> str:
    if not errors:
        return ""
    items = "".join(f"<li>{html.escape(e)}</li>" for e in errors)
    return f"<h4>Errors</h4><ul class=\"errors\">{items}</ul>"


# ---------------------------------------------------------------------------
# Style + script
# ---------------------------------------------------------------------------


_CSS = """
:root {
  --bg: #0d1117;
  --panel: #161b22;
  --border: #30363d;
  --text: #c9d1d9;
  --muted: #8b949e;
  --green: #238636;
  --green-text: #3fb950;
  --red: #da3633;
  --red-text: #f85149;
  --amber: #d29922;
  --blue: #1f6feb;
  --grey: #6e7681;
}
* { box-sizing: border-box; }
html, body { background: var(--bg); color: var(--text); margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
  font-size: 13px;
  line-height: 1.45;
}
.mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.muted { color: var(--muted); }
a { color: var(--blue); text-decoration: none; }
a:hover { text-decoration: underline; }

.page-header { padding: 24px 32px 8px; }
.page-header h1 { margin: 0 0 4px; font-size: 22px; letter-spacing: 0.3px; }
.page-header .subtitle { color: var(--muted); font-size: 12px; }

.stat-row { display: flex; gap: 16px; padding: 16px 32px; flex-wrap: wrap; }
.stat-card {
  flex: 1; min-width: 180px;
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 16px 20px;
}
.stat-label { color: var(--muted); font-size: 11px; text-transform: uppercase; letter-spacing: 0.8px; }
.stat-value { font-size: 28px; font-weight: 600; margin-top: 4px; display: block; }
.stat-good { color: var(--green-text); }
.stat-warn { color: var(--amber); }
.stat-bad  { color: var(--red-text); }
a.stat-value { text-decoration: none; }

.dashboard {
  display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: 16px; padding: 8px 32px 16px;
}
.chart-card {
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 16px; min-height: 280px;
}
.chart-card h3 { margin: 0 0 12px; font-size: 13px; color: var(--muted);
  text-transform: uppercase; letter-spacing: 0.8px; font-weight: 600; }
.chart-card canvas { width: 100% !important; height: 240px !important; }

.filter-bar { display: flex; gap: 16px; padding: 8px 32px 16px; flex-wrap: wrap; }
.filter-bar label { color: var(--muted); font-size: 11px; text-transform: uppercase;
  letter-spacing: 0.8px; display: flex; flex-direction: column; gap: 4px; }
.filter-bar select {
  background: var(--panel); color: var(--text); border: 1px solid var(--border);
  border-radius: 6px; padding: 6px 10px; font-size: 13px; min-width: 160px;
}

.table-wrap { padding: 0 32px 24px; overflow-x: auto; }
.trades {
  width: 100%; border-collapse: separate; border-spacing: 0;
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  overflow: hidden;
}
.trades thead th {
  position: sticky; top: 0; background: #1c2129; z-index: 2;
  color: var(--muted); font-size: 10.5px; text-transform: uppercase;
  letter-spacing: 0.8px; font-weight: 600;
  padding: 10px 12px; text-align: left; border-bottom: 1px solid var(--border);
  white-space: nowrap;
}
.trades tbody td {
  padding: 9px 12px; border-bottom: 1px solid #21262d;
  white-space: nowrap; vertical-align: middle;
}
.trades tbody tr:last-child td { border-bottom: none; }
.trades tbody tr:hover { background: #1c2129; }

.pill {
  display: inline-block; padding: 2px 9px; border-radius: 999px;
  font-size: 11px; font-weight: 600; letter-spacing: 0.3px;
  color: #fff; white-space: nowrap;
}
.pill-buy   { background: var(--blue); }
.pill-sell  { background: var(--amber); }
.pill-green { background: var(--green); }
.pill-red   { background: var(--red); }
.pill-amber { background: var(--amber); }
.pill-grey  { background: var(--grey); }

.pnl-pos { color: var(--green-text); font-weight: 600; }
.pnl-neg { color: var(--red-text); font-weight: 600; }

.match { font-size: 16px; font-weight: 700; }
.match-yes { color: var(--green-text); }
.match-no  { color: var(--red-text); }
.match-na  { color: var(--muted); }

.mismatches { padding: 16px 32px 48px; }
.mismatches h2 { font-size: 16px; margin: 0; }
.mismatches summary { cursor: pointer; padding: 8px 0; }
.mismatches summary h2.inline { display: inline; }
.mismatch-list { display: flex; flex-direction: column; gap: 16px; margin-top: 16px; }
.mismatch-card {
  background: var(--panel); border: 1px solid var(--border); border-radius: 8px;
  padding: 16px;
}
.mismatch-header { font-size: 14px; margin-bottom: 12px; }
.mh-strategy { font-weight: 600; }
.mismatch-body { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
.mismatch-shot img { max-width: 100%; border: 1px solid var(--border); border-radius: 6px; }
.no-shot {
  border: 1px dashed var(--border); border-radius: 6px;
  padding: 32px; text-align: center; color: var(--muted);
}
.mismatch-info h4 {
  margin: 8px 0 6px; font-size: 11px; text-transform: uppercase;
  letter-spacing: 0.8px; color: var(--muted); font-weight: 600;
}
.mismatch-info ul { margin: 0 0 12px; padding-left: 20px; }
.mismatch-info li { margin: 4px 0; }
.errors li { color: var(--red-text); }

@media (max-width: 900px) {
  .mismatch-body { grid-template-columns: 1fr; }
}
"""


_JS = """
(function() {
  const fStrategy = document.getElementById('filter-strategy');
  const fSignal = document.getElementById('filter-signal');
  const fOverall = document.getElementById('filter-overall');
  const rows = document.querySelectorAll('tr.trade-row');

  function applyFilters() {
    const s = fStrategy.value, sig = fSignal.value, ov = fOverall.value;
    rows.forEach(r => {
      const showS  = !s   || r.dataset.strategy === s;
      const showSig = !sig || r.dataset.signal === sig;
      const showOv  = !ov  || r.dataset.overall === ov;
      r.style.display = (showS && showSig && showOv) ? '' : 'none';
    });
  }
  [fStrategy, fSignal, fOverall].forEach(el => el && el.addEventListener('change', applyFilters));

  if (typeof Chart === 'undefined') return;
  Chart.defaults.color = '#c9d1d9';
  Chart.defaults.borderColor = '#30363d';
  Chart.defaults.font.family = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

  const COLORS = {
    green: '#238636', red: '#da3633', amber: '#d29922',
    blue: '#1f6feb', grey: '#6e7681'
  };

  new Chart(document.getElementById('chart-strategy'), {
    type: 'bar',
    data: {
      labels: CHART_DATA.strategy.labels,
      datasets: [
        { label: 'Supports',         data: CHART_DATA.strategy.supports,    backgroundColor: COLORS.green },
        { label: 'Contradicts',      data: CHART_DATA.strategy.contradicts, backgroundColor: COLORS.red },
        { label: 'Mixed/Indistinct', data: CHART_DATA.strategy.other,       backgroundColor: COLORS.grey }
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { x: { stacked: true }, y: { stacked: true, beginAtZero: true } },
      plugins: { legend: { position: 'bottom' } }
    }
  });

  const verdictColors = CHART_DATA.verdict.labels.map(l => ({
    correct: COLORS.green, partial: COLORS.amber,
    incorrect: COLORS.red, unverifiable: COLORS.grey
  }[l] || COLORS.grey));
  new Chart(document.getElementById('chart-verdict'), {
    type: 'doughnut',
    data: {
      labels: CHART_DATA.verdict.labels,
      datasets: [{ data: CHART_DATA.verdict.data, backgroundColor: verdictColors, borderColor: '#161b22' }]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      plugins: { legend: { position: 'bottom' } }
    }
  });

  const pnlColors = CHART_DATA.pnl.labels.map(l => ({
    correct: COLORS.green, partial: COLORS.amber,
    incorrect: COLORS.red, unverifiable: COLORS.grey
  }[l] || COLORS.grey));
  new Chart(document.getElementById('chart-pnl'), {
    type: 'bar',
    data: {
      labels: CHART_DATA.pnl.labels,
      datasets: [
        { label: 'Sum P&L %',  data: CHART_DATA.pnl.sum,  backgroundColor: pnlColors },
        { label: 'Mean P&L %', data: CHART_DATA.pnl.mean, backgroundColor: pnlColors.map(c => c + '99') }
      ]
    },
    options: {
      responsive: true, maintainAspectRatio: false,
      scales: { y: { beginAtZero: true } },
      plugins: { legend: { position: 'bottom' } }
    }
  });
})();
"""
