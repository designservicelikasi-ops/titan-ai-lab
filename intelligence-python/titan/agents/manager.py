"""The three founding agents and the Agent Factory (15 agents at most)."""

from __future__ import annotations

from typing import Any

from ..brains import Brain, BrainRegistry
from ..database import Database
from ..events import EventBus
from ..security.permissions import Permission as P
from ..utils import dumps, loads, now, slugify

MAX_AGENTS = 15
TOOLS = ("search_brain", "learn", "list_dir", "read_file", "write_file", "run_python", "web_fetch", "web_search", "search_files")

BUILTIN: list[dict[str, Any]] = [
    {"id": "titan-one", "name": "TITAN ONE", "role": "STRATEGIST", "personality": "Direct, pragmatique, orienté décision. Distingue toujours les faits des hypothèses.",
     "objectives": ["Trouver et chiffrer des opportunités", "Construire des plans réalistes"],
     "instructions": "Tu traites business, marketing, stratégie et planification. N'invente jamais de chiffre : utilise ceux fournis ou écris « donnée manquante ». Ne promets jamais de rentabilité.",
     "domains": ["business"], "tools": ["search_brain", "learn", "web_fetch", "web_search", "search_files"], "permissions": [P.READ, P.ANALYZE, P.CREATE]},
    {"id": "titan-two", "name": "TITAN TWO", "role": "EXECUTOR", "personality": "Méthodique, précis. Ne considère un code comme terminé que lorsque ses tests passent.",
     "objectives": ["Développer des logiciels testés", "Transformer les solutions en compétences réutilisables"],
     "instructions": "Tu développes, automatises, débogues et testes. Écris du code lisible, bibliothèque standard de préférence, avec des tests unittest. Ne supprime jamais un test.",
     "domains": ["software", "automation"], "tools": list(TOOLS), "permissions": [P.READ, P.ANALYZE, P.CREATE, P.EXECUTE, P.MODIFY]},
    {"id": "titan-three", "name": "TITAN THREE", "role": "ANALYST", "personality": "Sceptique, rigoureux. Cherche la preuve contraire avant de conclure.",
     "objectives": ["Vérifier", "Détecter incohérences et risques"],
     "instructions": "Tu recherches, vérifies, compares et contrôles. Classe chaque affirmation : FAIT (avec source), ESTIMATION, HYPOTHÈSE ou NON VÉRIFIÉ.",
     "domains": ["research", "security"], "tools": ["search_brain", "learn", "list_dir", "read_file", "web_fetch", "web_search", "search_files"], "permissions": [P.READ, P.ANALYZE]},
]
SKILL_OWNER = {"python": "titan-two", "rust": "titan-two", "automation": "titan-two", "web-development": "titan-two", "business": "titan-one",
               "research": "titan-three", "documents": "titan-three", "cybersecurity": "titan-three"}
STRATEGIES = {
    "titan-one": [("Chiffrer avant de conseiller", "question de rentabilité, prix, marge, offre", "Lister les données fournies, nommer les manquantes, calculer seulement ce qui est calculable, puis conclure.")],
    "titan-two": [("Tests d'abord", "création ou correction de code", "Écrire les tests attendus, implémenter, exécuter, analyser le premier échec, corriger, rejouer toute la suite.")],
    "titan-three": [("Deux sources indépendantes", "vérification d'une affirmation", "Chercher deux origines indépendantes ; en l'absence, conclure NON VÉRIFIÉ.")],
}
_JSON = ("objectives", "domains", "tools", "permissions")


