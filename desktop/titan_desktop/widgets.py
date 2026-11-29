"""Reusable widgets: cards, tables, charts, toasts, background workers, page base."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QPointF,
    QPropertyAnimation,
    QRectF,
    QRunnable,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFrame,
    QGraphicsOpacityEffect,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLayout,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from . import theme

if TYPE_CHECKING:
    from .window import MainWindow

log = logging.getLogger("titan.desktop")


# -- background work ---------------------------------------------------------------------------
class _Signals(QObject):
    done = Signal(object)
    failed = Signal(object)


class Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.setAutoDelete(False)  # kept alive by the page until its signals are delivered
        self.fn, self.signals = fn, _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as e:
            log.info("action failed: %s", e)
            self.signals.failed.emit(e)
        else:
            self.signals.done.emit(result)


def when(ts: str | None, fmt: str = "%d/%m %H:%M") -> str:
    """Stored times are UTC; the interface shows local time."""
    return datetime.fromisoformat(ts).astimezone().strftime(fmt) if ts else "—"


def money(v: float, digits: int = 2) -> str:
    return f"{v:,.{digits}f}".replace(",", "\u202f").replace(".", ",")


# -- small builders ------------------------------------------------------------------------------
def label(text: str, name: str = "", wrap: bool = True) -> QLabel:
    w = QLabel(text)
    if name:
        w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def button(text: str, fn: Callable[[], Any], kind: str = "", tip: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setObjectName(kind)
    b.setToolTip(tip)
    b.setAccessibleName(text)
    if kind != "nav":
        b.setSizePolicy(QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Fixed)  # a caption is never cut
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda *_: fn())
    return b


class Flow(QWidget):
    """Children on a line that wraps; expanding children share the spare width of their line."""

    GAP = 8

    def __init__(self, items: Sequence[QWidget | None]) -> None:
        super().__init__()
        self._items = list(items)
        for w in self._items:
            if w is not None:
                w.setParent(self)
        p = QSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        p.setHeightForWidth(True)
        self.setSizePolicy(p)

    @staticmethod
    def _least(w: QWidget) -> int:
        return max(w.minimumWidth(), w.minimumSizeHint().width() if not isinstance(w, QLabel) else 0)

    def _want(self, w: QWidget) -> int:
        hint = w.sizeHint().width()
        return max(self._least(w), hint if isinstance(w, (QPushButton, QLabel)) and not (isinstance(w, QLabel) and w.wordWrap()) else min(hint, 220))

    @staticmethod
    def _grows(w: QWidget) -> bool:
        return w.sizePolicy().horizontalPolicy() in (QSizePolicy.Policy.Expanding, QSizePolicy.Policy.MinimumExpanding)

    @staticmethod
    def _height(w: QWidget, width: int) -> int:
        h = w.heightForWidth(width) if w.hasHeightForWidth() else w.sizeHint().height()
        return max(h, w.minimumHeight(), w.minimumSizeHint().height())

    def _arrange(self, width: int, apply: bool) -> int:
        lines: list[list[QWidget | None]] = [[]]
        x = 0
        for w in self._items:
            if w is not None and w.isHidden() and w.testAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide):
                continue
            want = min(self._want(w), width) if w is not None else 0
            if w is not None and any(lines[-1]) and x + want > width:
                lines.append([])
                x = 0
            lines[-1].append(w)
            if w is not None:
                x += want + self.GAP
        y = 0
        for line in lines:
            ws = [w for w in line if w is not None]
            if not ws:
                continue
            size = {w: min(self._want(w), width) for w in ws}
            spare = max(0, width - sum(size.values()) - self.GAP * (len(ws) - 1))
            grow = [w for w in ws if self._grows(w)]
            for w in grow:
                size[w] += spare // len(grow)
            h = max(self._height(w, size[w]) for w in ws)
            stretch = 0 if grow else spare // max(1, sum(w is None for w in line))
            x = 0
            for w in line:
                if w is None:
                    x += stretch
                    continue
                if apply:
                    wh = h if isinstance(w, QFrame) and w.objectName() == "card" else min(h, self._height(w, size[w]))
                    w.setGeometry(x, y + (h - wh) // 2, size[w], wh)
                x += size[w] + self.GAP
            y += h + self.GAP
        return max(0, y - self.GAP)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._arrange(width, False)

    def sizeHint(self) -> QSize:
        w = self.width() if self.width() > 100 else 700
        return QSize(min(700, w), self._arrange(w, False))

    def minimumSizeHint(self) -> QSize:
        return QSize(max((self._least(w) for w in self._items if w is not None), default=0), self._arrange(max(200, self.width()), False))

    def resizeEvent(self, _: Any) -> None:
        self._arrange(self.width(), True)
        self.updateGeometry()

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.LayoutRequest:
            self._arrange(self.width(), True)
            self.updateGeometry()
        return super().event(e)


def row(*items: QWidget | None) -> Flow:
    """Widgets on a line that wraps on narrow windows; None is a stretch."""
    return Flow(items)


def field(placeholder: str, name: str = "") -> QLineEdit:
    e = QLineEdit()
    e.setPlaceholderText(placeholder)
    e.setAccessibleName(name or placeholder)
    return e


def area(placeholder: str, height: int = 90) -> QPlainTextEdit:
    e = QPlainTextEdit()
    e.setPlaceholderText(placeholder)
    e.setAccessibleName(placeholder)
    e.setFixedHeight(height)
    e.setTabChangesFocus(True)
    return e


def combo(items: Sequence[tuple[str, Any]], name: str = "") -> QComboBox:
    c = QComboBox()
    c.setAccessibleName(name)
    c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
    c.setMinimumContentsLength(9)
    for text, data in items:
        c.addItem(text, data)
    return c


def checks(items: Sequence[tuple[str, Any]], columns: int = 4, on: Sequence[Any] = ()) -> tuple[QGridLayout, dict[Any, QCheckBox]]:
    g, boxes = QGridLayout(), {}
    for n, (text, data) in enumerate(items):
        b = QCheckBox(text)
        b.setChecked(data in on)
        boxes[data] = b
        g.addWidget(b, n // columns, n % columns)
    return g, boxes


class Card(QFrame):
    def __init__(self, title: str = "", *content: QWidget | QLayout, hint: str = "") -> None:
        super().__init__()
        self.setObjectName("card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 16, 18, 16)
        self.box.setSpacing(10)
        if title:
            self.box.addWidget(label(title, "h2"))
        if hint:
            self.box.addWidget(label(hint, "muted"))
        self.add(*content)

    def add(self, *content: QWidget | QLayout) -> Card:
        for c in content:
            self.box.addLayout(c) if isinstance(c, QLayout) else self.box.addWidget(c)
        return self


class Stat(QFrame):
    def __init__(self, title: str) -> None:
        super().__init__()
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        v.setSpacing(2)
        self._value, self._note = label("—", "value", False), label("", "muted")
        for w in (label(title, "muted"), self._value, self._note):
            v.addWidget(w)
        self.setMinimumWidth(150)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set(self, value: Any, note: str = "") -> None:
        self._value.setText("—" if value is None else str(value))
        self._note.setText(note)

    @property
    def text(self) -> str:
        return self._value.text()


class Table(QTableWidget):
    def __init__(self, headers: Sequence[str], height: int = 260, stretch: int = 0) -> None:
        super().__init__(0, len(headers))
        self.setHorizontalHeaderLabels(list(headers))
        self.setAlternatingRowColors(True)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.verticalHeader().hide()
        self.setMinimumHeight(height)
        self.setShowGrid(False)
        self.setTabKeyNavigation(False)
        self.setWordWrap(False)
        h = self.horizontalHeader()
        h.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        h.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        h.setMaximumSectionSize(420)
        h.setSectionResizeMode(stretch, QHeaderView.ResizeMode.Stretch)
        h.setMinimumSectionSize(48)
        self.setMinimumWidth(120)
        self._keys: list[Any] = []
        self._stretch = stretch

    def resizeEvent(self, e: Any) -> None:
        super().resizeEvent(e)
        h, narrow = self.horizontalHeader(), self.viewport().width() < 640 and self.columnCount() > 4
        mode = QHeaderView.ResizeMode.Interactive if narrow else QHeaderView.ResizeMode.Stretch
        if h.sectionResizeMode(self._stretch) != mode:  # keep the main column readable on narrow windows
            h.setSectionResizeMode(self._stretch, mode)
            if narrow:
                h.resizeSection(self._stretch, 180)

    def fill(self, rows: Sequence[Sequence[Any]], keys: Sequence[Any] | None = None) -> None:
        current = self.key()
        self.blockSignals(True)
        self.setRowCount(len(rows))
        for r, values in enumerate(rows):
            for c, v in enumerate(values):
                text = "—" if v is None else str(v)
                it = QTableWidgetItem(text[:400])
                it.setToolTip(text[:1000])
                if text in theme.STATUS:
                    it.setForeground(QColor(theme.STATUS[text]))
                self.setItem(r, c, it)
        self._keys = list(keys) if keys is not None else list(range(len(rows)))
        self.clearSelection()
        if current in self._keys:
            self.selectRow(self._keys.index(current))
        else:
            self.setCurrentCell(-1, -1)
        self.blockSignals(False)

    def paintEvent(self, e: Any) -> None:
        super().paintEvent(e)
        if self.rowCount() == 0:
            p = QPainter(self.viewport())
            p.setPen(QColor(theme.MUTED))
            p.drawText(self.viewport().rect(), Qt.AlignmentFlag.AlignCenter, "Aucun élément")

    def key(self) -> Any:
        rows = self.selectionModel().selectedRows() if self.selectionModel() else []
        return self._keys[rows[0].row()] if rows and rows[0].row() < len(self._keys) else None


class Viewer(QTextBrowser):
    def __init__(self, height: int = 240) -> None:
        super().__init__()
        self.setMinimumHeight(height)
        self.setOpenLinks(False)  # content may come from the web
        self.setPlaceholderText("Le résultat s'affichera ici")

    def markdown(self, text: str) -> None:
        self.setMarkdown(text)

    def plain(self, text: str) -> None:
        self.setPlainText(text)


# -- charts --------------------------------------------------------------------------------------
class Chart(QWidget):
    """Line or bar chart on one axis, with hover readout, legend and an exact table in its tooltip-free data()."""

    def __init__(self, kind: str = "line", height: int = 220, unit: str = "") -> None:
        super().__init__()
        self.kind, self.unit = kind, unit
        self.labels: list[str] = []
        self.series: list[tuple[str, list[float]]] = []
        self._hover = -1
        self.setMinimumHeight(height)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def data(self, labels: Sequence[str], series: Sequence[tuple[str, Sequence[float]]]) -> None:
        assert len(series) <= len(theme.SERIES)
        self.labels, self.series = list(labels), [(n, [float(v) for v in vs]) for n, vs in series]
        self._hover = -1
        self.setAccessibleDescription("; ".join(f"{n} : " + ", ".join(f"{lab} {v:g}" for lab, v in zip(self.labels, vs, strict=True)) for n, vs in self.series)[:2000])
        self.update()

    @property
    def empty(self) -> bool:
        return not self.labels or not self.series

    def _plot(self) -> QRectF:
        return QRectF(52, 14, max(10, self.width() - 70), max(10, self.height() - (70 if len(self.series) > 1 else 44)))

    def _x(self, i: int, r: QRectF) -> float:
        n = len(self.labels)
        if self.kind == "bar":
            return r.left() + r.width() * (i + 0.5) / n
        return r.center().x() if n == 1 else r.left() + r.width() * i / (n - 1)

    @staticmethod
    def nice(v: float) -> float:
        if v <= 0:
            return 1.0
        mag = 10.0 ** (len(str(int(v))) - 1) if v >= 1 else 0.1
        while mag > v:
            mag /= 10
        return next(m * mag for m in (1, 2, 4, 5, 10) if m * mag >= v - 1e-12)

    def paintEvent(self, _: Any) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = QFont(self.font())
        f.setPixelSize(11)
        p.setFont(f)
        muted, grid = QColor(theme.MUTED), QPen(QColor(theme.BORDER), 1)
        r = self._plot()
        if self.empty:
            p.setPen(muted)
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Aucune donnée mesurée pour l'instant")
            return
        hi = self.nice(max((max(vs, default=0) for _, vs in self.series), default=0))
        low = min((min(vs, default=0) for _, vs in self.series), default=0)
        lo = -self.nice(-low) if low < 0 else 0.0

        def y(v: float) -> float:
            return r.bottom() - r.height() * (v - lo) / (hi - lo)

        for k in range(5):
            v = lo + (hi - lo) * k / 4
            p.setPen(grid)
            p.drawLine(QPointF(r.left(), y(v)), QPointF(r.right(), y(v)))
            p.setPen(muted)
            p.drawText(QRectF(0, y(v) - 8, 46, 16), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, f"{v:g}")
        step = max(1, len(self.labels) // max(1, int(r.width() // 80)))
        for i in range(0, len(self.labels), step):
            p.drawText(QRectF(self._x(i, r) - 45, r.bottom() + 6, 90, 16), Qt.AlignmentFlag.AlignCenter, self.labels[i][-10:])
        for s, (_, vs) in enumerate(self.series):
            color = QColor(theme.SERIES[s])
            if self.kind == "bar":
                slot = r.width() / len(self.labels)
                w = min(26.0, (slot - 8) / len(self.series) - 2)
                for i, v in enumerate(vs):
                    x = self._x(i, r) + (s - (len(self.series) - 1) / 2) * (w + 2) - w / 2
                    top, base = min(y(v), y(0)), max(y(v), y(0))
                    path = QPainterPath()
                    path.setFillRule(Qt.FillRule.WindingFill)
                    path.addRoundedRect(QRectF(x, top, w, base - top), min(4, (base - top) / 2), min(4, (base - top) / 2))
                    if base - top > 4:  # square on the baseline, rounded at the data end
                        path.addRect(QRectF(x, top + 4 if v >= 0 else top, w, base - top - 4))
                    p.fillPath(path.simplified(), color)
            else:
                path = QPainterPath()
                for i, v in enumerate(vs):
                    pt = QPointF(self._x(i, r), y(v))
                    path.lineTo(pt) if i else path.moveTo(pt)
                p.setPen(QPen(color, 2))
                p.drawPath(path)
                if len(vs) <= 14:
                    for i, v in enumerate(vs):
                        p.setPen(QPen(QColor(theme.SURFACE), 2))
                        p.setBrush(color)
                        p.drawEllipse(QPointF(self._x(i, r), y(v)), 4.5, 4.5)
                    p.setBrush(Qt.BrushStyle.NoBrush)
        if len(self.series) > 1:
            x = r.left()
            for s, (name, _) in enumerate(self.series):
                p.fillRect(QRectF(x, self.height() - 16, 10, 10), QColor(theme.SERIES[s]))
                p.setPen(QColor(theme.TEXT))
                w = p.fontMetrics().horizontalAdvance(name) + 34
                p.drawText(QRectF(x + 16, self.height() - 20, w, 18), Qt.AlignmentFlag.AlignVCenter, name)
                x += w
        if 0 <= self._hover < len(self.labels):
            hx = self._x(self._hover, r)
            p.setPen(QPen(QColor(theme.MUTED), 1, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(hx, r.top()), QPointF(hx, r.bottom()))
            lines = [self.labels[self._hover], *(f"{n} : {vs[self._hover]:g}{self.unit}" for n, vs in self.series)]
            w = max(p.fontMetrics().horizontalAdvance(t) for t in lines) + 20
            box = QRectF(min(hx + 10, self.width() - w - 4), r.top(), w, 18 * len(lines) + 10)
            p.setPen(QPen(QColor(theme.GOLD), 1))
            p.setBrush(QColor(theme.SECONDARY))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QColor(theme.TEXT))
            for n, t in enumerate(lines):
                p.drawText(QRectF(box.left() + 10, box.top() + 5 + 18 * n, w, 18), Qt.AlignmentFlag.AlignVCenter, t)

    def mouseMoveEvent(self, e: Any) -> None:
        if not self.empty:
            r = self._plot()
            self._hover = min(range(len(self.labels)), key=lambda i: abs(self._x(i, r) - e.position().x()))
            self.update()

    def leaveEvent(self, _: Any) -> None:
        self._hover = -1
        self.update()


# -- toast -----------------------------------------------------------------------------------------
class Toast(QFrame):
    def __init__(self, parent: QWidget, text: str, kind: str, animate: bool) -> None:
        super().__init__(parent)
        self.setObjectName("toast")
        self.setProperty("kind", kind)
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 10, 16, 10)
        self.text = label(text)
        self.text.setMinimumWidth(240)
        h.addWidget(self.text)
        self.setMaximumWidth(460)
        self.adjustSize()
        self.move(max(8, parent.width() - self.width() - 24), max(8, parent.height() - self.height() - 24))
        self.show()
        self.raise_()
        if animate:
            fx = QGraphicsOpacityEffect(self)
            self.setGraphicsEffect(fx)
            self._anim = QPropertyAnimation(fx, b"opacity", self)
            self._anim.setDuration(180)
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.start()
        QTimer.singleShot(6000 if kind == "error" else 3500, self.deleteLater)


# -- page base ----------------------------------------------------------------------------------------
class Page(QScrollArea):
    title, subtitle = "", ""

    def __init__(self, win: MainWindow) -> None:
        super().__init__()
        self.win, self.k = win, win.k
        self._tasks: set[Task] = set()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        body.setObjectName("page")
        self.box = QVBoxLayout(body)
        self.box.setContentsMargins(28, 22, 28, 28)
        self.box.setSpacing(14)
        self.box.addWidget(label(self.title, "title"))
        self.box.addWidget(label(self.subtitle, "subtitle"))
        self.build()
        self.box.addStretch(1)
        self.setWidget(body)

    def build(self) -> None: ...

    def refresh(self) -> None: ...

    def visit(self) -> None: ...

    def on_event(self, topic: str, payload: dict) -> None: ...

    def add(self, *content: QWidget | QLayout) -> None:
        for c in content:
            self.box.addLayout(c) if isinstance(c, QLayout) else self.box.addWidget(c)

    def user(self) -> Any:
        return self.win.user_context()

    def agents(self) -> list[tuple[str, str]]:
        return [(a["name"], a["id"]) for a in self.k.agents.list()]

    def reload_combo(self, c: QComboBox, items: Sequence[tuple[str, Any]]) -> None:
        cur = c.currentData()
        if [(c.itemText(i), c.itemData(i)) for i in range(c.count())] == list(items):
            return
        c.blockSignals(True)
        c.clear()
        for t, d in items:
            c.addItem(t, d)
        i = c.findData(cur)
        c.setCurrentIndex(max(0, i))
        c.blockSignals(False)

    def guard(self, fn: Callable[[], Any], ok: str = "") -> Any:
        """Run a quick action; every error becomes a readable message."""
        try:
            r = fn()
        except Exception as e:
            log.info("action failed: %s", e)
            self.win.toast(str(e) or type(e).__name__, "error")
            return None
        if ok:
            self.win.toast(ok, "ok")
        self.refresh()
        return r

    def run(self, btn: QPushButton | None, fn: Callable[[], Any], then: Callable[[Any], Any] | None = None, ok: str = "") -> None:
        """Run a slow action in the background with a loading state on its button."""
        text = btn.text() if btn else ""
        if btn:
            btn.setEnabled(False)
            btn.setText("En cours…")
        t = Task(fn)
        self._tasks.add(t)
        self.win.busy(+1)

        def end() -> None:
            self._tasks.discard(t)
            self.win.busy(-1)
            if btn:
                btn.setText(text)
                btn.setEnabled(True)

        def done(result: Any) -> None:
            end()
            if then:
                self.guard(lambda: then(result))
            if ok:
                self.win.toast(ok, "ok")
            self.refresh()

        def failed(e: Exception) -> None:
            end()
            self.win.toast(str(e) or type(e).__name__, "error")
            self.refresh()

        t.signals.done.connect(done)
        t.signals.failed.connect(failed)
        QThreadPool.globalInstance().start(t)

    def need(self, value: Any, message: str) -> Any:
        if not value:
            raise ValueError(message)
        return value
