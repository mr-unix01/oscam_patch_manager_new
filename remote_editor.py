"""Integrated configuration file editor for OSCam Patch Manager."""

import re
import os

from PyQt6.QtCore import Qt, QRect, QSize
from PyQt6.QtGui import (
    QColor, QFont, QPainter,
    QTextFormat, QTextCharFormat,
    QSyntaxHighlighter, QKeySequence,
    QShortcut, QTextCursor
)
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout,
    QHBoxLayout, QLabel, QPushButton,
    QPlainTextEdit, QTextEdit,
    QLineEdit, QMessageBox, QInputDialog
)


class LineNumberArea(QWidget):

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.line_number_width(), 0)

    def paintEvent(self, event):
        self.editor.paint_line_numbers(event)


class ConfigEditor(QPlainTextEdit):

    def __init__(self):
        super().__init__()

        self.setFont(QFont("Monospace", 13))
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.NoWrap
        )

        self.line_area = LineNumberArea(self)

        self.blockCountChanged.connect(
            self.update_line_width
        )
        self.updateRequest.connect(
            self.update_line_area
        )
        self.cursorPositionChanged.connect(
            self.highlight_current_line
        )

        self.update_line_width()
        self.highlight_current_line()

    def line_number_width(self):
        digits = len(str(max(1, self.blockCount())))
        return 14 + self.fontMetrics().horizontalAdvance(
            "9"
        ) * digits

    def update_line_width(self, *_):
        self.setViewportMargins(
            self.line_number_width(), 0, 0, 0
        )

    def update_line_area(self, rect, dy):
        if dy:
            self.line_area.scroll(0, dy)
        else:
            self.line_area.update(
                0, rect.y(),
                self.line_area.width(),
                rect.height()
            )

        if rect.contains(self.viewport().rect()):
            self.update_line_width()

    def resizeEvent(self, event):
        super().resizeEvent(event)

        rect = self.contentsRect()

        self.line_area.setGeometry(
            QRect(
                rect.left(), rect.top(),
                self.line_number_width(),
                rect.height()
            )
        )

    def paint_line_numbers(self, event):
        painter = QPainter(self.line_area)
        painter.fillRect(event.rect(), QColor("#151C27"))
        painter.setPen(QColor("#8190A5"))

        block = self.firstVisibleBlock()
        number = block.blockNumber()

        top = int(
            self.blockBoundingGeometry(block)
            .translated(self.contentOffset()).top()
        )

        bottom = top + int(
            self.blockBoundingRect(block).height()
        )

        while block.isValid() and top <= event.rect().bottom():

            if block.isVisible() and bottom >= event.rect().top():
                painter.drawText(
                    0, top,
                    self.line_area.width() - 6,
                    self.fontMetrics().height(),
                    Qt.AlignmentFlag.AlignRight,
                    str(number + 1)
                )

            block = block.next()
            top = bottom

            if block.isValid():
                bottom = top + int(
                    self.blockBoundingRect(block).height()
                )

            number += 1

    def highlight_current_line(self):
        selection = QTextEdit.ExtraSelection()

        selection.format.setBackground(
            QColor("#182332")
        )
        selection.format.setProperty(
            QTextFormat.Property.FullWidthSelection,
            True
        )

        selection.cursor = self.textCursor()
        selection.cursor.clearSelection()

        self.setExtraSelections([selection])


class ConfigHighlighter(QSyntaxHighlighter):

    def __init__(self, document):
        super().__init__(document)

        self.rules = []

        for pattern, color, bold in [
            (r"^\s*\[[^\]]+\]", "#65D5FF", True),
            (r"^\s*[^#;=\s][^=]*?(?==)", "#7DD3FC", False),
            (r"(?<==).*$", "#EEEEEE", False),
            (r"^\s*[#;].*$", "#82916F", False),
        ]:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))

            if bold:
                fmt.setFontWeight(QFont.Weight.Bold)

            self.rules.append(
                (re.compile(pattern), fmt)
            )

    def highlightBlock(self, text):
        for pattern, fmt in self.rules:
            for match in pattern.finditer(text):
                self.setFormat(
                    match.start(),
                    match.end() - match.start(),
                    fmt
                )