class AgentManager:
    def __init__(self, db: Database, brains: BrainRegistry, bus: EventBus) -> None:
        self.db, self.brains, self.bus = db, brains, bus

    def ensure_builtin(self) -> None:
        for a in BUILTIN:
            if not self.db.one("SELECT 1 AS x FROM agent WHERE id=:i", i=a["id"]):
                self.db.insert("agent", {**a, **{k: dumps(a[k]) for k in _JSON}, "builtin": 1, "created_at": now()})
            brain = self.brains.get(a["id"])
            for name, situation, method in STRATEGIES[a["id"]]:
                if not brain.db.one("SELECT 1 AS x FROM strategy WHERE name=:n", n=name):
                    brain.add_strategy(name, situation, method, a["domains"][0], "titan-seed")

    @staticmethod
    def _row(r: dict) -> dict:
        return r | {k: loads(r[k], []) for k in _JSON}

    def list(self, enabled_only: bool = False) -> list[dict]:
        rows = self.db.query("SELECT * FROM agent ORDER BY builtin DESC, created_at, id")
        return [self._row(r) for r in rows if r["enabled"] or not enabled_only]

    def get(self, agent_id: str) -> dict:
        r = self.db.one("SELECT * FROM agent WHERE id=:i", i=agent_id)
        if not r:
            raise KeyError(f"agent inconnu : {agent_id}")
        return self._row(r)

    def brain(self, agent_id: str) -> Brain:
        self.get(agent_id)
        return self.brains.get(agent_id)

    def create(self, name: str, role: str, personality: str = "", objectives: list[str] | None = None, instructions: str = "", domains: list[str] | None = None,
               tools: list[str] | None = None, model: str = "") -> dict:
        """New agents start with READ and ANALYZE only; the user grants the rest explicitly."""
        name = name.strip()
        if not name or len(name) > 60:
            raise ValueError("nom requis (60 caractères maximum)")
        if self.db.scalar("SELECT COUNT(*) FROM agent") >= MAX_AGENTS:
            raise ValueError(f"limite de {MAX_AGENTS} agents atteinte")
        if any(t not in TOOLS for t in tools or []):
            raise ValueError("outil inconnu")
        aid = slugify(name, "agent")
        if self.db.one("SELECT 1 AS x FROM agent WHERE id=:i OR lower(name)=lower(:n)", i=aid, n=name):
            raise ValueError("un agent porte déjà ce nom")
        self.db.insert("agent", {"id": aid, "name": name, "role": role.strip() or "ASSISTANT", "personality": personality, "objectives": dumps(objectives or []), "instructions": instructions,
                                 "domains": dumps(domains or ["general"]), "tools": dumps(tools or ["search_brain", "learn"]), "permissions": dumps([P.READ, P.ANALYZE]), "model": model, "created_at": now()})
        self.brains.get(aid)
        self.bus.publish("agent.created", agent_id=aid)
        return self.get(aid)

    def update(self, agent_id: str, **values: Any) -> dict:
        self.get(agent_id)
        allowed = {"name", "role", "personality", "objectives", "instructions", "domains", "tools", "model", "enabled"}  # never permissions
        if set(values) - allowed:
            raise ValueError("champ non modifiable : " + ", ".join(set(values) - allowed))
        if any(t not in TOOLS for t in values.get("tools", [])):
            raise ValueError("outil inconnu")
        self.db.update("agent", "id", agent_id, {k: dumps(v) if k in _JSON else int(v) if k == "enabled" else v for k, v in values.items()})
        return self.get(agent_id)

    def delete(self, agent_id: str) -> None:
        """The brain file is kept: knowledge is never destroyed implicitly."""
        if self.get(agent_id)["builtin"]:
            raise ValueError("les agents fondateurs ne peuvent pas être supprimés")
        self.db.execute("DELETE FROM agent WHERE id=:i", i=agent_id)

    def for_domain(self, domain: str) -> dict:
        agents = self.list(enabled_only=True)
        if not agents:
            raise RuntimeError("aucun agent activé")
        specialists = [a for a in agents if domain in a["domains"]]
        # An agent created by the user for this domain is preferred over a generalist founder.
        specialists.sort(key=lambda a: (a["builtin"] == 0, -len(a["domains"])))
        fallback = next((a for a in agents if a["id"] == "titan-three"), agents[0])
        return specialists[0] if specialists else fallback

    def message(self, agent_id: str, role: str, content: str, meta: dict | None = None) -> None:
        self.db.insert("agent_message", {"agent_id": agent_id, "role": role, "content": content[:20000], "meta": dumps(meta or {}), "created_at": now()})

    def history(self, agent_id: str, limit: int = 50) -> list[dict]:
        return list(reversed(self.db.query("SELECT * FROM agent_message WHERE agent_id=:i ORDER BY id DESC LIMIT :n", i=agent_id, n=limit)))
