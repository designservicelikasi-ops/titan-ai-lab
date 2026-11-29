"""Index of the folders the user selected: search, classification, duplicates."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..core_bridge import PythonCore, RustCore
from ..database import Database
from ..documents import SUPPORTED, ExtractError, extract
from ..events import EventBus
from ..pc_control import PCControl
from ..security.permissions import Context, Permission, PermissionEngine
from ..security.scan import SENSITIVE_DIRS, is_sensitive
from ..utils import fts_query, now

EXCLUDED = sorted(SENSITIVE_DIRS | {".git", "node_modules", ".venv", "venv", "__pycache__", "target", ".cache", ".trash", "dist", "build"})


class FileIntelligence:
    def __init__(self, db: Database, core: RustCore | PythonCore, pc: PCControl, perms: PermissionEngine, bus: EventBus) -> None:
        self.db, self.core, self.pc, self.perms, self.bus = db, core, pc, perms, bus

    def index(self, ctx: Context, folder: str, max_files: int = 5000) -> dict[str, int]:
        """Incremental: unchanged files (same hash) are skipped, vanished files are removed."""
        root = self.pc.resolve(folder)
        self.perms.check(ctx, Permission.READ, "index", str(root))
        scan = self.core.hash_tree(str(root), EXCLUDED, 60_000_000, max_files)
        known = {r["path"]: r["sha256"] for r in self.db.query("SELECT path,sha256 FROM file_index WHERE root=:r", r=str(root))}
        stats = {"indexed": 0, "unchanged": 0, "unsupported": 0, "errors": 0, "removed": 0, "skipped": scan["skipped"]}
        seen = set()
        for f in scan["files"]:
            p = Path(f["path"])
            if is_sensitive(p, root):
                stats["skipped"] += 1
                continue
            seen.add(f["path"])
            if known.get(f["path"]) == f["sha256"]:
                stats["unchanged"] += 1
                continue
            kind, text, status = p.suffix.lower().lstrip("."), "", "METADATA"
            if kind in SUPPORTED:
                try:
                    text, status = extract(p), "INDEXED"
                    stats["indexed"] += 1
                except (ExtractError, OSError) as e:
                    status = f"ERROR: {e}"[:200]
                    stats["errors"] += 1
            else:
                stats["unsupported"] += 1
            with self.db.tx():  # delete+insert keeps the FTS triggers consistent
                self.db.execute("DELETE FROM file_index WHERE path=:p", p=f["path"])
                self.db.insert("file_index", {"path": f["path"], "root": str(root), "kind": kind, "size": f["size"], "mtime": f["mtime"], "sha256": f["sha256"], "title": p.name, "content": text[:200_000], "status": status, "indexed_at": now()})
        if not scan["truncated"]:
            for gone in set(known) - seen:
                self.db.execute("DELETE FROM file_index WHERE path=:p", p=gone)
                stats["removed"] += 1
        self.bus.publish("files.indexed", root=str(root), **stats)
        return stats

    def search(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
        q = fts_query(query)
        if not q:
            return []
        return self.db.query("""SELECT f.path, f.title, f.kind, f.size, snippet(file_index_fts,1,'[',']','…',24) AS snippet FROM file_index_fts JOIN file_index f ON f.rowid=file_index_fts.rowid
                                WHERE file_index_fts MATCH :q ORDER BY bm25(file_index_fts,4.0,1.0) LIMIT :n""", q=q, n=limit)

    def duplicates(self) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT sha256, size, COUNT(*) AS n FROM file_index WHERE size>0 GROUP BY sha256,size HAVING n>1 ORDER BY size*(n-1) DESC LIMIT 200")
        return [{**r, "paths": [x["path"] for x in self.db.query("SELECT path FROM file_index WHERE sha256=:s ORDER BY path", s=r["sha256"])], "wasted": r["size"] * (r["n"] - 1)} for r in rows]

    def stats(self) -> list[dict]:
        return self.db.query("SELECT kind, COUNT(*) AS files, SUM(size) AS bytes FROM file_index GROUP BY kind ORDER BY files DESC")

    def forget(self, root: str) -> int:
        return self.db.execute("DELETE FROM file_index WHERE root=:r", r=root)
