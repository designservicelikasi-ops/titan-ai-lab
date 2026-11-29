"""Scheduled, conditional and event-driven automations: configurable, can be disabled, journaled."""

from __future__ import annotations

import fnmatch
import operator
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from ..database import Database
from ..events import EventBus
from ..utils import dumps, loads, new_id, now

OPS = {">": operator.gt, "<": operator.lt, ">=": operator.ge, "<=": operator.le}
TRIGGERS = ("interval", "daily", "event", "condition")
COOLDOWN = timedelta(minutes=10)  # for conditions and events: never a storm


class AutomationEngine:
    def __init__(self, db: Database, bus: EventBus, metric: Callable[[str], float | None]) -> None:
        self.db, self.bus, self.metric = db, bus, metric
        self.actions: dict[str, Callable[[dict], str]] = {}
        self._firing = threading.local()
        self._event_rules: list[dict] | None = None
        self._unsubscribe = bus.subscribe("*", self._on_event)

    def register(self, name: str, fn: Callable[[dict], str]) -> None:
        self.actions[name] = fn

    # -- definition ----------------------------------------------------------------------------------
    def create(self, name: str, trigger_type: str, trigger: dict, action_type: str, action: dict, at: datetime | None = None) -> str:
        if not name.strip():
            raise ValueError("nom requis")
        if action_type not in self.actions:
            raise ValueError(f"action inconnue : {action_type}")
        self._validate(trigger_type, trigger)
        aid = new_id("aut")
        at = at or datetime.now(UTC)
        self.db.insert("automation", {"id": aid, "name": name.strip(), "trigger_type": trigger_type, "trigger_config": dumps(trigger), "action_type": action_type, "action_config": dumps(action), "enabled": 1,
                                      "next_run": self._next(trigger_type, trigger, at), "created_at": now()})
        self._event_rules = None
        return aid

    @staticmethod
    def _validate(kind: str, c: dict) -> None:
        if kind == "interval":
            if not 1 <= int(c.get("minutes", 0)) <= 60 * 24 * 31:
                raise ValueError("intervalle entre 1 minute et 31 jours")
        elif kind == "daily":
            h, _, m = str(c.get("time", "")).partition(":")
            if not (h.isdigit() and m.isdigit() and int(h) < 24 and int(m) < 60):
                raise ValueError("heure attendue au format HH:MM")
        elif kind == "event":
            if not c.get("topic") or c["topic"] == "*" or str(c["topic"]).startswith("automation"):
                raise ValueError("événement précis requis")
        elif kind == "condition":
            if c.get("op") not in OPS or not c.get("metric"):
                raise ValueError("condition attendue : metric, op, value")
            float(c.get("value", "x"))
        else:
            raise ValueError(f"déclencheur inconnu : {kind}")

    @staticmethod
    def _next(kind: str, c: dict, at: datetime) -> str | None:
        if kind == "interval":
            return (at + timedelta(minutes=int(c["minutes"]))).astimezone(UTC).isoformat()
        if kind == "daily":
            local = at.astimezone()
            h, m = map(int, c["time"].split(":"))
            run = local.replace(hour=h, minute=m, second=0, microsecond=0)
            if run <= local:
                run += timedelta(days=1)
            return run.astimezone(UTC).isoformat()
        return None

    def set_enabled(self, aid: str, enabled: bool) -> None:
        a = self.db.one("SELECT * FROM automation WHERE id=:i", i=aid)
        if not a:
            raise KeyError(aid)
        nxt = self._next(a["trigger_type"], loads(a["trigger_config"], {}), datetime.now(UTC)) if enabled else None
        self.db.update("automation", "id", aid, {"enabled": int(enabled), "next_run": nxt})
        self._event_rules = None

    def delete(self, aid: str) -> None:
        self.db.execute("DELETE FROM automation WHERE id=:i", i=aid)
        self._event_rules = None

    def list(self) -> list[dict]:
        return self.db.query("SELECT * FROM automation ORDER BY created_at")

    def logs(self, aid: str | None = None, limit: int = 100) -> list[dict]:
        return self.db.query("SELECT l.*, a.name FROM automation_log l LEFT JOIN automation a ON a.id=l.automation_id WHERE :i IS NULL OR automation_id=:i ORDER BY l.id DESC LIMIT :n", i=aid, n=limit)

    # -- execution -------------------------------------------------------------------------------------
    def tick(self, at: datetime | None = None) -> list[str]:
        """Run what is due. A missed slot (PC off) runs once, not once per missed occurrence."""
        at = at or datetime.now(UTC)
        fired = []
        for a in self.db.query("SELECT * FROM automation WHERE enabled=1"):
            c = loads(a["trigger_config"], {})
            if a["next_run"] and datetime.fromisoformat(a["next_run"]) <= at:
                self.db.update("automation", "id", a["id"], {"next_run": self._next(a["trigger_type"], c, at)})
                self.fire(a, at)
                fired.append(a["id"])
            elif a["trigger_type"] == "condition" and self._cool(a, at):
                v = self.metric(c["metric"])
                if v is not None and OPS[c["op"]](v, float(c["value"])):
                    self.fire(a, at, f"{c['metric']}={v:g}")
                    fired.append(a["id"])
        return fired

    @staticmethod
    def _cool(a: dict, at: datetime) -> bool:
        return not a["last_run"] or at - datetime.fromisoformat(a["last_run"]) >= COOLDOWN

    def _on_event(self, topic: str, payload: dict[str, Any]) -> None:
        if topic.startswith("automation") or getattr(self._firing, "on", False):
            return  # an automation can never trigger itself
        if self._event_rules is None:
            self._event_rules = self.db.query("SELECT * FROM automation WHERE enabled=1 AND trigger_type='event'")
        for a in self._event_rules:
            at = datetime.now(UTC)
            if fnmatch.fnmatchcase(topic, loads(a["trigger_config"], {}).get("topic", "")) and self._cool(a, at):
                self.fire(a, at, topic)

    def fire(self, a: dict, at: datetime | None = None, cause: str = "") -> bool:
        self.db.update("automation", "id", a["id"], {"last_run": (at or datetime.now(UTC)).isoformat()})
        self._event_rules = None
        self._firing.on = True
        try:
            detail, status = self.actions[a["action_type"]](loads(a["action_config"], {})), "OK"
        except Exception as e:
            detail, status = f"{type(e).__name__}: {e}", "ERROR"
        finally:
            self._firing.on = False
        self.db.insert("automation_log", {"automation_id": a["id"], "ts": now(), "status": status, "detail": f"{cause} {detail}".strip()})
        self.bus.publish("automation.fired", automation_id=a["id"], status=status)
        return status == "OK"

    def close(self) -> None:
        self._unsubscribe()
