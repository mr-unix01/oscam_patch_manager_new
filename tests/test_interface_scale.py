"""Desktop-accessibility regression tests. All widgets are local and offline."""
import os
from pathlib import Path
import tempfile
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import QSettings, Qt
    from PyQt6.QtGui import QColor, QFont, QPixmap, QTextFormat
    from PyQt6.QtWidgets import (
        QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
        QPushButton, QSizePolicy, QTextEdit, QWidget,
    )
except ImportError:
    HAS_QT = False
else:
    HAS_QT = True
    from interface_scale import (
        CONSOLE_BASE_PT, CONSOLE_MIN_HEIGHT, ConsoleScale, ProgressBanner,
        ResponsiveLogoLabel, RevisionLabel, ViewScale,
        font_override, make_scroll_content, read_preferences, scale_percent,
        strip_override, write_preferences,
    )


@unittest.skipUnless(HAS_QT, "PyQt6 non disponibile")
class InterfaceScaleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.settings = QSettings(str(Path(self.directory.name) / "view.ini"),
                                  QSettings.Format.IniFormat)
        self.window = QWidget()
        self.addCleanup(self.window.close)

    def events(self):
        for _ in range(4):
            self.app.processEvents()

    def test_preferences_bounds_and_roundtrip(self):
        self.assertEqual(read_preferences(self.settings), (100, True))
        for value, expected in ((0, 50), ("250", 200), ("bad", 100),
                                (None, 100), (125, 125)):
            with self.subTest(value=value):
                self.assertEqual(scale_percent(value), expected)
        write_preferences(self.settings, 175, False)
        reopened = QSettings(self.settings.fileName(), QSettings.Format.IniFormat)
        self.assertEqual(read_preferences(reopened), (175, False))

    def test_override_reversible_and_not_cumulative(self):
        for original in ("color: green;", "QPushButton { color: green; }", ""):
            first = font_override(original, "QPushButton", 18, 4)
            second = font_override(first, "QPushButton", 9, 2)
            self.assertEqual(strip_override(second), original)
            self.assertIn("9.00pt", second)
            self.assertNotIn("18.00pt", second)

    def test_console_existing_and_new_rich_text(self):
        editor = QTextEdit(self.window)
        editor.setFont(QFont("Sans Serif", 11))
        editor.append('<p align="center"><span style="color:#c01020; '
                      'font-size:32px; font-weight:bold">Before</span></p>')
        controller = ConsoleScale(editor)
        controller.apply(150)
        self.events()
        doc = editor.document()
        before = doc.find("Before")
        self.assertEqual(doc.defaultFont().pointSizeF(), CONSOLE_BASE_PT * 1.5)
        self.assertTrue(before.blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter)
        self.assertEqual(before.charFormat().foreground().color(), QColor("#c01020"))
        self.assertGreaterEqual(before.charFormat().fontWeight(), QFont.Weight.Bold)
        for size in (50, 200, 75, 100):
            controller.apply(size)
            editor.append(f'<span style="font-size:24pt;color:#00aa44">New{size}</span>')
            self.events()
            points = max(9., CONSOLE_BASE_PT * size / 100)
            self.assertEqual(doc.defaultFont().pointSizeF(), points)
            for text in ("Before", f"New{size}"):
                fmt = doc.find(text).charFormat()
                self.assertEqual(fmt.fontPointSize(), points)
                self.assertFalse(fmt.hasProperty(QTextFormat.Property.FontPixelSize))
        # Theme changes must not change the explicit size of old or new logs.
        editor.setStyleSheet("QTextEdit { font-size: 7px; }")
        editor.append("Plain message")
        self.events()
        self.assertEqual(doc.find("Before").charFormat().fontPointSize(), CONSOLE_BASE_PT)
        self.assertEqual(doc.find("Plain message").charFormat().fontPointSize(), CONSOLE_BASE_PT)
        self.assertEqual(doc.find("New200").charFormat().foreground().color(),
                         QColor("#00aa44"))
        self.assertEqual(doc.find("Before").selectedText(), "Before")

    def test_capped_console_does_not_rescan_retained_text(self):
        editor = QTextEdit(self.window)
        editor.document().setMaximumBlockCount(50)
        controller = ConsoleScale(editor)
        for number in range(80):
            editor.append(f'<span style="color:#c01020">riga {number}</span>')
        self.events()
        editor.append('<span style="font-size:30px">ultima</span>')
        # Con il tetto raggiunto l'append scarta la riga piu' vecchia: resta da
        # uniformare solo il testo nuovo, non l'intero documento.
        start, end = controller._range
        self.assertGreater(start, editor.document().characterCount() - 40)
        self.events()
        doc = editor.document()
        self.assertEqual(doc.blockCount(), 50)
        for text in ("riga 79", "ultima"):
            self.assertEqual(doc.find(text).charFormat().fontPointSize(), CONSOLE_BASE_PT)
        self.assertEqual(doc.find("riga 79").charFormat().foreground().color(),
                         QColor("#c01020"))

    def test_revision_and_optional_banner(self):
        label = RevisionLabel(self.window)
        label.setText('<span style="font-size:26px;color:red">r12000</span>')
        label.set_scale(200)
        self.assertIn("52.00px", label.text())
        label.set_scale(50)
        self.assertIn("13.00px", label.text())
        self.assertIn("color:red", label.text())
        label.set_scale(100)
        self.assertIn("26px", label.text())

        progress = QProgressBar(self.window)
        progress.resize(300, 36)
        self.window.show()
        banner = ProgressBanner(progress, False)
        banner.setText("Build")
        banner.present(optional=True)
        self.assertTrue(banner.isHidden())
        banner.set_preference(True)
        self.assertFalse(banner.isHidden())
        progress.resize(250, 44)
        self.events()
        self.assertIs(banner.parentWidget(), progress)
        self.assertEqual(banner.geometry(), progress.rect())
        banner.set_preference(False)
        banner.present(optional=False)
        self.assertFalse(banner.isHidden())  # Important status is not optional.
        self.assertTrue(banner.important_requested)
        self.assertTrue(banner.requested)
        banner.hide()
        self.assertFalse(banner.requested)
        banner.set_preference(True)
        self.assertTrue(banner.isHidden())  # Do not interrupt an active job.

    def test_main_controls_scale_and_restore_with_scroll(self):
        scroll, content, layout = make_scroll_content(self.window)
        group = QFrame()
        row = QGridLayout(group)
        row.setHorizontalSpacing(5)
        row.setVerticalSpacing(9)
        button = QPushButton("Long test button")
        button.setFont(QFont("Sans Serif", 12))
        original_style = "QPushButton { color:#aa5522; font-size:12pt; }"
        button.setStyleSheet(original_style)
        button.setFixedSize(220, 40)
        row.addWidget(button, 0, 0)
        layout.addWidget(group)
        editor = QTextEdit()
        layout.addWidget(editor)
        self.window.resize(340, 240)
        self.window.show()
        self.events()
        original_min, original_max = button.minimumSize(), button.maximumSize()
        controller = ViewScale(self.window, content, editor, self.settings)
        controller.apply(50, True)
        self.events()
        self.assertIn("8.50pt", button.styleSheet())
        self.assertEqual(button.minimumHeight(), button.maximumHeight())
        self.assertEqual(row.horizontalSpacing(), 2)
        self.assertEqual(row.verticalSpacing(), 4)
        controller.apply(200, False)
        self.events()
        self.assertIn("24.00pt", button.styleSheet())
        self.assertGreaterEqual(button.height(), button.fontMetrics().height())
        self.assertGreater(scroll.horizontalScrollBar().maximum(), 0)
        scroll.ensureWidgetVisible(button)
        # An ordinary theme change must not lose the selected scale.
        changed_style = "QPushButton { color:#2255aa; font-size:12pt; }"
        button.setStyleSheet(changed_style)
        self.events()
        self.assertIn("24.00pt", button.styleSheet())
        self.assertIn("#2255aa", button.styleSheet())
        self.assertEqual(row.horizontalSpacing(), 10)
        self.assertEqual(row.verticalSpacing(), 18)
        button.setProperty("_rcl_orig", button.styleSheet())
        controller.apply(100, True)
        self.events()
        self.assertEqual(button.styleSheet(), changed_style)
        self.assertEqual(button.property("_rcl_orig"), changed_style)
        self.assertEqual(row.horizontalSpacing(), 5)
        self.assertEqual(row.verticalSpacing(), 9)
        self.assertEqual(button.minimumSize(), original_min)
        self.assertEqual(button.maximumSize(), original_max)


    def test_header_and_console_recover_after_large_zoom(self):
        scroll, content, layout = make_scroll_content(self.window)
        header = QFrame()
        header.setMinimumHeight(110)
        header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        row = QHBoxLayout(header)
        logo = ResponsiveLogoLabel()
        controls = QPushButton("Controls")
        controls.setFixedSize(130, 35)
        row.addWidget(logo, 1)
        row.addWidget(controls)
        layout.addWidget(header)
        editor = QTextEdit()
        layout.addWidget(editor, 20)
        self.window.resize(600, 510)
        self.window.show()
        self.events()
        logo.setPixmap(QPixmap(450, header.height()))
        self.events()
        original_height = header.height()
        original_min = editor.minimumSize()
        controller = ViewScale(self.window, content, editor, self.settings)
        controller.apply(150, True)
        self.events()
        self.assertGreaterEqual(editor.minimumHeight(), round(CONSOLE_MIN_HEIGHT * 1.5))
        # Simulate a much larger banner rendered at the previous zoom.
        logo.setPixmap(QPixmap(800, 300))
        self.events()
        controller.apply(100, True)
        self.events()
        self.assertEqual(editor.minimumSize(), original_min)
        self.assertLessEqual(header.height(), original_height + 2)
        self.assertEqual(scroll.horizontalScrollBar().maximum(), 0)

    def test_zoom_keeps_latest_log_in_view(self):
        editor = QTextEdit(self.window)
        editor.resize(240, 100)
        self.window.show()
        editor.show()
        controller = ConsoleScale(editor)
        controller.apply(100)
        for n in range(80):
            editor.append(f"Log entry {n}")
        self.events()
        bar = editor.verticalScrollBar()
        bar.setValue(bar.maximum())
        for size in (150, 75, 100):
            controller.apply(size)
            self.events()
            self.assertEqual(bar.value(), bar.maximum())

if __name__ == "__main__":
    unittest.main()
