"""Import → analyse → extract → summarise → classify → store (UNVERIFIED) → verify on evidence."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..brains import Brain
from ..documents import DocumentAnalyzer, extract
from ..intelligence_router import classify
from ..pc_control import PCControl
from ..research import ResearchEngine
from ..security.permissions import Context, Permission, PermissionEngine
from ..security.scan import detect_injection, redact

MAX_QUOTE = 600


class LearningCenter:
    def __init__(self, perms: PermissionEngine, pc: PCControl, research: ResearchEngine, analyzer: DocumentAnalyzer) -> None:
        self.perms, self.pc, self.research, self.analyzer = perms, pc, research, analyzer

    def _store(self, brain: Brain, title: str, text: str, source: str) -> dict[str, Any]:
        warnings = detect_injection(text)
        if warnings:
            return {"title": title, "source": source, "stored": [], "warnings": warnings, "status": "REFUSÉ : instructions suspectes dans le contenu", "summary": []}
        domain = classify(text[:4000])[0]
        summary = self.analyzer.summarize(text, 6)
        ids = []
        # Short excerpts with their source, not a copy of the work.
        for s in summary:
            ids.append(brain.learn(f"{title} : {s[:80]}", redact(s[:MAX_QUOTE]), source, domain))
        return {"title": title, "source": source, "stored": ids, "warnings": [], "status": "ENREGISTRÉ (NON VÉRIFIÉ)", "domain": domain, "summary": summary}

    def from_file(self, ctx: Context, brain: Brain, path: str) -> dict[str, Any]:
        """A file picked by the user in the interface is readable for this import, even outside the allowed folders."""
        self.perms.check(ctx, Permission.READ, "learn_file", path)
        p = Path(path)
        return self._store(brain, p.name, extract(p), f"fichier : {p.name}")

    def from_url(self, ctx: Context, brain: Brain, url: str) -> dict[str, Any]:
        self.perms.check(ctx, Permission.READ, "learn_url", url)
        page = self.research.read(url)
        return self._store(brain, page["title"], page["text"], page["url"])

    def from_text(self, ctx: Context, brain: Brain, title: str, text: str) -> dict[str, Any]:
        self.perms.check(ctx, Permission.ANALYZE, "learn_text", title)
        if not title.strip() or not text.strip():
            raise ValueError("titre et texte requis")
        return self._store(brain, title.strip(), text, "saisi par l'utilisateur")

    def evaluate(self, brain: Brain, limit: int = 100) -> dict[str, Any]:
        rows = brain.db.query("SELECT * FROM knowledge ORDER BY created_at DESC LIMIT :n", n=limit)
        texts = {r["id"]: r["content"] for r in rows}
        return {"total": len(rows), "by_status": {s: sum(r["status"] == s for r in rows) for s in ("VERIFIED", "UNVERIFIED", "DISPUTED", "OBSOLETE")},
                "contradictions": self.analyzer.contradictions(texts), "duplicates": brain.duplicates()}
