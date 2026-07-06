"""Strategy registry loader. Reads config/strategies.yaml."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import yaml

from src.utils.config import CONFIG_DIR

log = logging.getLogger(__name__)


@dataclass
class IndicatorSpec:
    tv_name: str
    judge_key: str
    params: dict


@dataclass
class StrategySpec:
    name: str
    description: str
    timeframe: str
    indicators: list[IndicatorSpec]


def load_strategy_registry(path: Path | None = None) -> dict[str, StrategySpec]:
    path = path or (CONFIG_DIR / "strategies.yaml")
    with open(path) as f:
        raw = yaml.safe_load(f) or {}

    registry: dict[str, StrategySpec] = {}
    for name, body in raw.items():
        indicators = [
            IndicatorSpec(
                tv_name=ind["tv_name"],
                judge_key=ind["judge_key"],
                params=dict(ind.get("params") or {}),
            )
            for ind in (body.get("indicators") or [])
        ]
        registry[name.upper()] = StrategySpec(
            name=name.upper(),
            description=body.get("description", ""),
            timeframe=str(body.get("timeframe", "1D")),
            indicators=indicators,
        )
    log.info("loaded %d strategies from %s", len(registry), path)
    return registry


def get_strategy(registry: dict[str, StrategySpec], name: str) -> StrategySpec | None:
    return registry.get(name.upper())
