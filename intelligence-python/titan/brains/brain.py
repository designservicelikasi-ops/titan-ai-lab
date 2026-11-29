"""One SQLite file per agent: Knowledge, Experience, Skill and Strategic compartments."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..database import BRAIN_MIGRATIONS, Database
from ..events import EventBus
from ..utils import dumps, fts_query, new_id, now, sha256_text, tokens

COMPARTMENTS = ("knowledge", "experience", "skill", "strategy")
VERIFY_METHODS = {"user", "test", "cross_source"}


class Brain:
    def __init__(self, agent_id: str, path: Path, backup_dir: Path, bus: EventBus) -> None:
        self.agent_id, self.bus = agent_id, bus
        self.db = Database(path, BRAIN_MIGRATIONS, backup_dir)

    # -- Knowledge ----------------------------------------------------------------------------
    def learn(self, title: str, content: str, source: str, domain: str = "general", confidence: float = 0.3, expires_in_days: int | None = None, origin_agent: str | None = None) -> str:
        """New information always enters as UNVERIFIED, with its source."""
        content, title = content.strip(), title.strip()
        if not content or not title or not source.strip():
            raise ValueError("title, content and source are required")
        digest = sha256_text(" ".join(content.lower().split()))
        with self.db.tx():
            existing = self.db.one("SELECT id,source FROM knowledge WHERE content_hash=:h", h=digest)
            if existing:
                sources = existing["source"].split(" | ")
                if source not in sources:
                    self.db.update("knowledge", "id", existing["id"], {"source": " | ".join([*sources, source]), "updated_at": now()})
                return existing["id"]
            kid = new_id("kn")
            expires = (datetime.now(UTC) + timedelta(days=expires_in_days)).isoformat() if expires_in_days else None
            self.db.insert("knowledge", {"id": kid, "title": title[:200], "content": content, "domain": domain, "source": source, "confidence": min(max(confidence, 0.0), 0.6),
                                         "origin_agent": origin_agent or self.agent_id, "content_hash": digest, "created_at": now(), "updated_at": now(), "expires_at": expires})
        self.bus.publish("brain.knowledge", agent_id=self.agent_id, id=kid, title=title)
        return kid

    def verify(self, kid: str, method: str, evidence: str) -> None:
        """Only a user, an executed test or two independent sources can turn information into a fact."""
        if method not in VERIFY_METHODS:
            raise ValueError(f"unknown verification method {method}")
        if not evidence.strip():
            raise ValueError("evidence is required")
        row = self.db.one("SELECT * FROM knowledge WHERE id=:i", i=kid)
        if not row:
            raise KeyError(kid)
        if method == "cross_source":
            origins = {urlsplit(s).netloc or s for s in row["source"].split(" | ")}
            if len(origins) < 2:
                raise ValueError("cross_source requires at least two independent sources")
        self.db.update("knowledge", "id", kid, {"status": "VERIFIED", "confidence": {"test": 0.95, "user": 0.9, "cross_source": 0.8}[method],
                                                "verified_by": f"{method}: {evidence}"[:500], "updated_at": now()})
        self.bus.publish("brain.verified", agent_id=self.agent_id, id=kid)

    def set_status(self, kid: str, status: str, reason: str) -> None:
        if status == "VERIFIED":
            raise ValueError("use verify()")
        self.db.update("knowledge", "id", kid, {"status": status, "confidence": 0.1, "verified_by": reason[:500], "updated_at": now()})

    def link(self, src: str, dst: str, relation: str) -> None:
        self.db.insert("knowledge_links", {"src": src, "dst": dst, "relation": relation}, replace=True)

    def links(self, kid: str) -> list[dict]:
        return self.db.query("SELECT l.relation, k.id, k.title FROM knowledge_links l JOIN knowledge k ON k.id=l.dst WHERE l.src=:i", i=kid)

    def search(self, query: str, limit: int = 8, statuses: tuple[str, ...] = ("VERIFIED", "UNVERIFIED")) -> list[dict]:
        q = fts_query(query)
        if not q:
            return []
        rows = self.db.query("SELECT k.* FROM knowledge_fts f JOIN knowledge k ON k.rowid=f.rowid WHERE knowledge_fts MATCH :q ORDER BY bm25(knowledge_fts,3.0,1.0) LIMIT :n", q=q, n=limit * 4)
        wanted = set(tokens(query))
        out = []
        for r in rows:
            if r["status"] not in statuses or (r["expires_at"] and r["expires_at"] < now()):
                continue
            have = set(tokens(r["title"] + " " + r["content"]))
            r["coverage"] = len(wanted & have) / len(wanted) if wanted else 0.0
            r["title_coverage"] = len(wanted & set(tokens(r["title"]))) / len(wanted) if wanted else 0.0
            out.append(r)
        return sorted(out, key=lambda r: (-r["coverage"], r["status"] != "VERIFIED"))[:limit]

    def delete_knowledge(self, kid: str) -> None:
        self.db.execute("DELETE FROM knowledge WHERE id=:i", i=kid)

    # -- Experience ---------------------------------------------------------------------------
    def record(self, task: str, domain: str, mode: str, outcome: str, **kw: Any) -> str:
        eid = new_id("xp")
        fields = ("error", "solution", "decision", "duration_ms", "api_calls", "api_calls_avoided", "quality", "skill_id", "mission_id")
        unknown = set(kw) - set(fields)
        if unknown:
            raise TypeError(f"unknown experience fields: {unknown}")
        self.db.insert("experience", {"id": eid, "task": task[:2000], "domain": domain, "mode": mode, "outcome": outcome, "created_at": now(), **kw})
        self.bus.publish("brain.experience", agent_id=self.agent_id, id=eid, outcome=outcome)
        return eid

    def recall(self, query: str, limit: int = 5) -> list[dict]:
        q = fts_query(query)
        if not q:
            return []
        return self.db.query("SELECT e.* FROM experience_fts f JOIN experience e ON e.rowid=f.rowid WHERE experience_fts MATCH :q ORDER BY bm25(experience_fts) LIMIT :n", q=q, n=limit)

    # -- Skills (files are managed by the Skill Factory) ------------------------------------------
    def skills(self, status: str | None = None) -> list[dict]:
        if status:
            return self.db.query("SELECT * FROM skill WHERE status=:s ORDER BY name", s=status)
        return self.db.query("SELECT * FROM skill ORDER BY name")

    def skill(self, skill_id: str) -> dict | None:
        return self.db.one("SELECT * FROM skill WHERE id=:i", i=skill_id)

    def find_skills(self, query: str, limit: int = 10) -> list[dict]:
        q = fts_query(query)
        if not q:
            return []
        return self.db.query("SELECT s.* FROM skill_fts f JOIN skill s ON s.rowid=f.rowid WHERE skill_fts MATCH :q ORDER BY bm25(skill_fts) LIMIT :n", q=q, n=limit)

    # -- Strategies ---------------------------------------------------------------------------
    def add_strategy(self, name: str, situation: str, method: str, domain: str, source: str) -> str:
        existing = self.db.one("SELECT id FROM strategy WHERE name=:n AND domain=:d", n=name, d=domain)
        if existing:
            self.db.update("strategy", "id", existing["id"], {"situation": situation, "method": method, "updated_at": now()})
            return existing["id"]
        sid = new_id("st")
        self.db.insert("strategy", {"id": sid, "name": name, "situation": situation, "method": method, "domain": domain, "origin_agent": self.agent_id, "source": source, "created_at": now(), "updated_at": now()})
        return sid

    def strategies(self, query: str = "", limit: int = 20) -> list[dict]:
        q = fts_query(query)
        if q:
            return self.db.query("SELECT s.* FROM strategy_fts f JOIN strategy s ON s.rowid=f.rowid WHERE strategy_fts MATCH :q ORDER BY bm25(strategy_fts) LIMIT :n", q=q, n=limit)
        return self.db.query("SELECT * FROM strategy ORDER BY wins DESC, uses DESC LIMIT :n", n=limit) if not query else []

    def strategy_result(self, sid: str, won: bool) -> None:
        self.db.execute("UPDATE strategy SET uses=uses+1, wins=wins+:w, updated_at=:t WHERE id=:i", w=int(won), t=now(), i=sid)

    # -- Sharing ------------------------------------------------------------------------------
    def share_knowledge(self, kid: str, other: Brain) -> str:
        """Only verified knowledge is shared; provenance and verification travel with it."""
        row = self.db.one("SELECT * FROM knowledge WHERE id=:i", i=kid)
        if not row:
            raise KeyError(kid)
        if row["status"] != "VERIFIED":
            raise ValueError("only verified knowledge can be shared")
        existing = other.db.one("SELECT id FROM knowledge WHERE content_hash=:h", h=row["content_hash"])
        values = {k: row[k] for k in ("title", "content", "domain", "status", "confidence", "source", "origin_agent", "content_hash", "verified_by", "expires_at")}
        if existing:
            other.db.update("knowledge", "id", existing["id"], {"status": "VERIFIED", "confidence": row["confidence"], "verified_by": row["verified_by"], "updated_at": now()})
            return existing["id"]
        new = new_id("kn")
        other.db.insert("knowledge", {"id": new, **values, "created_at": now(), "updated_at": now()})
        return new

    # -- Statistics and maintenance ---------------------------------------------------------------
    def stats(self) -> dict[str, Any]:
        s = self.db.scalar
        runs, ok = s("SELECT COUNT(*) FROM experience"), s("SELECT COUNT(*) FROM experience WHERE outcome='SUCCESS'")
        avoided, calls = s("SELECT COALESCE(SUM(api_calls_avoided),0) FROM experience"), s("SELECT COALESCE(SUM(api_calls),0) FROM experience")
        ext = s("SELECT AVG(duration_ms) FROM experience WHERE api_calls>0 AND outcome='SUCCESS'")
        loc = s("SELECT AVG(duration_ms) FROM experience WHERE mode='INTERNAL' AND outcome='SUCCESS'")
        n_loc = s("SELECT COUNT(*) FROM experience WHERE mode='INTERNAL' AND outcome='SUCCESS'")
        return {
            "agent_id": self.agent_id,
            "knowledge": s("SELECT COUNT(*) FROM knowledge"), "knowledge_verified": s("SELECT COUNT(*) FROM knowledge WHERE status='VERIFIED'"),
            "skills": s("SELECT COUNT(*) FROM skill"), "skills_validated": s("SELECT COUNT(*) FROM skill WHERE status='VALIDATED'"),
            "skills_disabled": s("SELECT COUNT(*) FROM skill WHERE status='DISABLED'"), "skills_reused": s("SELECT COUNT(*) FROM skill WHERE uses>0"),
            "skill_uses": s("SELECT COALESCE(SUM(uses),0) FROM skill"),
            "experiences": runs, "successes": ok, "failures": s("SELECT COUNT(*) FROM experience WHERE outcome='FAILURE'"),
            "success_rate": ok / runs if runs else None,
            "api_calls": calls, "api_calls_avoided": avoided, "tasks_without_api": s("SELECT COUNT(*) FROM experience WHERE api_calls=0 AND outcome='SUCCESS'"),
            # Only claimed when both sides were measured.
            "time_saved_ms": max(0, int((ext - loc) * n_loc)) if ext is not None and loc is not None else None,
            "errors_corrected": s("SELECT COUNT(*) FROM experience WHERE error IS NOT NULL AND solution IS NOT NULL AND outcome='SUCCESS'"),
            "quality": s("SELECT AVG(quality) FROM experience WHERE quality IS NOT NULL"),
            "strategies": s("SELECT COUNT(*) FROM strategy"), "healthy": self.db.integrity_ok(),
        }

    def timeline(self, days: int = 30) -> list[dict]:
        since = (datetime.now(UTC) - timedelta(days=days)).isoformat()
        return self.db.query("""SELECT substr(created_at,1,10) AS day, COUNT(*) AS tasks, SUM(outcome='SUCCESS') AS successes, SUM(api_calls) AS api_calls,
                                SUM(api_calls_avoided) AS avoided FROM experience WHERE created_at>=:s GROUP BY day ORDER BY day""", s=since)

    def duplicates(self, threshold: float = 0.85, cap: int = 400) -> list[tuple[str, str, float]]:
        rows = self.db.query("SELECT id,title,content FROM knowledge ORDER BY created_at DESC LIMIT :c", c=cap)
        sets = [(r["id"], set(tokens(r["title"] + " " + r["content"]))) for r in rows]
        out = []
        for i, (a, sa) in enumerate(sets):
            for b, sb in sets[i + 1:]:
                if len(sa) < 4 or len(sb) < 4:
                    continue
                j = len(sa & sb) / len(sa | sb)
                if j >= threshold:
                    out.append((a, b, round(j, 3)))
        return out

    def expire(self) -> int:
        return self.db.execute("UPDATE knowledge SET status='OBSOLETE', updated_at=:t WHERE expires_at IS NOT NULL AND expires_at<:t AND status<>'OBSOLETE'", t=now())

    def export(self) -> dict[str, Any]:
        return {"agent_id": self.agent_id, "exported_at": now(), **{c: self.db.query(f"SELECT * FROM {c}") for c in COMPARTMENTS}}

    def export_json(self) -> str:
        return dumps(self.export())


class BrainRegistry:
    """Opens brains lazily: an idle agent costs no memory."""

    def __init__(self, folder: Path, backups: Path, bus: EventBus) -> None:
        self.folder, self.backups, self.bus = folder, backups, bus
        self._open: dict[str, Brain] = {}
        self._lock = threading.RLock()

    def get(self, agent_id: str) -> Brain:
        with self._lock:
            if agent_id not in self._open:
                if not agent_id.replace("-", "").replace("_", "").isalnum():
                    raise ValueError("invalid agent id")
                self._open[agent_id] = Brain(agent_id, self.folder / f"{agent_id}.db", self.backups / "brains", self.bus)
            return self._open[agent_id]

    def backup_all(self) -> list[Path]:
        return [self.get(p.stem).db.backup() for p in sorted(self.folder.glob("*.db"))]

    def close(self) -> None:
        with self._lock:
            for b in self._open.values():
                b.db.close()
            self._open.clear()
