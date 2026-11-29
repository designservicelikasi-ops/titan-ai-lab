"""DISCOVER → CREATE → TEST → VALIDATE → REGISTER → REUSE → IMPROVE."""

from __future__ import annotations

import hashlib
import json
import math
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from ..brains import Brain
from ..config import Paths, resource_root
from ..events import EventBus
from ..sandbox import Sandbox, SandboxResult
from ..security.scan import find_secrets, inspect_python
from ..utils import dumps, new_id, now, slugify
from .matching import Match, best_match

CATEGORIES = ("python", "rust", "automation", "business", "research", "documents", "cybersecurity", "web-development")
REQUIRED_FILES = ("SKILL.md", "skill.json", "script.py", "tests.json")
PARAM_TYPES = {"number", "integer", "string", "text", "path", "list_number", "list_string"}
MIN_TESTS = 2
FAILURES_BEFORE_RETEST = 2


class SkillRejected(ValueError):
    pass


def checksum(folder: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(folder.rglob("*")):
        if p.is_file() and "__pycache__" not in p.parts:
            h.update(p.relative_to(folder).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return h.hexdigest()


def matches(expected: Any, actual: Any) -> bool:
    """Dict expectations are partial; floats are compared with tolerance."""
    if isinstance(expected, dict) and set(expected) == {"$contains"}:
        return isinstance(actual, str) and expected["$contains"] in actual
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, dict):
        return isinstance(actual, dict) and all(k in actual and matches(v, actual[k]) for k, v in expected.items())
    if isinstance(expected, list):
        return isinstance(actual, list) and len(expected) == len(actual) and all(map(matches, expected, actual))
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        return math.isclose(expected, actual, rel_tol=1e-6, abs_tol=1e-6)
    return expected == actual


class SkillFactory:
    def __init__(self, paths: Paths, sandbox: Sandbox, bus: EventBus) -> None:
        self.paths, self.sandbox, self.bus = paths, sandbox, bus
        self._lock = threading.RLock()

    # -- manifest -----------------------------------------------------------------------------
    @staticmethod
    def manifest(skill: dict) -> dict:
        return json.loads(Path(skill["path"], "skill.json").read_text(encoding="utf-8"))

    @staticmethod
    def check_folder(folder: Path) -> dict:
        """Structural and security inspection, before anything is executed."""
        for f in REQUIRED_FILES:
            if not (folder / f).is_file():
                raise SkillRejected(f"fichier manquant : {f}")
        for p in folder.rglob("*"):
            if p.is_symlink():
                raise SkillRejected(f"lien symbolique interdit : {p.name}")
            if p.is_file() and p.suffix.lower() in {".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".ps1", ".sh", ".msi", ".pyc", ".pyd"}:
                raise SkillRejected(f"fichier exécutable interdit : {p.name}")
        try:
            m = json.loads((folder / "skill.json").read_text(encoding="utf-8"))
            tests = json.loads((folder / "tests.json").read_text(encoding="utf-8"))
        except ValueError as e:
            raise SkillRejected(f"JSON invalide : {e}") from e
        for k in ("name", "category", "description", "triggers", "version", "params"):
            if k not in m:
                raise SkillRejected(f"champ manquant dans skill.json : {k}")
        if m["category"] not in CATEGORIES:
            raise SkillRejected(f"catégorie inconnue : {m['category']}")
        if not re.fullmatch(r"\d+\.\d+\.\d+", str(m["version"])):
            raise SkillRejected("version attendue au format x.y.z")
        if not m["triggers"] or not all(isinstance(t, str) and t.strip() for t in m["triggers"]):
            raise SkillRejected("au moins un déclencheur est requis")
        for n, s in m["params"].items():
            if not n.isidentifier() or s.get("type", "string") not in PARAM_TYPES:
                raise SkillRejected(f"paramètre invalide : {n}")
        # A skill may not give itself rights: the only declared capabilities understood are none.
        if m.get("allow"):
            raise SkillRejected("une compétence ne peut pas demander de permissions système")
        if not isinstance(tests, list) or not all(isinstance(t, dict) and "params" in t and ("expect" in t or t.get("error")) for t in tests):
            raise SkillRejected("tests.json doit être une liste de cas {params, expect} ou {params, error}")
        for py in folder.rglob("*.py"):
            findings = inspect_python(py.read_text(encoding="utf-8"))
            if findings:
                raise SkillRejected(f"{py.name} refusé — " + "; ".join(map(str, findings[:4])))
        for p in folder.rglob("*"):
            if p.is_file() and find_secrets(p.read_text(encoding="utf-8", errors="ignore")):
                raise SkillRejected(f"secret détecté dans {p.name}")
        return m

    # -- creation ------------------------------------------------------------------------------
    def create(self, brain: Brain, spec: dict, test: bool = True) -> dict:
        """`spec`: name, category, description, triggers, params, script, tests, [examples, limits, instructions, version]."""
        slug = slugify(spec.get("name", ""), "competence")
        version = spec.get("version", "1.0.0")
        dest = self.paths.skills / brain.agent_id / slug / version
        tmp = self.paths.skills / brain.agent_id / f".new-{new_id('sk')}"
        tmp.mkdir(parents=True)
        try:
            meta = {k: spec[k] for k in ("name", "category", "description", "triggers", "params") if k in spec}
            meta |= {"version": version, "examples": spec.get("examples", []), "limits": spec.get("limits", []), "dependencies": []}
            if spec.get("positional_numbers"):
                meta["positional_numbers"] = True
            (tmp / "skill.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
            (tmp / "script.py").write_text(spec.get("script", ""), encoding="utf-8")
            (tmp / "tests.json").write_text(json.dumps(spec.get("tests", []), ensure_ascii=False, indent=2), encoding="utf-8")
            limits = "\n".join(f"- {x}" for x in meta["limits"]) or "- Non documentées."
            (tmp / "SKILL.md").write_text(f"# {meta.get('name')}\n\n{meta.get('description')}\n\n## Instructions\n\n{spec.get('instructions', 'Appeler `run(params)`.')}\n\n## Limites connues\n\n{limits}\n", encoding="utf-8")
            self.check_folder(tmp)
            return self._register(brain, tmp, dest, origin=brain.agent_id, test=test)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def import_folder(self, brain: Brain, folder: Path, test: bool = True) -> dict:
        """Downloaded or user-provided skill: inspected first, then tested like any other."""
        m = self.check_folder(folder)
        dest = self.paths.skills / brain.agent_id / slugify(m["name"]) / m["version"]
        return self._register(brain, folder, dest, origin=f"import:{folder.name}", test=test)

    def _register(self, brain: Brain, src: Path, dest: Path, origin: str, test: bool) -> dict:
        with self._lock:
            m = json.loads((src / "skill.json").read_text(encoding="utf-8"))
            old = brain.db.one("SELECT * FROM skill WHERE path=:p", p=str(dest))
            if dest.exists():
                shutil.rmtree(dest)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
            row = {"name": m["name"], "category": m["category"], "description": m["description"], "triggers": " ; ".join(m["triggers"]), "version": m["version"], "path": str(dest),
                   "checksum": checksum(dest), "status": "CREATED", "origin_agent": origin, "updated_at": now(), "disabled_reason": None}
            if old:
                sid = old["id"]
                brain.db.update("skill", "id", sid, row)
            else:
                sid = new_id("sk")
                brain.db.insert("skill", {"id": sid, "created_at": now(), **row})
        self.bus.publish("skill.created", agent_id=brain.agent_id, skill_id=sid, name=m["name"])
        if test:
            self.test(brain, sid)
        return brain.skill(sid)  # type: ignore[return-value]

    # -- testing -----------------------------------------------------------------------------
    def test(self, brain: Brain, skill_id: str) -> dict[str, Any]:
        skill = brain.skill(skill_id)
        if not skill:
            raise KeyError(skill_id)
        folder = Path(skill["path"])
        details: list[dict] = []
        reason: str | None = None
        try:
            self.check_folder(folder)
            if checksum(folder) != skill["checksum"]:
                reason = "fichiers modifiés depuis l'enregistrement (empreinte différente)"
        except (SkillRejected, OSError) as e:
            reason = str(e)
        cases: list[dict] = []
        if reason is None:
            cases = json.loads((folder / "tests.json").read_text(encoding="utf-8"))
            for i, case in enumerate(cases):
                r = self.sandbox.run_skill(folder / "script.py", case["params"], timeout=20)
                if r.cancelled:
                    raise RuntimeError("test de compétence interrompu")
                passed = (not r.ok and not r.timed_out) if case.get("error") else r.ok and matches(case["expect"], r.result)
                details.append({"case": i, "passed": passed, "result": r.result, "error": r.error, "expected": case.get("expect", "erreur"), "ms": r.duration_ms})
        ok = sum(d["passed"] for d in details)
        if reason is None and len(cases) < MIN_TESTS:
            status, reason = "TESTED", f"au moins {MIN_TESTS} tests sont nécessaires pour valider"
        elif reason is None and ok == len(cases):
            status = "VALIDATED"
        else:
            status = "DISABLED"
            reason = reason or f"{len(cases) - ok} test(s) en échec sur {len(cases)}"
        brain.db.update("skill", "id", skill_id, {"status": status, "tests_total": len(cases), "tests_passed": ok, "last_tested_at": now(), "disabled_reason": reason, "updated_at": now()})
        self.bus.publish("skill.tested", agent_id=brain.agent_id, skill_id=skill_id, name=skill["name"], status=status, reason=reason)
        return {"status": status, "passed": ok, "total": len(cases), "details": details, "reason": reason}

    # -- reuse ---------------------------------------------------------------------------------
    def execute(self, brain: Brain, skill_id: str, params: dict, *, read_roots: list[Path] | None = None, write_roots: list[Path] | None = None,
                timeout: float = 30, task_id: str | None = None) -> SandboxResult:
        skill = brain.skill(skill_id)
        if not skill:
            raise KeyError(skill_id)
        if skill["status"] != "VALIDATED":
            raise SkillRejected(f"compétence non validée ({skill['status']}) : {skill['name']}")
        folder = Path(skill["path"])
        if not folder.is_dir() or checksum(folder) != skill["checksum"]:
            self.disable(brain, skill_id, "intégrité compromise : fichiers absents ou modifiés")
            raise SkillRejected(f"intégrité compromise, compétence désactivée : {skill['name']}")
        r = self.sandbox.run_skill(folder / "script.py", params, read_roots=read_roots, write_roots=write_roots, timeout=timeout, task_id=task_id)
        if r.cancelled:
            return r
        brain.db.execute("UPDATE skill SET uses=uses+1, successes=successes+:o, failures=CASE WHEN :o=1 THEN 0 ELSE failures+1 END, updated_at=:t WHERE id=:i", o=int(r.ok), t=now(), i=skill_id)
        if not r.ok and brain.skill(skill_id)["failures"] >= FAILURES_BEFORE_RETEST:  # type: ignore[index]
            self.test(brain, skill_id)
        return r

    def disable(self, brain: Brain, skill_id: str, reason: str) -> None:
        brain.db.update("skill", "id", skill_id, {"status": "DISABLED", "disabled_reason": reason, "updated_at": now()})
        self.bus.publish("skill.disabled", agent_id=brain.agent_id, skill_id=skill_id, reason=reason)

    def reject_result(self, brain: Brain, skill_id: str, params: dict, expected: Any, evidence: str) -> dict:
        """A verified wrong answer becomes a permanent regression test, then the skill is retested."""
        skill = brain.skill(skill_id)
        if not skill:
            raise KeyError(skill_id)
        tests_path = Path(skill["path"], "tests.json")
        cases = json.loads(tests_path.read_text(encoding="utf-8"))
        cases.append({"params": params, "expect": expected, "note": evidence[:300]})
        tests_path.write_text(json.dumps(cases, ensure_ascii=False, indent=2), encoding="utf-8")
        brain.db.update("skill", "id", skill_id, {"checksum": checksum(Path(skill["path"]))})
        return self.test(brain, skill_id)

    def match(self, brain: Brain, request: str) -> Match | None:
        candidates = []
        for s in brain.find_skills(request) or []:
            if s["status"] != "VALIDATED":
                continue
            try:
                candidates.append((s, self.manifest(s)))
            except (OSError, ValueError):
                self.disable(brain, s["id"], "manifeste illisible")
        return best_match(request, candidates)

    # -- sharing, improving, removing -------------------------------------------------------------
    def share(self, brain: Brain, skill_id: str, other: Brain) -> dict:
        skill = brain.skill(skill_id)
        if not skill:
            raise KeyError(skill_id)
        if skill["status"] != "VALIDATED":
            raise SkillRejected("seule une compétence validée peut être partagée")
        src = Path(skill["path"])
        if checksum(src) != skill["checksum"]:
            self.disable(brain, skill_id, "intégrité compromise")
            raise SkillRejected("intégrité compromise")
        dest = self.paths.skills / other.agent_id / src.parent.name / src.name
        existing = other.db.one("SELECT id FROM skill WHERE path=:p", p=str(dest))
        if existing:
            return other.skill(existing["id"])  # type: ignore[return-value]
        shutil.copytree(src, dest, dirs_exist_ok=True)
        sid = new_id("sk")
        keep = ("name", "category", "description", "triggers", "version", "checksum", "status", "origin_agent", "tests_total", "tests_passed", "last_tested_at")
        other.db.insert("skill", {"id": sid, **{k: skill[k] for k in keep}, "path": str(dest), "origin_skill": skill["origin_skill"] or skill_id, "shared_by": brain.agent_id, "created_at": now(), "updated_at": now()})
        self.bus.publish("skill.shared", skill=skill["name"], source=brain.agent_id, target=other.agent_id)
        return other.skill(sid)  # type: ignore[return-value]

    def improve(self, brain: Brain, skill_id: str, changes: dict) -> dict:
        """Create a new version; the previous one stays active if the new one fails its tests."""
        skill = brain.skill(skill_id)
        if not skill:
            raise KeyError(skill_id)
        m, folder = self.manifest(skill), Path(skill["path"])
        major, minor, _ = map(int, m["version"].split("."))
        old_tests = json.loads((folder / "tests.json").read_text(encoding="utf-8"))
        tests = changes.get("tests", old_tests)
        if any(t not in tests for t in old_tests):
            raise SkillRejected("une amélioration ne peut pas supprimer ou modifier des tests existants")
        spec = m | {"script": (folder / "script.py").read_text(encoding="utf-8"), "tests": tests} | changes | {"version": f"{major}.{minor + 1}.0", "tests": tests}
        new = self.create(brain, spec)
        if new["status"] == "VALIDATED" and skill["status"] == "VALIDATED":
            self.disable(brain, skill_id, f"remplacée par la version {new['version']}")
        return new

    def delete(self, brain: Brain, skill_id: str) -> None:
        skill = brain.skill(skill_id)
        if skill:
            brain.db.execute("DELETE FROM skill WHERE id=:i", i=skill_id)
            folder = Path(skill["path"])
            if self.paths.skills in folder.parents:
                shutil.rmtree(folder, ignore_errors=True)

    # -- seeds -----------------------------------------------------------------------------------
    def seed_folders(self) -> list[Path]:
        root = resource_root() / "assets" / "skills"
        return sorted(p.parent for p in root.glob("*/*/skill.json"))

    def install_seeds(self, brains: dict[str, Brain], owner: dict[str, str]) -> list[dict]:
        """Bundled skills are registered and really tested on this machine, never assumed valid."""
        done = []
        for folder in self.seed_folders():
            m = json.loads((folder / "skill.json").read_text(encoding="utf-8"))
            brain = brains.get(owner.get(m["category"], ""))
            if brain is None:
                continue
            dest = self.paths.skills / brain.agent_id / slugify(m["name"]) / m["version"]
            if brain.db.one("SELECT 1 AS x FROM skill WHERE path=:p", p=str(dest)):
                continue
            self.check_folder(folder)
            done.append(self._register(brain, folder, dest, origin="titan-seed", test=True))
        return done

    def export_manifest(self, skill: dict) -> str:
        return dumps(self.manifest(skill))
