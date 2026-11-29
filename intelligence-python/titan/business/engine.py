"""Business reports built only from supplied figures and sourced knowledge. Missing data is listed, never invented."""

from __future__ import annotations

import math
from typing import Any

from ..brains import Brain
from ..utils import dumps

MISSING = "DONNÉE MANQUANTE"
STUDIES = {
    "market": ("Étude de marché", ["taille du marché", "croissance du marché", "segments clients", "tendances", "réglementation"]),
    "competitors": ("Analyse concurrentielle", ["concurrents directs", "prix des concurrents", "forces", "faiblesses", "différenciation"]),
    "niche": ("Étude de niche", ["besoin client", "taille de la niche", "concurrence de niche", "canaux d'acquisition"]),
    "opportunity": ("Opportunités", ["problème à résoudre", "solution existante", "avantage", "risques"]),
    "marketing": ("Stratégie marketing", ["cible", "proposition de valeur", "canaux", "budget", "indicateurs"]),
}


class BusinessIntelligence:
    def unit_economics(self, *, price: float, variable_cost: float, fixed_costs: float, volume: float, acquisition_cost: float = 0.0, initial_investment: float = 0.0) -> dict[str, Any]:
        """Monthly figures. Pure arithmetic on the user's assumptions."""
        values = dict(price=price, variable_cost=variable_cost, fixed_costs=fixed_costs, volume=volume, acquisition_cost=acquisition_cost, initial_investment=initial_investment)
        for k, v in values.items():
            if not math.isfinite(v) or v < 0:
                raise ValueError(f"{k} doit être un nombre positif")
        if price == 0:
            raise ValueError("le prix doit être supérieur à zéro")
        margin = price - variable_cost - acquisition_cost
        profit = margin * volume - fixed_costs
        return {"inputs": values, "unit_margin": round(margin, 4), "margin_rate": round(margin / price, 4), "revenue": round(price * volume, 2), "profit": round(profit, 2),
                "break_even_units": math.ceil(round(fixed_costs / margin, 9)) if margin > 0 else None,
                "payback_months": round(initial_investment / profit, 1) if profit > 0 and initial_investment > 0 else None,
                "notice": "Calcul à partir de vos hypothèses. Ce n'est ni une prévision ni une garantie de rentabilité."}

    def scenarios(self, base: dict[str, float], spread: float = 0.2) -> dict[str, dict]:
        if not 0 < spread < 1:
            raise ValueError("écart entre 0 et 1")
        return {"prudent": self.unit_economics(**base | {"volume": base["volume"] * (1 - spread), "variable_cost": base["variable_cost"] * (1 + spread / 2)}), "central": self.unit_economics(**base),
                "favorable": self.unit_economics(**base | {"volume": base["volume"] * (1 + spread)})}

    def costs(self, lines: list[dict]) -> dict[str, Any]:
        out, total = [], {"once": 0.0, "monthly": 0.0}
        for line in lines:
            amount, kind = float(line["amount"]), line.get("kind", "once")
            if kind not in total or amount < 0:
                raise ValueError("ligne de coût invalide")
            total[kind] += amount
            out.append({"label": str(line["label"]), "amount": amount, "kind": kind})
        return {"lines": out, "once": round(total["once"], 2), "monthly": round(total["monthly"], 2), "first_year": round(total["once"] + 12 * total["monthly"], 2)}

    def competitor_grid(self, rows: list[dict]) -> dict[str, Any]:
        """rows: {name, price?, source?, criteria:{name: 1..5}}; a criterion nobody scored stays missing."""
        if not rows:
            raise ValueError("aucun concurrent fourni")
        names = sorted({c for r in rows for c in r.get("criteria", {})})
        out = []
        for r in rows:
            scores = {c: r.get("criteria", {}).get(c) for c in names}
            if any(v is not None and not 1 <= v <= 5 for v in scores.values()):
                raise ValueError("notes entre 1 et 5")
            known = [v for v in scores.values() if v is not None]
            out.append({"name": r["name"], "price": r.get("price"), "scores": scores, "average": round(sum(known) / len(known), 2) if known else None, "coverage": f"{len(known)}/{len(names)}", "source": r.get("source") or "NON SOURCÉ"})
        prices = [r["price"] for r in out if r["price"] is not None]
        return {"criteria": names, "competitors": out, "price_min": min(prices) if prices else None, "price_max": max(prices) if prices else None, "price_average": round(sum(prices) / len(prices), 2) if prices else None}

    def study(self, kind: str, topic: str, brain: Brain) -> str:
        """Markdown report from the brain's own knowledge, each item with its status and source."""
        if kind not in STUDIES:
            raise ValueError("type d'étude inconnu")
        if not topic.strip():
            raise ValueError("sujet requis")
        title, sections = STUDIES[kind]
        lines, missing = [f"# {title} — {topic}", "", "> Construit uniquement à partir des connaissances enregistrées. Aucun chiffre n'est inventé.", ""], []
        for s in sections:
            lines += [f"## {s.capitalize()}", ""]
            hits = [k for k in brain.search(f"{topic} {s}", 5) if k["coverage"] >= 0.5]
            if hits:
                lines += [f"- **[{k['status']}]** {k['content'][:500]} — _source : {k['source']}_" for k in hits]
            else:
                missing.append(s)
                lines.append(f"- {MISSING}")
            lines.append("")
        lines += ["## Données à collecter", ""] + ([f"- {m}" for m in missing] or ["- Aucune"])
        return "\n".join(lines)

    def business_plan(self, name: str, idea: str, econ: dict | None, study: str | None = None) -> str:
        e = econ or {}
        rows = [("Prix de vente", e.get("inputs", {}).get("price")), ("Marge unitaire", e.get("unit_margin")), ("Chiffre d'affaires mensuel (hypothèse)", e.get("revenue")), ("Résultat mensuel (hypothèse)", e.get("profit")), ("Seuil de rentabilité (unités)", e.get("break_even_units"))]
        table = "\n".join(f"| {k} | {v if v is not None else MISSING} |" for k, v in rows)
        return f"# Plan d'affaires — {name}\n\n## Idée\n\n{idea or MISSING}\n\n## Chiffres\n\n| Indicateur | Valeur |\n|---|---|\n{table}\n\n> {e.get('notice', 'Aucune hypothèse chiffrée fournie.')}\n\n{study or ''}\n"

    @staticmethod
    def remember(brain: Brain, title: str, data: Any) -> str:
        return brain.learn(title, dumps(data), "hypothèses de l'utilisateur", "business")
