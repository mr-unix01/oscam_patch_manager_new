"""Font settings, integration and (where Qt is installed) actual widgets."""

import ast
import os
from pathlib import Path
import tempfile
import unittest

from module_view_preferences import DEFAULT_FONT_PT, font_size, preference_key

MODULES = (
    "system_dashboard", "cyber_terminal", "update_timemachine",
    "build_statistics", "smart_notifications", "backup_explorer",
    "startup_settings", "patch_compatibility_scanner", "patch_radar",
)


class ModuleViewPreferenceTests(unittest.TestCase):
    def test_default_and_invalid(self):
        for value in (None, "", "invalid", "nan", "16.5", True, object()):
            with self.subTest(value=value):
                self.assertEqual(font_size(value), DEFAULT_FONT_PT)

    def test_bounds_and_string_preferences(self):
        for value, expected in ((-100, 12), (100, 24), ("12", 12),
                                (" 19 ", 19), (24, 24), (16, 16)):
            with self.subTest(value=value):
                self.assertEqual(font_size(value), expected)

    def test_independent_preference_keys(self):
        self.assertNotEqual(preference_key("Dashboard"), preference_key("Radar"))
        self.assertNotEqual(preference_key("Radar"), "patch_radar/window_size")

    def test_all_nine_modules_use_scrollable_layout(self):
        root = Path(__file__).resolve().parents[1]
        for module in MODULES:
            with self.subTest(module=module):
                tree = ast.parse((root / (module + ".py")).read_text(encoding="utf-8"))
                matches = [
                    node for node in tree.body if isinstance(node, ast.ClassDef)
                    and any(isinstance(base, ast.Name) and base.id == "ModuleViewDialog"
                            for base in node.bases)
                ]
                self.assertEqual(len(matches), 1)
                self.assertTrue(any(
                    isinstance(node, ast.Call) and
                    isinstance(node.func, ast.Attribute) and
                    node.func.attr == "module_content_layout"
                    for node in ast.walk(matches[0])
                ))


try:
    from PyQt6.QtCore import QSettings
    from PyQt6.QtWidgets import QApplication, QLabel, QPushButton, QTableWidget, QTextEdit
except ImportError:
    HAS_QT = False
else:
    from module_view_dialog import ModuleViewDialog
    HAS_QT = True


@unittest.skipUnless(HAS_QT, "PyQt6 non disponibile")
class ModuleViewQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])
        cls.directory = tempfile.TemporaryDirectory()
        # Explicitly isolate test preferences from the user's real QSettings.
        cls.original_format = QSettings.defaultFormat()
        cls.original_path = str(Path(QSettings(
            QSettings.Format.IniFormat, QSettings.Scope.UserScope,
            "OSCamPatchManager", "OSCamPatchManager"
        ).fileName()).parent.parent)
        QSettings.setDefaultFormat(QSettings.Format.IniFormat)
        QSettings.setPath(QSettings.Format.IniFormat,
                          QSettings.Scope.UserScope, cls.directory.name)

        class Sample(ModuleViewDialog):
            def __init__(self):
                super().__init__()
                self.language = "it"
                self.resize(420, 300)
                layout = self.module_content_layout()
                self.normal = QLabel("Testo del modulo")
                self.normal.setStyleSheet("color: #ffcc00; font-weight: bold;")
                layout.addWidget(self.normal)
                self.button = QPushButton("Test")
                layout.addWidget(self.button)
                self.lamp = QLabel("●")
                self.lamp.setStyleSheet("font-size: 48px; color: red;")
                layout.addWidget(self.lamp)
                self.editor = QTextEdit()
                self.editor.setPlainText("Testo già presente")
                layout.addWidget(self.editor)
                self.table = QTableWidget(3, 2)
                layout.addWidget(self.table)
                for _ in range(20):
                    layout.addWidget(QLabel("Riga di prova"))

        class Other(Sample):
            pass

        cls.Sample = Sample
        cls.Other = Other

    @classmethod
    def tearDownClass(cls):
        QSettings.setPath(QSettings.Format.IniFormat,
                          QSettings.Scope.UserScope, cls.original_path)
        QSettings.setDefaultFormat(cls.original_format)
        cls.directory.cleanup()

    def test_zoom_real_widgets_and_persistent_preference(self):
        before = self.app.font().pointSize()
        first, other = self.Sample(), self.Other()
        try:
            first.show()
            other.show()
            self.app.processEvents()
            self.assertEqual(first.normal.font().pointSize(), 16)
            self.assertEqual(first.button.font().pointSize(), 16)
            first._view_plus.click()
            self.app.processEvents()
            self.assertEqual(first.normal.font().pointSize(), 17)
            self.assertEqual(other.normal.font().pointSize(), 16)
            first._set_view_size(24)
            self.app.processEvents()
            self.assertEqual(first.normal.font().pointSize(), 24)
            self.assertEqual(first.button.font().pointSize(), 24)
            self.assertEqual(first.table.font().pointSize(), 24)
            self.assertEqual(first.editor.document().defaultFont().pointSize(), 24)
            self.assertEqual(first.editor.toPlainText(), "Testo già presente")
            self.assertEqual(first.lamp.font().pixelSize(), 48)
            self.assertIn("color: #ffcc00", first.normal.styleSheet())
            self.assertEqual(self.app.font().pointSize(), before)
            self.assertFalse(first._view_plus.isEnabled())
            self.assertGreater(first._view_scroll.verticalScrollBar().maximum(), 0)
            first.close()
            reopened = self.Sample()
            try:
                reopened.show()
                self.app.processEvents()
                self.assertEqual(reopened.normal.font().pointSize(), 24)
                reopened._view_reset.click()
                self.app.processEvents()
                self.assertEqual(reopened.normal.font().pointSize(), 16)
                reopened._set_view_size(12)
                self.assertFalse(reopened._view_minus.isEnabled())
                reopened._view_reset.click()
            finally:
                reopened.close()
        finally:
            first.close()
            other.close()


if __name__ == "__main__":
    unittest.main()
