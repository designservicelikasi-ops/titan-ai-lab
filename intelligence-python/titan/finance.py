"""Ledger entered by the user. TITAN records and adds up; it never moves money."""

from __future__ import annotations

import math
from datetime import date
from typing import Any

from .database import Database
from .utils import new_id, now


class FinanceCenter:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, day: str, kind: str, category: str, amount: float, currency: str = "EUR", note: str = "") -> str:
        date.fromisoformat(day)
        if kind not in ("income", "expense"):
            raise ValueError("type : income ou expense")
        if not math.isfinite(amount) or amount <= 0:
            raise ValueError("montant positif requis")
        if not category.strip():
            raise ValueError("catégorie requise")
        if len(currency.strip()) != 3:
            raise ValueError("devise sur 3 lettres")
        fid = new_id("fin")
        self.db.insert("finance", {"id": fid, "day": day, "kind": kind, "category": category.strip(), "amount": round(amount, 2), "currency": currency.strip().upper(), "note": note, "created_at": now()})
        return fid

    def list(self, limit: int = 300) -> list[dict]:
        return self.db.query("SELECT * FROM finance ORDER BY day DESC, created_at DESC LIMIT :n", n=limit)

    def delete(self, fid: str) -> None:
        self.db.execute("DELETE FROM finance WHERE id=:i", i=fid)

    def summary(self) -> dict[str, dict[str, float]]:
        """Per currency: amounts in different currencies are never added together."""
        out: dict[str, dict[str, float]] = {}
        for r in self.db.query("SELECT currency, kind, SUM(amount) AS s FROM finance GROUP BY currency, kind"):
            out.setdefault(r["currency"], {"income": 0.0, "expense": 0.0})[r["kind"]] = round(r["s"], 2)
        for v in out.values():
            v["balance"] = round(v["income"] - v["expense"], 2)
        return out

    def monthly(self, currency: str) -> list[dict[str, Any]]:
        return self.db.query("SELECT substr(day,1,7) AS month, SUM(CASE WHEN kind='income' THEN amount ELSE 0 END) AS income, SUM(CASE WHEN kind='expense' THEN amount ELSE 0 END) AS expense FROM finance WHERE currency=:c GROUP BY month ORDER BY month", c=currency)
