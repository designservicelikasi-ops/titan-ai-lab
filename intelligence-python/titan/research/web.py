"""Polite, confined HTTP reading: no private network, robots.txt respected, bounded size."""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

USER_AGENT = "TITAN-AI-LAB/0.9 (personal research assistant)"
MAX_BYTES = 3_000_000
TEXT_TYPES = ("text/", "application/json", "application/xml", "application/xhtml")


class FetchError(RuntimeError):
    pass


@dataclass
class Page:
    url: str
    title: str
    text: str
    links: list[str]
    content_type: str


def public_host(host: str) -> None:
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as e:
        raise FetchError(f"hôte introuvable : {host}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global or ip.is_multicast:
            raise FetchError(f"adresse non publique refusée : {host}")


class WebClient:
    def __init__(self, transport: httpx.BaseTransport | None = None, check_hosts: bool = True, delay: float = 1.0, offline=lambda: False) -> None:
        self._client = httpx.Client(timeout=20, follow_redirects=False, transport=transport, headers={"User-Agent": USER_AGENT})
        self._check, self._delay, self._offline = check_hosts, delay, offline
        self._robots: dict[str, RobotFileParser | None] = {}
        self._last: dict[str, float] = {}

    def _validate(self, url: str) -> None:
        u = urlsplit(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            raise FetchError("seules les adresses http(s) sont acceptées")
        if u.username or u.password:
            raise FetchError("identifiants interdits dans l'adresse")
        if u.port not in (None, 80, 443) and self._check:
            raise FetchError("port non standard refusé")
        if self._check:
            public_host(u.hostname)

    def _get(self, url: str) -> httpx.Response:
        for _ in range(5):
            self._validate(url)
            try:
                with self._client.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    body = b""
                    for chunk in r.iter_bytes():
                        body += chunk
                        if len(body) > MAX_BYTES:
                            raise FetchError("document trop volumineux")
                    return httpx.Response(r.status_code, headers={"content-type": r.headers.get("content-type", "")}, content=body, request=httpx.Request("GET", url))
            except httpx.HTTPError as e:
                raise FetchError(f"réseau : {type(e).__name__}") from e
        raise FetchError("trop de redirections")

    def allowed(self, url: str) -> bool:
        u = urlsplit(url)
        origin = f"{u.scheme}://{u.netloc}"
        if origin not in self._robots:
            rp: RobotFileParser | None = RobotFileParser()
            r = self._get(origin + "/robots.txt")
            if r.status_code == 200:
                rp.parse(r.text.splitlines())  # type: ignore[union-attr]
            elif r.status_code in (401, 403):
                rp.disallow_all = True  # type: ignore[union-attr]
            else:
                rp = None
            self._robots[origin] = rp
        rp = self._robots[origin]
        return rp is None or rp.can_fetch(USER_AGENT, url)

    def get(self, url: str, respect_robots: bool = True) -> httpx.Response:
        if self._offline():
            raise FetchError("mode hors ligne activé")
        self._validate(url)
        if respect_robots and not self.allowed(url):
            raise FetchError("le site interdit la lecture automatique de cette page (robots.txt)")
        host = urlsplit(url).netloc
        wait = self._delay - (time.monotonic() - self._last.get(host, 0))
        if wait > 0:
            time.sleep(wait)
        self._last[host] = time.monotonic()
        r = self._get(url)
        if r.status_code >= 400:
            raise FetchError(f"HTTP {r.status_code}")
        return r

    def fetch(self, url: str) -> Page:
        r = self.get(url)
        ctype = r.headers.get("content-type", "").lower()
        if not any(t in ctype for t in TEXT_TYPES):
            raise FetchError(f"type non pris en charge : {ctype or 'inconnu'}")
        if "html" not in ctype:
            return Page(str(r.request.url), url, r.text[:200_000], [], ctype)
        return self.parse(str(r.request.url), r.text, ctype)

    @staticmethod
    def parse(url: str, html: str, ctype: str = "text/html") -> Page:
        soup = BeautifulSoup(html, "html.parser")
        for t in soup(["script", "style", "noscript", "nav", "footer", "form", "svg", "template"]):
            t.decompose()
        for t in soup.select("[hidden],[style*='display:none'],[style*='display: none']"):  # invisible text is a classic injection vector
            t.decompose()
        title = soup.title.get_text(strip=True) if soup.title else url
        links = list(dict.fromkeys(urljoin(url, a["href"]) for a in soup.find_all("a", href=True) if not a["href"].startswith(("#", "javascript:", "mailto:"))))
        text = re.sub(r"\n{3,}", "\n\n", soup.get_text("\n", strip=True))
        return Page(url, title[:200], text[:200_000], links[:200], ctype)

    def close(self) -> None:
        self._client.close()
