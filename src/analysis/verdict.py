"""Phase 5 — Final Verdict: weighted combination of the per-dimension verdicts.

Each present dimension contributes its normalized `.score` in [-1, +1]. Missing or
errored dimensions are dropped and the remaining weights are re-normalized to sum to
1.0, so the final weighted score also lands in [-1, +1].
"""

from __future__ import annotations

import logging

from src.analysis.types import (
    FinalVerdict,
    FundamentalVerdict,
    NewsVerdict,
    TechnicalVerdict,
    score_to_label,
)
from src.utils.config import Settings

logger = logging.getLogger(__name__)

_DEFAULT_WEIGHTS: dict[str, float] = {"technical": 0.4, "fundamental": 0.4, "news": 0.2}


def combine(
    technical: TechnicalVerdict | None,
    fundamental: FundamentalVerdict | None,
    news: NewsVerdict | None,
    settings: Settings,
) -> FinalVerdict:
    """Combine the three dimension verdicts into a single weighted FinalVerdict.

    Dimensions that are None or carry an ``error`` are excluded and the surviving
    weights are re-normalized to sum to 1.0. Returns a Hold verdict with
    ``["No data available"]`` when nothing usable is present.
    """
    weights_cfg = settings.get("verdict_weights") or {}
    thresholds = settings.get("verdict_thresholds") or {}

    def _weight(name: str) -> float:
        return float(weights_cfg.get(name, _DEFAULT_WEIGHTS[name]))

    # Collect the usable dimensions in weight-priority order (highest first for ties).
    present: list[tuple[str, str, float, object]] = []  # (name, tag, weight, verdict)
    if technical is not None:
        present.append(("technical", "Technical", _weight("technical"), technical))
    if fundamental is not None and fundamental.error is None:
        present.append(("fundamental", "Fundamental", _weight("fundamental"), fundamental))
    if news is not None and news.error is None:
        present.append(("news", "News", _weight("news"), news))

    if not present:
        logger.debug("combine: no usable dimensions; returning neutral Hold verdict")
        return FinalVerdict(
            score=0.0,
            label="Hold",
            drivers=["No data available"],
            weights_used={},
        )

    total = sum(w for _, _, w, _ in present)
    if total <= 0:
        # Degenerate config: fall back to equal weights across present dimensions.
        norm = {name: 1.0 / len(present) for name, _, _, _ in present}
    else:
        norm = {name: w / total for name, _, w, _ in present}

    score = sum(norm[name] * float(v.score) for name, _, _, v in present)  # type: ignore[attr-defined]
    score = max(-1.0, min(1.0, score))
    label = score_to_label(score, thresholds)

    # Drivers: top 3 overall, favoring the highest re-normalized weight dimensions.
    # Round-robin across dimensions (weight order) so each contributor is represented
    # while higher-weighted dimensions still get first pick.
    ordered = sorted(present, key=lambda p: norm[p[0]], reverse=True)
    queues = [(tag, list(getattr(v, "drivers", []) or [])) for _, tag, _, v in ordered]
    drivers: list[str] = []
    while len(drivers) < 3 and any(q for _, q in queues):
        for tag, q in queues:
            if q:
                drivers.append(f"[{tag}] {q.pop(0)}")
                if len(drivers) >= 3:
                    break

    logger.debug("combine: score=%.4f label=%s weights=%s", score, label, norm)
    return FinalVerdict(score=score, label=label, drivers=drivers, weights_used=norm)