class RemoteEditorDialog(QDialog):

    def __init__(
        self, parent=None, filename="",
        content="", colors=None, encoding="utf-8"
    ):
        super().__init__(parent)

        self.filename = filename
        self.colors = colors or {}
        self.encoding = encoding

        self.save_handler = None
        self.save_as_handler = None

        self.setWindowTitle(
            "Editor - " + os.path.basename(filename)
        )

        self.resize(1250, 800)
        self.setMinimumSize(750, 500)

        self.build_ui()
        self.apply_theme()

        self.editor.setPlainText(content)
        self.editor.document().setModified(False)
        self.update_status()

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(15, 15, 15, 15)
        root.setSpacing(8)

        self.path_label = QLabel(self.filename)
        root.addWidget(self.path_label)

        toolbar = QHBoxLayout()

        for label, callback in [
            ("Salva", self.save),
            ("Salva con nome", self.save_as),
            ("Annulla", lambda: self.editor.undo()),
            ("Ripeti", lambda: self.editor.redo()),
        ]:
            button = QPushButton(label)
            button.clicked.connect(callback)
            toolbar.addWidget(button)

        toolbar.addStretch(1)

        close_button = QPushButton("Chiudi")
        close_button.clicked.connect(self.reject)
        toolbar.addWidget(close_button)

        root.addLayout(toolbar)

        search = QHBoxLayout()

        self.search_text = QLineEdit()
        self.search_text.setPlaceholderText("Cerca")

        self.replace_text = QLineEdit()
        self.replace_text.setPlaceholderText(
            "Sostituisci con"
        )

        find_button = QPushButton("Trova")
        find_button.clicked.connect(self.find_next)

        replace_button = QPushButton("Sostituisci")
        replace_button.clicked.connect(self.replace_one)

        replace_all_button = QPushButton("Sostituisci tutto")
        replace_all_button.clicked.connect(self.replace_all)

        search.addWidget(self.search_text, 1)
        search.addWidget(find_button)
        search.addWidget(self.replace_text, 1)
        search.addWidget(replace_button)
        search.addWidget(replace_all_button)

        root.addLayout(search)

        self.editor = ConfigEditor()

        self.highlighter = ConfigHighlighter(
            self.editor.document()
        )

        root.addWidget(self.editor, 1)

        self.status = QLabel()
        root.addWidget(self.status)

        self.editor.cursorPositionChanged.connect(
            self.update_status
        )

        self.editor.document().modificationChanged.connect(
            self.update_status
        )

        self.search_text.returnPressed.connect(
            self.find_next
        )

        self.save_shortcut = QShortcut(
            QKeySequence("Ctrl+S"), self
        )
        self.save_shortcut.activated.connect(self.save)

        self.find_shortcut = QShortcut(
            QKeySequence("Ctrl+F"), self
        )
        self.find_shortcut.activated.connect(
            self.search_text.setFocus
        )

    def apply_theme(self):
        bg = self.colors.get("bg", "#37699C")
        fg = self.colors.get("fg", "#FFFFFF")
        hover = self.colors.get("hover", "#FFFFFF")

        window_bg = self.colors.get(
            "window_bg", "#111620"
        )

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {window_bg};
                color: {fg};
            }}
            QLabel {{
                color: {fg};
            }}
            QPlainTextEdit {{
                background-color: #0B1017;
                color: #EEEEEE;
                border: 1px solid #35465A;
                border-radius: 6px;
                selection-background-color: #37699C;
            }}
            QLineEdit, QPushButton {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 6px;
                padding: 7px 12px;
            }}
            QPushButton {{
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {hover};
                color: {bg};
            }}
        """)

    def update_status(self, *_):
        cursor = self.editor.textCursor()

        modified = self.editor.document().isModified()

        self.status.setText(
            f"Riga {cursor.blockNumber() + 1}  |  "
            f"Colonna {cursor.positionInBlock() + 1}  |  "
            f"{self.encoding.upper()}  |  "
            + ("Modificato" if modified else "Salvato")
        )

        self.setWindowTitle(
            ("* " if modified else "")
            + "Editor - "
            + os.path.basename(self.filename)
        )

    def find_next(self):
        text = self.search_text.text()

        if not text:
            return

        original = self.editor.textCursor()

        if not self.editor.find(text):
            self.editor.moveCursor(
                QTextCursor.MoveOperation.Start
            )

            if not self.editor.find(text):
                self.editor.setTextCursor(original)
                QMessageBox.information(
                    self, "Ricerca", "Testo non trovato."
                )

    def replace_one(self):
        cursor = self.editor.textCursor()
        text = self.search_text.text()

        if not text:
            return

        if cursor.selectedText() == text:
            cursor.insertText(
                self.replace_text.text()
            )
        else:
            self.find_next()

    def replace_all(self):
        text = self.search_text.text()

        if not text:
            return

        original = self.editor.toPlainText()
        count = original.count(text)

        if not count:
            return

        cursor = self.editor.textCursor()
        cursor.beginEditBlock()

        cursor.select(
            QTextCursor.SelectionType.Document
        )
        cursor.insertText(
            original.replace(
                text, self.replace_text.text()
            )
        )

        cursor.endEditBlock()

        QMessageBox.information(
            self, "Sostituzione",
            f"{count} occorrenze sostituite."
        )

    def save(self):
        if not self.save_handler:
            QMessageBox.warning(
                self, "Editor",
                "Salvataggio remoto non ancora collegato."
            )
            return False

        return self.save_handler(
            self.editor.toPlainText()
        )

    def save_as(self):
        if not self.save_as_handler:
            QMessageBox.warning(
                self, "Editor",
                "Salvataggio remoto non ancora collegato."
            )
            return

        name, ok = QInputDialog.getText(
            self, "Salva con nome", "Nome file:",
            text=os.path.basename(self.filename)
        )

        if not ok:
            return

        name = name.strip()

        if (
            not name or name in (".", "..")
            or "/" in name or "\\" in name
            or "\r" in name or "\n" in name
        ):
            QMessageBox.warning(
                self, "Editor", "Nome non valido."
            )
            return

        self.save_as_handler(
            name, self.editor.toPlainText()
        )

    def mark_saved(self):
        self.editor.document().setModified(False)
        self.update_status()

    def reject(self):
        if self.editor.document().isModified():

            answer = QMessageBox.question(
                self, "Modifiche non salvate",
                "Chiudere senza salvare le modifiche?",
                QMessageBox.StandardButton.Yes |
                QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No
            )

            if answer != QMessageBox.StandardButton.Yes:
                return

        super().reject()
