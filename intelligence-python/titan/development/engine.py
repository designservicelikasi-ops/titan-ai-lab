"""BUILD → TEST → ANALYZE → FIX → RETEST → VALIDATE, with checkpoints, rollback and loop detection."""

from __future__ import annotations

import ast
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..brains import Brain
from ..config import Paths
from ..database import Database
from ..events import EventBus
from ..openrouter import ApiError, ApiUnavailable, OpenRouter
from ..openrouter.client import parse_json
from ..sandbox import Sandbox
from ..security.permissions import Context, Permission, PermissionEngine
from ..security.scan import confine, find_secrets, inspect_python
from ..skill_factory import SkillFactory, SkillRejected
from ..utils import dumps, new_id, now, sha256_text, slugify

MAX_ATTEMPTS = 5
EXTENSIONS = {".py", ".md", ".txt", ".json", ".csv", ".html", ".css", ".js", ".toml"}

BUILD_PROMPT = """Tu es {name}, ingénieur logiciel. Réalise cet objectif en Python 3.12, bibliothèque standard uniquement, sans réseau, sans sous-processus, sans eval/exec, sans modules sys, sqlite3, ctypes ou importlib, sans threads, sans unittest.mock.
Objectif : {goal}
{context}
Réponds UNIQUEMENT par un objet JSON :
{{"files": {{"main.py": "...", "test_main.py": "..."}}, "entry": "main.py",
 "skill": {{"name": "...", "category": "python", "description": "...", "triggers": ["formulation courte de la demande", "..."],
  "params": {{"x": {{"type": "number", "required": true}}}},
  "script": "def run(p):\\n    return {{...}}", "tests": [{{"params": {{...}}, "expect": {{...}}}}, ...],
  "examples": [{{"request": "phrase type contenant les valeurs", "params": {{...}}}}]}}}}
Règles : au moins 3 tests unittest dans des fichiers test*.py ; "skill" seulement si le programme est une fonction réutilisable (au moins 2 tests) ;
types de paramètres autorisés : number, integer, string, text, list_number, list_string."""

FIX_PROMPT = """Les tests échouent. Corrige le code de production. Les fichiers de test existants sont gelés : toute modification en sera ignorée.
Objectif : {goal}
Erreurs :
{errors}
Fichiers actuels :
{files}
Réponds UNIQUEMENT par un objet JSON {{"diagnosis": "cause en une phrase", "files": {{"chemin": "contenu complet"}}, "skill": {{...}} ou null}}"""


@dataclass
class BuildReport:
    project_id: str
    path: Path
    status: str
    attempts: int = 0
    tests_run: int = 0
    tests_failed: int = 0
    api_calls: int = 0
    history: list[dict[str, Any]] = field(default_factory=list)
    skill_id: str | None = None
    error: str | None = None
    entry: str = "main.py"

    @property
    def ok(self) -> bool:
        return self.status == "VALIDATED"


def count_tests(root: Path) -> int:
    n = 0
    for p in root.glob("test*.py"):
        try:
            tree = ast.parse(p.read_text(encoding="utf-8"))
        except SyntaxError:
            continue
        n += sum(isinstance(x, ast.FunctionDef) and x.name.startswith("test") for x in ast.walk(tree))
    return n


