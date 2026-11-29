"""Local document analysis. Every output keeps facts, estimates, hypotheses and unverified claims apart."""

from __future__ import annotations

import difflib
import re
from collections import Counter
from itertools import combinations
from typing import Any

from ..security.scan import detect_injection
from ..utils import fold, tokens

_SENT = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-ÖØ-Þ0-9«\"])|\n+")
_HYP = re.compile(r"(?i)\b(?:si |peut-être|pourrait|pourraient|hypothèse|suppos|probablement|possible|might|could|maybe|assum|likely)")
_EST = re.compile(r"(?i)\b(?:environ|estim|approximativ|près de|à peu près|prévu|prévision|objectif|around|about|approximately|forecast|expected)|~\s*\d")
_NUM = re.compile(r"(?<![\w.,])(\d{1,3}(?:[   ]\d{3})+|\d+)(?:[.,](\d+))?\s*(%|€|\$|euros?|dollars?|millions?|milliards?|km|kg|ans?|jours?|mois|heures?|personnes?|salariés?|clients?)?(?!\w)", re.IGNORECASE)
_SOURCE = re.compile(r"(?i)\b(?:selon|d'après|source|according to|d’après)\b|https?://|\[\d+\]")
_NEG = re.compile(r"(?i)\b(?:n'|ne |pas |aucun|jamais|non |sans |not |no |never )")
_ANTONYMS = [("augment", "diminu"), ("hausse", "baisse"), ("autoris", "interdi"), ("ouvert", "ferm"), ("actif", "inactif"), ("obligatoire", "facultatif"), ("gratuit", "payant"), ("increas", "decreas"), ("allowed", "forbidden")]


def sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENT.split(text) if len(s.strip()) > 2]


class DocumentAnalyzer:
    def summarize(self, text: str, count: int = 5) -> list[str]:
        sents = sentences(text)
        freq = Counter(t for s in sents for t in set(tokens(s)))
        scored = []
        for i, s in enumerate(sents):
            ts = tokens(s)
            if len(ts) >= 3:
                scored.append((sum(freq[t] for t in set(ts)) / len(ts) ** 0.5 + (1.5 if i == 0 else 0), i))
        keep = sorted(i for _, i in sorted(scored, key=lambda x: (-x[0], x[1]))[:count])
        return [sents[i] for i in keep]

    @staticmethod
    def classify(sentence: str) -> str:
        """FAIT DÉCLARÉ means 'stated with a source in the document', not 'verified by TITAN'."""
        if _HYP.search(sentence):
            return "HYPOTHÈSE"
        if _EST.search(sentence):
            return "ESTIMATION"
        if _SOURCE.search(sentence):
            return "FAIT SOURCÉ"
        return "NON VÉRIFIÉ"

    def claims(self, text: str, limit: int = 60) -> list[dict]:
        return [{"text": s, "class": self.classify(s)} for s in sentences(text) if _NUM.search(s) or _HYP.search(s) or _SOURCE.search(s)][:limit]

    @staticmethod
    def figures(sentence: str) -> list[tuple[float, str]]:
        out = []
        for m in _NUM.finditer(sentence):
            v = float(re.sub(r"[   ]", "", m.group(1)) + ("." + m.group(2) if m.group(2) else ""))
            out.append((v, stem_unit(m.group(3) or "")))
        return out

    def contradictions(self, documents: dict[str, str], cap: int = 400) -> list[dict]:
        """Heuristic: same subject, incompatible figure, negation or opposite term. To be confirmed by a human."""
        items = []
        for name, text in documents.items():
            for s in sentences(text):
                words = {t for t in tokens(s) if not t.isdigit()}
                if len(words) >= 3:
                    items.append((name, s, words, self.figures(s)))
        out = []
        for (na, sa, wa, fa), (nb, sb, wb, fb) in combinations(items[:cap], 2):
            common = wa & wb
            if len(common) < 2 or sa == sb:
                continue
            sim = len(common) / len(wa | wb)
            if sim < 0.5:
                continue
            why = None
            if len(fa) == 1 and len(fb) == 1 and fa[0][1] == fb[0][1] and fa[0][0] != fb[0][0]:
                why = f"chiffres différents : {fa[0][0]:g} / {fb[0][0]:g} {fa[0][1]}".strip()
            elif bool(_NEG.search(sa)) != bool(_NEG.search(sb)) and sim >= 0.6:
                why = "affirmation et négation"
            else:
                a, b = fold(sa), fold(sb)
                for x, y in _ANTONYMS:
                    if (x in a and y in b and y not in a) or (y in a and x in b and x not in a):
                        why = f"termes opposés : {x}… / {y}…"
                        break
            if why:
                out.append({"a": {"document": na, "text": sa}, "b": {"document": nb, "text": sb}, "reason": why, "similarity": round(sim, 2), "status": "À VÉRIFIER"})
        return sorted(out, key=lambda c: -c["similarity"])[:50]

    def ask(self, question: str, documents: dict[str, str], limit: int = 4) -> dict[str, Any]:
        """Extractive answer: exact passages with their document, or an explicit 'not found'."""
        want = set(tokens(question))
        scored = []
        for name, text in documents.items():
            sents = sentences(text)
            for i, s in enumerate(sents):
                hit = want & set(tokens(s))
                if hit:
                    scored.append((len(hit) / len(want), name, " ".join(sents[max(0, i - 1): i + 2])[:700], s))
        scored.sort(key=lambda x: -x[0])
        best = [x for x in scored if x[0] >= 0.5][:limit]
        return {"question": question, "found": bool(best), "answers": [{"document": n, "passage": p, "sentence": s, "coverage": round(c, 2), "class": self.classify(s)} for c, n, p, s in best],
                "message": "" if best else "Aucun passage ne répond à cette question dans les documents fournis."}

    def compare(self, a: str, b: str) -> dict[str, Any]:
        sa, sb = sentences(a), sentences(b)
        added, removed = [], []
        for d in difflib.ndiff(sa, sb):
            if d.startswith("+ "):
                added.append(d[2:])
            elif d.startswith("- "):
                removed.append(d[2:])
        wa, wb = re.findall(r"\w+", a.lower())[:5000], re.findall(r"\w+", b.lower())[:5000]
        return {"similarity": round(difflib.SequenceMatcher(None, wa, wb, autojunk=False).ratio(), 3), "added": added[:100], "removed": removed[:100]}

    def analyze(self, name: str, text: str) -> dict[str, Any]:
        claims = self.claims(text)
        return {"name": name, "characters": len(text), "words": len(re.findall(r"\w+", text)), "sentences": len(sentences(text)), "summary": self.summarize(text), "claims": claims, "classes": dict(Counter(c["class"] for c in claims)),
                "contradictions": self.contradictions({name: text}), "warnings": detect_injection(text)}


def stem_unit(u: str) -> str:
    u = fold(u)
    return {"euros": "€", "euro": "€", "dollars": "$", "dollar": "$"}.get(u, u.rstrip("s") if len(u) > 2 else u)
