"""Main window: navigation, status bar, emergency stop, notifications."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QButtonGroup,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from titan.kernel import Kernel
from titan.security.permissions import Context

from . import theme
from .pages import GROUPS
from .voice import Recorder, Speaker
from .widgets import Page, Toast, button, label


class MainWindow(QMainWindow):
    bus_event = Signal(str, object)

    def __init__(self, kernel: Kernel) -> None:
        super().__init__()
        self.k = kernel
        self._authority = kernel.user()
        self.speaker, self.recorder = Speaker(), Recorder()
        self.api_server: Any = None
        self.setWindowTitle("TITAN AI LAB")
        self.resize(1320, 840)
        self.setMinimumSize(760, 520)
        self._classes: dict[str, type[Page]] = {c.title: c for _, cs in GROUPS for c in cs}
        self.pages: dict[str, Page] = {}
        self._busy = 0
        self.last_toast = ""
        root = QWidget()
        root.setObjectName("root")
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)
        h.addWidget(self._sidebar())
        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self._topbar())
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)
        self.setCentralWidget(root)
        self.bus_event.connect(self._on_event)
        self._off = kernel.bus.subscribe("*", lambda t, p: self.bus_event.emit(t, p))
        QShortcut(QKeySequence("Ctrl+Shift+X"), self, activated=self.emergency)
        self._timer = QTimer(self, interval=5000)
        self._timer.timeout.connect(self.update_status)
        self._timer.start()
        self._dirty = QTimer(self, singleShot=True, interval=250)
        self._dirty.timeout.connect(self._refresh_current)
        self.go("Overview")
        self.update_status()

    # -- layout ------------------------------------------------------------------------------------
    def _sidebar(self) -> QWidget:
        outer = QWidget()
        outer.setObjectName("sidebar")
        outer.setFixedWidth(206)
        ov = QVBoxLayout(outer)
        ov.setContentsMargins(0, 0, 0, 0)
        b = label("TITAN AI LAB", "brand", False)
        b.setContentsMargins(16, 18, 0, 8)
        ov.addWidget(b)
        inner = QWidget()
        inner.setObjectName("sidebar")
        v = QVBoxLayout(inner)
        v.setContentsMargins(0, 0, 0, 12)
        v.setSpacing(0)
        self.nav, group = {}, QButtonGroup(self)
        for name, classes in GROUPS:
            v.addWidget(label(name, "group"))
            for c in classes:
                nb = button(c.title.replace("&", "&&"), lambda t=c.title: self.go(t), "nav")
                nb.setAccessibleName(c.title)
                nb.setCheckable(True)
                group.addButton(nb)
                self.nav[c.title] = nb
                v.addWidget(nb)
        v.addStretch(1)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setWidget(inner)
        ov.addWidget(sc, 1)
        return outer

    def _topbar(self) -> QWidget:
        w = QWidget()
        w.setObjectName("topbar")
        h = QHBoxLayout(w)
        h.setContentsMargins(24, 8, 24, 8)
        h.setSpacing(16)
        self.status_mode, self.status_api, self.status_res, self.status_busy = (label("", "muted", False) for _ in range(4))
        for x in (self.status_mode, self.status_api, self.status_res, self.status_busy):
            h.addWidget(x)
        h.addStretch(1)
        self.btn_approvals = button("Confirmations (0)", lambda: self.go("Activity Center"), tip="Actions en attente de votre accord")
        self.btn_stop = button("Arrêt d'urgence", self.emergency, "danger", "Ctrl+Maj+X : interrompt tout immédiatement")
        self.btn_reset = button("Reprendre", self.resume, "primary")
        self.btn_reset.hide()
        for b in (self.btn_approvals, self.btn_stop, self.btn_reset):
            h.addWidget(b)
        return w

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        w = self.width()
        self.status_res.setVisible(w >= 1120)
        self.status_api.setVisible(w >= 900)
        self.status_mode.setVisible(w >= 820)

    # -- navigation ----------------------------------------------------------------------------------
    def go(self, title: str) -> Page:
        if title not in self.pages:  # pages are built on first visit: faster start, less memory
            page = self._classes[title](self)
            self.pages[title] = page
            self.stack.addWidget(page)
        page = self.pages[title]
        self.stack.setCurrentWidget(page)
        self.nav[title].setChecked(True)
        page.visit()
        self._safe_refresh(page)
        return page

    def _safe_refresh(self, page: Page) -> None:
        try:
            page.refresh()
        except Exception as e:
            self.toast(f"Affichage : {e}", "error")

    def current(self) -> Page:
        return self.stack.currentWidget()  # type: ignore[return-value]

    def _refresh_current(self) -> None:
        self._safe_refresh(self.current())

    def _on_event(self, topic: str, payload: dict) -> None:
        if topic == "notification":
            self.toast(payload.get("message", ""))
        elif topic == "security.approval_required":
            self.toast(f"Confirmation requise : {payload.get('action')}")
            self.update_status()
        elif topic == "mission.finished":
            self.toast(f"Mission {payload.get('status')} : {payload.get('objective', '')[:80]}", "ok" if payload.get("status") == "COMPLETED" else "error")
        for p in self.pages.values():
            p.on_event(topic, payload)
        if topic.startswith(("mission.", "skill.", "arena.", "dev.", "security.", "kernel.", "cloud.", "agent.", "brain.")) and not self._dirty.isActive():
            self._dirty.start()

    # -- status ----------------------------------------------------------------------------------------
    def update_status(self) -> None:
        k = self.k
        self.status_mode.setText("ARRÊT D'URGENCE" if k.stopped else "Hors ligne" if k.settings.get("offline_mode") else "En ligne")
        why = k.api.why_unavailable()
        u = k.api.usage_today()
        self.status_api.setText(f"OpenRouter : {'prêt' if not why else 'indisponible'} · {u['calls']}/{k.settings.get('daily_call_limit')} appels")
        self.status_api.setToolTip(why)
        m = k.monitor.sample()
        self.status_res.setText(f"CPU {m['cpu_percent']:.0f} % · RAM {m['ram_percent']:.0f} % · TITAN {m['titan_rss'] / 1e6:.0f} Mo")
        n = len(k.permissions.pending())
        self.btn_approvals.setText(f"Confirmations ({n})")
        self.btn_stop.setVisible(not k.stopped)
        self.btn_reset.setVisible(k.stopped)

    def busy(self, delta: int) -> None:
        self._busy += delta
        self.status_busy.setText(f"{self._busy} tâche(s) en cours" if self._busy else "")

    def toast(self, text: str, kind: str = "info") -> None:
        self.last_toast = f"{kind}:{text}"
        Toast(self, text, kind, bool(self.k.settings.get("animations")))

    # -- actions ------------------------------------------------------------------------------------------
    def authority(self) -> Any:
        return self._authority

    def user_context(self) -> Context:
        return Context("user", authority=self._authority)

    def emergency(self) -> None:
        r = self.k.emergency_stop()
        if self.recorder.active:
            self.recorder.stop().unlink(missing_ok=True)
        self.speaker.stop()
        self.toast(f"Arrêt d'urgence : {r['killed']} processus arrêtés, {r['paused']} missions en pause", "error")
        self.update_status()
        self._refresh_current()

    def resume(self) -> None:
        self.k.reset()
        self.toast("Système réactivé. Les missions restent en pause : reprenez celles que vous souhaitez.", "ok")
        self.update_status()
        self._refresh_current()

    # -- dialogs (one place, so that tests can replace them) -------------------------------------------------
    def confirm(self, text: str) -> bool:
        return QMessageBox.question(self, "Confirmation", text) == QMessageBox.StandardButton.Yes

    def ask_text(self, title: str, prompt: str, value: str = "") -> str:
        text, ok = QInputDialog.getMultiLineText(self, title, prompt, value)
        return text if ok else ""

    def pick_file(self, title: str, pattern: str = "Tous les fichiers (*)") -> str:
        return QFileDialog.getOpenFileName(self, title, "", pattern)[0]

    def pick_files(self, title: str) -> list[str]:
        return QFileDialog.getOpenFileNames(self, title)[0]

    def pick_folder(self, title: str) -> str:
        return QFileDialog.getExistingDirectory(self, title)

    def pick_save(self, title: str, name: str) -> str:
        return QFileDialog.getSaveFileName(self, title, name)[0]

    def open_path(self, path: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def stop_api_server(self) -> None:
        if self.api_server:
            self.api_server.should_exit = True
            self.api_server = None

    def closeEvent(self, e: QCloseEvent) -> None:
        self._timer.stop()
        self._off()
        self.stop_api_server()
        if self.recorder.active:
            self.recorder.stop().unlink(missing_ok=True)
        self.speaker.stop()
        from PySide6.QtCore import QThreadPool
        QThreadPool.globalInstance().waitForDone(3000)
        e.accept()


__all__ = ["MainWindow", "theme"]
