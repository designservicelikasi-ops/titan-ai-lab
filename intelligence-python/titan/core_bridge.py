"""Client of the Rust core, with a Python fallback offering the same interface."""

from __future__ import annotations

import hashlib
import itertools
import json
import logging
import os
import queue
import signal
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import psutil

from .config import core_binary
from .events import EventBus

log = logging.getLogger("titan.core")


class CoreError(RuntimeError):
    pass


@dataclass
class RunResult:
    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    cancelled: bool = False
    truncated: bool = False
    duration_ms: int = 0

    @property
    def ok(self) -> bool:
        return self.exit_code == 0 and not self.timed_out and not self.cancelled


class RustCore:
    name = "rust"

    def __init__(self, binary: Path, bus: EventBus | None = None) -> None:
        self.binary, self.bus = binary, bus
        self._ids, self._task_ids = itertools.count(1), itertools.count(1)
        self._pending: dict[int, queue.Queue] = {}
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._closed = False
        self._start()

    def _start(self) -> None:
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen([str(self.binary)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=flags)
        threading.Thread(target=self._read, args=(self._proc,), daemon=True, name="titan-core-reader").start()
        self._send("subscribe", {}, 10)

    def _read(self, proc: subprocess.Popen) -> None:
        assert proc.stdout
        for raw in proc.stdout:
            try:
                msg = json.loads(raw)
            except ValueError:
                continue
            if "event" in msg:
                if self.bus:
                    self.bus.publish(msg["event"]["topic"], **(msg["event"].get("payload") or {}))
                continue
            with self._lock:
                q = self._pending.pop(msg.get("id"), None)
            if q:
                q.put(msg)
        with self._lock:
            orphans, self._pending = list(self._pending.values()), {}
        for q in orphans:
            q.put({"ok": False, "error": "titan-core stopped"})

    def _send(self, method: str, params: dict, timeout: float) -> Any:
        q: queue.Queue = queue.Queue(1)
        proc = self._proc
        assert proc and proc.stdin
        with self._lock:
            rid = next(self._ids)
            self._pending[rid] = q
            try:
                proc.stdin.write((json.dumps({"id": rid, "method": method, "params": params}) + "\n").encode())
                proc.stdin.flush()
            except (OSError, ValueError) as e:
                self._pending.pop(rid, None)
                raise CoreError("titan-core is not running") from e
        try:
            msg = q.get(timeout=timeout)
        except queue.Empty:
            with self._lock:
                self._pending.pop(rid, None)
            raise CoreError(f"titan-core did not answer '{method}'") from None
        if not msg["ok"]:
            raise CoreError(msg["error"])
        return msg["result"]

    def call(self, method: str, timeout: float = 30, **params: Any) -> Any:
        if self._closed:
            raise CoreError("titan-core is closed")
        if self._proc is None or self._proc.poll() is not None:
            log.warning("titan-core died, restarting it")
            self._start()
        return self._send(method, params, timeout)

    def run(self, program: str, args: list[str], *, cwd: str | None = None, env: dict[str, str] | None = None, timeout: float = 60,
            stdin: str = "", task_id: str | None = None, max_output: int = 1_000_000) -> RunResult:
        r = self.call("run", timeout=timeout + 15, task_id=task_id or f"t{os.getpid()}-{next(self._task_ids)}", program=program, args=args, cwd=cwd, env=env or {},
                      timeout_ms=int(timeout * 1000), stdin=stdin, max_output=max_output)
        return RunResult(**r)

    def cancel(self, task_id: str) -> bool:
        return self.call("cancel", task_id=task_id)

    def emergency_stop(self) -> int:
        return self.call("emergency_stop")

    def reset_stop(self) -> None:
        self.call("reset_stop")

    def metrics(self) -> dict:
        return self.call("metrics")

    def processes(self, limit: int = 30) -> list[dict]:
        return self.call("processes", limit=limit)

    def hash_tree(self, root: str, excludes: list[str], max_bytes: int = 200 << 20, max_files: int = 20_000) -> dict:
        return self.call("hash_tree", timeout=600, root=root, excludes=excludes, max_bytes=max_bytes, max_files=max_files)

    def close(self) -> None:
        self._closed = True
        if self._proc and self._proc.poll() is None:
            try:
                if self._proc.stdin:
                    self._proc.stdin.close()
                self._proc.wait(5)
            except (OSError, subprocess.TimeoutExpired):
                self._proc.kill()
                self._proc.wait(5)


_FORBIDDEN = {"sudo", "su", "doas", "runas", "shutdown", "reboot", "mkfs", "format", "diskpart", "dd", "sh", "bash", "zsh", "dash", "cmd", "powershell", "pwsh", "reg", "wscript", "cscript"}


class PythonCore:
    """Fallback used when the Rust binary is absent. Slower, same contract."""

    name = "python"

    def __init__(self, bus: EventBus | None = None) -> None:
        self.bus = bus
        self._procs: dict[str, subprocess.Popen] = {}
        self._cancelled: set[str] = set()
        self._lock = threading.Lock()
        self._stopped = False
        self._ids = itertools.count(1)
        psutil.cpu_percent(None)

    @staticmethod
    def _kill(proc: subprocess.Popen) -> None:
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                for c in psutil.Process(proc.pid).children(recursive=True):
                    c.kill()
                proc.kill()
        except (OSError, psutil.Error):
            pass

    def run(self, program: str, args: list[str], *, cwd: str | None = None, env: dict[str, str] | None = None, timeout: float = 60,
            stdin: str = "", task_id: str | None = None, max_output: int = 1_000_000) -> RunResult:
        stem = Path(program.replace("\\", "/")).name.lower().removesuffix(".exe")
        if stem in _FORBIDDEN:
            raise CoreError(f"command '{stem}' is forbidden")
        task_id = task_id or f"p{next(self._ids)}"
        env = dict(env or {})
        if os.name == "nt":
            for k in ("SystemRoot", "SystemDrive", "TEMP", "TMP"):
                env.setdefault(k, os.environ.get(k, ""))
        started = time.monotonic()
        with self._lock:
            if self._stopped:
                raise CoreError("emergency stop is active")
            if task_id in self._procs:
                raise CoreError(f"task '{task_id}' is already running")
            try:
                proc = subprocess.Popen([program, *args], cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        start_new_session=os.name == "posix", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            except OSError as e:
                raise CoreError(f"cannot start '{program}': {e}") from e
            self._procs[task_id] = proc
        timed_out = False
        try:
            out, err = proc.communicate(stdin.encode(), timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            self._kill(proc)
            out, err = proc.communicate()
        finally:
            with self._lock:
                self._procs.pop(task_id, None)
                cancelled = task_id in self._cancelled
                self._cancelled.discard(task_id)
        return RunResult(None if timed_out or cancelled else proc.returncode, out[:max_output].decode("utf-8", "replace"), err[:max_output].decode("utf-8", "replace"),
                         timed_out, cancelled, len(out) > max_output or len(err) > max_output, int((time.monotonic() - started) * 1000))

    def cancel(self, task_id: str) -> bool:
        with self._lock:
            proc = self._procs.get(task_id)
            if not proc:
                return False
            self._cancelled.add(task_id)
        self._kill(proc)
        return True

    def emergency_stop(self) -> int:
        with self._lock:
            self._stopped = True
            ids = list(self._procs)
        return sum(self.cancel(i) for i in ids)

    def reset_stop(self) -> None:
        self._stopped = False

    def metrics(self) -> dict:
        vm, disk, net = psutil.virtual_memory(), psutil.disk_usage(str(Path.home())), psutil.net_io_counters()
        return {"cpu_percent": psutil.cpu_percent(None), "cpus": psutil.cpu_count() or 1, "ram_total": vm.total, "ram_used": vm.total - vm.available,
                "disk_total": disk.total, "disk_free": disk.free, "net_rx": net.bytes_recv, "net_tx": net.bytes_sent}

    def processes(self, limit: int = 30) -> list[dict]:
        rows = []
        for p in psutil.process_iter(["pid", "name", "memory_info"]):
            mem = p.info["memory_info"]
            rows.append({"pid": p.info["pid"], "name": p.info["name"] or "?", "memory": mem.rss if mem else 0, "cpu": 0.0})
        return sorted(rows, key=lambda r: -r["memory"])[:limit]

    def hash_tree(self, root: str, excludes: list[str], max_bytes: int = 200 << 20, max_files: int = 20_000) -> dict:
        if not Path(root).is_dir():
            raise CoreError(f"not a directory: {root}")
        ex, files, skipped, truncated = {e.lower() for e in excludes}, [], 0, False
        for base, dirs, names in os.walk(root, followlinks=False):
            dirs[:] = [d for d in dirs if d.lower() not in ex]
            for n in names:
                p = Path(base, n)
                if n.lower() in ex or p.is_symlink():
                    continue
                if len(files) >= max_files:
                    truncated = True
                    break
                try:
                    st = p.stat()
                    if st.st_size > max_bytes:
                        skipped += 1
                        continue
                    with p.open("rb") as f:
                        digest = hashlib.file_digest(f, "sha256").hexdigest()
                    files.append({"path": str(p), "size": st.st_size, "mtime": int(st.st_mtime), "sha256": digest})
                except OSError:
                    skipped += 1
        return {"files": files, "skipped": skipped, "truncated": truncated}

    def close(self) -> None:
        self.emergency_stop()


def open_core(bus: EventBus | None = None, prefer_rust: bool = True) -> RustCore | PythonCore:
    binary = core_binary() if prefer_rust else None
    if binary:
        try:
            return RustCore(binary, bus)
        except (OSError, CoreError) as e:
            log.error("cannot start titan-core (%s), using the Python fallback", e)
    return PythonCore(bus)
