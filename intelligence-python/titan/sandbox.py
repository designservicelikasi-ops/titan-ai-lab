"""Runs inspected Python code in an isolated interpreter through the core."""

from __future__ import annotations

import json
import os
import sys
import sysconfig
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import is_frozen
from .core_bridge import PythonCore, RustCore
from .security import sandbox_runner
from .security.sandbox_runner import MARK


@dataclass
class SandboxResult:
    ok: bool
    result: Any = None
    error: str | None = None
    stdout: str = ""
    stderr: str = ""
    timed_out: bool = False
    cancelled: bool = False
    duration_ms: int = 0


def _interpreter_roots() -> list[str]:
    roots = {sys.prefix, sys.base_prefix, sysconfig.get_path("stdlib"), str(Path(sys.executable).resolve().parent)}
    if is_frozen():
        roots.add(getattr(sys, "_MEIPASS", ""))
    return [r for r in roots if r]


class Sandbox:
    def __init__(self, core: RustCore | PythonCore) -> None:
        self.core = core

    @staticmethod
    def command() -> tuple[str, list[str]]:
        if is_frozen():  # no Python is needed on the user's PC
            twin = Path(sys.executable).with_name("titan-sandbox.exe" if os.name == "nt" else "titan-sandbox")
            return (str(twin), []) if twin.exists() else (sys.executable, ["--titan-sandbox"])
        return sys.executable, ["-I", "-B", str(Path(sandbox_runner.__file__).resolve())]

    def _run(self, mode: str, target: Path, *, params: dict | None = None, args: list[str] | None = None, workdir: Path | None = None,
             read_roots: list[Path] | None = None, write_roots: list[Path] | None = None, network: bool = False, timeout: float = 30, task_id: str | None = None) -> SandboxResult:
        with tempfile.TemporaryDirectory(prefix="titan-sbx-") as tmp:
            scratch = Path(tmp, "work")
            scratch.mkdir()
            cwd = workdir or scratch
            policy = Path(tmp, "policy.json")
            code_root = target if target.is_dir() else target.parent
            policy.write_text(json.dumps({
                "write_roots": [str(scratch), *[str(p) for p in (write_roots or [])]],
                "read_roots": [*_interpreter_roots(), str(code_root), str(cwd), *[str(p) for p in (read_roots or [])]],
                "code_root": str(code_root), "network": network, "cpu_seconds": max(1, int(timeout) + 1),
            }), encoding="utf-8")
            program, prefix = self.command()
            env = {"PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1", "TMPDIR": str(scratch), "TEMP": str(scratch), "TMP": str(scratch), "HOME": str(scratch), "PYTHONHASHSEED": "0"}
            if is_frozen() and os.name == "posix":
                env["PATH"] = "/usr/bin:/bin"
            r = self.core.run(program, [*prefix, str(policy), mode, str(target), *(args or [])], cwd=str(cwd), env=env, timeout=timeout,
                              stdin=json.dumps(params or {}), task_id=task_id)
        head, sep, rest = r.stdout.rpartition(MARK)
        if sep:
            body, _, payload = head.rpartition(MARK)
            try:
                data = json.loads(payload)
                return SandboxResult(bool(data.get("ok")), data.get("result"), data.get("error") or data.get("traceback"), body.strip(), r.stderr, r.timed_out, r.cancelled, r.duration_ms)
            except ValueError:
                pass
        why = "délai dépassé" if r.timed_out else "annulé" if r.cancelled else f"arrêt anormal (code {r.exit_code}) {r.stderr[-500:]}"
        return SandboxResult(False, None, why, r.stdout, r.stderr, r.timed_out, r.cancelled, r.duration_ms)

    def run_skill(self, script: Path, params: dict, **kw: Any) -> SandboxResult:
        return self._run("skill", script, params=params, **kw)

    def run_script(self, script: Path, args: list[str] | None = None, **kw: Any) -> SandboxResult:
        return self._run("script", script, args=args, **kw)

    def run_tests(self, directory: Path, **kw: Any) -> SandboxResult:
        return self._run("unittest", directory, **kw)
