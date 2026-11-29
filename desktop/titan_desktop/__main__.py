"""Desktop entry point. Also the sandbox and self-test entry point of the packaged application."""

from __future__ import annotations

import sys
import time
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    started = time.perf_counter()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["--titan-sandbox"]:
        from titan.security.sandbox_runner import main as sandbox
        return sandbox(argv[1:])
    if any(a in ("--self-test", "--version", "--serve", "--help", "-h") for a in argv):
        from titan.__main__ import main as headless
        return headless(argv)
    import argparse
    p = argparse.ArgumentParser(prog="titan-ai-lab")
    p.add_argument("--home", type=Path)
    p.add_argument("--smoke", type=Path, metavar="JSON", help="ouvre toutes les pages, écrit un rapport et quitte (contrôle d'installation)")
    a = p.parse_args(argv)

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QIcon, QPixmap
    from PySide6.QtWidgets import QApplication, QMessageBox, QSplashScreen
    from titan.config import resource_root
    from titan.kernel import AlreadyRunning, Kernel

    from . import theme
    from .window import MainWindow
    app = QApplication(sys.argv[:1])
    app.setApplicationName("TITAN AI LAB")
    app.setStyleSheet(theme.QSS)
    icon = resource_root() / "assets" / "icon.png"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    splash = QSplashScreen(QPixmap(str(icon)) if icon.exists() else QPixmap(256, 256))
    splash.show()
    splash.showMessage("Ouverture…", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, QColor(theme.TEXT))
    app.processEvents()
    try:
        k = Kernel(a.home, background=True)
    except AlreadyRunning as e:
        if not a.smoke:
            QMessageBox.information(None, "TITAN AI LAB", str(e))
        return 3
    try:
        if not k.settings.get("first_run_done"):
            splash.showMessage("Test des compétences…", Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter, QColor(theme.TEXT))
            app.processEvents()
        first = k.first_run()
        win = MainWindow(k)
        win.show()
        splash.finish(win)
        app.processEvents()
        ready = time.perf_counter() - started
        if a.smoke:
            return smoke(app, win, k, ready, a.smoke)
        if first:
            win.toast(f"Bienvenue. Je m'appelle {first['name']} : {first['reason']}.", "ok")
            win.go("Settings")
        return app.exec()
    finally:
        k.close()


def smoke(app, win, k, ready: float, out: Path) -> int:
    import json

    from PySide6.QtGui import QFontInfo
    from titan import __version__
    pages, errors = {}, []
    for title in win.nav:
        t = time.perf_counter()
        win.last_toast = ""
        win.go(title)
        app.processEvents()
        pages[title] = round((time.perf_counter() - t) * 1000, 1)
        if win.last_toast.startswith("error:"):
            errors.append(f"{title} {win.last_toast}")
    r = k.runtime.handle("titan-two", "Calcule la moyenne de la liste [2, 4, 9]", record=False)
    if not (r.status == "DONE" and r.data["mean"] == 5):
        errors.append(f"agent local : {r.error}")
    diag = k.diagnostics.run()
    errors += [f"{d['name']} : {d['detail']}" for d in diag if d["status"] == "FAIL"]
    doc = {"version": __version__, "core": k.core.name, "frozen": bool(getattr(sys, "frozen", False)), "platform": app.platformName(), "font": QFontInfo(win.font()).family(), "startup_ms": round(ready * 1000), "pages_ms": pages, "rss_mb": round(k.monitor.sample()["titan_rss"] / 1e6, 1),
           "assistant": k.settings.get("assistant_name"), "diagnostics": diag, "errors": errors}
    out.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    win.go("Overview")
    app.processEvents()
    win.grab().save(str(out.with_suffix(".png")))
    win.close()
    return 1 if errors else 0


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
