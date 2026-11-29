"""Continuity memory (projects, preferences) and the assistant's chosen name."""

from __future__ import annotations

import secrets
from typing import Any

from ..database import Database
from ..openrouter import ApiError, OpenRouter
from ..openrouter.client import parse_json
from ..utils import dumps, fts_query, loads, new_id, now

KINDS = ("preference", "project", "fact", "note")
NAMES = [("Astéria", "il évoque une étoile-repère : je veux servir de point fixe à tes projets"), ("Calypse", "il évoque ce qui se dévoile : mon rôle est d'éclairer ce qui est caché dans les données"),
         ("Orion", "c'est une constellation facile à retrouver, comme je veux l'être dans ton travail"), ("Séléné", "il évoque une lumière calme : je préfère la précision à l'emphase"),
         ("Thémis", "il évoque l'équilibre : je pèse les preuves avant de conclure"), ("Nova", "il évoque un nouveau départ, et je progresse à chaque mission")]


def choose_name(api: OpenRouter | None = None) -> tuple[str, str, str]:
    """Returns (name, short reason, origin)."""
    if api is not None and api.available():
        try:
            r = api.chat([{"role": "user", "content": "Tu es un assistant logiciel. Choisis-toi un prénom original (un mot, 3 à 12 lettres) et explique en une phrase. N'affirme pas avoir une conscience ou des émotions. JSON : {\"name\": \"...\", \"reason\": \"...\"}"}],
                         agent_id="titan-three", reason="premier démarrage : choix du nom de l'assistant", max_tokens=150, use_cache=False)
            d = parse_json(r.text)
            name = str(d["name"]).strip()
            if name.isalpha() and 3 <= len(name) <= 12:
                return name, str(d["reason"]).strip()[:300], "modèle externe"
        except (ApiError, ValueError, KeyError, TypeError):
            pass
    name, reason = secrets.choice(NAMES)
    return name, reason, "choix local"


class MemoryStore:
    def __init__(self, db: Database) -> None:
        self.db = db

    def add(self, title: str, content: str, kind: str = "note", project: str = "") -> str:
        if kind not in KINDS:
            raise ValueError("type de souvenir inconnu")
        if not title.strip() or not content.strip():
            raise ValueError("titre et contenu requis")
        mid = new_id("mem")
        self.db.insert("memory", {"id": mid, "kind": kind, "title": title.strip()[:200], "content": content.strip(), "project": project.strip(), "created_at": now(), "updated_at": now()})
        return mid

    def update(self, mid: str, title: str, content: str) -> None:
        if not title.strip() or not content.strip():
            raise ValueError("titre et contenu requis")
        if not self.db.update("memory", "id", mid, {"title": title.strip(), "content": content.strip(), "updated_at": now()}):
            raise KeyError(mid)

    def search(self, query: str = "", kind: str | None = None, limit: int = 200) -> list[dict]:
        q = fts_query(query)
        if q:
            rows = self.db.query("SELECT m.* FROM memory_fts f JOIN memory m ON m.rowid=f.rowid WHERE memory_fts MATCH :q ORDER BY bm25(memory_fts,3.0,1.0) LIMIT :n", q=q, n=limit)
        else:
            rows = [] if query.strip() else self.db.query("SELECT * FROM memory ORDER BY updated_at DESC LIMIT :n", n=limit)
        return [r for r in rows if kind is None or r["kind"] == kind]

    def delete(self, mid: str) -> None:
        if not self.db.execute("DELETE FROM memory WHERE id=:i", i=mid):
            raise KeyError(mid)

    def delete_all(self) -> int:
        return self.db.execute("DELETE FROM memory")

    def export(self) -> str:
        return dumps({"format": "titan-memory-1", "exported_at": now(), "items": self.db.query("SELECT * FROM memory ORDER BY created_at")})

    def restore(self, text: str) -> int:
        data: Any = loads(text)
        if not isinstance(data, dict) or data.get("format") != "titan-memory-1" or not isinstance(data.get("items"), list):
            raise ValueError("fichier de mémoire non reconnu")
        n = 0
        with self.db.tx():
            for i in data["items"]:
                if i.get("kind") not in KINDS or not i.get("id") or not i.get("title") or not i.get("content"):
                    raise ValueError("élément de mémoire invalide : aucune modification effectuée")
                if not self.db.one("SELECT 1 AS x FROM memory WHERE id=:i", i=i["id"]):
                    self.db.insert("memory", {k: str(i.get(k) or "") for k in ("id", "kind", "title", "content", "project", "created_at", "updated_at")})
                    n += 1
        return n
