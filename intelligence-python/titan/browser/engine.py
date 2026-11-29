"""Playwright automation using a browser already installed (Edge on Windows, Chrome elsewhere). Started on demand, closed after use."""

from __future__ import annotations

import os
import sys
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from ..config import Paths
from ..research.web import WebClient, public_host
from ..security.permissions import Context, Permission, PermissionEngine
from ..security.scan import detect_injection
from ..utils import new_id

DANGEROUS = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".scr", ".vbs", ".js", ".jar", ".dmg", ".pkg", ".sh", ".app", ".lnk"}


class BrowserUnavailable(RuntimeError):
    pass


class BrowserEngine:
    def __init__(self, paths: Paths, perms: PermissionEngine, web: WebClient, check_hosts: bool = True) -> None:
        self.paths, self.perms, self.web, self.check = paths, perms, web, check_hosts
        self._lock = threading.Lock()  # one browser at a time on a small machine

    @staticmethod
    def installed() -> bool:
        try:
            import playwright  # noqa: F401
        except ImportError:
            return False
        return True

    @contextmanager
    def _page(self, headless: bool = True) -> Iterator[Any]:
        if not self.installed():
            raise BrowserUnavailable("module Playwright non installé (pip install titan-ai-lab[browser])")
        from playwright.sync_api import Error, sync_playwright
        with self._lock, sync_playwright() as pw:
            channels = ["msedge", "chrome", None] if os.name == "nt" else ["chrome", "chromium", None] if sys.platform == "darwin" else ["chrome", None]
            browser, error = None, ""
            for ch in channels:
                try:
                    browser = pw.chromium.launch(channel=ch, headless=headless) if ch else pw.chromium.launch(headless=headless)
                    break
                except Error as e:
                    error = str(e).splitlines()[0]
            if browser is None:
                raise BrowserUnavailable(f"aucun navigateur utilisable : {error}")
            try:
                context = browser.new_context(accept_downloads=True)
                if self.check:
                    context.route("**/*", self._guard)
                page = context.new_page()
                page.set_default_timeout(20_000)
                yield page
            finally:
                browser.close()

    def probe(self) -> str:
        """Really starts a browser and renders a local document."""
        with self._page() as page:
            page.set_content("<title>titan</title>")
            assert page.title() == "titan"
            return f"{page.context.browser.browser_type.name} {page.context.browser.version}"

    @staticmethod
    def _guard(route: Any) -> None:
        """Blocks file:// and private addresses, including those reached by redirects or scripts."""
        u = urlsplit(route.request.url)
        try:
            if u.scheme in ("data", "blob"):
                return route.continue_()
            if u.scheme not in ("http", "https", "ws", "wss"):
                raise ValueError(u.scheme)
            public_host(u.hostname or "")
        except Exception:
            return route.abort()
        return route.continue_()

    def _goto(self, page: Any, url: str) -> None:
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise ValueError("adresse http(s) attendue")
        if self.check:
            public_host(u.hostname)
            if not self.web.allowed(url):
                raise PermissionError("le site interdit l'automatisation de cette page (robots.txt)")
        page.goto(url, wait_until="domcontentloaded")

    def read(self, ctx: Context, url: str, screenshot: bool = False) -> dict[str, Any]:
        self.perms.check(ctx, Permission.READ, "browse", url)
        with self._page() as page:
            self._goto(page, url)
            text = page.inner_text("body")[:100_000]
            shot = None
            if screenshot:
                shot = self.paths.workspaces / f"{new_id('shot')}.png"
                page.screenshot(path=str(shot), full_page=False)
            links = page.eval_on_selector_all("a[href]", "els => els.slice(0,60).map(e => ({text: e.innerText.trim().slice(0,80), href: e.href}))")
            return {"url": page.url, "title": page.title(), "text": text, "links": links, "screenshot": str(shot) if shot else None, "warnings": detect_injection(text)}

    def extract(self, ctx: Context, url: str, selector: str) -> list[str]:
        self.perms.check(ctx, Permission.READ, "extract", url)
        with self._page() as page:
            self._goto(page, url)
            return [t.strip() for t in page.locator(selector).all_inner_texts()][:500]

    def compare(self, ctx: Context, urls: list[str], selector: str) -> dict[str, list[str]]:
        return {u: self.extract(ctx, u, selector) for u in urls[:6]}

    def interact(self, ctx: Context, url: str, steps: list[dict], headless: bool = True) -> dict[str, Any]:
        """steps: {do: fill|click|press|wait|check, selector, value}. Submitting data is an external action the user confirms."""
        if any(s.get("do") not in ("fill", "click", "press", "wait", "check") for s in steps):
            raise ValueError("étape inconnue")
        self.perms.check(ctx, Permission.EXTERNAL_ACTION, "publish", f"{url} : " + " > ".join(f"{s['do']} {s.get('selector', '')}" for s in steps))
        with self._page(headless) as page:
            self._goto(page, url)
            log = []
            for s in steps:
                loc = page.locator(s["selector"]).first if s.get("selector") else None
                if s["do"] == "fill":
                    loc.fill(str(s["value"]))
                elif s["do"] == "click":
                    loc.click()
                elif s["do"] == "press":
                    loc.press(str(s["value"]))
                elif s["do"] == "check":
                    if not loc.is_visible():
                        raise RuntimeError(f"élément absent : {s['selector']}")
                else:
                    page.wait_for_timeout(min(int(s.get("value", 500)), 5000))
                log.append(s["do"])
            return {"url": page.url, "title": page.title(), "text": page.inner_text("body")[:20_000], "steps": log}

    def download(self, ctx: Context, url: str, selector: str) -> Path:
        self.perms.check(ctx, Permission.CREATE, "download", url)
        with self._page() as page:
            self._goto(page, url)
            with page.expect_download() as info:
                page.locator(selector).first.click()
            d = info.value
            name = Path(d.suggested_filename).name
            if Path(name).suffix.lower() in DANGEROUS:
                d.cancel()
                raise PermissionError(f"téléchargement d'un exécutable refusé : {name}")
            dest = self.paths.workspaces / "downloads" / name
            dest.parent.mkdir(exist_ok=True)
            d.save_as(str(dest))
            return dest
