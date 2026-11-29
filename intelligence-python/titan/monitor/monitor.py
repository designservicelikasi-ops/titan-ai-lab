"""Resource sampling, on demand. History is thinned so the database stays small."""

from __future__ import annotations

import time
from typing import Any

import psutil

from ..core_bridge import CoreError, PythonCore, RustCore
from ..database import Database
from ..openrouter import OpenRouter
from ..utils import now


class ResourceMonitor:
    def __init__(self, db: Database, core: RustCore | PythonCore, api: OpenRouter) -> None:
        self.db, self.core, self.api = db, core, api
        self._net: tuple[float, int, int] | None = None
        self._proc = psutil.Process()
        self.last: dict[str, Any] = {}

    def sample(self, store: bool = False) -> dict[str, Any]:
        try:
            m = self.core.metrics()
        except CoreError:
            m = PythonCore().metrics()
        t = time.monotonic()
        up = down = 0.0
        if self._net and t > self._net[0]:
            down = max(0, m["net_rx"] - self._net[1]) / (t - self._net[0])
            up = max(0, m["net_tx"] - self._net[2]) / (t - self._net[0])
        self._net = (t, m["net_rx"], m["net_tx"])
        u = self.api.usage_today()
        m |= {"ram_percent": round(100 * m["ram_used"] / max(1, m["ram_total"]), 1), "disk_percent": round(100 * (1 - m["disk_free"] / max(1, m["disk_total"])), 1), "net_down": down, "net_up": up,
              "titan_rss": self._proc.memory_info().rss, "api_calls_today": u["calls"], "api_cost_today": u["cost"]}
        self.last = m
        if store:
            with self.db.tx():
                for k in ("cpu_percent", "ram_percent", "disk_percent", "titan_rss", "api_calls_today"):
                    self.db.insert("metric", {"ts": now(), "name": k, "value": float(m[k])})
                self.db.execute("DELETE FROM metric WHERE rowid NOT IN (SELECT rowid FROM metric ORDER BY rowid DESC LIMIT 10000)")
        return m

    def metric(self, name: str) -> float | None:
        m = self.last or self.sample()
        v = m.get(name)
        return float(v) if isinstance(v, (int, float)) else None

    def history(self, name: str, limit: int = 120) -> list[dict]:
        return list(reversed(self.db.query("SELECT ts,value FROM metric WHERE name=:n ORDER BY rowid DESC LIMIT :l", n=name, l=limit)))
