"""Typed settings stored in the main database."""

from __future__ import annotations

from typing import Any

from .database import Database
from .utils import dumps, loads, now

DEFAULTS: dict[str, Any] = {
    "offline_mode": False, "allow_paid_models": False, "daily_call_limit": 100, "daily_cost_limit": 0.5, "max_retries": 2, "max_fallbacks": 5,
    "language": "fr", "assistant_name": "", "assistant_name_reason": "", "first_run_done": False, "dream_mode": False, "voice_enabled": False, "voice_rate": 0.0,
    "animations": True, "cloud_url": "", "max_parallel_missions": 2, "api_enabled": False, "auto_backup": True, "ram_limit_percent": 90,
}
LIMITS = {"daily_call_limit": (0, 10000), "daily_cost_limit": (0, 1000), "max_retries": (0, 6), "max_fallbacks": (0, 20), "max_parallel_missions": (1, 4), "voice_rate": (-1, 1), "ram_limit_percent": (50, 99)}


class Settings:
    def __init__(self, db: Database) -> None:
        self.db = db

    def get(self, key: str) -> Any:
        if key not in DEFAULTS:
            raise KeyError(key)
        row = self.db.one("SELECT value FROM setting WHERE key=:k", k=key)
        return loads(row["value"], DEFAULTS[key]) if row else DEFAULTS[key]

    def set(self, key: str, value: Any) -> None:
        if key not in DEFAULTS:
            raise KeyError(key)
        d = DEFAULTS[key]
        if isinstance(d, bool):
            if not isinstance(value, bool):
                raise ValueError(f"{key} : booléen attendu")
        elif isinstance(d, (int, float)):
            value = type(d)(value)
            lo, hi = LIMITS.get(key, (float("-inf"), float("inf")))
            if not lo <= value <= hi:
                raise ValueError(f"{key} doit être compris entre {lo} et {hi}")
        else:
            value = str(value)
        self.set_json(key, value)

    def get_json(self, key: str) -> Any:
        row = self.db.one("SELECT value FROM setting WHERE key=:k", k=key)
        return loads(row["value"]) if row else None

    def set_json(self, key: str, value: Any) -> None:
        self.db.insert("setting", {"key": key, "value": dumps(value), "updated_at": now()}, replace=True)

    def all(self) -> dict[str, Any]:
        return {k: self.get(k) for k in DEFAULTS}
