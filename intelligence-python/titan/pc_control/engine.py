"""Authorised operations on the computer. Every public method checks a permission first."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

from ..config import Paths
from ..core_bridge import PythonCore, RustCore
from ..database import Database
from ..events import EventBus
from ..sandbox import Sandbox, SandboxResult
from ..security.permissions import Context, Permission, PermissionEngine
from ..security.scan import inspect_python, is_sensitive
from ..settings import Settings
from ..utils import dumps, loads, new_id, now

GROUPS = {"Documents": "pdf doc docx odt txt md rtf", "Tableurs": "xls xlsx csv ods", "Présentations": "ppt pptx odp", "Images": "png jpg jpeg gif webp svg bmp heic",
          "Vidéos": "mp4 mov mkv avi webm", "Audio": "mp3 wav flac m4a ogg", "Archives": "zip rar 7z tar gz", "Code": "py rs js ts html css json toml yaml yml sql"}
_EXT = {e: g for g, es in GROUPS.items() for e in es.split()}


class PCControl:
    def __init__(self, paths: Paths, db: Database, settings: Settings, perms: PermissionEngine, core: RustCore | PythonCore, sandbox: Sandbox, bus: EventBus) -> None:
        self.paths, self.db, self.settings, self.perms, self.core, self.sandbox, self.bus = paths, db, settings, perms, core, sandbox, bus

    # -- allowed folders (chosen by the user in the interface) -------------------------------------
    def allowed_folders(self) -> list[Path]:
        return [Path(p) for p in (self.settings.get_json("allowed_folders") or [])]

    def allow_folder(self, authority: object, folder: str | Path) -> None:
        self.perms._require_user(authority)
        p = Path(os.path.realpath(Path(folder).expanduser()))
        if not p.is_dir():
            raise ValueError("dossier introuvable")
        if p == Path(p.anchor) or p == Path(os.path.realpath(Path.home())):
            raise ValueError("choisir un dossier précis, pas la racine du disque ni le dossier personnel")
        if is_sensitive(p, p.parent):
            raise ValueError("dossier système ou sensible refusé")
        self.settings.set_json("allowed_folders", sorted({str(x) for x in self.allowed_folders()} | {str(p)}))

    def revoke_folder(self, authority: object, folder: str) -> None:
        self.perms._require_user(authority)
        self.settings.set_json("allowed_folders", [str(x) for x in self.allowed_folders() if str(x) != folder])

    def resolve(self, path: str | Path) -> Path:
        p = Path(path).expanduser()
        if not p.is_absolute():
            p = self.paths.workspaces / p
        p = Path(os.path.realpath(p))
        for root in [Path(os.path.realpath(self.paths.workspaces)), *self.allowed_folders()]:
            if p == root or root in p.parents:
                if is_sensitive(p, root):
                    raise PermissionError(f"élément sensible exclu : {p.name}")
                return p
        raise PermissionError(f"hors des dossiers autorisés : {p}")

    def _log(self, ctx: Context, action: str, **data: Any) -> None:
        self.bus.publish("pc.action", agent_id=ctx.agent_id, action=action, **data)

    # -- reading ------------------------------------------------------------------------------------
    def list_dir(self, ctx: Context, path: str) -> list[dict]:
        p = self.resolve(path)
        self.perms.check(ctx, Permission.READ, "list_dir", str(p))
        return [{"name": c.name, "dir": c.is_dir(), "size": c.stat().st_size if c.is_file() else 0} for c in sorted(p.iterdir()) if not is_sensitive(c, p) and not c.is_symlink()][:500]

    def read_file(self, ctx: Context, path: str, limit: int = 200_000) -> str:
        p = self.resolve(path)
        self.perms.check(ctx, Permission.READ, "read_file", str(p))
        with p.open("rb") as f:
            return f.read(limit).decode("utf-8", "replace")

    def processes(self, ctx: Context, limit: int = 30) -> list[dict]:
        self.perms.check(ctx, Permission.READ, "processes")
        return self.core.processes(limit)

    # -- creating and modifying -------------------------------------------------------------------------
    def make_dir(self, ctx: Context, path: str) -> Path:
        p = self.resolve(path)
        self.perms.check(ctx, Permission.CREATE, "make_dir", str(p))
        p.mkdir(parents=True, exist_ok=True)
        self._log(ctx, "make_dir", path=str(p))
        return p

    def write_file(self, ctx: Context, path: str, content: str) -> Path:
        p = self.resolve(path)
        exists = p.exists()
        self.perms.check(ctx, Permission.MODIFY if exists else Permission.CREATE, "write_file", str(p))
        p.parent.mkdir(parents=True, exist_ok=True)
        if exists:
            self._keep(p, "avant modification")
        fd, tmp = tempfile.mkstemp(dir=p.parent)
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(content)
        os.replace(tmp, p)
        self._log(ctx, "write_file", path=str(p), bytes=len(content))
        return p

    def move(self, ctx: Context, src: str, dst: str) -> Path:
        s, d = self.resolve(src), self.resolve(dst)
        self.perms.check(ctx, Permission.MODIFY, "move", f"{s} -> {d}")
        if d.exists():
            raise FileExistsError(f"la destination existe déjà : {d}")
        d.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(s), str(d))
        self._log(ctx, "move", src=str(s), dst=str(d))
        return d

    def plan_organize(self, folder: str) -> list[tuple[str, str]]:
        root = self.resolve(folder)
        plan = []
        for f in sorted(root.iterdir()):
            if f.is_file() and not f.is_symlink() and not f.name.startswith(".") and not is_sensitive(f, root):
                d = root / _EXT.get(f.suffix.lower().lstrip("."), "Autres") / f.name
                n = 1
                while d.exists():
                    d = d.with_name(f"{f.stem} ({n}){f.suffix}")
                    n += 1
                plan.append((str(f), str(d)))
        return plan

    def organize(self, ctx: Context, folder: str) -> str:
        """Applies the plan and returns an undo id."""
        root = self.resolve(folder)
        self.perms.check(ctx, Permission.MODIFY, "organize", str(root))
        done: list[list[str]] = []
        for s, d in self.plan_organize(folder):
            Path(d).parent.mkdir(exist_ok=True)
            shutil.move(s, d)
            done.append([s, d])
        undo = new_id("undo")
        self.settings.set_json(undo, done)
        self._log(ctx, "organize", path=str(root), moved=len(done), undo=undo)
        return undo

    def undo_organize(self, ctx: Context, undo: str) -> int:
        self.perms.check(ctx, Permission.MODIFY, "undo_organize", undo)
        n = 0
        for s, d in reversed(self.settings.get_json(undo) or []):
            if Path(d).exists() and not Path(s).exists():
                shutil.move(d, s)
                n += 1
            parent = Path(d).parent
            if parent.is_dir() and not any(parent.iterdir()):
                parent.rmdir()
        return n

    # -- deletion: reversible by default --------------------------------------------------------------------
    def _keep(self, p: Path, why: str) -> str:
        tid = new_id("tr")
        dest = self.paths.trash / tid
        dest.mkdir(parents=True)
        (dest / "info.json").write_text(dumps({"path": str(p), "at": now(), "why": why}), encoding="utf-8")
        if p.is_dir():
            shutil.copytree(p, dest / "content", symlinks=True)
        else:
            shutil.copy2(p, dest / "content")
        return tid

    def trash(self, ctx: Context, path: str) -> str:
        p = self.resolve(path)
        if p in [Path(os.path.realpath(self.paths.workspaces)), *self.allowed_folders()]:
            raise PermissionError("un dossier racine autorisé ne peut pas être supprimé")
        self.perms.check(ctx, Permission.MODIFY, "trash", str(p))
        tid = self._keep(p, "supprimé")
        shutil.rmtree(p) if p.is_dir() else p.unlink()
        self._log(ctx, "trash", path=str(p), trash_id=tid)
        return tid

    def trash_items(self) -> list[dict]:
        out = []
        for d in sorted(self.paths.trash.iterdir(), reverse=True):
            info = loads((d / "info.json").read_text(encoding="utf-8"), {}) if (d / "info.json").exists() else {}
            out.append({"id": d.name, **info})
        return out

    def restore(self, ctx: Context, trash_id: str) -> Path:
        d = self.paths.trash / Path(trash_id).name
        info = loads((d / "info.json").read_text(encoding="utf-8"), {})
        p = self.resolve(info["path"])
        self.perms.check(ctx, Permission.CREATE, "restore", str(p))
        if p.exists():
            raise FileExistsError(f"un élément existe déjà à cet emplacement : {p}")
        p.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(d / "content"), str(p))
        shutil.rmtree(d)
        self._log(ctx, "restore", path=str(p))
        return p

    def delete_permanent(self, ctx: Context, trash_id: str) -> None:
        d = self.paths.trash / Path(trash_id).name
        if not d.is_dir():
            raise FileNotFoundError(trash_id)
        self.perms.check(ctx, Permission.MODIFY, "delete_permanent", d.name)  # always asks the user
        shutil.rmtree(d)
        self._log(ctx, "delete_permanent", trash_id=d.name)

    # -- execution ---------------------------------------------------------------------------------------------
    def run_python(self, ctx: Context, path: str, args: list[str] | None = None, timeout: float = 60, task_id: str | None = None) -> SandboxResult:
        p = self.resolve(path)
        self.perms.check(ctx, Permission.EXECUTE, "run_python", str(p))
        findings = inspect_python(p.read_text(encoding="utf-8"))
        if findings:
            raise PermissionError("script refusé — " + "; ".join(map(str, findings[:3])))
        self._log(ctx, "run_python", path=str(p))
        return self.sandbox.run_script(p, args, workdir=p.parent, write_roots=[p.parent], timeout=timeout, task_id=task_id)

    def open_item(self, ctx: Context, path: str) -> None:
        """Open a document or folder with its default application."""
        p = self.resolve(path)
        self.perms.check(ctx, Permission.EXECUTE, "open_item", str(p))
        if p.suffix.lower() in {".exe", ".bat", ".cmd", ".ps1", ".sh", ".app", ".msi", ".com", ".scr", ".vbs", ".js", ".command", ".jar", ".lnk", ".desktop"}:
            raise PermissionError("ouverture d'un exécutable refusée")
        self._launch(str(p), is_app=False)
        self._log(ctx, "open_item", path=str(p))

    def open_app(self, ctx: Context, name: str) -> None:
        self.perms.check(ctx, Permission.EXECUTE, "open_app", name)
        if not name or any(c in name for c in "/\\|&;<>\"'`$\n\r"):
            raise ValueError("nom d'application invalide")
        self._launch(name, is_app=True)
        self._log(ctx, "open_app", name=name)

    def _launch(self, target: str, is_app: bool) -> None:
        if sys.platform == "darwin":
            r = self.core.run("/usr/bin/open", ["-a", target] if is_app else [target], env={"HOME": str(Path.home())}, timeout=15)
            if not r.ok:
                raise RuntimeError(r.stderr.strip() or "ouverture impossible")
        elif os.name == "nt":
            exe = shutil.which(target) if is_app else target
            if not exe:
                raise RuntimeError(f"application introuvable : {target}")
            if is_app:
                subprocess.Popen([exe], close_fds=True)
            else:
                os.startfile(exe)  # type: ignore[attr-defined]
        else:
            exe = shutil.which(target) if is_app else shutil.which("xdg-open")
            if not exe:
                raise RuntimeError(f"application introuvable : {target}")
            subprocess.Popen([exe] if is_app else [exe, target], start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
