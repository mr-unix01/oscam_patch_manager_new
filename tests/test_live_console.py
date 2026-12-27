"""Regression tests for local console behavior and recognized log credentials."""
import ast
import json
import os
from pathlib import Path
import tempfile
import unittest

from console_privacy import mask_html, mask_text

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
try:
    from PyQt6.QtCore import QPoint, Qt
    from PyQt6.QtGui import QColor, QTextCursor
    from PyQt6.QtWidgets import QApplication, QAbstractSlider
except ImportError:
    HAS_QT = False
else:
    HAS_QT = True
    from live_console import LiveConsole, append_console_html
    from interface_scale import ConsoleScale, CONSOLE_BASE_PT


class ConsolePrivacyTests(unittest.TestCase):
    def test_passwords_tokens_and_command_arguments(self):
        for message, secret in (
            ('password="example with spaces" port=443', "example with spaces"),
            ("Passwort='example with spaces'", "example with spaces"),
            ("passwd=example&secret;@#more", "example&secret;@#more"),
            ("--token example-token", "example-token"),
            ('{"github_token": "private-token", "branch":"main"}', "private-token"),
            ("API_KEY=example-key", "example-key"),
            ("client_secret=example-client-secret", "example-client-secret"),
            ("Authorization: Bearer example.jwt.string", "example.jwt.string"),
            ('"Proxy-Authorization": "Basic ZGVtbzp0ZXN0"', "ZGVtbzp0ZXN0"),
            ("ghp_" + "x" * 36, "ghp_" + "x" * 36),
        ):
            with self.subTest(message=message):
                masked = mask_text(message)
                self.assertNotIn(secret, masked)
                self.assertIn("***", masked)
                self.assertEqual(mask_text(masked), masked)

    def test_url_credentials_and_public_urls(self):
        original = "https://demo:pass@word@example.invalid/repo?access_token=secret&ref=main"
        result = mask_text(original)
        self.assertEqual(result, "https://***@example.invalid/repo?access_token=***&ref=main")
        self.assertEqual(mask_text(result), result)
        for public in (
            "Repository: https://github.com/example/project.git",
            "ssh://git@example.invalid/repo",
            "git@example.invalid:project.git",
            "r12093 4a56e6d token_count=12",
            "SHA256=" + "a" * 64,
            "Password management enabled",
        ):
            self.assertEqual(mask_text(public), public)

    def test_html_preserves_style_and_masks_split_text_and_attributes(self):
        html = ('<!-- oscam:center-first --><p align="center">'
                '<b>password:</b> <span style="color:#ff0011">private-first&amp;secret</span>'
                ' <b>token</b>=<i>part-one</i><b>part-two</b><br>'
                '<a href="https://demo:pw@example.invalid/?token=hidden&amp;ref=main">'
                'Repository</a></p>')
        result = mask_html(html)
        for secret in ("private-first", "secret", "part-one", "part-two", "demo:pw", "hidden"):
            self.assertNotIn(secret, result)
        self.assertIn("<!-- oscam:center-first -->", result)
        self.assertIn('align="center"', result)
        self.assertIn('style="color:#ff0011">***</span>', result)
        self.assertIn('href="https://***@example.invalid/?token=***&amp;ref=main"', result)
        self.assertEqual(mask_html(result), result)
        unchanged = '<P align="center"><b>Version 2.2.53 &amp; Git</b></P>'
        self.assertEqual(mask_html(unchanged), unchanged)


