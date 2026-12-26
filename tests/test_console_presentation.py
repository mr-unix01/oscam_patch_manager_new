"""Verify the explicit paragraph alignment in the startup console."""

import ast
import os
from html.parser import HTMLParser
from pathlib import Path
import unittest


def fragment(name):
    """Read the real HTML template without starting the system-check worker."""
    source = Path(__file__).resolve().parents[1] / "system_check.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    matches = [
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == name
                for target in node.targets)
        and isinstance(node.value, ast.JoinedStr)
    ]
    if len(matches) != 1:
        raise AssertionError(f"Expected exactly one HTML template: {name}")
    parts = []
    for element in matches[0].values:
        if isinstance(element, ast.Constant):
            parts.append(element.value)
        elif isinstance(element, ast.FormattedValue):
            expr = element.value
            if (isinstance(expr, ast.Call) and
                isinstance(expr.func, ast.Attribute) and
                expr.func.attr == "tr" and len(expr.args) >= 2 and
                isinstance(expr.args[1], ast.Constant)):
                parts.append(str(expr.args[1].value))
            elif isinstance(expr, ast.Name) and expr.id == "copyright_text":
                parts.append("All rights reserved.")
            elif isinstance(expr, ast.Name) and expr.id.startswith("C_"):
                parts.append("#ffffff")
            elif isinstance(expr, ast.Name) and expr.id.startswith("S_"):
                parts.append("16pt")
            else:
                parts.append("example")
    return "".join(parts)


class CenteredParagraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.current = [] if dict(attrs).get("align") == "center" else None

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.current is not None:
            self.paragraphs.append("".join(self.current))
            self.current = None


class ConsolePresentationTests(unittest.TestCase):
    def test_copyright_centered(self):
        parser = CenteredParagraphs()
        parser.feed(fragment("header"))
        self.assertTrue(any("©" in text and "All rights reserved." in text
                            for text in parser.paragraphs))

    def test_completion_centered(self):
        parser = CenteredParagraphs()
        parser.feed(fragment("footer"))
        self.assertTrue(any("System Check OK." in text and "Ready." in text
                            for text in parser.paragraphs))


try:
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QTextCursor, QTextDocument
    from PyQt6.QtWidgets import QApplication
except ImportError:
    HAS_QT = False
else:
    from system_check_html import append_system_check_fragment
    HAS_QT = True


@unittest.skipUnless(HAS_QT, "PyQt6 non disponibile")
class ConsoleQtTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        cls.app = QApplication.instance() or QApplication([])

    def assert_centered(self, name, marker):
        document = QTextDocument()
        cursor = QTextCursor(document)
        cursor.insertText("Messaggio precedente")
        append_system_check_fragment(cursor, fragment(name))
        block = document.begin()
        self.assertEqual(block.text(), "Messaggio precedente")
        self.assertFalse(block.blockFormat().alignment()
                         & Qt.AlignmentFlag.AlignHCenter)
        while block.isValid():
            if marker in block.text():
                self.assertTrue(block.blockFormat().alignment()
                                & Qt.AlignmentFlag.AlignHCenter)
                return
            block = block.next()
        self.fail(f"Testo non trovato: {marker}")

    def test_copyright_rendered_centered(self):
        self.assert_centered("header", "©")

    def test_completion_rendered_centered(self):
        self.assert_centered("footer", "System Check OK.")

    def test_following_log_is_not_centered(self):
        document = QTextDocument()
        cursor = QTextCursor(document)
        cursor.insertText("Messaggio precedente")
        append_system_check_fragment(cursor, fragment("footer"))
        cursor.insertHtml("<br>Messaggio successivo")
        block = document.begin()
        footer_found = following_found = False
        while block.isValid():
            if "System Check OK." in block.text():
                footer_found = True
                self.assertTrue(block.blockFormat().alignment()
                                & Qt.AlignmentFlag.AlignHCenter)
            if "Messaggio successivo" in block.text():
                following_found = True
                self.assertFalse(block.blockFormat().alignment()
                                 & Qt.AlignmentFlag.AlignHCenter)
            block = block.next()
        self.assertTrue(footer_found and following_found)


if __name__ == "__main__":
    unittest.main()
