"""Agents confront independent solutions; the winner is chosen on evidence, not on eloquence."""

from __future__ import annotations

import re
from typing import Any

from ..agents import AgentManager, AgentRuntime
from ..database import Database
from ..events import EventBus
from ..openrouter import ApiError, OpenRouter
from ..openrouter.client import parse_json
from ..skill_factory import SkillFactory, SkillRejected
from ..utils import dumps, loads, new_id, now, tokens

WEIGHTS = {"exactitude": 0.3, "qualité": 0.15, "faisabilité": 0.1, "sécurité": 0.1, "robustesse": 0.15, "temps": 0.1, "coût": 0.1}


def is_complex(objective: str) -> bool:
    return len(tokens(objective)) >= 12 or len(re.findall(r"(?i)\b(?:puis|ensuite|et|compare[rz]?|strat[ée]gie|architecture|plan)\b", objective)) >= 3


class Arena:
    def __init__(self, db: Database, agents: AgentManager, runtime: AgentRuntime, api: OpenRouter, factory: SkillFactory, bus: EventBus) -> None:
        self.db, self.agents, self.runtime, self.api, self.factory, self.bus = db, agents, runtime, api, factory, bus

    def compete(self, objective: str, agent_ids: list[str] | None = None, force: bool = False) -> dict[str, Any]:
        if not force and not is_complex(objective):
            raise ValueError("tâche simple : un seul agent suffit (option « forcer » disponible)")
        ids = agent_ids or [a["id"] for a in self.agents.list(enabled_only=True)][:3]
        if not 2 <= len(set(ids)) <= 4:
            raise ValueError("choisir entre 2 et 4 agents différents")
        aid = new_id("arn")
        self.db.insert("arena", {"id": aid, "objective": objective, "status": "RUNNING", "agents": dumps(ids), "created_at": now()})
        entries = []
        # Sequential on purpose: predictable on an 8 GB machine, and answers stay independent (no shared context).
        for i in dict.fromkeys(ids):
            self.bus.publish("arena.agent", arena_id=aid, agent_id=i)
            r = self.runtime.handle(i, objective)
            entries.append({"agent_id": i, "status": r.status, "mode": r.mode, "text": r.text, "data": r.data, "verified": r.verified, "evidence": r.evidence, "api_calls": r.api_calls, "duration_ms": r.duration_ms, "skill_id": r.skill_id, "error": r.error})
        done = [e for e in entries if e["status"] == "DONE"]
        reviews = self._peer_review(objective, done)
        for e in entries:
            e["scores"] = self._score(e, done, reviews.get(e["agent_id"]))
            known = {k: v for k, v in e["scores"].items() if v is not None}
            e["total"] = round(sum(WEIGHTS[k] * v for k, v in known.items()) / sum(WEIGHTS[k] for k in known), 4) if known and e["status"] == "DONE" else 0.0
        ranked = sorted(done, key=lambda e: -e["total"])
        winner = ranked[0] if ranked else None
        shared = self._share(winner, ids) if winner else []
        status = "DONE" if winner else "WAITING_API" if all(e["status"] == "WAITING_API" for e in entries) else "FAILED"
        result = {"entries": entries, "reviewed": bool(reviews), "shared": shared}
        self.db.update("arena", "id", aid, {"status": status, "winner": winner["agent_id"] if winner else None, "result": dumps(result)})
        for e in entries:
            for s in self.agents.brain(e["agent_id"]).strategies(objective, 1):
                self.agents.brain(e["agent_id"]).strategy_result(s["id"], bool(winner) and e["agent_id"] == winner["agent_id"])
        self.bus.publish("arena.finished", arena_id=aid, status=status, winner=winner["agent_id"] if winner else None)
        return {"id": aid, "status": status, "winner": winner["agent_id"] if winner else None, **result}

    @staticmethod
    def _score(e: dict, done: list[dict], review: dict | None) -> dict[str, float | None]:
        """Measured criteria come from execution; the others stay empty unless peers really reviewed them."""
        if e["status"] != "DONE":
            return dict.fromkeys(WEIGHTS, None)
        fastest, calls = min(x["duration_ms"] for x in done) or 1, e["api_calls"]
        s: dict[str, float | None] = {"temps": round(fastest / max(e["duration_ms"], 1), 4) if e["duration_ms"] else 1.0, "coût": round(1 / (1 + calls), 4),
                                      "robustesse": 1.0 if e["verified"] else None, "exactitude": 1.0 if e["verified"] else None, "sécurité": 1.0 if e["verified"] and e["skill_id"] else None, "qualité": None, "faisabilité": None}
        for k, v in (review or {}).items():
            if k in s and s[k] is None:
                s[k] = v
        if s["exactitude"] is None:
            s["exactitude"] = 0.4  # unverified answer: capped, never assumed correct
        return s

    def _peer_review(self, objective: str, done: list[dict]) -> dict[str, dict[str, float]]:
        if len(done) < 2 or not self.api.available() or all(e["verified"] and e["mode"] == "INTERNAL" for e in done):
            return {}
        sheets = "\n\n".join(f"SOLUTION {n}\n{e['text'][:2500]}" for n, e in enumerate(done, 1))
        try:
            res = self.api.chat([{"role": "user", "content": f"Évalue ces solutions anonymes pour l'objectif : {objective}\n\n{sheets}\n\nNote chaque critère de 0 à 1 : exactitude, qualité, faisabilité, sécurité, robustesse. "
                                                              "Réponds UNIQUEMENT en JSON : {\"1\": {\"exactitude\": 0.5, ...}, \"2\": {...}}"}], agent_id="titan-three", reason="ARENA : évaluation croisée anonyme", max_tokens=700)
            data = parse_json(res.text)
        except (ApiError, ValueError):
            return {}
        out = {}
        for n, e in enumerate(done, 1):
            row = data.get(str(n)) if isinstance(data, dict) else None
            if isinstance(row, dict):
                out[e["agent_id"]] = {k: min(1.0, max(0.0, float(v))) for k, v in row.items() if isinstance(v, (int, float)) and k in WEIGHTS}
        return out

    def _share(self, winner: dict, ids: list[str]) -> list[str]:
        """Only a validated skill of the winner is shared."""
        if not winner["skill_id"] or not winner["verified"]:
            return []
        src, shared = self.agents.brain(winner["agent_id"]), []
        for i in ids:
            if i != winner["agent_id"]:
                try:
                    self.factory.share(src, winner["skill_id"], self.agents.brain(i))
                    shared.append(i)
                except (SkillRejected, KeyError):
                    continue
        return shared

    def history(self, limit: int = 30) -> list[dict]:
        rows = self.db.query("SELECT * FROM arena ORDER BY created_at DESC LIMIT :n", n=limit)
        return [r | {"agents": loads(r["agents"], []), "result": loads(r["result"], {})} for r in rows]
