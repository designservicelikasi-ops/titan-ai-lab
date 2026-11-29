"""Persistent missions: every state change is in the database, so a restart resumes where it stopped."""

from __future__ import annotations

import logging
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from ..agents import AgentManager, AgentResult, AgentRuntime
from ..core_bridge import PythonCore, RustCore
from ..database import Database
from ..events import EventBus
from ..intelligence_router import classify
from ..openrouter import ApiError, OpenRouter
from ..openrouter.client import parse_json
from ..security.permissions import Permission, PermissionEngine
from ..settings import Settings
from ..utils import dumps, loads, new_id, now, tokens

log = logging.getLogger("titan.missions")
PHASES = ("OBJECTIVE", "ANALYSIS", "PLANNING", "DECOMPOSITION", "ASSIGNMENT", "EXECUTION", "EVALUATION", "CORRECTION", "VERIFICATION", "REPORT", "LEARNING")
ACTIVE = ("PENDING", "RUNNING")
FINAL = ("COMPLETED", "FAILED", "CANCELLED")
MAX_SUBTASKS = 8
MAX_ATTEMPTS = 2
_SPLIT = re.compile(r"\s*(?:\n+|;|(?<!\d)\.\s+(?=[A-ZÉÈÀ])|,?\s+(?:puis|ensuite|and then|then)\s+)\s*(?:\d+[.)]\s*|[-•]\s*)?", re.IGNORECASE)


def decompose(objective: str) -> list[str]:
    """Local decomposition on explicit separators; text pasted after ':' + newline belongs to its step."""
    if ":\n" in objective or len(tokens(objective)) < 4:
        return [objective.strip()]
    parts = [re.sub(r"^(?:\d+[.)]|[-•])\s*", "", p).strip(" .") for p in _SPLIT.split(objective)]
    parts = [p for p in parts if tokens(p)]
    return parts[:MAX_SUBTASKS] or [objective.strip()]


class Interrupted(Exception):
    def __init__(self, status: str) -> None:
        super().__init__(status)
        self.status = status