@unittest.skipUnless(HAS_QT, "PyQt6 non disponibile")
class LiveConsoleTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.editor = LiveConsole()
        self.editor.resize(500, 220)
        self.editor.setReadOnly(True)
        self.editor.show()
        self.addCleanup(self.editor.close)
        self.document = self.editor.document()
        self.bar = self.editor.verticalScrollBar()
        self.scale = ConsoleScale(self.editor)
        self.scale.apply(100)
        self.events()

    def events(self):
        for _ in range(5):
            self.app.processEvents()

    def top_text(self):
        return self.editor.cursorForPosition(QPoint(2, 2)).block().text()

    def fill_console(self, count=100):
        for n in range(count):
            self.editor.append(f'<span style="font-size:30px">old {n:03}</span>')
        self.events()

    def test_reader_position_is_preserved_when_cap_trims_old_rows(self):
        self.document.setMaximumBlockCount(100)
        self.fill_console()
        self.assertEqual(self.bar.value(), self.bar.maximum())
        self.bar.setValue(self.bar.maximum() // 2)
        original = self.top_text()
        for n in range(10):
            self.editor.append(f"new {n}")
        self.events()
        self.assertEqual(self.document.blockCount(), 100)
        self.assertEqual(self.top_text(), original)
        self.assertLess(self.bar.value(), self.bar.maximum())
        # User returns to the bottom: subsequent messages follow again.
        self.bar.setValue(self.bar.maximum())
        append_console_html(self.editor, '<br>latest')
        self.events()
        self.assertEqual(self.bar.value(), self.bar.maximum())
        self.assertTrue(self.document.lastBlock().text().endswith("latest"))

    def test_direct_and_cursor_appends_keep_selection(self):
        self.fill_console()
        cursor = self.document.find("old 040")
        self.editor.setTextCursor(cursor)
        self.events()
        top = self.top_text()
        self.editor.append('<b>direct</b>')
        append_console_html(self.editor, '<p>cursor append</p>')
        self.events()
        self.assertEqual(self.editor.textCursor().selectedText(), "old 040")
        self.assertEqual(self.top_text(), top)
        self.assertIn("direct", self.editor.toPlainText())
        self.assertIn("cursor append", self.editor.toPlainText())

    def test_user_scroll_cancels_pending_follow(self):
        self.fill_console()
        self.editor.append("new at tail")
        # A real scrollbar action must win over the queued auto-follow.
        self.bar.triggerAction(QAbstractSlider.SliderAction.SliderPageStepSub)
        self.events()
        self.assertLess(self.bar.value(), self.bar.maximum())
        top = self.top_text()
        self.editor.append("another")
        self.events()
        self.assertEqual(self.top_text(), top)

    def test_all_console_entry_methods_redact_and_keep_formatting(self):
        self.editor.setHtml('<p align="center">password=<b>secret-one</b></p>')
        self.editor.append('<span style="color:#cc0022">token=secret-two</span>')
        self.editor.insertHtml('<p>Authorization: Bearer secret-three</p>')
        self.editor.insertPlainText(" passwd=secret-four")
        append_console_html(self.editor,
                            '<a href="https://user:secret-five@example.invalid/">link</a>')
        self.events()
        plain = self.editor.toPlainText()
        rich = self.editor.toHtml()
        for secret in ("secret-one", "secret-two", "secret-three", "secret-four", "secret-five"):
            self.assertNotIn(secret, plain)
            self.assertNotIn(secret, rich)
        self.assertIn("https://***@example.invalid/", rich)
        token = self.document.find("token=")
        self.assertEqual(token.charFormat().foreground().color(), QColor("#cc0022"))
        self.assertEqual(token.charFormat().fontPointSize(), CONSOLE_BASE_PT)
        self.assertTrue(self.document.begin().blockFormat().alignment() & Qt.AlignmentFlag.AlignHCenter)
        self.editor.setPlainText("api_key=another-secret")
        self.events()
        self.assertEqual(self.editor.toPlainText(), "api_key=***")
        self.editor.setText("token=last-secret")
        self.events()
        self.assertEqual(self.editor.toPlainText(), "token=***")

    def test_production_append_masks_event_history_before_write(self):
        # Execute the actual handler in isolation without importing the
        # application, sound system or network workers.
        root = Path(__file__).resolve().parents[1]
        tree = ast.parse((root / "gui_logs.py").read_text(encoding="utf-8"))
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef)
                   and node.name == "PatchManagerLogsMixin")
        handler = next(node for node in cls.body if isinstance(node, ast.FunctionDef)
                       and node.name == "append_info")
        with tempfile.TemporaryDirectory() as tmp:
            namespace = {
                "__file__": str(Path(tmp) / "gui_logs.py"),
                "mask_text": mask_text,
                "append_console_html": append_console_html,
            }
            exec(compile(ast.Module(body=[handler], type_ignores=[]),
                         str(root / "gui_logs.py"), "exec"), namespace)
            owner = type("Owner", (), {})()
            # Ensure the hot-path does not read the entire log just to decide
            # whether the next message requires a separator.
            self.editor.toPlainText = lambda: self.fail("unexpected full-document conversion")
            namespace["append_info"](owner, self.editor, "password=event-secret", "error")
            namespace["append_info"](owner, self.editor, "Operation completed", "success")
            self.events()
            events = [json.loads(line) for line in
                      (Path(tmp) / "event_history" / "events.jsonl").read_text().splitlines()]
            self.assertEqual(events[0]["message"], "password=***")
            self.assertEqual(events[1]["message"], "Operation completed")
            self.assertNotIn("event-secret", self.document.toPlainText())
            self.assertIn("Operation completed", self.document.toPlainText())


if __name__ == "__main__":
    unittest.main()
