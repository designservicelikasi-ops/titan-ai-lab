"""Thin, explicit layer over SQLAlchemy Core + SQLite (WAL, FTS5, migrations, backups)."""

from __future__ import annotations

import shutil
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, create_engine, event, text
from sqlalchemy.pool import QueuePool

from ..utils import now

Migration = tuple[int, str, list[str]]


class DatabaseCorrupt(RuntimeError):
    pass


class Database:
    def __init__(self, path: Path, migrations: list[Migration], backup_dir: Path | None = None) -> None:
        self.path = Path(path)
        self.migrations = migrations
        self.backup_dir = backup_dir
        self.recovered_from: Path | None = None
        self._write_lock = threading.RLock()
        self._local = threading.local()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if self.path.exists() and not self._healthy(self.path):
            self._recover()
        self._open()
        self.migrate()

    # -- opening and recovery -------------------------------------------------------------
    def _open(self) -> None:
        self.engine = create_engine(f"sqlite:///{self.path.as_posix()}", poolclass=QueuePool, pool_size=4, max_overflow=12,
                                    connect_args={"check_same_thread": False, "timeout": 15})

        @event.listens_for(self.engine, "connect")
        def _setup(dbapi: sqlite3.Connection, _: Any) -> None:
            dbapi.isolation_level = None  # transactions are opened explicitly below
            cur = dbapi.cursor()
            for pragma in ("journal_mode=WAL", "synchronous=NORMAL", "foreign_keys=ON", "busy_timeout=15000", "cache_size=-4000"):
                cur.execute(f"PRAGMA {pragma}")
            cur.close()

    @staticmethod
    def _healthy(path: Path) -> bool:
        try:
            con = sqlite3.connect(path)
            try:
                return con.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            finally:
                con.close()
        except sqlite3.DatabaseError:
            return False

    def _recover(self) -> None:
        """Keep the damaged file aside and restore the newest healthy backup."""
        stamp = now().replace(":", "").replace("+", "_")
        for suffix in ("-wal", "-shm"):
            Path(f"{self.path}{suffix}").unlink(missing_ok=True)
        self.path.rename(self.path.with_name(f"{self.path.name}.corrupt-{stamp}"))
        for backup in self.list_backups():
            if self._healthy(backup):
                shutil.copy2(backup, self.path)
                self.recovered_from = backup
                return

    def migrate(self) -> int:
        with self.tx() as c:
            c.execute(text("CREATE TABLE IF NOT EXISTS schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)"))
        current = self.version()
        newest = max((m[0] for m in self.migrations), default=0)
        if current > newest:
            raise RuntimeError(f"database {self.path.name} is at version {current}, newer than this application ({newest})")
        for version, name, statements in sorted(self.migrations):
            if version <= current:
                continue
            with self.tx() as c:
                for s in statements:
                    c.exec_driver_sql(s)
                c.execute(text("INSERT INTO schema_migrations VALUES(:v,:n,:t)"), {"v": version, "n": name, "t": now()})
        return self.version()

    def version(self) -> int:
        return self.scalar("SELECT COALESCE(MAX(version),0) FROM schema_migrations")

    # -- access ---------------------------------------------------------------------------
    @contextmanager
    def tx(self) -> Iterator[Connection]:
        """Write transaction; re-entrant in a thread (inner blocks join the outer transaction)."""
        active = getattr(self._local, "conn", None)
        if active is not None:
            yield active
            return
        with self._write_lock, self.engine.connect() as conn:
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            self._local.conn = conn
            try:
                yield conn
                conn.exec_driver_sql("COMMIT")
            except BaseException:
                conn.exec_driver_sql("ROLLBACK")
                raise
            finally:
                self._local.conn = None

    def query(self, sql: str, **params: Any) -> list[dict[str, Any]]:
        active = getattr(self._local, "conn", None)
        if active is not None:
            return [dict(r) for r in active.execute(text(sql), params).mappings()]
        with self.engine.connect() as c:
            return [dict(r) for r in c.execute(text(sql), params).mappings()]

    def one(self, sql: str, **params: Any) -> dict[str, Any] | None:
        rows = self.query(sql, **params)
        return rows[0] if rows else None

    def scalar(self, sql: str, **params: Any) -> Any:
        row = self.one(sql, **params)
        return next(iter(row.values())) if row else None

    def execute(self, sql: str, **params: Any) -> int:
        with self.tx() as c:
            return c.execute(text(sql), params).rowcount

    def insert(self, table: str, values: dict[str, Any], replace: bool = False) -> None:
        cols = ",".join(values)
        marks = ",".join(f":{k}" for k in values)
        self.execute(f"INSERT {'OR REPLACE ' if replace else ''}INTO {table}({cols}) VALUES({marks})", **values)

    def update(self, table: str, key: str, key_value: Any, values: dict[str, Any]) -> int:
        sets = ",".join(f"{k}=:{k}" for k in values)
        return self.execute(f"UPDATE {table} SET {sets} WHERE {key}=:_key", _key=key_value, **values)

    # -- maintenance ----------------------------------------------------------------------
    def integrity_ok(self) -> bool:
        return self.scalar("PRAGMA integrity_check") == "ok"

    def backup(self, keep: int = 7) -> Path:
        if self.backup_dir is None:
            raise RuntimeError("no backup directory configured")
        self.backup_dir.mkdir(parents=True, exist_ok=True)
        stamp = now().replace(":", "").replace("-", "").replace("+0000", "").replace(".", "")
        dest = self.backup_dir / f"{self.path.stem}-{stamp}.db"
        src, dst = sqlite3.connect(self.path), sqlite3.connect(dest)
        try:
            src.backup(dst)
        finally:
            src.close()
            dst.close()
        for old in self.list_backups()[keep:]:
            old.unlink(missing_ok=True)
        return dest

    def list_backups(self) -> list[Path]:
        if self.backup_dir is None or not self.backup_dir.exists():
            return []
        return sorted(self.backup_dir.glob(f"{self.path.stem}-*.db"), reverse=True)

    def restore(self, backup: Path) -> None:
        if not self._healthy(backup):
            raise DatabaseCorrupt(f"backup {backup.name} is damaged")
        with self._write_lock:
            self.engine.dispose()
            src, dst = sqlite3.connect(backup), sqlite3.connect(self.path)
            try:
                src.backup(dst)
            finally:
                src.close()
                dst.close()
            self._open()
        self.migrate()

    def close(self) -> None:
        self.engine.dispose()
