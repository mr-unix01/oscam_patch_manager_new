"""Regression tests for the IT edition's existing OutlinedProgressBar."""

import os
from pathlib import Path
import symtable
import unittest
from unittest.mock import patch


class ProgressImportTests(unittest.TestCase):
    def test_qpainter_is_not_a_local_variable(self):
        source = Path(__file__).resolve().parents[1] / "progress_bar_text.py"
        symbols = symtable.symtable(source.read_text(encoding="utf-8"),
                                    str(source), "exec")
        self.assertTrue(symbols.lookup("QPainter").is_imported())
        method = (symbols.lookup("OutlinedProgressBar").get_namespace()
                  .lookup("paintEvent").get_namespace())
        self.assertTrue(method.lookup("QPainter").is_global())


try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QPixmap
    from PyQt6.QtWidgets import QApplication, QStylePainter
except ImportError:
    HAS_QT = False
else:
    from progress_bar_text import OutlinedProgressBar
    HAS_QT = True


NORMAL = """
QProgressBar { background-color: #222; color: white; }
QProgressBar::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                      stop:0 #f37804, stop:1 #ffd700);
}
"""
RAINBOW = """
QProgressBar { background-color: #222; color: black; }
QProgressBar::chunk {
    background-color: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                                      stop:0 red, stop:0.5 yellow, stop:1 green);
}
"""
FADE = """
QProgressBar { background-color: transparent; color: black; }
QProgressBar::chunk { background-color: transparent; }
"""


@unittest.skipUnless(HAS_QT, "PyQt6 non disponibile")
class ProgressPaintTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def check_render(self, style, text_visible, custom):
        bar = OutlinedProgressBar()
        bar.resize(320, 40)
        bar.setRange(0, 100)
        bar.setTextVisible(text_visible)
        bar.setStyleSheet(style)
        bar.ensurePolished()
        target = QPixmap(bar.size())
        target.fill(Qt.GlobalColor.transparent)

        try:
            for value in (0, 50, 100):
                with self.subTest(value=value):
                    bar.setValue(value)
                    # Observe the custom rendering path while letting the real
                    # native painter run. QWidget.render supplies a paint device.
                    with patch("progress_bar_text.QStylePainter",
                               wraps=QStylePainter) as painter:
                        bar.render(target)
                    self.assertEqual(painter.called, custom)
                    self.assertFalse(target.isNull())
                    self.assertEqual(bar.value(), value)
                    self.assertEqual(bar.isTextVisible(), text_visible)
        finally:
            bar.close()

    def test_normal(self):
        self.check_render(NORMAL, True, False)

    def test_rainbow(self):
        self.check_render(RAINBOW, True, True)

    def test_fade(self):
        self.check_render(FADE, True, True)

    def test_text_hidden(self):
        self.check_render(RAINBOW, False, False)


if __name__ == "__main__":
    unittest.main()
