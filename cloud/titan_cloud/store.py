"""Server storage. PostgreSQL in production; SQLite works for tests and single-user use."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    insert,
    select,
    update,
)

meta = MetaData()
items = Table("items", meta, Column("collection", String(40), primary_key=True), Column("item_id", String(120), primary_key=True), Column("version", BigInteger, nullable=False),
              Column("data", Text, nullable=False), Column("deleted", Boolean, nullable=False), Column("device", String(80), nullable=False), Column("updated_at", String(40), nullable=False), Index("items_version", "version"))
history = Table("item_history", meta, Column("collection", String(40), primary_key=True), Column("item_id", String(120), primary_key=True), Column("version", BigInteger, primary_key=True),
                Column("data", Text, nullable=False), Column("deleted", Boolean, nullable=False), Column("device", String(80), nullable=False), Column("updated_at", String(40), nullable=False))
counter = Table("counter", meta, Column("id", Integer, primary_key=True), Column("value", BigInteger, nullable=False))
missions = Table("cloud_missions", meta, Column("id", String(60), primary_key=True), Column("objective", Text, nullable=False), Column("params", Text, nullable=False), Column("status", String(30), nullable=False),
                 Column("priority", Integer, nullable=False), Column("attempts", Integer, nullable=False, default=0), Column("worker", String(80)), Column("lease_until", String(40)), Column("result", Text), Column("error", Text),
                 Column("created_at", String(40), nullable=False), Column("updated_at", String(40), nullable=False), Index("missions_queue", "status", "priority", "created_at"))
LEASE = timedelta(minutes=2)
MAX_ATTEMPTS = 3
FINAL = ("COMPLETED", "FAILED", "CANCELLED")


def stamp(delta: timedelta = timedelta()) -> str:
    return (datetime.now(UTC) + delta).isoformat(timespec="milliseconds")


class CloudStore:
    def __init__(self, url: str) -> None:
        kw: dict[str, Any] = {"connect_args": {"timeout": 15}} if url.startswith("sqlite") else {"pool_pre_ping": True}
        self.engine = create_engine(url, **kw)
        self.pg = self.engine.dialect.name == "postgresql"
        meta.create_all(self.engine)
        with self.engine.begin() as c:
            if c.execute(select(counter.c.value).where(counter.c.id == 1)).first() is None:
                c.execute(insert(counter).values(id=1, value=0))

    @staticmethod
    def _next(c: Any) -> int:
        """Version allocation is serialised by the row lock, so a reader can never skip a late commit."""
        c.execute(update(counter).where(counter.c.id == 1).values(value=counter.c.value + 1))
        return c.execute(select(counter.c.value).where(counter.c.id == 1)).scalar_one()

    # -- synchronisation ------------------------------------------------------------------------------
    def push(self, device: str, changes: list[dict]) -> list[dict]:
        out = []
        with self.engine.begin() as c:
            c.execute(update(counter).where(counter.c.id == 1).values(value=counter.c.value))  # take the lock first
            for ch in changes:
                key = (items.c.collection == ch["collection"]) & (items.c.item_id == ch["item_id"])
                cur = c.execute(select(items).where(key)).mappings().first()
                ref = {"collection": ch["collection"], "item_id": ch["item_id"]}
                current = cur["version"] if cur else 0
                data = json.dumps(ch["data"], sort_keys=True, ensure_ascii=False)
                if cur and cur["data"] == data and cur["deleted"] == ch["deleted"]:
                    out.append(ref | {"status": "ok", "version": current})  # retry of a push whose answer was lost
                    continue
                if ch["base_version"] != current:
                    out.append(ref | {"status": "conflict", "version": current, "data": json.loads(cur["data"]) if cur else None, "deleted": cur["deleted"] if cur else True})
                    continue
                v = self._next(c)
                row = {"collection": ch["collection"], "item_id": ch["item_id"], "version": v, "data": data, "deleted": ch["deleted"], "device": device, "updated_at": stamp()}
                c.execute(update(items).where(key).values(**row) if cur else insert(items).values(**row))
                c.execute(insert(history).values(**row))
                out.append(ref | {"status": "ok", "version": v})
        return out

    def pull(self, since: int, limit: int) -> dict[str, Any]:
        with self.engine.connect() as c:
            rows = c.execute(select(items).where(items.c.version > since).order_by(items.c.version).limit(limit)).mappings().all()
        return {"items": [dict(r) | {"data": json.loads(r["data"])} for r in rows], "cursor": rows[-1]["version"] if rows else since, "more": len(rows) == limit}

    def versions(self, collection: str, item_id: str) -> list[dict]:
        with self.engine.connect() as c:
            rows = c.execute(select(history).where((history.c.collection == collection) & (history.c.item_id == item_id)).order_by(history.c.version.desc()).limit(50)).mappings().all()
        return [dict(r) | {"data": json.loads(r["data"])} for r in rows]

    # -- mission queue ----------------------------------------------------------------------------------
    def enqueue(self, objective: str, params: dict, priority: int, mission_id: str | None = None) -> str:
        mid = mission_id or f"cm_{uuid4().hex[:12]}"
        with self.engine.begin() as c:
            if c.execute(select(missions.c.id).where(missions.c.id == mid)).first() is None:
                c.execute(insert(missions).values(id=mid, objective=objective, params=json.dumps(params), status="PENDING", priority=priority, attempts=0, created_at=stamp(), updated_at=stamp()))
        return mid

    def claim(self, worker: str) -> dict | None:
        """Take the next mission; a mission whose worker died (lease expired) is taken over."""
        with self.engine.begin() as c:
            if not self.pg:
                c.execute(update(counter).where(counter.c.id == 1).values(value=counter.c.value))
            c.execute(update(missions).where((missions.c.status == "RUNNING") & (missions.c.lease_until < stamp()) & (missions.c.attempts >= MAX_ATTEMPTS)).values(status="FAILED", error="trop de tentatives interrompues", updated_at=stamp()))
            q = select(missions).where((missions.c.status == "PENDING") | ((missions.c.status == "RUNNING") & (missions.c.lease_until < stamp()))).order_by(missions.c.priority, missions.c.created_at).limit(1)
            row = c.execute(q.with_for_update(skip_locked=True) if self.pg else q).mappings().first()
            if not row:
                return None
            c.execute(update(missions).where(missions.c.id == row["id"]).values(status="RUNNING", worker=worker, lease_until=stamp(LEASE), attempts=row["attempts"] + 1, updated_at=stamp()))
            return dict(row) | {"params": json.loads(row["params"]), "attempts": row["attempts"] + 1}

    def heartbeat(self, mid: str, worker: str) -> bool:
        """False when the mission was cancelled or taken over: the worker must stop."""
        with self.engine.begin() as c:
            return c.execute(update(missions).where((missions.c.id == mid) & (missions.c.worker == worker) & (missions.c.status == "RUNNING")).values(lease_until=stamp(LEASE))).rowcount == 1

    def finish(self, mid: str, worker: str, status: str, result: str | None, error: str | None) -> bool:
        with self.engine.begin() as c:
            return c.execute(update(missions).where((missions.c.id == mid) & (missions.c.worker == worker) & (missions.c.status == "RUNNING")).values(status=status, result=result, error=error, lease_until=None, updated_at=stamp())).rowcount == 1

    def release(self, mid: str, worker: str) -> None:
        with self.engine.begin() as c:
            c.execute(update(missions).where((missions.c.id == mid) & (missions.c.worker == worker) & (missions.c.status == "RUNNING")).values(status="PENDING", worker=None, lease_until=None, attempts=missions.c.attempts - 1, updated_at=stamp()))

    def cancel(self, mid: str) -> bool:
        with self.engine.begin() as c:
            return c.execute(update(missions).where((missions.c.id == mid) & missions.c.status.not_in(FINAL)).values(status="CANCELLED", updated_at=stamp())).rowcount == 1

    def list_missions(self, limit: int = 100) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(select(missions).order_by(missions.c.created_at.desc()).limit(limit)).mappings()]

    def get_mission(self, mid: str) -> dict | None:
        with self.engine.connect() as c:
            r = c.execute(select(missions).where(missions.c.id == mid)).mappings().first()
        return dict(r) if r else None

    def close(self) -> None:
        self.engine.dispose()
