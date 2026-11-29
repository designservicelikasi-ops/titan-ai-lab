"""Evolution figures (all measured) and Dream Mode (background maintenance)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from typing import Any

from ..agents import AgentManager
from ..database import Database
from ..events import EventBus
from ..settings import Settings
from ..skill_factory import SkillFactory
from ..utils import dumps, now


class EvolutionEngine:
    def __init__(self, db: Database, agents: AgentManager) -> None:
        self.db, self.agents = db, agents

    def agent(self, agent_id: str) -> dict[str, Any]:
        b = self.agents.brain(agent_id)
        return b.stats() | {"timeline": b.timeline()}

    def all(self) -> list[dict]:
        return [a | {"stats": self.agents.brain(a["id"]).stats()} for a in self.agents.list()]

    def learning_effect(self, agent_id: str) -> dict[str, Any]:
        """Compare the first half and the second half of recorded tasks. No claim below 10 tasks."""
        rows = self.agents.brain(agent_id).db.query("SELECT api_calls,duration_ms,outcome FROM experience ORDER BY created_at, rowid")
        if len(rows) < 10:
            return {"measurable": False, "tasks": len(rows), "reason": "moins de 10 tâches enregistrées"}
        mid = len(rows) // 2

        def part(x: list[dict]) -> dict:
            return {"tasks": len(x), "api_calls_per_task": round(sum(r["api_calls"] for r in x) / len(x), 3), "avg_ms": round(sum(r["duration_ms"] for r in x) / len(x), 1), "success_rate": round(sum(r["outcome"] == "SUCCESS" for r in x) / len(x), 3)}

        return {"measurable": True, "tasks": len(rows), "before": part(rows[:mid]), "after": part(rows[mid:])}


class DreamMode:
    """Low-priority maintenance. Stops as soon as the machine is busy or the user asks."""

    def __init__(self, db: Database, agents: AgentManager, factory: SkillFactory, settings: Settings, metrics, bus: EventBus) -> None:
        self.db, self.agents, self.factory, self.settings, self.metrics, self.bus = db, agents, factory, settings, metrics, bus
        self._stop = threading.Event()
        self.running = False
        self._lock = threading.Lock()

    def stop(self) -> None:
        self._stop.set()

    def _busy(self) -> str | None:
        if self._stop.is_set():
            return "arrêt demandé"
        m = self.metrics()
        if 100 * m["ram_used"] / max(1, m["ram_total"]) > float(self.settings.get("ram_limit_percent")):
            return "mémoire vive au-dessus de la limite configurée"
        if m["cpu_percent"] > 85:
            return "processeur très sollicité"
        return None

    def run(self, force: bool = False) -> dict[str, Any]:
        if not self._lock.acquire(blocking=False):
            raise RuntimeError("Dream Mode est déjà en cours")
        self._stop.clear()
        self.running = True
        rep: dict[str, Any] = {"started": now(), "agents": {}, "interrupted": None}
        try:
            for a in self.agents.list(enabled_only=True):
                why = self._busy()
                if why and not (force and why != "arrêt demandé"):
                    rep["interrupted"] = why
                    break
                b = self.agents.brain(a["id"])
                r: dict[str, Any] = {"obsolete": b.expire(), "duplicates": len(b.duplicates()), "retested": 0, "disabled": []}
                for s in b.skills("VALIDATED"):
                    if self._stop.is_set():
                        rep["interrupted"] = "arrêt demandé"
                        break
                    old = not s["last_tested_at"] or datetime.fromisoformat(s["last_tested_at"]) < datetime.now(UTC) - timedelta(days=7)
                    if old or s["failures"]:
                        res = self.factory.test(b, s["id"])
                        r["retested"] += 1
                        if res["status"] != "VALIDATED":
                            r["disabled"].append(s["name"])
                fails = b.db.query("SELECT error, COUNT(*) AS n FROM experience WHERE outcome='FAILURE' AND error IS NOT NULL GROUP BY error ORDER BY n DESC LIMIT 5")
                r["recurrent_failures"] = [f for f in fails if f["n"] > 1]
                r["unverified"] = b.stats()["knowledge"] - b.stats()["knowledge_verified"]
                rep["agents"][a["id"]] = r
            rep["finished"] = now()
            self.db.insert("activity", {"ts": now(), "level": "INFO", "source": "dream", "message": "Dream Mode terminé" if not rep["interrupted"] else f"Dream Mode interrompu : {rep['interrupted']}", "data": dumps(rep)})
            self.bus.publish("dream.finished", interrupted=rep["interrupted"])
            return rep
        finally:
            self.running = False
            self._lock.release()
