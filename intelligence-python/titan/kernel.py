"""Composition root: one object owning every engine. The interface, the local API and the worker all use it."""

from __future__ import annotations

import logging
import logging.handlers
import os
import threading
import time
from pathlib import Path
from typing import Any

import httpx

from .agents import AgentManager, AgentRuntime
from .agents.manager import SKILL_OWNER
from .automation import AutomationEngine
from .brains import BrainRegistry
from .browser import BrowserEngine
from .business import BusinessIntelligence
from .competition import Arena
from .config import Paths
from .core_bridge import open_core
from .database import MAIN_MIGRATIONS, Database
from .development import DevEngine
from .documents import DocumentAnalyzer
from .events import EventBus
from .evolution import DreamMode, EvolutionEngine
from .files import FileIntelligence
from .finance import FinanceCenter
from .intelligence_router import Router
from .learning import LearningCenter
from .memory import MemoryStore, choose_name
from .mission_engine import MissionEngine
from .monitor import ResourceMonitor
from .openrouter import OpenRouter
from .pc_control import PCControl
from .qa import Diagnostics
from .reports import ReportEngine
from .research import ResearchEngine, WebClient
from .sandbox import Sandbox
from .security.permissions import PermissionEngine, UserAuthority
from .security.scan import redact
from .security.secrets import SecretStore
from .settings import Settings
from .skill_factory import SkillFactory
from .sync import CloudClient
from .utils import dumps, now
from .voice import Transcriber

log = logging.getLogger("titan.kernel")
JOURNAL = {"agent.created": "INFO", "mission.finished": "INFO", "skill.created": "INFO", "skill.tested": "INFO", "skill.disabled": "WARNING", "skill.shared": "INFO", "security.denied": "WARNING", "security.approval_required": "WARNING",
           "security.approval_decided": "INFO", "security.grants": "WARNING", "pc.action": "INFO", "files.indexed": "INFO", "dev.finished": "INFO", "arena.finished": "INFO", "cloud.synced": "INFO", "core.emergency_stop": "WARNING",
           "automation.fired": "INFO", "brain.verified": "INFO", "api.call": "INFO", "kernel.emergency_stop": "WARNING", "kernel.reset": "INFO"}


class AlreadyRunning(RuntimeError):
    pass


