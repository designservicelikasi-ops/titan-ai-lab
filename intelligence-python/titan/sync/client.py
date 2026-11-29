"""Differential, versioned synchronisation. The cloud is optional: every failure leaves local data untouched."""

from __future__ import annotations

import platform
from typing import Any
from urllib.parse import urlsplit

import httpx

from ..database import Database
from ..events import EventBus
from ..security.secrets import SecretStore
from ..settings import Settings
from ..utils import dumps, loads, new_id, now, sha256_text

COLUMNS = {"memory": ("id", "kind", "title", "content", "project", "created_at", "updated_at"), "finance": ("id", "day", "kind", "category", "amount", "currency", "note", "created_at"),
           "report": ("id", "kind", "title", "period_start", "period_end", "markdown", "data", "created_at")}
TOKEN = "cloud_token"
BATCH = 100


class CloudError(RuntimeError):
    pass


class CloudClient:
    def __init__(self, db: Database, secrets: SecretStore, settings: Settings, bus: EventBus, transport: httpx.BaseTransport | None = None) -> None:
        self.db, self.secrets, self.settings, self.bus = db, secrets, settings, bus
        self._client = httpx.Client(timeout=20, transport=transport)

    # -- configuration --------------------------------------------------------------------------------
    def configure(self, url: str, token: str) -> None:
        url = url.strip().rstrip("/")
        u = urlsplit(url)
        if u.scheme != "https" and not (u.scheme == "http" and u.hostname in ("localhost", "127.0.0.1", "testserver")):
            raise ValueError("une adresse https:// est requise")
        if len(token.strip()) < 24:
            raise ValueError("jeton trop court")
        self.secrets.set(TOKEN, token.strip())
        self.settings.set("cloud_url", url)

    @property
    def configured(self) -> bool:
        return bool(self.settings.get("cloud_url") and self.secrets.get(TOKEN))

    def disconnect(self) -> None:
        self.secrets.delete(TOKEN)
        self.settings.set("cloud_url", "")

    @property
    def device(self) -> str:
        d = self.settings.get_json("device_id")
        if not d:
            d = f"{platform.system().lower()}-{new_id('dev')}"
            self.settings.set_json("device_id", d)
        return d

    def _request(self, method: str, path: str, **kw: Any) -> dict:
        if not self.configured:
            raise CloudError("cloud non configuré")
        if self.settings.get("offline_mode"):
            raise CloudError("mode hors ligne activé")
        try:
            r = self._client.request(method, self.settings.get("cloud_url") + path, headers={"Authorization": f"Bearer {self.secrets.get(TOKEN)}"}, **kw)
        except httpx.HTTPError as e:
            raise CloudError(f"cloud injoignable : {type(e).__name__}") from e
        if r.status_code == 401:
            raise CloudError("jeton refusé par le serveur")
        if r.status_code >= 400:
            raise CloudError(f"le serveur a répondu {r.status_code}")
        return r.json()

    def check(self) -> bool:
        self._request("GET", "/sync/pull?since=0&limit=1")
        return True

    # -- synchronisation --------------------------------------------------------------------------------
    @staticmethod
    def _hash(data: dict) -> str:
        return sha256_text(dumps(data))

    def _local(self, col: str, item: str) -> dict | None:
        return self.db.one(f"SELECT {','.join(COLUMNS[col])} FROM {col} WHERE id=:i", i=item)

    def _apply(self, col: str, item: str, data: dict, deleted: bool, version: int) -> None:
        with self.db.tx():
            self.db.execute(f"DELETE FROM {col} WHERE id=:i", i=item)
            if not deleted:
                self.db.insert(col, {k: data.get(k) for k in COLUMNS[col]})
            self._state(col, item, None if deleted else {k: data.get(k) for k in COLUMNS[col]}, version)

    def _state(self, col: str, item: str, data: dict | None, version: int) -> None:
        self.db.insert("sync_state", {"collection": col, "item_id": item, "local_hash": self._hash(data) if data is not None else "", "base_version": version}, replace=True)

    def _changes(self) -> list[dict]:
        out = []
        blocked = {(c["collection"], c["item_id"]) for c in self.conflicts()}
        for col, cols in COLUMNS.items():
            state = {s["item_id"]: s for s in self.db.query("SELECT * FROM sync_state WHERE collection=:c", c=col)}
            rows = {r["id"]: r for r in self.db.query(f"SELECT {','.join(cols)} FROM {col}")}
            for i, r in rows.items():
                s = state.get(i)
                if (col, i) not in blocked and (s is None or s["local_hash"] != self._hash(r)):
                    out.append({"collection": col, "item_id": i, "base_version": s["base_version"] if s else 0, "data": r, "deleted": False})
            for i, s in state.items():
                if i not in rows and s["local_hash"] and (col, i) not in blocked:
                    out.append({"collection": col, "item_id": i, "base_version": s["base_version"], "data": {}, "deleted": True})
        return out

    def _conflict(self, col: str, item: str, local: dict | None, remote: dict | None, deleted: bool, version: int) -> None:
        with self.db.tx():
            self.db.execute("DELETE FROM sync_conflict WHERE collection=:c AND item_id=:i AND status='OPEN'", c=col, i=item)
            self.db.insert("sync_conflict", {"collection": col, "item_id": item, "local": dumps(local), "remote": dumps({"data": remote, "deleted": deleted}), "remote_version": version, "created_at": now()})

    def sync(self) -> dict[str, int]:
        """Pull then push. The cursor moves with each applied page, so an interrupted run resumes cleanly."""
        stats = {"pulled": 0, "pushed": 0, "conflicts": 0}
        backed_up = False
        while True:
            cursor = self.settings.get_json("sync_cursor") or 0
            page = self._request("GET", f"/sync/pull?since={cursor}&limit={BATCH}")
            if page["items"] and not backed_up and self.db.backup_dir:
                self.db.backup()
                backed_up = True
            with self.db.tx():
                for it in page["items"]:
                    col, item = it["collection"], it["item_id"]
                    if col not in COLUMNS:
                        continue
                    s = self.db.one("SELECT * FROM sync_state WHERE collection=:c AND item_id=:i", c=col, i=item)
                    if s and s["base_version"] >= it["version"]:
                        continue
                    local = self._local(col, item)
                    known = s["local_hash"] if s else ""
                    mine = self._hash(local) if local else ""
                    theirs = "" if it["deleted"] else self._hash({k: it["data"].get(k) for k in COLUMNS[col]})
                    if mine == known or mine == theirs:
                        self._apply(col, item, it["data"], it["deleted"], it["version"])
                        stats["pulled"] += 1
                    else:
                        self._conflict(col, item, local, it["data"], it["deleted"], it["version"])
                        stats["conflicts"] += 1
                self.settings.set_json("sync_cursor", page["cursor"])
            if not page["more"]:
                break
        changes = self._changes()
        for n in range(0, len(changes), BATCH):
            batch = changes[n:n + BATCH]
            res = self._request("POST", "/sync/push", json={"device": self.device, "changes": batch})["results"]
            for ch, r in zip(batch, res, strict=True):
                if r["status"] == "ok":
                    self._state(ch["collection"], ch["item_id"], None if ch["deleted"] else ch["data"], r["version"])
                    stats["pushed"] += 1
                else:
                    self._conflict(ch["collection"], ch["item_id"], None if ch["deleted"] else ch["data"], r["data"], r["deleted"], r["version"])
                    stats["conflicts"] += 1
        self.settings.set_json("last_sync", now())
        self.bus.publish("cloud.synced", **stats)
        return stats

    def conflicts(self) -> list[dict]:
        return [c | {"local": loads(c["local"]), "remote": loads(c["remote"])} for c in self.db.query("SELECT * FROM sync_conflict WHERE status='OPEN' ORDER BY id")]

    def resolve(self, conflict_id: int, keep: str) -> None:
        c = next((x for x in self.conflicts() if x["id"] == conflict_id), None)
        if not c:
            raise KeyError(conflict_id)
        if keep not in ("local", "remote"):
            raise ValueError("keep: local ou remote")
        with self.db.tx():
            if keep == "remote":
                self._apply(c["collection"], c["item_id"], c["remote"]["data"] or {}, c["remote"]["deleted"], c["remote_version"])
            else:  # rebase: the local value will be pushed on top of the remote version
                self.db.insert("sync_state", {"collection": c["collection"], "item_id": c["item_id"], "local_hash": "rebase", "base_version": c["remote_version"]}, replace=True)
            self.db.execute("UPDATE sync_conflict SET status=:s WHERE id=:i", s=f"KEPT_{keep.upper()}", i=conflict_id)

    # -- cloud missions ------------------------------------------------------------------------------------
    def submit(self, objective: str, priority: int = 3, budget_calls: int = 20) -> str:
        return self._request("POST", "/missions", json={"objective": objective, "priority": priority, "params": {"budget_calls": budget_calls}})["id"]

    def missions(self) -> list[dict]:
        return self._request("GET", "/missions")["missions"]

    def cancel(self, mid: str) -> bool:
        return self._request("POST", f"/missions/{mid}/cancel")["cancelled"]

    def close(self) -> None:
        self._client.close()
