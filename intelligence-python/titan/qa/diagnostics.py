"""Live self-test of the installed application. Each check really exercises the component."""

from __future__ import annotations

import shutil
import socket
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..brains import Brain
from ..browser import BrowserUnavailable
from ..openrouter import ApiAuthError, ApiUnavailable
from ..security.permissions import Context, Permission, PermissionDenied
from ..utils import fts_query, now

if TYPE_CHECKING:
    from ..kernel import Kernel


class Blocked(Exception):
    """The check needs something that is not configured: neither a success nor a failure."""


class Diagnostics:
    def __init__(self, kernel: Kernel) -> None:
        self.k = kernel

    def checks(self) -> dict[str, Callable[[], str]]:
        return {"Base de données": self._db, "Recherche plein texte": self._fts, "Cerveaux": self._brains, "Cœur natif": self._core, "Bac à sable": self._sandbox, "Compétences": self._skills,
                "Routeur local": self._router, "Exécution hors ligne": self._offline, "Permissions": self._permissions, "Coffre de secrets": self._secrets, "Sauvegarde": self._backup,
                "Espace disque": self._disk, "OpenRouter": self._openrouter, "Cloud": self._cloud, "Navigateur": self._browser, "Voix (dictée)": self._voice}

    def run(self, only: list[str] | None = None) -> list[dict[str, Any]]:
        out = []
        for name, fn in self.checks().items():
            if only and name not in only:
                continue
            t = time.monotonic()
            try:
                status, detail = "PASS", fn()
            except Blocked as e:
                status, detail = "BLOCKED", str(e)
            except Exception as e:
                status, detail = "FAIL", f"{type(e).__name__}: {e}"
            out.append({"name": name, "status": status, "detail": detail, "ms": int((time.monotonic() - t) * 1000)})
            self.k.db.insert("diagnostic", {"ts": now(), "name": name, "status": status, "detail": detail[:1000]})
        return out

    def _db(self) -> str:
        assert self.k.db.integrity_ok(), "intégrité compromise"
        return f"schéma v{self.k.db.version()}, intégrité vérifiée"

    def _fts(self) -> str:
        with tempfile.TemporaryDirectory() as d:
            b = Brain("diag", Path(d) / "b.db", Path(d), self.k.bus)
            b.learn("énergie", "panneau photovoltaïque", "diagnostic")
            n = b.db.scalar("SELECT COUNT(*) FROM knowledge_fts WHERE knowledge_fts MATCH :q", q=fts_query("photovoltaique"))
            b.db.close()
        assert n == 1, "index incohérent"
        return "index FTS5 opérationnel"

    def _brains(self) -> str:
        agents = self.k.agents.list()
        bad = [a["name"] for a in agents if not self.k.agents.brain(a["id"]).db.integrity_ok()]
        assert not bad, f"cerveaux endommagés : {bad}"
        return f"{len(agents)} cerveaux indépendants intègres"

    def _core(self) -> str:
        m = self.k.core.metrics()
        assert m["ram_total"] > 0
        return f"moteur {self.k.core.name}, {m['cpus']} processeurs"

    def _sandbox(self) -> str:
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.py"
            p.write_text("def run(p):\n    return p['a'] + 1\n", encoding="utf-8")
            r = self.k.sandbox.run_skill(p, {"a": 1})
            assert r.ok and r.result == 2, r.error
            # Proof by fact, not by message: a real server listens and must receive nothing.
            with socket.create_server(("127.0.0.1", 0)) as srv:
                srv.settimeout(0.3)
                port = srv.getsockname()[1]
                p.write_text(f"import socket\ndef run(p):\n    socket.create_connection(('127.0.0.1', {port}), 1).close()\n    return 'connecté'\n", encoding="utf-8")
                bad = self.k.sandbox.run_skill(p, {})
                try:
                    srv.accept()[0].close()
                    reached = True
                except TimeoutError:
                    reached = False
            assert not bad.ok and not reached, "le réseau n'est pas bloqué"
        return f"exécution isolée en {r.duration_ms} ms, réseau bloqué"

    def _skills(self) -> str:
        rows = [(a["id"], s) for a in self.k.agents.list() for s in self.k.agents.brain(a["id"]).skills("VALIDATED")]
        assert rows, "aucune compétence validée"
        agent, s = rows[0]
        r = self.k.factory.test(self.k.agents.brain(agent), s["id"])
        assert r["status"] == "VALIDATED", r["reason"]
        return f"{len(rows)} compétences validées ; « {s['name']} » retestée {r['passed']}/{r['total']}"

    def _router(self) -> str:
        d = self.k.router.decide("Calcule la moyenne de la liste [2, 4, 9]", self.k.agents.brain("titan-two"))
        assert d.mode == "INTERNAL", d.reason
        e = self.k.router.decide("Écris un poème sur la mer", self.k.agents.brain("titan-two"))
        assert e.mode == "EXTERNAL", e.reason
        return "tâche connue → INTERNAL, tâche inconnue → EXTERNAL"

    def _offline(self) -> str:
        before = self.k.api.stats()["total"]
        # record=False: a self-test must never inflate the agent's statistics
        r = self.k.runtime.handle("titan-two", "Calcule la moyenne de la liste [2, 4, 9]", record=False)
        assert r.status == "DONE" and r.data["mean"] == 5 and self.k.api.stats()["total"] == before, r.error
        return f"résultat exact sans aucun appel API ({r.duration_ms} ms)"

    def _permissions(self) -> str:
        try:
            self.k.permissions.check(Context("titan-three"), Permission.FINANCIAL_ACTION, "payment", "diagnostic")
        except PermissionDenied:
            return "action financière refusée sans autorisation"
        raise AssertionError("action financière acceptée")

    def _secrets(self) -> str:
        self.k.secrets.set("_diag", "valeur")
        try:
            assert self.k.secrets.get("_diag") == "valeur"
            assert b"valeur" not in self.k.secrets.data_path.read_bytes()
        finally:
            self.k.secrets.delete("_diag")
        return "chiffrement et relecture vérifiés"

    def _backup(self) -> str:
        p = self.k.db.backup()
        assert self.k.db._healthy(p)
        return f"{p.name} ({p.stat().st_size // 1024} Ko) relue avec succès"

    def _disk(self) -> str:
        free = shutil.disk_usage(self.k.paths.home).free
        assert free > 500_000_000, f"seulement {free // 10**6} Mo libres"
        return f"{free / 10**9:.1f} Go libres"

    def _openrouter(self) -> str:
        if not self.k.api.configured:
            raise Blocked("aucune clé configurée (Paramètres)")
        if self.k.settings.get("offline_mode"):
            raise Blocked("mode hors ligne activé")
        try:
            self.k.api.verify()
        except ApiUnavailable as e:
            raise Blocked(str(e)) from e
        except ApiAuthError as e:
            raise AssertionError(str(e)) from e
        return f"clé acceptée, {sum(m['free'] for m in self.k.api.catalog())} modèles gratuits"

    def _cloud(self) -> str:
        if not self.k.cloud.configured:
            raise Blocked("aucun serveur configuré (optionnel)")
        self.k.cloud.check()
        return "serveur joignable"

    def _browser(self) -> str:
        if not self.k.browser.installed():
            raise Blocked("module Playwright non installé (optionnel)")
        try:
            return "navigateur lancé : " + self.k.browser.probe()
        except BrowserUnavailable as e:
            raise Blocked(str(e)) from e

    def _voice(self) -> str:
        if not self.k.voice.installed():
            raise Blocked("module Vosk non installé (optionnel)")
        if not self.k.voice.ready("fr"):
            raise Blocked("modèle vocal français non téléchargé (optionnel)")
        return "modèle français prêt"
