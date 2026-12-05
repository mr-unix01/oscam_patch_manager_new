"""Decorazione natalizia stagionale."""

from datetime import date
from math import sin
from random import Random

from PyQt6.QtCore import Qt, QTimer, QEvent, QPointF, QRectF
from PyQt6.QtGui import QPainter, QColor, QFont, QPolygonF
from PyQt6.QtWidgets import QWidget


def christmas_active(day=None):
    day = day or date.today()
    return day.month == 12 or (day.month == 1 and day.day <= 6)


class ChristmasOverlay(QWidget):


    def __init__(self, parent):
        super().__init__(parent)

        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAutoFillBackground(False)

        self.phase = 0
        rng = Random(2026)
        self.snow = [
            (rng.random(), rng.random(), rng.uniform(1.3, 3.2))
            for _ in range(60)
        ]

        parent.installEventFilter(self)

        self.animation = QTimer(self)
        self.animation.timeout.connect(self.animate)

        self.calendar = QTimer(self)
        self.calendar.timeout.connect(self.sync)
        self.calendar.start(60000)

        self.sync()

    def sync(self):
        self.setGeometry(self.parentWidget().rect())

        if christmas_active():
            self.show()
            self.raise_()
            if not self.animation.isActive():
                self.animation.start(100)
        else:
            self.animation.stop()
            self.hide()

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.sync()
        return False

    def animate(self):
        self.phase = (self.phase + 1) % 100000
        if self.isVisible():
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        colors = ["#ff4545", "#40e070", "#ffd54a", "#42dfff"]

        # Lucine natalizie
        p.setPen(Qt.PenStyle.NoPen)

        for i, x in enumerate(range(8, w - 4, 18)):
            y = 5 + 4 * abs(sin(i * 0.6))
            color = QColor(colors[i % 4])
            color.setAlpha(100 if (i + self.phase // 5) % 4 == 0 else 240)
            glow = QColor(color)
            glow.setAlpha(25)
            p.setBrush(glow)
            p.drawEllipse(QPointF(x, y), 7.0, 7.0)

            glow.setAlpha(65)
            p.setBrush(glow)
            p.drawEllipse(QPointF(x, y), 4.8, 4.8)

            p.setBrush(color)
            p.drawEllipse(QPointF(x, y), 3.2, 3.2)

        # Nevicata leggera
        p.setBrush(QColor(255, 255, 255, 180))

        for i, (sx, sy, radius) in enumerate(self.snow):
            x = sx * w + 4 * sin(self.phase / 15 + i)
            y = (sy * h + self.phase * (0.4 + radius / 3)) % max(h, 1)
            p.drawEllipse(QPointF(x, y), radius, radius)

        # Spazio libero ai lati del logo
        pixmap = self.parentWidget().pixmap()
        logo_width = pixmap.deviceIndependentSize().width() if pixmap and not pixmap.isNull() else w
        margin = max(0, (w - logo_width) / 2)

        # Albero di Natale
        if margin >= 48 and h >= 65:
            scale = min(2.2, (h - 25) / 60, (margin - 12) / 50)

            p.save()
            p.translate(margin / 2, h / 2 + 5)
            p.scale(scale, scale)

            x = 0
            y = -25

            p.setBrush(QColor("#86532d"))
            p.drawRect(QRectF(x - 4, y + 44, 8, 9))

            for offset, size in ((0, 13), (13, 19), (26, 24)):
                p.setBrush(QColor("#169447"))
                p.drawPolygon(QPolygonF([
                    QPointF(x, y + offset),
                    QPointF(x - size, y + offset + 20),
                    QPointF(x + size, y + offset + 20)
                ]))

            for i, (dx, dy) in enumerate(
                [(-6, 15), (7, 23), (-12, 34), (11, 40), (0, 31)]
            ):
                p.setBrush(QColor(colors[i % 4]))
                p.drawEllipse(QPointF(x + dx, y + dy), 2.5, 2.5)

            p.setBrush(QColor("#ffd54a"))
            p.drawPolygon(QPolygonF([
                QPointF(x, y - 9),
                QPointF(x + 2, y - 4),
                QPointF(x + 7, y - 4),
                QPointF(x + 3, y),
                QPointF(x + 5, y + 5),
                QPointF(x, y + 2),
                QPointF(x - 5, y + 5),
                QPointF(x - 3, y),
                QPointF(x - 7, y - 4),
                QPointF(x - 2, y - 4),
            ]))

            p.restore()

        # Auguri natalizi dorati
        if margin >= 95:
            font = QFont("Sans Serif")
            font.setBold(True)
            font.setPixelSize(28)
            p.setFont(font)

            while p.fontMetrics().horizontalAdvance("Buone Feste!") > margin - 12:
                if font.pixelSize() <= 10:
                    break
                font.setPixelSize(font.pixelSize() - 1)
                p.setFont(font)

            area = QRectF(w - margin, 15, margin, h - 30)
            alignment = int(Qt.AlignmentFlag.AlignCenter)

            p.setPen(QColor("#79551a"))
            p.drawText(area.translated(1, 2), alignment, "Buone Feste!")

            p.setPen(QColor("#ffe09a"))
            p.drawText(area, alignment, "Buone Feste!")

        p.end()
