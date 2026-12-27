"""Non-destructive, user-aware scrolling for the live console only."""
from contextlib import contextmanager
import re

from PyQt6.QtCore import QObject, QPoint, QTimer, Qt
from PyQt6.QtGui import QTextCursor
from PyQt6.QtWidgets import QTextEdit

from console_privacy import mask_html, mask_text


class _Viewport(QObject):
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.snapshot = None
        self.depth = 0
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.finish)
        bar = editor.verticalScrollBar()
        bar.actionTriggered.connect(self.cancel)
        bar.sliderPressed.connect(self.cancel)

    def cancel(self, *_):
        self.timer.stop()
        self.snapshot = None

    def capture(self):
        bar = self.editor.verticalScrollBar()
        cursor = self.editor.textCursor()
        follow = bar.value() >= bar.maximum() and not cursor.hasSelection()
        # A document cursor tracks retained text even when Qt trims leading
        # blocks. A raw scrollbar offset would gradually move the reader.
        anchor = None if follow else self.editor.cursorForPosition(QPoint(2, 2))
        top = self.editor.cursorRect(anchor).top() if anchor is not None else 0
        selection = QTextCursor(cursor) if cursor.hasSelection() else None
        return follow, anchor, top, selection, self.editor.horizontalScrollBar().value()

    def restore(self):
        if self.snapshot is None:
            return
        follow, anchor, top, selection, horizontal = self.snapshot
        editor = self.editor
        bar = editor.verticalScrollBar()
        if selection is not None and editor.textCursor() != selection:
            editor.setTextCursor(selection)
        if follow:
            bar.setValue(bar.maximum())
        else:
            bar.setValue(bar.value() + editor.cursorRect(anchor).top() - top)
            editor.horizontalScrollBar().setValue(horizontal)

    def finish(self):
        self.restore()
        self.snapshot = None

    @contextmanager
    def hold(self):
        if self.depth == 0:
            self.timer.stop()
            if self.snapshot is None:
                self.snapshot = self.capture()
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
            if self.depth == 0:
                self.restore()
                if self.snapshot is not None:
                    self.timer.start(0)


def _viewport(widget):
    controller = getattr(widget, "_live_viewport", None)
    if controller is None:
        controller = widget._live_viewport = _Viewport(widget)
    return controller


def preserve_console_view(widget):
    return _viewport(widget).hold()


def append_console_html(widget, fragment, insert=None):
    """Append trusted rich text, never replace the user's selection."""
    fragment = mask_html(fragment)
    with preserve_console_view(widget):
        cursor = QTextCursor(widget.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        if insert is None:
            cursor.insertHtml(fragment)
        else:
            insert(cursor, fragment)


def _rich_text(text):
    detect = getattr(Qt, "mightBeRichText", None)
    if detect is not None:
        return detect(text)
    # Some Qt bindings do not expose Qt::mightBeRichText. These are the
    # standard tags used by the application's formatted log messages.
    return bool(re.search(r"<(?:html|body|p|div|span|b|strong|i|em|a|font|br|"
                          r"table|tr|td|pre|h[1-6])\b", text, re.I))


class LiveConsole(QTextEdit):
    """Limit masking and input-event behavior to the application's log widget."""
    def _cancel_view(self):
        controller = getattr(self, "_live_viewport", None)
        if controller is not None:
            controller.cancel()

    def append(self, text):
        text = str(text)
        # QTextEdit.append auto-detects rich text, unlike insertHtml.
        value = mask_html(text) if _rich_text(text) else mask_text(text)
        with preserve_console_view(self):
            super().append(value)

    def insertHtml(self, text):
        append_console_html(self, text)

    def insertPlainText(self, text):
        with preserve_console_view(self):
            cursor = QTextCursor(self.document())
            cursor.movePosition(QTextCursor.MoveOperation.End)
            cursor.insertText(mask_text(text))

    def setHtml(self, text):
        self._cancel_view()
        super().setHtml(mask_html(text))

    def setPlainText(self, text):
        self._cancel_view()
        super().setPlainText(mask_text(text))

    def setText(self, text):
        if _rich_text(str(text)):
            self.setHtml(text)
        else:
            self.setPlainText(text)

    def clear(self):
        self._cancel_view()
        super().clear()

    def wheelEvent(self, event):
        self._cancel_view()
        super().wheelEvent(event)

    def keyPressEvent(self, event):
        self._cancel_view()
        super().keyPressEvent(event)

    def mousePressEvent(self, event):
        self._cancel_view()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons():
            self._cancel_view()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        self._cancel_view()
        super().mouseReleaseEvent(event)
