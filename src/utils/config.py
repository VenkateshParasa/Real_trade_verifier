"""Config loader: reads config/settings.yaml + .env, resolves the watchlist."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv

from src.utils.nifty50 import NIFTY_50

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


@dataclass
class Settings:
    raw: dict[str, Any]
    env: dict[str, str]

    def get(self, *keys: str, default: Any = None) -> Any:
        node: Any = self.raw
        for k in keys:
            if not isinstance(node, dict) or k not in node:
                return default
            node = node[k]
        return node


def load_settings(settings_path: Path | None = None) -> Settings:
    load_dotenv(PROJECT_ROOT / ".env")
    path = settings_path or (CONFIG_DIR / "settings.yaml")
    with open(path) as f:
        raw = yaml.safe_load(f) or {}
    return Settings(raw=raw, env=dict(os.environ))


def load_watchlist(watchlist_path: Path | None = None) -> list[str]:
    path = watchlist_path or (CONFIG_DIR / "watchlist.yaml")
    if not path.exists():
        return list(NIFTY_50)
    with open(path) as f:
        data = yaml.safe_load(f) or {}
    stocks = data.get("stocks") or []
    return [s.strip().upper() for s in stocks if s] or list(NIFTY_50)
