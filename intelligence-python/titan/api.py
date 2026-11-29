"""Local HTTP API (optional, disabled by default). Bound to 127.0.0.1, bearer token, no approval endpoint:
confirming a sensitive action stays in the user's hands, in the interface."""

from __future__ import annotations

import hmac
import secrets as pysecrets
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import __version__
from .kernel import Kernel

TOKEN = "local_api_token"


def api_token(k: Kernel) -> str:
    t = k.secrets.get(TOKEN)
    if not t:
        t = pysecrets.token_urlsafe(32)
        k.secrets.set(TOKEN, t)
    return t


class Ask(BaseModel):
    request: str = Field(min_length=1, max_length=20000)


class NewMission(BaseModel):
    objective: str = Field(min_length=1, max_length=20000)
    agent_id: str | None = None
    priority: int = Field(3, ge=1, le=5)
    budget_calls: int = Field(20, ge=0, le=500)


def create_app(k: Kernel) -> FastAPI:
    token = api_token(k)
    app = FastAPI(title="TITAN AI LAB", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, call_next: Any) -> Any:
        # DNS-rebinding protection: the Host header must be the loopback address.
        if request.headers.get("host", "").rsplit(":", 1)[0] not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse({"detail": "forbidden host"}, 403)
        return await call_next(request)

    def auth(authorization: str = Header("")) -> None:
        if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "unauthorized")

    @app.exception_handler(KeyError)
    async def missing(_: Request, e: KeyError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 404)

    @app.exception_handler(ValueError)
    async def invalid(_: Request, e: ValueError) -> JSONResponse:
        return JSONResponse({"detail": str(e)}, 422)

    g = [Depends(auth)]

    @app.get("/health")
    def health() -> dict:
        return {"status": "stopped" if k.stopped else "ok", "version": __version__}

    @app.get("/status", dependencies=g)
    def status() -> dict:
        return {"core": k.core.name, "api_available": k.api.available(), "api_reason": k.api.why_unavailable(), "usage": k.api.usage_today(), "resources": k.monitor.sample()}

    @app.get("/agents", dependencies=g)
    def agents() -> list:
        return k.agents.list()

    @app.post("/agents/{aid}/ask", dependencies=g)
    def ask(aid: str, body: Ask) -> dict:
        k.agents.get(aid)
        return k.runtime.handle(aid, body.request).as_dict()

    @app.get("/agents/{aid}/brain", dependencies=g)
    def brain(aid: str) -> dict:
        return k.evolution.agent(aid)

    @app.get("/missions", dependencies=g)
    def missions() -> list:
        return k.missions.list()

    @app.post("/missions", dependencies=g, status_code=201)
    def create(m: NewMission) -> dict:
        mid = k.missions.create(m.objective, agent_id=m.agent_id, priority=m.priority, budget_calls=m.budget_calls)
        k.missions.start(mid)
        return {"id": mid}

    @app.get("/missions/{mid}", dependencies=g)
    def mission(mid: str) -> dict:
        return k.missions.get(mid)

    @app.post("/missions/{mid}/{action}", dependencies=g)
    def act(mid: str, action: str) -> dict:
        if action not in ("pause", "resume", "cancel"):
            raise HTTPException(404, "unknown action")
        k.missions.get(mid)
        getattr(k.missions, action)(mid)
        return {"status": k.missions.get(mid)["status"]}

    @app.post("/diagnostics", dependencies=g)
    def diagnostics() -> list:
        return k.diagnostics.run()

    @app.post("/emergency-stop", dependencies=g)
    def stop() -> dict:
        return k.emergency_stop()

    return app
