"""HTTP API. Run: uvicorn titan_cloud.server:from_env --factory (behind HTTPS)."""

from __future__ import annotations

import hmac
import os
from typing import Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from .store import CloudStore

Collection = Literal["memory", "finance", "report"]


class Change(BaseModel):
    collection: Collection
    item_id: str = Field(min_length=1, max_length=120)
    base_version: int = Field(ge=0)
    data: dict[str, Any]
    deleted: bool = False


class Push(BaseModel):
    device: str = Field(min_length=1, max_length=80)
    changes: list[Change] = Field(max_length=500)


class NewMission(BaseModel):
    objective: str = Field(min_length=1, max_length=20000)
    params: dict[str, Any] = {}
    priority: int = Field(3, ge=1, le=5)
    id: str | None = Field(None, max_length=60)


def create_app(store: CloudStore, token: str) -> FastAPI:
    if len(token) < 24:
        raise ValueError("TITAN_CLOUD_TOKEN doit contenir au moins 24 caractères")
    app = FastAPI(title="TITAN Cloud", docs_url=None, redoc_url=None, openapi_url=None)

    def auth(authorization: str = Header("")) -> None:
        if not hmac.compare_digest(authorization.encode(), f"Bearer {token}".encode()):
            raise HTTPException(401, "unauthorized")

    guard = [Depends(auth)]

    @app.get("/health")
    def health() -> dict:
        return {"status": "ok"}

    @app.post("/sync/push", dependencies=guard)
    def push(p: Push) -> dict:
        return {"results": store.push(p.device, [c.model_dump() for c in p.changes])}

    @app.get("/sync/pull", dependencies=guard)
    def pull(since: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=500)) -> dict:
        return store.pull(since, limit)

    @app.get("/sync/versions/{collection}/{item_id}", dependencies=guard)
    def versions(collection: Collection, item_id: str) -> dict:
        return {"versions": store.versions(collection, item_id)}

    @app.post("/missions", dependencies=guard, status_code=201)
    def create(m: NewMission) -> dict:
        return {"id": store.enqueue(m.objective, m.params, m.priority, m.id)}

    @app.get("/missions", dependencies=guard)
    def missions() -> dict:
        return {"missions": store.list_missions()}

    @app.get("/missions/{mid}", dependencies=guard)
    def mission(mid: str) -> dict:
        m = store.get_mission(mid)
        if not m:
            raise HTTPException(404, "unknown mission")
        return m

    @app.post("/missions/{mid}/cancel", dependencies=guard)
    def cancel(mid: str) -> dict:
        return {"cancelled": store.cancel(mid)}

    return app


def from_env() -> FastAPI:
    return create_app(CloudStore(os.environ["DATABASE_URL"]), os.environ["TITAN_CLOUD_TOKEN"])