class InstanceLock:
    """Two processes must never write the same data folder."""

    def __init__(self, path: Path) -> None:
        self._f = path.open("a+")
        try:
            if os.name == "nt":
                import msvcrt
                self._f.seek(0)
                msvcrt.locking(self._f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(self._f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            self._f.close()
            raise AlreadyRunning("TITAN AI LAB est déjà ouvert") from e

    def release(self) -> None:
        self._f.close()


class _Redact(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg, record.args = redact(record.getMessage()), ()
        return True


class Kernel:
    def __init__(self, home: Path | None = None, *, api_transport: httpx.BaseTransport | None = None, web: WebClient | None = None, cloud_transport: httpx.BaseTransport | None = None,
                 api_base: str | None = None, prefer_rust: bool = True, background: bool = False, sleep=time.sleep) -> None:
        self.paths = (Paths(Path(home)) if home else Paths.default()).ensure()
        self.lock = InstanceLock(self.paths.home / ".lock")
        self._logging()
        self.bus = EventBus()
        self.db = Database(self.paths.main_db, MAIN_MIGRATIONS, self.paths.backups)
        self.settings = Settings(self.db)
        self.secrets = SecretStore(self.paths.home)
        self.core = open_core(self.bus, prefer_rust)
        self.sandbox = Sandbox(self.core)
        self.brains = BrainRegistry(self.paths.brains, self.paths.backups, self.bus)
        self.permissions = PermissionEngine(self.db, self.bus)
        self.agents = AgentManager(self.db, self.brains, self.bus)
        self.agents.ensure_builtin()
        self.factory = SkillFactory(self.paths, self.sandbox, self.bus)
        kw: dict[str, Any] = {"transport": api_transport, "sleep": sleep}
        if api_base:
            kw["base_url"] = api_base
        self.api = OpenRouter(self.db, self.secrets, self.settings, self.bus, **kw)
        self.router = Router(self.db, self.factory)
        self.web = web or WebClient(offline=lambda: bool(self.settings.get("offline_mode")))
        self.research = ResearchEngine(self.web)
        self.pc = PCControl(self.paths, self.db, self.settings, self.permissions, self.core, self.sandbox, self.bus)
        self.dev = DevEngine(self.paths, self.db, self.sandbox, self.factory, self.api, self.permissions, self.bus)
        self.runtime = AgentRuntime(self.agents, self.router, self.factory, self.api, self.dev, self.permissions, self.pc, self.research)
        self.files = FileIntelligence(self.db, self.core, self.pc, self.permissions, self.bus)
        self.runtime.file_search = self.files.search
        self.missions = MissionEngine(self.db, self.agents, self.runtime, self.api, self.permissions, self.core, self.settings, self.bus)
        self.arena = Arena(self.db, self.agents, self.runtime, self.api, self.factory, self.bus)
        self.documents = DocumentAnalyzer()
        self.business = BusinessIntelligence()
        self.memory = MemoryStore(self.db)
        self.learning = LearningCenter(self.permissions, self.pc, self.research, self.documents)
        self.monitor = ResourceMonitor(self.db, self.core, self.api)
        self.evolution = EvolutionEngine(self.db, self.agents)
        self.dream = DreamMode(self.db, self.agents, self.factory, self.settings, self.monitor.sample, self.bus)
        self.reports = ReportEngine(self.db, self.agents, self.api, self.paths.reports)
        self.browser = BrowserEngine(self.paths, self.permissions, self.web)
        self.voice = Transcriber(self.paths.models)
        self.finance = FinanceCenter(self.db)
        self.cloud = CloudClient(self.db, self.secrets, self.settings, self.bus, transport=cloud_transport)
        self.automation = AutomationEngine(self.db, self.bus, self.monitor.metric)
        self.diagnostics = Diagnostics(self)
        self.stopped = False
        self._register_actions()
        self.bus.subscribe("*", self._journal)
        self._halt = threading.Event()
        self._thread: threading.Thread | None = None
        self._user: UserAuthority | None = None
        if background:
            self.start_background()

    # -- start-up -----------------------------------------------------------------------------------
    def _logging(self) -> None:
        root = logging.getLogger("titan")
        root.setLevel(logging.INFO)
        self._handler = logging.handlers.RotatingFileHandler(self.paths.logs / "titan.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8", delay=True)
        self._handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
        self._handler.addFilter(_Redact())
        root.addHandler(self._handler)

    def user(self) -> UserAuthority:
        """Handed once, to the interface."""
        if self._user is not None:
            raise RuntimeError("user authority already taken")
        self._user = self.permissions.issue_authority()
        return self._user

    def install_seeds(self) -> list[dict]:
        ids = {a["id"] for a in self.agents.list() if a["builtin"]}
        return self.factory.install_seeds({i: self.brains.get(i) for i in ids}, SKILL_OWNER)

    def first_run(self) -> dict[str, Any] | None:
        if self.settings.get("first_run_done"):
            return None
        self.install_seeds()
        name, reason, origin = choose_name(self.api)
        self.settings.set("assistant_name", name)
        self.settings.set("assistant_name_reason", reason)
        self.settings.set("first_run_done", True)
        self.memory.add("Nom de l'assistant", f"{name} — {reason} ({origin})", "fact")
        return {"name": name, "reason": reason, "origin": origin}

    def start_background(self) -> None:
        if self._thread is None:
            self.missions.recover()
            self._thread = threading.Thread(target=self._scheduler, daemon=True, name="titan-scheduler")
            self._thread.start()

    def _scheduler(self) -> None:
        n = 0
        while not self._halt.wait(15):
            n += 1
            try:
                if not self.stopped:
                    self.monitor.sample(store=n % 4 == 0)
                    self.automation.tick()
                    self.missions.retry_waiting()
                    if n % 20 == 0:
                        self._auto_backup()
            except Exception:
                log.exception("scheduler tick failed")

    def _auto_backup(self) -> None:
        if not self.settings.get("auto_backup"):
            return
        last = self.settings.get_json("last_backup") or ""
        if last[:10] != now()[:10]:
            self.backup()

    def backup(self) -> list[Path]:
        files = [self.db.backup(), *self.brains.backup_all()]
        self.settings.set_json("last_backup", now())
        return files

    # -- automation actions --------------------------------------------------------------------------
    def _register_actions(self) -> None:
        a = self.automation

        def mission(c: dict) -> str:
            mid = self.missions.create(str(c["objective"]), agent_id=c.get("agent_id"), budget_calls=int(c.get("budget_calls", 10)))
            self.missions.start(mid)
            return f"mission {mid}"

        a.register("mission", mission)
        a.register("backup", lambda c: f"{len(self.backup())} fichiers sauvegardés")
        a.register("report", lambda c: self.reports.period(str(c.get("kind", "daily"))))
        a.register("dream", lambda c: f"{len(self.dream.run()['agents'])} agents analysés")
        a.register("sync", lambda c: dumps(self.cloud.sync()))
        a.register("notify", self._notify)

    def _notify(self, c: dict) -> str:
        self.bus.publish("notification", message=str(c["message"]))
        return str(c["message"])

    # -- journal and emergency stop ---------------------------------------------------------------------
    def _journal(self, topic: str, payload: dict[str, Any]) -> None:
        level = JOURNAL.get(topic)
        if level:
            text = ", ".join(f"{k}={v}" for k, v in payload.items() if v is not None)[:600]
            self.db.insert("activity", {"ts": now(), "level": level, "source": topic, "message": redact(text), "data": redact(dumps(payload))[:4000]})

    def activity(self, limit: int = 200, level: str | None = None) -> list[dict]:
        return self.db.query("SELECT * FROM activity WHERE :l IS NULL OR level=:l ORDER BY id DESC LIMIT :n", l=level, n=limit)

    def emergency_stop(self) -> dict[str, int]:
        """Stops processes, missions, API calls and background work. Nothing restarts until reset()."""
        self.stopped = True
        self.api.stop()
        self.dream.stop()
        paused = 0
        for m in self.missions.list("RUNNING") + self.missions.list("PENDING"):
            self.missions.pause(m["id"])
            paused += 1
        killed = self.core.emergency_stop()
        self.bus.publish("kernel.emergency_stop", killed=killed, paused=paused)
        return {"killed": killed, "paused": paused}

    def reset(self) -> None:
        self.core.reset_stop()
        self.api.resume()
        self.stopped = False
        self.bus.publish("kernel.reset")

    def close(self) -> None:
        self._halt.set()
        self.missions.close()
        self.automation.close()
        if self._thread:
            self._thread.join(5)
        for c in (self.api, self.web, self.cloud, self.core):
            c.close()
        self.brains.close()
        self.db.close()
        logging.getLogger("titan").removeHandler(self._handler)
        self._handler.close()
        self.lock.release()
