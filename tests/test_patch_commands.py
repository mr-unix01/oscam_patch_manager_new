"""Offline regression checks for the existing create/renew GUI commands.

Execute the production handlers in isolation: Qt, the worker's environment
and the patch engine are replaced by test doubles. No startup, Git network
access, downloads, repository changes or real patch creation.
"""
import ast
import contextlib
import io
import os
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import Mock, MagicMock, patch


ROOT = Path(__file__).resolve().parents[1]


def tree(filename):
    return ast.parse((ROOT / filename).read_text(encoding="utf-8"),
                     filename=filename)


def named(nodes, kind, name):
    return next(node for node in nodes
                if isinstance(node, kind) and node.name == name)


def method(filename, class_name, method_name, namespace):
    cls = named(tree(filename).body, ast.ClassDef, class_name)
    node = named(cls.body, ast.FunctionDef, method_name)
    # Preserve the real method body while avoiding imports and startup side
    # effects from the surrounding GUI module.
    unit = ast.Module(body=[node], type_ignores=[])
    exec(compile(unit, str(ROOT / filename), "exec"), namespace)
    return namespace[method_name]


class Signal:
    def __init__(self):
        self.callbacks = []

    def connect(self, callback):
        self.callbacks.append(callback)

    def emit(self, *args):
        for callback in list(self.callbacks):
            callback(*args)


class Button:
    def __init__(self, text, parent):
        self.clicked = Signal()
        self.text_value = text
        self.style_value = ""
        self.enabled = True
        self.visible = True
        self.blocked = False
        self.properties = {}

    def __getattr__(self, name):
        # Styling/layout calls are deliberately irrelevant to these tests.
        if name in ("setIcon", "setIconSize", "setFixedHeight", "setCursor",
                    "setSizePolicy", "setMinimumWidth", "setMinimumHeight",
                    "setMaximumHeight", "setToolTip", "deleteLater"):
            return lambda *args: None
        raise AttributeError(name)

    def setText(self, text):
        self.text_value = text

    def text(self):
        return self.text_value

    def setStyleSheet(self, style):
        self.style_value = style

    def styleSheet(self):
        return self.style_value

    def setProperty(self, name, value):
        self.properties[name] = value

    def setEnabled(self, value):
        self.enabled = bool(value)

    def setDisabled(self, value):
        self.setEnabled(not value)

    def isEnabled(self):
        return self.enabled

    def setVisible(self, value):
        self.visible = bool(value)

    def hide(self):
        self.setVisible(False)

    def isVisible(self):
        return self.visible

    def isHidden(self):
        return not self.visible

    def blockSignals(self, value):
        self.blocked = bool(value)

    def signalsBlocked(self):
        return self.blocked

    def objectName(self):
        return ""

    def click(self):
        if self.enabled and self.visible and not self.blocked:
            self.clicked.emit()


def qt_doubles():
    widgets = types.ModuleType("PyQt6.QtWidgets")
    widgets.QPushButton = Button
    for name in ("QApplication", "QSizePolicy", "QStyle"):
        setattr(widgets, name, MagicMock())
    gui = types.ModuleType("PyQt6.QtGui")
    gui.QIcon = MagicMock()
    core = types.ModuleType("PyQt6.QtCore")
    for name in ("QSize", "Qt", "QTimer"):
        setattr(core, name, MagicMock())
    package = types.ModuleType("PyQt6")
    package.__path__ = []
    package.QtWidgets, package.QtGui, package.QtCore = widgets, gui, core
    return {"PyQt6": package, "PyQt6.QtWidgets": widgets,
            "PyQt6.QtGui": gui, "PyQt6.QtCore": core}


