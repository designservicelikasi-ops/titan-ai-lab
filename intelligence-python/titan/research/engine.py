"""Research: sources are collected, quoted, compared. Nothing found on the web becomes a fact by itself."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import quote, urlsplit

from ..brains import Brain
from ..security.scan import detect_injection
from ..utils import tokens
from .web import FetchError, WebClient


class ResearchEngine:
    def __init__(self, web: WebClient) -> None:
        self.web = web

    def search(self, query: str, lang: str = "fr", limit: int = 5) -> list[dict]:
        """Encyclopaedic search through Wikipedia's public API."""
        if lang not in ("fr", "en"):
            raise ValueError("langue non prise en charge")
        url = f"https://{lang}.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit={int(limit)}&srsearch={quote(query)}"
        data = self.web.get(url, respect_robots=False).json()  # documented public API, not a crawled page
        hits = data.get("query", {}).get("search", [])
        return [{"title": h["title"], "url": f"https://{lang}.wikipedia.org/wiki/{quote(h['title'].replace(' ', '_'))}", "snippet": re.sub(r"<[^>]+>", "", h.get("snippet", ""))} for h in hits]

    def read(self, url: str, question: str = "") -> dict[str, Any]:
        page = self.web.fetch(url)
        return {"url": page.url, "title": page.title, "text": page.text, "host": urlsplit(page.url).netloc, "passages": self.passages(page.text, question) if question else [],
                "warnings": detect_injection(page.text), "links": page.links[:40]}

    @staticmethod
    def passages(text: str, question: str, limit: int = 4) -> list[str]:
        want = set(tokens(question))
        blocks = [b.strip() for b in re.split(r"\n+", text) if len(b.strip()) > 60]
        scored = sorted(((len(want & set(tokens(b))), -i, b) for i, b in enumerate(blocks)), reverse=True)
        return [b[:800] for s, _, b in scored[:limit] if s >= max(1, len(want) // 3)]

    def investigate(self, question: str, urls: list[str] | None = None, lang: str = "fr", max_sources: int = 3) -> dict[str, Any]:
        errors, sources = [], []
        targets = list(urls or [])
        if not targets:
            targets = [h["url"] for h in self.search(question, lang, max_sources)]
        for u in targets[:max_sources]:
            try:
                s = self.read(u, question)
                sources.append({k: s[k] for k in ("url", "title", "host", "passages", "warnings")})
            except FetchError as e:
                errors.append({"url": u, "error": str(e)})
        hosts = {s["host"] for s in sources if s["passages"]}
        return {"question": question, "sources": sources, "errors": errors, "independent_hosts": len(hosts),
                "status": "SOURCES MULTIPLES À COMPARER" if len(hosts) >= 2 else "SOURCE UNIQUE — NON VÉRIFIÉ" if hosts else "AUCUNE SOURCE PERTINENTE"}

    def store(self, brain: Brain, result: dict) -> list[str]:
        """Passages enter the brain UNVERIFIED with their exact source."""
        ids = []
        for s in result["sources"]:
            if s["warnings"]:
                continue  # suspicious pages are never stored
            ids += [brain.learn(f"{s['title']} — {result['question']}"[:200], p, s["url"], "research") for p in s["passages"]]
        return ids
