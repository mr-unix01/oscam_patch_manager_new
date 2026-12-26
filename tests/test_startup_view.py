"""The startup settings dialog keeps its actions visible while scrolling."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

try:
    from PyQt6.QtCore import QPoint, QSettings
    from PyQt6.QtWidgets import QApplication
except ImportError:
    HAS_QT = False
else:
    HAS_QT = True


@unittest.skipUnless(HAS_QT, "PyQt6 non disponibile")
class StartupViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        import module_view_dialog
        import startup_settings

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        root = Path(self.directory.name)

        # Neither the real configuration nor persistent user font settings
        # should be written by these tests. No audio devices are required.
        settings = patch.object(module_view_dialog, "QSettings",
                                side_effect=lambda *args: QSettings(
                                    str(root / "font.ini"), QSettings.Format.IniFormat
                                ))
        config = patch.object(startup_settings, "CONFIG_FILE", root / "config.json")
        audio = patch.object(startup_settings, "QAudioOutput", None)
        player = patch.object(startup_settings, "QMediaPlayer", None)
        for override in (settings, config, audio, player):
            override.start()
            self.addCleanup(override.stop)

        self.dialog = startup_settings.StartupSettingsDialog(language="it")
        self.addCleanup(self.dialog.close)
        self.dialog.show()
        self.app.processEvents()

    def assert_actions_visible(self):
        dialog = self.dialog
        self.assertEqual(len(dialog._startup_action_buttons), 3)
        for button in dialog._startup_action_buttons:
            with self.subTest(button=button.text()):
                self.assertTrue(button.isVisibleTo(dialog))
                self.assertFalse(dialog._view_content.isAncestorOf(button))
                top_left = button.mapTo(dialog, QPoint(0, 0))
                self.assertGreaterEqual(top_left.x(), 0)
                self.assertGreaterEqual(top_left.y(), 0)
                self.assertLessEqual(top_left.x() + button.width(), dialog.width())
                self.assertLessEqual(top_left.y() + button.height(), dialog.height())

    def test_initial_height_fits_screen(self):
        area = self.dialog.screen().availableGeometry()
        self.assertGreaterEqual(self.dialog.height(), min(656, area.height() - 60))
        self.assertLessEqual(self.dialog.height(), area.height() - 60)
        self.assertLessEqual(self.dialog.width(), area.width() - 40)
        self.assert_actions_visible()

    def test_actions_remain_visible_at_zoom_and_small_size(self):
        self.dialog._set_view_size(24)
        self.dialog.resize(520, 360)
        self.app.processEvents()
        self.assert_actions_visible()
        for button in self.dialog._startup_action_buttons:
            self.assertEqual(button.font().pointSize(), 24)

        scroll = self.dialog._view_scroll.verticalScrollBar()
        self.assertGreater(scroll.maximum(), 0)
        before = self.dialog.preview_button.mapTo(self.dialog, QPoint(0, 0))
        scroll.setValue(scroll.maximum())
        self.app.processEvents()
        self.assert_actions_visible()
        self.assertEqual(self.dialog.preview_button.mapTo(self.dialog, QPoint(0, 0)),
                         before)

        self.dialog._set_view_size(12)
        self.app.processEvents()
        self.assert_actions_visible()
        for button in self.dialog._startup_action_buttons:
            self.assertEqual(button.font().pointSize(), 12)


if __name__ == "__main__":
    unittest.main()