class MissionEngine:
    def __init__(self, db: Database, agents: AgentManager, runtime: AgentRuntime, api: OpenRouter, perms: PermissionEngine, core: RustCore | PythonCore, settings: Settings, bus: EventBus) -> None:
        self.db, self.agents, self.runtime, self.api, self.perms, self.core, self.settings, self.bus = db, agents, runtime, api, perms, core, settings, bus
        self._pool: ThreadPoolExecutor | None = None
        self._running: set[str] = set()
        self._lock = threading.RLock()
        self._closing = False

    # -- creation and queries -------------------------------------------------------------------------
    def create(self, objective: str, *, agent_id: str | None = None, priority: int = 3, budget_calls: int = 20, permissions: list[Permission] | None = None,
               deadline: str | None = None, params: dict | None = None, mission_id: str | None = None, location: str = "local") -> str:
        objective = objective.strip()
        if not objective:
            raise ValueError("objectif requis")
        if len(objective) > 20000:
            raise ValueError("objectif trop long")
        if not 1 <= priority <= 5:
            raise ValueError("priorité entre 1 et 5")
        if not 0 <= budget_calls <= 500:
            raise ValueError("budget entre 0 et 500 appels")
        if agent_id:
            self.agents.get(agent_id)
        perms = permissions if permissions is not None else [Permission.READ, Permission.ANALYZE, Permission.CREATE, Permission.EXECUTE]
        mid = mission_id or new_id("mis")
        self.db.insert("mission", {"id": mid, "objective": objective, "status": "PENDING", "phase": "OBJECTIVE", "agent_id": agent_id, "priority": priority, "permissions": dumps(perms),
                                   "budget_calls": budget_calls, "deadline": deadline, "params": dumps(params or {}), "location": location, "created_at": now(), "updated_at": now()})
        self._note(mid, "OBJECTIVE", objective[:500])
        self.bus.publish("mission.created", mission_id=mid)
        return mid

    def get(self, mid: str) -> dict:
        m = self.db.one("SELECT * FROM mission WHERE id=:i", i=mid)
        if not m:
            raise KeyError(f"mission inconnue : {mid}")
        m["result"] = loads(m["result"])
        m["subtasks"] = self.subtasks(mid)
        return m

    def subtasks(self, mid: str) -> list[dict]:
        return self.db.query("SELECT * FROM subtask WHERE mission_id=:m ORDER BY position", m=mid)

    def list(self, status: str | None = None, limit: int = 100) -> list[dict]:
        if status:
            return self.db.query("SELECT * FROM mission WHERE status=:s ORDER BY priority, created_at LIMIT :n", s=status, n=limit)
        return self.db.query("SELECT * FROM mission ORDER BY created_at DESC LIMIT :n", n=limit)

    def logs(self, mid: str) -> list[dict]:
        return self.db.query("SELECT * FROM mission_log WHERE mission_id=:m ORDER BY id", m=mid)

    def _note(self, mid: str, phase: str, message: str, data: Any = None) -> None:
        self.db.insert("mission_log", {"mission_id": mid, "ts": now(), "phase": phase, "message": message, "data": dumps(data) if data is not None else None})

    def _set(self, mid: str, **values: Any) -> None:
        self.db.update("mission", "id", mid, {**values, "updated_at": now()})
        self.bus.publish("mission.updated", mission_id=mid, **{k: v for k, v in values.items() if k in ("status", "phase")})

    def _phase(self, mid: str, phase: str, message: str, data: Any = None) -> None:
        self._set(mid, phase=phase)
        self._note(mid, phase, message, data)

    # -- control ------------------------------------------------------------------------------------------
    def start(self, mid: str) -> None:
        """Queue a mission on the worker pool."""
        with self._lock:
            if self._closing or mid in self._running:
                return
            if self._pool is None:
                self._pool = ThreadPoolExecutor(int(self.settings.get("max_parallel_missions")), thread_name_prefix="mission")
            self._running.add(mid)
        self._pool.submit(self._guarded, mid)

    def _guarded(self, mid: str) -> None:
        try:
            self.run(mid)
        except Exception as e:
            log.exception("mission %s crashed", mid)
            self._set(mid, status="FAILED", error=f"erreur interne : {e}", finished_at=now())
        finally:
            with self._lock:
                self._running.discard(mid)
            self.bus.publish("mission.idle", mission_id=mid)

    def pause(self, mid: str) -> None:
        if self.get(mid)["status"] in ("RUNNING", "PENDING", "WAITING_API"):
            self._set(mid, status="PAUSED")
            self._note(mid, self.get(mid)["phase"], "mise en pause par l'utilisateur")
            self._cancel_tasks(mid)

    def resume(self, mid: str) -> None:
        if self.get(mid)["status"] in ("PAUSED", "WAITING_API", "WAITING_APPROVAL", "FAILED"):
            self.db.execute("UPDATE subtask SET status='PENDING', attempts=0 WHERE mission_id=:m AND status<>'DONE'", m=mid)
            self._set(mid, status="PENDING", error=None, finished_at=None)
            self._note(mid, "EXECUTION", "reprise")
            self.start(mid)

    def cancel(self, mid: str) -> None:
        if self.get(mid)["status"] not in FINAL:
            self._set(mid, status="CANCELLED", finished_at=now())
            self._note(mid, "EXECUTION", "annulée par l'utilisateur")
            self.perms.cancel_for_mission(mid)
            self._cancel_tasks(mid)

    def _cancel_tasks(self, mid: str) -> None:
        for s in self.subtasks(mid):
            self.core.cancel(s["id"])

    def recover(self) -> list[str]:
        """At start-up: missions interrupted by a crash or shutdown go back to the queue."""
        self.db.execute("UPDATE subtask SET status='PENDING', attempts=MAX(attempts-1,0) WHERE status='RUNNING'")
        ids = [r["id"] for r in self.db.query("SELECT id FROM mission WHERE status IN ('RUNNING','PENDING') AND location='local' ORDER BY priority, created_at")]
        for mid in ids:
            self._set(mid, status="PENDING")
            self._note(mid, "EXECUTION", "reprise après redémarrage")
            self.start(mid)
        return ids

    def retry_waiting(self) -> list[str]:
        """Called periodically: restart missions whose blocking cause is gone."""
        ids = []
        if self.api.available():
            ids += [r["id"] for r in self.db.query("SELECT id FROM mission WHERE status='WAITING_API' AND location='local'")]
        for r in self.db.query("SELECT id FROM mission WHERE status='WAITING_APPROVAL' AND location='local'"):
            if not self.db.one("SELECT 1 AS x FROM approval WHERE mission_id=:m AND status='PENDING'", m=r["id"]):
                ids.append(r["id"])
        for mid in ids:
            self._set(mid, status="PENDING")
            self.start(mid)
        return ids

    def close(self) -> None:
        with self._lock:
            self._closing = True
            pool, self._pool = self._pool, None
        if pool:
            for mid in list(self._running):
                self._cancel_tasks(mid)
            pool.shutdown(wait=True, cancel_futures=True)

    def wait_idle(self, timeout: float = 30) -> bool:
        import time
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self._lock:
                if not self._running:
                    return True
            time.sleep(0.02)
        return False

    # -- execution ------------------------------------------------------------------------------------------
    def _checkpoint(self, mid: str) -> None:
        m = self.db.one("SELECT status,deadline FROM mission WHERE id=:i", i=mid)
        assert m
        if m["status"] in ("PAUSED", "CANCELLED"):
            raise Interrupted(m["status"])
        if m["deadline"] and m["deadline"] < now():
            raise TimeoutError("délai de la mission dépassé")
        if self._closing:
            raise Interrupted("CLOSING")

    def run(self, mid: str) -> dict:
        m = self.get(mid)
        if m["status"] in FINAL or m["status"] == "PAUSED":
            return m
        self._set(mid, status="RUNNING")
        try:
            self._checkpoint(mid)
            if not m["subtasks"]:
                self._plan(mid, m)
            self._phase(mid, "EXECUTION", f"{len(self.subtasks(mid))} étape(s)")
            for s in self.subtasks(mid):
                if s["status"] == "DONE":
                    continue
                self._checkpoint(mid)
                outcome = self._run_subtask(mid, m, s)
                self._checkpoint(mid)
                if outcome == "FAILED":  # later steps build on this one
                    self.db.execute("UPDATE subtask SET status='SKIPPED', updated_at=:t WHERE mission_id=:m AND status='PENDING'", t=now(), m=mid)
                    break
                if outcome:
                    self._set(mid, status=outcome)
                    return self.get(mid)
            self._finish(mid)
        except Interrupted as e:
            if e.status == "CLOSING":  # stays RUNNING in the database: recover() will pick it up
                self._note(mid, "EXECUTION", "interrompue par la fermeture de l'application")
        except TimeoutError as e:
            self._set(mid, status="FAILED", error=str(e), finished_at=now())
            self._note(mid, "EXECUTION", str(e))
        return self.get(mid)

    def _plan(self, mid: str, m: dict) -> None:
        domain, strength = classify(m["objective"])
        self._phase(mid, "ANALYSIS", f"domaine {domain} (force {strength})")
        steps = [{"title": t, "agent": m["agent_id"]} for t in decompose(m["objective"])]
        how = "découpage local"
        # A model is only consulted for long objectives that the local rules could not split.
        if len(steps) == 1 and len(tokens(m["objective"])) >= 25 and ":\n" not in m["objective"] and self.api.available() and m["budget_calls"] >= 5:
            try:
                steps, how = self._model_plan(mid, m), "plan proposé par un modèle externe"
            except (ApiError, ValueError) as e:
                self._note(mid, "PLANNING", f"plan externe indisponible, découpage local conservé : {e}")
        self._phase(mid, "PLANNING", how, steps)
        self._phase(mid, "DECOMPOSITION", f"{len(steps)} étape(s)")
        with self.db.tx():
            for i, s in enumerate(steps):
                agent = s.get("agent") or self.runtime.best_agent(s["title"])
                self.db.insert("subtask", {"id": new_id("sub"), "mission_id": mid, "position": i, "title": s["title"], "agent_id": agent, "status": "PENDING", "updated_at": now()})
        self._phase(mid, "ASSIGNMENT", ", ".join(f"{s['agent_id']}" for s in self.subtasks(mid)))

    def _model_plan(self, mid: str, m: dict) -> list[dict]:
        ids = {a["id"]: a["role"] for a in self.agents.list(enabled_only=True)}
        res = self.api.chat([{"role": "user", "content": f"Décompose cet objectif en 2 à {MAX_SUBTASKS} étapes concrètes. Agents : {dumps(ids)}.\nObjectif : {m['objective']}\nRéponds UNIQUEMENT par un tableau JSON [{{\"title\": \"...\", \"agent\": \"id\"}}]."}],
                            agent_id=m["agent_id"] or "titan-one", mission_id=mid, reason="PLANNING : objectif long sans séparateurs explicites", max_tokens=900)
        data = parse_json(res.text)
        steps = [{"title": str(s["title"])[:2000], "agent": s.get("agent") if s.get("agent") in ids else None} for s in data if isinstance(s, dict) and str(s.get("title", "")).strip()] if isinstance(data, list) else []
        if not steps:
            raise ValueError("plan vide")
        return steps[:MAX_SUBTASKS]

    def _run_subtask(self, mid: str, m: dict, s: dict) -> str | None:
        """None when done, "FAILED", or the waiting status of the mission."""
        allowed = frozenset(Permission(p) for p in loads(m["permissions"], []))
        done = [x for x in self.subtasks(mid) if x["status"] == "DONE" and x["position"] < s["position"]]
        extra = "\n".join(f"Étape précédente « {x['title'][:100]} » : {str((loads(x['result'], {}) or {}).get('text', ''))[:800]}" for x in done[-3:])
        problems = ["tentatives épuisées"]
        for attempt in range(s["attempts"] + 1, MAX_ATTEMPTS + 1):
            self.db.update("subtask", "id", s["id"], {"status": "RUNNING", "attempts": attempt, "updated_at": now()})
            r: AgentResult = self.runtime.handle(s["agent_id"], s["title"], mission_id=mid, allowed=allowed, task_id=s["id"], extra=extra)
            self._checkpoint(mid)
            values = {"mode": r.mode, "result": dumps(r.as_dict()), "evidence": dumps(r.evidence), "error": r.error, "updated_at": now()}
            if r.status in ("WAITING_API", "WAITING_APPROVAL", "CANCELLED"):
                # A wait is not a failed attempt.
                self.db.update("subtask", "id", s["id"], {**values, "status": "PENDING", "attempts": attempt - 1})
                self._note(mid, "EXECUTION", f"en attente : {r.error}")
                return "PAUSED" if r.status == "CANCELLED" else r.status
            problems = self._evaluate(r)
            self._phase(mid, "EVALUATION", f"étape {s['position'] + 1} : " + ("conforme" if not problems else "; ".join(problems)))
            if not problems:
                self.db.update("subtask", "id", s["id"], {**values, "status": "DONE"})
                return None
            self.db.update("subtask", "id", s["id"], {**values, "status": "FAILED"})
            if attempt < MAX_ATTEMPTS:
                self._phase(mid, "CORRECTION", f"nouvelle tentative ({attempt + 1}/{MAX_ATTEMPTS})")
                extra += f"\nTentative précédente refusée : {'; '.join(problems)}"
        self._set(mid, error=f"étape {s['position'] + 1} : {'; '.join(problems)}")
        return "FAILED"

    @staticmethod
    def _evaluate(r: AgentResult) -> list[str]:
        problems = []
        if r.status != "DONE":
            problems.append(r.error or "échec")
        elif not r.text.strip():
            problems.append("résultat vide")
        elif not r.evidence:
            problems.append("aucune preuve")
        return problems

    def _finish(self, mid: str) -> None:
        subs = self.subtasks(mid)
        results = [loads(s["result"], {}) or {} for s in subs]
        ok = [s["status"] == "DONE" for s in subs]
        verified = [o and bool(r.get("verified")) for o, r in zip(ok, results, strict=True)]
        self._phase(mid, "VERIFICATION", f"{sum(verified)}/{len(subs)} étape(s) vérifiée(s) par exécution ou source validée")
        m = self.get(mid)
        lines = [f"# Mission {mid}", "", f"**Objectif** : {m['objective']}", "", f"**Étapes réussies** : {sum(ok)}/{len(subs)} — **vérifiées** : {sum(verified)}/{len(subs)} — **appels API** : {m['calls_used']}", ""]
        for s, r, v in zip(subs, results, verified, strict=True):
            mark = "VÉRIFIÉ" if v else "NON VÉRIFIÉ" if s["status"] == "DONE" else "NON EXÉCUTÉE" if s["status"] == "SKIPPED" else "ÉCHEC"
            lines += [f"## {s['position'] + 1}. {s['title'][:200]}", "", f"_{s['agent_id']} · {s['mode'] or '—'} · {mark}_", "", str(r.get("text") or s["error"] or ""), ""]
            lines += [f"- Preuve : {e}" for e in r.get("evidence", [])] + [""]
        result = {"report": "\n".join(lines), "succeeded": sum(ok), "verified": sum(verified), "total": len(subs)}
        self._phase(mid, "REPORT", "rapport produit")
        success = all(ok)
        if success and len(subs) > 1:
            lead = self.agents.brain(subs[0]["agent_id"])
            lead.add_strategy(f"Plan : {m['objective'][:80]}", m["objective"][:500], dumps([s["title"][:200] for s in subs]), classify(m["objective"])[0], f"mission {mid}")
        self._phase(mid, "LEARNING", "expériences enregistrées dans les cerveaux concernés")
        self._set(mid, status="COMPLETED" if success else "FAILED", result=dumps(result), finished_at=now())
        self.bus.publish("mission.finished", mission_id=mid, status="COMPLETED" if success else "FAILED", objective=m["objective"])
