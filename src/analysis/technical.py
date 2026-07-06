"""Aggregate per-indicator readings into a single technical verdict."""

from __future__ import annotations

import logging

from src.analysis.types import TechnicalVerdict, score_to_label
from src.data.types import IndicatorReading, StockIndicators
from src.utils.config import Settings

log = logging.getLogger(__name__)

# Signals that carry no directional weight and must be excluded from the mean.
_SKIP_SIGNALS = {"N/A", "No Trade"}


def _usable_readings(readings: list[IndicatorReading]) -> list[IndicatorReading]:
    """Drop readings whose signal carries no directional weight."""
    return [r for r in readings if r.signal not in _SKIP_SIGNALS]


def summarize_drivers(readings: list[IndicatorReading], top_n: int = 3) -> list[str]:
    """Return the reasoning strings of the `top_n` strongest (by |score|) readings."""
    ranked = sorted(readings, key=lambda r: abs(r.score), reverse=True)
    return [r.reasoning for r in ranked[:top_n]]


def aggregate(indicators: StockIndicators, settings: Settings) -> TechnicalVerdict:
    """Combine indicator readings into a weighted technical verdict in [-1, +1].

    Readings signalling "N/A" or "No Trade" are skipped. The remaining scores
    (on the -2..+2 scale) are averaged using per-indicator weights from config
    (`technical_weights`), falling back to equal weights when none are set.
    """
    usable = _usable_readings(indicators.readings)
    thresholds = settings.get("verdict_thresholds")

    if not usable:
        return TechnicalVerdict(
            score=0.0,
            label="Hold",
            drivers=["No usable technical signals"],
            raw_score=0.0,
        )

    weights_cfg: dict[str, float] = settings.get("technical_weights", default={}) or {}
    weighted_sum = 0.0
    total_weight = 0.0
    for r in usable:
        w = float(weights_cfg.get(r.name, 1.0))
        weighted_sum += w * r.score
        total_weight += w

    raw_score = weighted_sum / total_weight if total_weight else 0.0
    score = max(-1.0, min(1.0, raw_score / 2.0))
    label = score_to_label(score, thresholds)
    drivers = summarize_drivers(usable, top_n=3)

    log.debug(
        "technical aggregate for %s: raw=%.3f score=%.3f label=%s (%d/%d readings used)",
        indicators.ticker,
        raw_score,
        score,
        label,
        len(usable),
        len(indicators.readings),
    )
    return TechnicalVerdict(score=score, label=label, drivers=drivers, raw_score=raw_score)
