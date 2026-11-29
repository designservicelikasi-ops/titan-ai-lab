"""Local Intelligence Router: consult the agent's own brain before any external call.

Vocabulary: INTERNAL means the answer is produced on this machine by a validated skill or verified
knowledge. It says nothing about connectivity; being offline is a separate state, reported separately.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from ..brains import Brain
from ..database import Database
from ..skill_factory import Match, SkillFactory
from ..utils import dumps, fold, now, tokens

SKILL_THRESHOLD = 0.62
KNOWLEDGE_THRESHOLD = 0.8
HYBRID_THRESHOLD = 0.4
_QUOTED_TEXT = re.compile(r'"[^"]*"|«[^»]*»')


class Mode(StrEnum):
    INTERNAL = "INTERNAL"
    HYBRID = "HYBRID"
    EXTERNAL = "EXTERNAL"


DOMAINS: dict[str, str] = {
    "software": "python rust javascript code programme programmer script fonction bug test api application logiciel développer développement module classe algorithme compiler déployer html css",
    "business": "business marché marketing client prix vente concurrent stratégie entreprise revenu marge rentabilité offre niche campagne budget seuil",
    "research": "recherche rechercher source article étude vérifier comparer analyser preuve document résumer synthèse contradiction",
    "automation": "automatiser automatisation planifier fichier dossier organiser ranger renommer tâche surveiller",
    "security": "sécurité vulnérabilité secret chiffrement permission audit risque",
}
_VOCAB = {d: set(tokens(w)) for d, w in DOMAINS.items()}
# Verb forms only: "coût d'achat" is a figure, "achète" is an action.
_HIGH_RISK = re.compile(
    r"\b(?:supprim(?:e|er|ez|ons)|effac(?:e|er|ez)|detrui(?:s|re|sez)|pay(?:e|er|ez)|pai(?:e|es)|reg(?:le|ler|lez) la facture|achet(?:e|er|ez)|command(?:e|er|ez) (?:un|une|le|la|les|sur)"
    r"|publi(?:e|er|ez)|post(?:e|er|ez)|envo(?:ie|ies|yer|yez)|transfer(?:e|er|ez)|vir(?:e|er|ez) \d|formate[rz]?|desinstall(?:e|er|ez)|delete|remove|erase|pay|buy|purchase|publish|send|transfer|uninstall)\b")


def classify(request: str) -> tuple[str, float]:
    t = set(tokens(request))
    scores = {d: len(t & v) for d, v in _VOCAB.items()}
    best = max(scores, key=lambda d: scores[d])
    return (best, round(scores[best] / max(1, len(t)), 3)) if scores[best] else ("general", 0.0)


@dataclass
class RouteDecision:
    mode: Mode
    domain: str
    confidence: float
    risk: str
    reason: str
    skill: Match | None = None
    answer: dict | None = None
    knowledge: list[dict] = field(default_factory=list)
    experiences: list[dict] = field(default_factory=list)
    strategies: list[dict] = field(default_factory=list)
    trace: list[dict[str, Any]] = field(default_factory=list)


class Router:
    def __init__(self, db: Database, factory: SkillFactory) -> None:
        self.db, self.factory = db, factory

    def decide(self, request: str, brain: Brain) -> RouteDecision:
        trace: list[dict[str, Any]] = []

        def step(name: str, detail: Any) -> None:
            trace.append({"step": len(trace) + 1, "name": name, "detail": detail})

        words = tokens(request)
        step("Comprendre la demande", {"mots_utiles": len(words), "question": request.strip().endswith("?")})
        domain, strength = classify(request)
        step("Identifier le domaine", {"domaine": domain, "force": strength})
        knowledge = brain.search(request)
        step("Consulter les connaissances", {"trouvées": len(knowledge), "vérifiées": sum(k["status"] == "VERIFIED" for k in knowledge)})
        experiences = brain.recall(request)
        step("Rechercher les expériences", {"trouvées": len(experiences), "échecs": sum(e["outcome"] == "FAILURE" for e in experiences)})
        match = self.factory.match(brain, request)
        step("Rechercher les compétences", {"meilleure": match.skill["name"], "score": match.score, "méthode": match.how} if match else "aucune")
        reliability = 0.0
        if match:
            s = match.skill
            passed = s["tests_passed"] / s["tests_total"] if s["tests_total"] else 0.0
            used = s["successes"] / s["uses"] if s["uses"] else 1.0
            reliability = round(0.6 * passed + 0.4 * used, 3)
        step("Évaluer la fiabilité", {"compétence": reliability, "connaissance": max((k["confidence"] for k in knowledge), default=0.0)})
        compatible = bool(match and not match.missing)
        step("Vérifier la compatibilité", {"paramètres_manquants": match.missing if match else None, "compatible": compatible})
        risk = "HIGH" if _HIGH_RISK.search(fold(_QUOTED_TEXT.sub(" ", request.split(":\n", 1)[0]))) else "LOW"
        step("Évaluer les risques", {"niveau": risk})

        best_known = next((k for k in knowledge if k["status"] == "VERIFIED" and k["coverage"] >= KNOWLEDGE_THRESHOLD and k["title_coverage"] >= 0.5), None)
        if match and match.score >= SKILL_THRESHOLD and reliability >= 0.75 and compatible and risk == "LOW":
            d = RouteDecision(Mode.INTERNAL, domain, min(match.score, reliability), risk, f"compétence validée « {match.skill['name']} » (score {match.score:.2f}, fiabilité {reliability:.2f})", skill=match)
        elif best_known and risk == "LOW" and request.strip().endswith("?"):
            d = RouteDecision(Mode.INTERNAL, domain, best_known["confidence"], risk, f"connaissance vérifiée « {best_known['title']} »", answer=best_known)
        elif (match and match.score >= HYBRID_THRESHOLD) or any(k["coverage"] >= HYBRID_THRESHOLD for k in knowledge):
            why = f"compétence proche « {match.skill['name']} »" + (f", paramètres manquants : {', '.join(match.missing)}" if match.missing else "") if match and match.score >= HYBRID_THRESHOLD else "connaissances partielles"
            d = RouteDecision(Mode.HYBRID, domain, match.score if match else 0.4, risk, f"{why} ; un modèle externe doit compléter", skill=match if match and match.score >= HYBRID_THRESHOLD else None)
        else:
            d = RouteDecision(Mode.EXTERNAL, domain, 0.0, risk, "aucune compétence validée ni connaissance vérifiée ne couvre la demande")
        step("Choisir la stratégie", {"mode": d.mode, "raison": d.reason})
        step("Exécuter", "localement" if d.mode is Mode.INTERNAL else "avec OpenRouter si disponible, sinon mise en attente")
        d.knowledge, d.experiences, d.strategies, d.trace = knowledge, experiences, brain.strategies(request, 3), trace
        self.db.insert("route_log", {"ts": now(), "agent_id": brain.agent_id, "request": request[:1000], "mode": d.mode, "trace": dumps(trace)})
        return d
