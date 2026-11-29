"""Persistent worker: python -m titan_cloud.worker. Executes queued missions with a headless TITAN kernel."""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
from pathlib import Path

from titan.kernel import Kernel
from titan.security.permissions import Permission

from .store import CloudStore

log = logging.getLogger("titan.worker")
#: A server never controls a desktop and never acts outside.
CLOUD_PERMISSIONS = [Permission.READ, Permission.ANALYZE, Permission.CREATE, Permission.EXECUTE]
WAITING = ("WAITING_API", "WAITING_APPROVAL", "PAUSED", "RUNNING", "PENDING")


class Worker:
    def __init__(self, store: CloudStore, kernel: Kernel, name: str | None = None, beat: float = 20) -> None:
        self.store, self.kernel, self.beat = store, kernel, beat
        self.name = name or f"{socket.gethostname()}-{os.getpid()}"
        self.stop = threading.Event()

    def step(self) -> str | None:
        """Process one mission; returns its id, or None when the queue is empty."""
        m = self.store.claim(self.name)
        if not m:
            return None
        k = self.kernel
        # The local mission has the cloud id: after a crash, finished sub-tasks are not executed again.
        if not k.db.one("SELECT 1 AS x FROM mission WHERE id=:i", i=m["id"]):
            k.missions.create(m["objective"], priority=m["priority"], permissions=CLOUD_PERMISSIONS, budget_calls=int(m["params"].get("budget_calls", 20)), mission_id=m["id"], location="cloud")
        done = threading.Event()

        def keep_alive() -> None:
            while not done.wait(self.beat):
                if not self.store.heartbeat(m["id"], self.name):
                    k.missions.cancel(m["id"])
                    return

        t = threading.Thread(target=keep_alive, daemon=True)
        t.start()
        try:
            k.db.execute("UPDATE mission SET status='PENDING' WHERE id=:i AND status NOT IN ('COMPLETED','FAILED','CANCELLED')", i=m["id"])
            r = k.missions.run(m["id"])
        finally:
            done.set()
            t.join(5)
        if r["status"] in WAITING:
            self.store.release(m["id"], self.name)
        else:
            self.store.finish(m["id"], self.name, r["status"], (r["result"] or {}).get("report"), r["error"])
        return m["id"]

    def loop(self, idle: float = 10) -> None:
        while not self.stop.is_set():
            try:
                if self.step() is None:
                    self.stop.wait(idle)
            except Exception:
                log.exception("worker step failed")
                self.stop.wait(idle)


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    home = Path(os.environ.get("TITAN_HOME", "/var/lib/titan"))
    k = Kernel(home)
    key = os.environ.get("OPENROUTER_API_KEY")
    if key:
        k.api.set_key(key)
    w = Worker(CloudStore(os.environ["DATABASE_URL"]), k)
    for s in (signal.SIGTERM, signal.SIGINT):
        signal.signal(s, lambda *_: w.stop.set())
    try:
        w.loop()
    finally:
        k.close()


if __name__ == "__main__":
    main()
