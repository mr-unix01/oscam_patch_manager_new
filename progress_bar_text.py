"""Testo ad alto contrasto per la barra di avanzamento."""

import re
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import (
    QProgressBar,
    QStyle,
    QStyleOptionProgressBar,
    QStylePainter,
)


class OutlinedProgressBar(QProgressBar):

    def paintEvent(self, event):
        style = self.styleSheet().lower()

        rainbow = (
            "qlineargradient" in style
            and len(re.findall(r"\bstop\s*:", style)) >= 3
        )

        fade = (
            "background-color: transparent" in style
            and "color: black" in style
        )

        if not (rainbow or fade) or not self.isTextVisible():
            super().paintEvent(event)
            return

        option = QStyleOptionProgressBar()
        self.initStyleOption(option)

        text = option.text
        option.textVisible = False
        option.text = ""

        painter = QStylePainter(self)
        painter.drawControl(
            QStyle.ControlElement.CE_ProgressBar,
            option
        )

        painter.setRenderHint(
            QPainter.RenderHint.TextAntialiasing, True
        )
        painter.setFont(self.font())

        rect = self.rect()
        alignment = Qt.AlignmentFlag.AlignCenter

        painter.setPen(QColor("#000000"))

        for dx, dy in (
            (-1, -1), (0, -1), (1, -1),
            (-1, 0),            (1, 0),
            (-1, 1),  (0, 1),   (1, 1)
        ):
            painter.drawText(
                rect.translated(dx, dy),
                alignment,
                text
            )

        painter.setPen(QColor("#FFFFFF"))
        painter.drawText(rect, alignment, text)
        painter.end()
