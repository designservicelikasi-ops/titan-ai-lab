"""Filesystem layout. Nothing here depends on the developer's machine."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from platformdirs import user_data_dir


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def resource_root() -> Path:
    """Folder that contains `assets/` (repository root, or the PyInstaller bundle)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Paths:
    home: Path

    @classmethod
    def default(cls) -> Paths:
        env = os.environ.get("TITAN_HOME")
        return cls(Path(env).expanduser() if env else Path(user_data_dir("TITAN AI LAB", appauthor=False)))

    def ensure(self) -> Paths:
        for p in (self.brains, self.skills, self.workspaces, self.backups, self.reports, self.logs, self.trash, self.models):
            p.mkdir(parents=True, exist_ok=True)
        if os.name == "posix":
            os.chmod(self.home, 0o700)
        return self

    @property
    def main_db(self) -> Path:
        return self.home / "titan.db"

    @property
    def brains(self) -> Path:
        return self.home / "brains"

    @property
    def skills(self) -> Path:
        return self.home / "skills"

    @property
    def workspaces(self) -> Path:
        return self.home / "workspaces"

    @property
    def backups(self) -> Path:
        return self.home / "backups"

    @property
    def reports(self) -> Path:
        return self.home / "reports"

    @property
    def logs(self) -> Path:
        return self.home / "logs"

    @property
    def trash(self) -> Path:
        return self.home / "trash"

    @property
    def models(self) -> Path:
        return self.home / "models"


def core_binary() -> Path | None:
    """Locate the Rust core, or None when it was not built (the Python fallback is then used)."""
    name = "titan-core.exe" if os.name == "nt" else "titan-core"
    candidates = [resource_root() / name, resource_root() / "core-rust" / "target" / "release" / name,
                  resource_root() / "core-rust" / "target" / "debug" / name]
    env = os.environ.get("TITAN_CORE_BIN")
    if env:
        candidates.insert(0, Path(env))
    return next((c for c in candidates if c.is_file()), None)
