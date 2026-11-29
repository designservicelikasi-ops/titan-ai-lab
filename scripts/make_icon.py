"""Draws the application icon (assets/icon.png and assets/icon.ico). No third-party asset."""
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QLinearGradient, QPainter, QPainterPath, QPen

app = QGuiApplication([])
out = Path(__file__).resolve().parents[1] / "assets"


def draw(n: int) -> QImage:
    img = QImage(n, n, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(n / 256, n / 256)
    path = QPainterPath()
    path.addRoundedRect(QRectF(8, 8, 240, 240), 54, 54)
    p.fillPath(path, QColor("#11151C"))
    p.setPen(QPen(QColor("#26303D"), 4))
    p.drawPath(path)
    g = QLinearGradient(QPointF(0, 60), QPointF(0, 200))
    g.setColorAt(0, QColor("#E6C892"))
    g.setColorAt(1, QColor("#B8893E"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(g)
    p.drawRoundedRect(QRectF(60, 66, 136, 26), 9, 9)
    p.drawRoundedRect(QRectF(115, 66, 26, 130), 9, 9)
    p.setPen(QPen(QColor("#00A884"), 7))
    for x, y in ((72, 150), (184, 150)):
        p.drawLine(QPointF(128, 178), QPointF(x, y))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#00D6A0"))
    for x, y in ((72, 150), (184, 150)):
        p.drawEllipse(QPointF(x, y), 13, 13)
    p.end()
    return img


def png(img: QImage) -> bytes:
    b = QBuffer()
    b.open(QBuffer.OpenModeFlag.WriteOnly)
    img.save(b, "PNG")
    return bytes(b.data())


out.mkdir(exist_ok=True)
(out / "icon.png").write_bytes(png(draw(256)))
sizes = [16, 32, 48, 64, 128, 256]
data = [png(draw(s)) for s in sizes]
head, offset = struct.pack("<HHH", 0, 1, len(sizes)), 6 + 16 * len(sizes)
for s, d in zip(sizes, data, strict=True):
    head += struct.pack("<BBBBHHII", s % 256, s % 256, 0, 0, 1, 32, len(d), offset)
    offset += len(d)
(out / "icon.ico").write_bytes(head + b"".join(data))