class DevEngine:
    def __init__(self, paths: Paths, db: Database, sandbox: Sandbox, factory: SkillFactory, api: OpenRouter, perms: PermissionEngine, bus: EventBus) -> None:
        self.paths, self.db, self.sandbox, self.factory, self.api, self.perms, self.bus = paths, db, sandbox, factory, api, perms, bus

    # -- files ------------------------------------------------------------------------------------
    def write_files(self, root: Path, files: dict[str, str], frozen: set[str]) -> list[str]:
        if not isinstance(files, dict) or len(files) > 40:
            raise ValueError("liste de fichiers invalide")
        ignored = []
        for rel, content in files.items():
            if not isinstance(content, str) or len(content) > 400_000:
                raise ValueError(f"contenu invalide : {rel}")
            p = confine(rel, root)
            if p.suffix.lower() not in EXTENSIONS or ".checkpoints" in p.parts:
                raise PermissionError(f"type de fichier refusé : {rel}")
            if p.relative_to(confine(".", root)).as_posix() in frozen:
                ignored.append(rel)
                continue
            if p.suffix == ".py":
                bad = [f for f in inspect_python(content) if f.rule != "syntax"]
                if bad:
                    raise PermissionError(f"{rel} refusé — " + "; ".join(map(str, bad[:3])))
            if find_secrets(content):
                raise PermissionError(f"secret détecté dans {rel}")
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, encoding="utf-8")
        return ignored

    @staticmethod
    def _sources(root: Path) -> dict[str, str]:
        return {p.relative_to(root).as_posix(): p.read_text(encoding="utf-8") for p in sorted(root.rglob("*")) if p.is_file() and p.suffix in EXTENSIONS and ".checkpoints" not in p.parts and "__pycache__" not in p.parts}

    def checkpoint(self, root: Path, n: int) -> Path:
        dest = root / ".checkpoints" / f"{n:02d}.zip"
        dest.parent.mkdir(exist_ok=True)
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for rel, text in self._sources(root).items():
                z.writestr(rel, text)
        return dest

    def rollback(self, root: Path, n: int) -> None:
        src = root / ".checkpoints" / f"{n:02d}.zip"
        with zipfile.ZipFile(src) as z:
            names = set(z.namelist())
            for rel in self._sources(root):
                if rel not in names:
                    (root / rel).unlink()
            for name in names:
                p = confine(name, root)
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(z.read(name))

    # -- building ------------------------------------------------------------------------------------
    def build(self, agent: dict, brain: Brain, goal: str, ctx: Context, *, max_attempts: int = 4, context: str = "", task_id: str | None = None) -> BuildReport:
        self.perms.check(ctx, Permission.CREATE, "create_project", goal[:200])
        self.perms.check(ctx, Permission.EXECUTE, "run_tests", goal[:200])
        max_attempts = max(1, min(max_attempts, MAX_ATTEMPTS))
        pid = new_id("prj")
        root = self.paths.workspaces / "projects" / f"{slugify(goal)[:40]}-{pid[-6:]}"
        root.mkdir(parents=True)
        rep = BuildReport(pid, root, "BUILDING")
        self.db.insert("dev_project", {"id": pid, "name": root.name, "goal": goal, "path": str(root), "status": "BUILDING", "history": "[]", "created_at": now(), "updated_at": now()})
        try:
            self._cycle(agent, brain, goal, ctx, rep, max_attempts, context, task_id)
        except (ApiUnavailable, ApiError):
            rep.status, rep.error = "INTERRUPTED", "API indisponible"
            raise
        except (PermissionError, ValueError, SkillRejected) as e:
            rep.status, rep.error = "FAILED", str(e)
        finally:
            self.db.update("dev_project", "id", pid, {"status": rep.status, "history": dumps(rep.history), "updated_at": now()})
            self.bus.publish("dev.finished", project_id=pid, status=rep.status)
        return rep

    def _ask(self, rep: BuildReport, agent: dict, ctx: Context, prompt: str, reason: str) -> dict:
        res = self.api.chat([{"role": "user", "content": prompt}], agent_id=agent["id"], mission_id=ctx.mission_id, reason=reason, model=agent["model"], max_tokens=6000, use_cache=False)
        rep.api_calls += 1
        data = parse_json(res.text)
        if not isinstance(data, dict):
            raise ValueError("objet JSON attendu")
        return data

    def _cycle(self, agent: dict, brain: Brain, goal: str, ctx: Context, rep: BuildReport, max_attempts: int, context: str, task_id: str | None) -> None:
        def note(phase: str, **data: Any) -> None:
            rep.history.append({"phase": phase, "ts": now(), **data})
            self.bus.publish("dev.phase", project_id=rep.project_id, phase=phase, **data)

        data = self._ask(rep, agent, ctx, BUILD_PROMPT.format(name=agent["name"], goal=goal, context=context), "BUILD : aucune compétence locale ne couvre cet objectif")
        files = data.get("files") or {}
        self.write_files(rep.path, files, set())
        rep.entry = str(data.get("entry") or "main.py")
        skill = data.get("skill")
        note("BUILD", files=sorted(files))
        frozen = {f for f in self._sources(rep.path) if Path(f).name.startswith("test") and f.endswith(".py")}
        baseline = count_tests(rep.path)
        if baseline < 1:
            raise ValueError("aucun test fourni : le résultat ne peut pas être validé")
        seen: set[str] = set()
        best = (-1, 0)
        error_seen: str | None = None
        for attempt in range(1, max_attempts + 1):
            rep.attempts = attempt
            state = sha256_text(dumps([self._sources(rep.path), skill]))
            if state in seen:
                note("LOOP", message="état déjà rencontré : arrêt")
                break
            seen.add(state)
            self.checkpoint(rep.path, attempt)
            if count_tests(rep.path) < baseline:
                raise PermissionError("suppression de tests détectée")
            r = self.sandbox.run_tests(rep.path, workdir=rep.path, write_roots=[rep.path], timeout=60, task_id=task_id)
            if r.cancelled:
                rep.status, rep.error = "CANCELLED", "annulé"
                return
            info = r.result or {"run": 0, "failures": 0, "errors": 1, "log": r.error or ""}
            rep.tests_run, rep.tests_failed = info["run"], info["failures"] + info["errors"]
            note("TEST" if attempt == 1 else "RETEST", attempt=attempt, run=rep.tests_run, failed=rep.tests_failed, ms=r.duration_ms)
            skill_error = None
            if r.ok and rep.tests_run >= baseline:
                if isinstance(skill, dict):
                    try:
                        row = self.factory.create(brain, skill)
                        if row["status"] == "VALIDATED":
                            rep.skill_id = row["id"]
                        else:
                            skill_error = f"compétence {row['status']} : {row['disabled_reason']}"
                    except (SkillRejected, TypeError, AttributeError) as e:
                        skill_error = f"compétence refusée : {e}"
                if skill_error is None or attempt == max_attempts:
                    note("VALIDATE", tests=rep.tests_run, skill=rep.skill_id, skill_error=skill_error)
                    rep.status = "VALIDATED"
                    if error_seen:
                        brain.record(goal, "software", "EXTERNAL", "SUCCESS", error=error_seen[:1000], solution=dumps(rep.history[-3:])[:2000], api_calls=0, mission_id=ctx.mission_id)
                    return
            passed = rep.tests_run - rep.tests_failed
            if passed > best[0]:
                best = (passed, attempt)
            errors = skill_error or str(info.get("log") or r.error or "")[-3000:]
            error_seen = error_seen or errors
            note("ANALYZE", error=errors[-600:])
            if attempt == max_attempts:
                break
            sources = "\n".join(f"--- {k}\n{v}" for k, v in self._sources(rep.path).items())[:16000]
            fix = self._ask(rep, agent, ctx, FIX_PROMPT.format(goal=goal, errors=errors, files=sources + ("\n--- skill\n" + dumps(skill) if skill else "")), f"FIX : tentative {attempt + 1}, tests en échec")
            ignored = self.write_files(rep.path, fix.get("files") or {}, frozen)
            if isinstance(fix.get("skill"), dict):
                skill = fix["skill"]
            note("FIX", diagnosis=str(fix.get("diagnosis", ""))[:300], files=sorted(fix.get("files") or {}), tests_ignored=ignored)
        if best[1]:
            self.rollback(rep.path, best[1])
            note("ROLLBACK", checkpoint=best[1], passed=best[0])
        rep.status, rep.error = "FAILED", f"{rep.tests_failed} test(s) en échec après {rep.attempts} tentative(s)"

    def run(self, ctx: Context, project_id: str, args: list[str] | None = None, entry: str = "main.py"):
        row = self.db.one("SELECT * FROM dev_project WHERE id=:i", i=project_id)
        if not row:
            raise KeyError(project_id)
        root = Path(row["path"])
        self.perms.check(ctx, Permission.EXECUTE, "run_project", row["name"])
        return self.sandbox.run_script(confine(entry, root), args, workdir=root, write_roots=[root], timeout=60)

    def retest(self, project_id: str):
        root = Path(self.db.scalar("SELECT path FROM dev_project WHERE id=:i", i=project_id))
        return self.sandbox.run_tests(root, workdir=root, write_roots=[root], timeout=60)

    def package(self, project_id: str) -> Path:
        row = self.db.one("SELECT * FROM dev_project WHERE id=:i", i=project_id)
        if not row:
            raise KeyError(project_id)
        root = Path(row["path"])
        dest = self.paths.workspaces / f"{re.sub(r'[^a-z0-9-]', '', root.name)}.zip"
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as z:
            for rel, text in self._sources(root).items():
                z.writestr(rel, text)
        return dest

    def projects(self) -> list[dict]:
        return self.db.query("SELECT * FROM dev_project ORDER BY created_at DESC LIMIT 100")

    def delete(self, project_id: str) -> None:
        row = self.db.one("SELECT * FROM dev_project WHERE id=:i", i=project_id)
        if row:
            shutil.rmtree(row["path"], ignore_errors=True)
            self.db.execute("DELETE FROM dev_project WHERE id=:i", i=project_id)
