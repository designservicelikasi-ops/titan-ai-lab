"""OpenRouter gateway: catalogue, free-first selection, fallback, retry, cache, budgets, journal."""

from __future__ import annotations

import json
import logging
import random
import re
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from ..database import Database
from ..events import EventBus
from ..security.scan import redact
from ..security.secrets import SecretStore
from ..settings import Settings
from ..utils import dumps, loads, now, sha256_text

log = logging.getLogger("titan.openrouter")
BASE_URL = "https://openrouter.ai/api/v1"
SECRET_NAME = "openrouter_api_key"
CATALOG_TTL = 6 * 3600


class ApiError(RuntimeError):
    """Permanent problem with this request."""


class ApiAuthError(ApiError):
    """Missing or refused key."""


class ApiBudgetExceeded(ApiError):
    """A limit configured by the user was reached."""


class ApiUnavailable(ApiError):
    """Temporary: network, quota or provider outage. The mission should wait, not fail."""


@dataclass
class ChatResult:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost: float = 0.0
    cached: bool = False
    latency_ms: int = 0


class OpenRouter:
    def __init__(self, db: Database, secrets: SecretStore, settings: Settings, bus: EventBus, base_url: str = BASE_URL,
                 transport: httpx.BaseTransport | None = None, sleep=time.sleep) -> None:
        self.db, self.secrets, self.settings, self.bus = db, secrets, settings, bus
        self.base_url, self._sleep = base_url.rstrip("/"), sleep
        self._client = httpx.Client(timeout=httpx.Timeout(90, connect=10), transport=transport)
        self._stop = threading.Event()
        self._breaker_until = 0.0
        self._failures = 0
        self._lock = threading.Lock()

    # -- configuration -------------------------------------------------------------------------
    def set_key(self, key: str) -> None:
        key = key.strip()
        if not re.fullmatch(r"[\x21-\x7e]{16,200}", key):
            raise ValueError("format de clé invalide")
        self.secrets.set(SECRET_NAME, key)
        self._breaker_until = 0.0

    def clear_key(self) -> None:
        self.secrets.delete(SECRET_NAME)

    @property
    def configured(self) -> bool:
        return bool(self.secrets.get(SECRET_NAME))

    def available(self) -> bool:
        return self.configured and not self.settings.get("offline_mode") and not self._stop.is_set() and time.monotonic() >= self._breaker_until

    def why_unavailable(self) -> str:
        if not self.configured:
            return "aucune clé OpenRouter configurée"
        if self.settings.get("offline_mode"):
            return "mode hors ligne activé"
        if self._stop.is_set():
            return "arrêt d'urgence actif"
        if time.monotonic() < self._breaker_until:
            return f"service suspendu {int(self._breaker_until - time.monotonic())} s après des échecs répétés"
        return ""

    def stop(self) -> None:
        self._stop.set()

    def resume(self) -> None:
        self._stop.clear()

    def _headers(self) -> dict[str, str]:
        key = self.secrets.get(SECRET_NAME)
        if not key:
            raise ApiAuthError("aucune clé OpenRouter configurée")
        return {"Authorization": f"Bearer {key}", "X-Title": "TITAN AI LAB"}

    def verify(self) -> dict[str, Any]:
        """Real check of the configured key. Raises on failure."""
        try:
            r = self._client.get(f"{self.base_url}/key", headers=self._headers(), timeout=15)
        except httpx.HTTPError as e:
            raise ApiUnavailable(f"OpenRouter injoignable : {type(e).__name__}") from e
        if r.status_code in (401, 403):
            raise ApiAuthError("clé refusée par OpenRouter")
        if r.status_code != 200:
            raise ApiUnavailable(f"OpenRouter a répondu {r.status_code}")
        self._breaker_until, self._failures = 0.0, 0
        return r.json().get("data", {})

    # -- catalogue ------------------------------------------------------------------------------
    def catalog(self, refresh: bool = False) -> list[dict]:
        cached = self.settings.get_json("openrouter_catalog") or {}
        fresh = cached and time.time() - cached.get("at", 0) < CATALOG_TTL
        if (fresh and not refresh) or (self.settings.get("offline_mode") and cached):
            return cached["models"]
        try:
            r = self._client.get(f"{self.base_url}/models", timeout=20)
            r.raise_for_status()
            models = [self._model(m) for m in r.json()["data"] if "text" in (m.get("architecture") or {}).get("output_modalities", ["text"])]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            if cached:
                return cached["models"]  # an outdated catalogue beats none
            raise ApiUnavailable(f"catalogue indisponible : {type(e).__name__}") from e
        self.settings.set_json("openrouter_catalog", {"at": time.time(), "models": models})
        return models

    @staticmethod
    def _model(m: dict) -> dict:
        p = m.get("pricing") or {}

        def price(k: str) -> float:
            try:
                return float(p.get(k) or 0)
            except (TypeError, ValueError):
                return float("inf")

        pi, po = price("prompt"), price("completion")
        # Negative prices mean "variable" (automatic routers): never treat them as free.
        free = pi == 0 and po == 0 and price("request") == 0
        return {"id": m["id"], "name": m.get("name", m["id"]), "context": m.get("context_length") or 0, "prompt_price": pi, "completion_price": po, "free": free}

    def candidates(self, preferred: str = "") -> list[dict]:
        """Preferred model first, then free models, then paid ones only if the user allowed paid use."""
        models = self.catalog()
        by_id = {m["id"]: m for m in models}
        paid = bool(self.settings.get("allow_paid_models"))
        usable = [m for m in models if m["free"] or (paid and 0 <= m["prompt_price"] < 1 and m["completion_price"] >= 0)]
        usable.sort(key=lambda m: (not m["free"], m["prompt_price"] + m["completion_price"], -m["context"]))
        out = []
        for mid in [preferred, *(self.settings.get_json("fallback_models") or [])]:
            m = by_id.get(mid)
            if m and (m["free"] or paid) and m not in out:
                out.append(m)
        return out + [m for m in usable if m not in out][: int(self.settings.get("max_fallbacks"))]

    # -- budgets ----------------------------------------------------------------------------------
    def usage_today(self) -> dict[str, Any]:
        day = datetime.now(UTC).strftime("%Y-%m-%d")
        r = self.db.one("SELECT COUNT(*) AS calls, COALESCE(SUM(cost),0) AS cost, COALESCE(SUM(prompt_tokens+completion_tokens),0) AS tokens FROM api_call WHERE ts>=:d AND cached=0", d=day)
        return dict(r or {})

    def _check_budget(self, mission_id: str | None) -> None:
        u = self.usage_today()
        if u["calls"] >= int(self.settings.get("daily_call_limit")):
            raise ApiBudgetExceeded(f"limite quotidienne de {self.settings.get('daily_call_limit')} appels atteinte")
        if u["cost"] > 0 and u["cost"] >= float(self.settings.get("daily_cost_limit")):
            raise ApiBudgetExceeded(f"limite quotidienne de {self.settings.get('daily_cost_limit')} $ atteinte")
        if mission_id:
            m = self.db.one("SELECT budget_calls,calls_used FROM mission WHERE id=:i", i=mission_id)
            if m and m["calls_used"] >= m["budget_calls"]:
                raise ApiBudgetExceeded(f"budget de la mission épuisé ({m['budget_calls']} appels)")

    # -- chat --------------------------------------------------------------------------------------
    def chat(self, messages: list[dict[str, str]], *, agent_id: str, reason: str, mission_id: str | None = None, model: str = "",
             max_tokens: int = 2000, temperature: float = 0.2, use_cache: bool = True) -> ChatResult:
        if not reason.strip():
            raise ValueError("chaque appel OpenRouter doit être justifié")
        messages = [{"role": m["role"], "content": redact(m["content"])} for m in messages]
        key = sha256_text(dumps([messages, model, max_tokens, temperature]))
        if use_cache:
            hit = self.db.one("SELECT * FROM api_cache WHERE key=:k", k=key)
            if hit:
                data = loads(hit["response"], None)
                if isinstance(data, dict) and isinstance(data.get("text"), str):
                    self._journal(agent_id, mission_id, hit["model"], reason, "CACHED", cached=1)
                    return ChatResult(data["text"], hit["model"], cached=True)
                self.db.execute("DELETE FROM api_cache WHERE key=:k", k=key)  # damaged entry
        why = self.why_unavailable()
        if why:
            raise (ApiAuthError if not self.configured else ApiUnavailable)(why)
        self._check_budget(mission_id)
        cands = self.candidates(model)
        if not cands:
            raise ApiUnavailable("aucun modèle autorisé n'est disponible (modèles payants désactivés)")
        self.bus.publish("api.request", agent_id=agent_id, mission_id=mission_id, reason=reason)
        last: ApiError | None = None
        for cand in cands:
            try:
                res = self._try_model(cand["id"], messages, agent_id, mission_id, reason, max_tokens, temperature)
            except ApiAuthError:
                raise
            except ApiError as e:
                last = e
                if self._stop.is_set():
                    raise ApiUnavailable("arrêt d'urgence") from e
                continue
            with self._lock:
                self._failures = 0
            if use_cache:
                self.db.insert("api_cache", {"key": key, "model": res.model, "response": dumps({"text": res.text}), "created_at": now()}, replace=True)
            return res
        with self._lock:
            self._failures += 1
            if self._failures >= 3:
                self._breaker_until = time.monotonic() + 60
        raise ApiUnavailable(f"aucun modèle n'a répondu ; dernière erreur : {last}")

    def _try_model(self, model: str, messages: list, agent_id: str, mission_id: str | None, reason: str, max_tokens: int, temperature: float) -> ChatResult:
        attempts = int(self.settings.get("max_retries")) + 1
        delay, error = 1.0, "?"
        for attempt in range(attempts):
            self._check_budget(mission_id)
            if self._stop.is_set():
                raise ApiUnavailable("arrêt d'urgence")
            t0, wait = time.monotonic(), None
            try:
                r = self._client.post(f"{self.base_url}/chat/completions", headers=self._headers(),
                                      json={"model": model, "messages": messages, "max_tokens": max_tokens, "temperature": temperature, "usage": {"include": True}})
            except httpx.HTTPError as e:
                error = f"réseau : {type(e).__name__}"
                self._journal(agent_id, mission_id, model, reason, "ERROR", error=error, latency_ms=int((time.monotonic() - t0) * 1000))
            else:
                ms = int((time.monotonic() - t0) * 1000)
                body = loads(r.text, {}) if r.text else {}
                body = body if isinstance(body, dict) else {}
                err = body.get("error") if isinstance(body.get("error"), dict) else None
                code = int(err.get("code") or r.status_code) if err and str(err.get("code", "")).isdigit() else r.status_code
                if err and code == 200:
                    code = 502
                if code == 200:
                    choice = (body.get("choices") or [{}])[0]
                    text = ((choice.get("message") or {}).get("content") or "").strip()
                    usage = body.get("usage") or {}
                    if text:
                        res = ChatResult(text, body.get("model", model), int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0), float(usage.get("cost") or 0), latency_ms=ms)
                        self._journal(agent_id, mission_id, res.model, reason, "OK", res.prompt_tokens, res.completion_tokens, res.cost, ms)
                        return res
                    error = "réponse vide"
                    self._journal(agent_id, mission_id, model, reason, "ERROR", error=error, latency_ms=ms)
                else:
                    error = f"HTTP {code}"
                    self._journal(agent_id, mission_id, model, reason, "ERROR", error=error, latency_ms=ms)
                    if code in (401, 403):
                        raise ApiAuthError("clé refusée par OpenRouter")
                    if code not in (408, 409, 429) and code < 500:
                        raise ApiError(f"{model} : {error}")  # this model cannot serve the request: try the next one
                    try:
                        wait = float(r.headers.get("retry-after", ""))
                    except ValueError:
                        wait = None
            if attempt + 1 < attempts:
                pause = min(wait if wait is not None else delay + random.uniform(0, delay / 2), 30)
                self._sleep(pause)
                delay *= 2
        raise ApiUnavailable(f"{model} : {error}")

    def _journal(self, agent_id: str, mission_id: str | None, model: str, reason: str, status: str, pt: int = 0, ct: int = 0, cost: float = 0, latency_ms: int = 0, cached: int = 0, error: str | None = None) -> None:
        with self.db.tx():
            self.db.insert("api_call", {"ts": now(), "agent_id": agent_id, "mission_id": mission_id, "model": model, "reason": reason[:500], "status": status, "prompt_tokens": pt, "completion_tokens": ct, "cost": cost, "latency_ms": latency_ms, "cached": cached, "error": error})
            if mission_id and not cached:
                self.db.execute("UPDATE mission SET calls_used=calls_used+1 WHERE id=:i", i=mission_id)
        self.bus.publish("api.call", agent_id=agent_id, model=model, status=status, reason=reason, error=error)

    def stats(self) -> dict[str, Any]:
        r = self.db.one("""SELECT COUNT(*) AS total, COALESCE(SUM(status='OK'),0) AS ok, COALESCE(SUM(status='ERROR'),0) AS errors, COALESCE(SUM(cached),0) AS cached,
                           COALESCE(SUM(cost),0) AS cost, COALESCE(SUM(prompt_tokens+completion_tokens),0) AS tokens FROM api_call""")
        return dict(r or {})

    def close(self) -> None:
        self._client.close()


def parse_json(text: str) -> Any:
    """Read the first JSON object/array from a model reply (free models often add prose or fences)."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    for chunk in ([fence.group(1)] if fence else []) + [text]:
        dec = json.JSONDecoder(strict=False)
        for m in re.finditer(r"[{\[]", chunk):
            try:
                return dec.raw_decode(chunk[m.start():])[0]
            except ValueError:
                continue
    raise ValueError("aucun JSON valide dans la réponse du modèle")