class PatchCommandTests(unittest.TestCase):
    def setUp(self):
        self.qt = patch.dict(sys.modules, qt_doubles())
        self.qt.start()
        self.addCleanup(self.qt.stop)
        # Suppress the existing diagnostic prints, but not test failures.
        capture = contextlib.redirect_stdout(io.StringIO())
        capture.__enter__()
        self.addCleanup(capture.__exit__, None, None, None)

        self.engine = Mock(name="create_patch")
        self.worker = Mock(name="worker")
        self.worker.isRunning.return_value = False
        self.worker_factory = Mock(return_value=self.worker)
        namespace = {"os": os, "_PatchCreateWorker": self.worker_factory,
                     "create_patch": self.engine, "set_lucide_icon": Mock(),
                     "ResponsiveGridReflow": Mock()}

        class Owner:
            pass

        for name in ("setup_grid_buttons", "create_action_button"):
            setattr(Owner, name, method("gui_layout.py",
                    "PatchManagerLayoutMixin", name, namespace))
        Owner._run_grid_action = method("gui_actions.py",
            "PatchManagerActionsMixin", "_run_grid_action", namespace)

        self.owner = Owner()
        self.owner.LANG = "it"
        self.owner.BUTTON_RADIUS = 8
        self.owner.grid_container = Mock()
        self.owner.layout_grid_buttons = Mock()
        self.owner.layout_grid_buttons.count.return_value = 0
        self.owner.progress_bar = Mock()
        self.owner.info_text = Mock()
        self.owner.get_t = lambda key, default: key
        self.owner.apply_global_button_style = Mock()
        self.owner._fit_all_button_texts = Mock()
        self.owner.set_active_button = Mock()
        self.owner.append_info = Mock()
        self.owner.setup_grid_buttons()

    def click_command(self, key):
        self.assertIn(key, self.owner.buttons)
        button = self.owner.buttons[key]
        self.assertTrue(button.isEnabled())
        self.assertTrue(button.isVisible())
        self.assertFalse(button.signalsBlocked())
        self.assertEqual(button.properties["text_key"], key)
        self.assertTrue(button.clicked.callbacks)
        button.click()

    def assert_worker_started(self, key):
        self.owner.set_active_button.assert_called_once_with(key)
        self.worker_factory.assert_called_once_with(self.owner, self.engine)
        self.worker.start.assert_called_once_with()
        self.assertIs(self.owner._patch_create_worker, self.worker)

    def test_create_button_reaches_worker(self):
        self.click_command("patch_create")
        self.assert_worker_started("patch_create")

    def test_renew_button_reaches_worker(self):
        self.click_command("patch_renew")
        self.assert_worker_started("patch_renew")

    def test_parallel_click_does_not_start_second_worker(self):
        self.click_command("patch_create")
        self.worker.isRunning.return_value = True
        self.click_command("patch_renew")
        self.worker_factory.assert_called_once_with(self.owner, self.engine)
        self.worker.start.assert_called_once_with()
        self.owner.append_info.assert_called_once()
        self.assertEqual(self.owner.append_info.call_args.args[-1], "warning")


class PatchWorkerTests(unittest.TestCase):
    def setUp(self):
        self.run_worker = method("gui_helpers.py", "_PatchCreateWorker",
                                 "run", {})
        self.worker = types.SimpleNamespace(
            bridge=Mock(), done=Mock(), failed=Mock(), create_patch_func=Mock())

    def test_worker_forwards_engine_result_and_progress(self):
        def engine(bridge, info, progress):
            self.assertIs(bridge, self.worker.bridge)
            self.assertIsNone(info)
            progress(42, "test")
            return True

        self.worker.create_patch_func.side_effect = engine
        self.run_worker(self.worker)
        self.worker.create_patch_func.assert_called_once()
        self.worker.bridge.progress_value.emit.assert_called_once_with(42)
        self.worker.bridge.progress_text.emit.assert_called_once_with("test")
        self.worker.done.emit.assert_called_once_with(True)
        self.worker.failed.emit.assert_not_called()

    def test_worker_forwards_failure(self):
        self.worker.create_patch_func.side_effect = RuntimeError("test error")
        with contextlib.redirect_stderr(io.StringIO()):
            self.run_worker(self.worker)
        self.worker.failed.emit.assert_called_once_with("test error")
        self.worker.done.emit.assert_called_once_with(False)


class PatchWiringTests(unittest.TestCase):
    def test_gui_uses_existing_grid_and_engine(self):
        gui = named(tree("gui.py").body, ast.ClassDef, "PatchManagerGUI")
        self.assertIn("PatchManagerLayoutMixin",
                      [base.id for base in gui.bases
                       if isinstance(base, ast.Name)])
        self.assertTrue(any(
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "setup_grid_buttons"
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "self"
            for node in ast.walk(gui)))
        self.assertTrue(any(
            isinstance(node, ast.ImportFrom)
            and node.module == "patch_operations"
            and any(alias.name == "create_patch"
                    and alias.asname in (None, "create_patch")
                    for alias in node.names)
            for node in ast.walk(tree("gui_support.py"))))
        named(tree("patch_operations.py").body, ast.FunctionDef, "create_patch")


if __name__ == "__main__":
    unittest.main()
