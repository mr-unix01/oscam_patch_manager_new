"""Local zoom controls and scrollable content for secondary dialogs."""

from PyQt6.QtCore import QSettings
from PyQt6.QtGui import QFont, QFontMetrics
from PyQt6.QtWidgets import (
    QDialog, QFormLayout, QFrame, QHBoxLayout,
    QLabel, QLayout, QPushButton, QScrollArea, QTableView, QTextEdit,
    QPlainTextEdit, QVBoxLayout, QWidget,
)

from module_view_preferences import (
    DEFAULT_FONT_PT, MAX_FONT_PT, MIN_FONT_PT, font_size, preference_key,
)


_TEXT = {
    "it": ("Dimensione testo", "Riduci testo", "Ingrandisci testo",
           "Ripristina dimensione predefinita"),
    "de": ("Schriftgröße", "Schrift verkleinern", "Schrift vergrößern",
           "Standardschriftgröße wiederherstellen"),
    "en": ("Text size", "Decrease text size", "Increase text size",
           "Restore default text size"),
}


class ModuleViewDialog(QDialog):
    """A dialog-local font setting; never changes the application font."""

    def module_content_layout(self):
        # Same settings store already used for the Radar and Control Center;
        # use independent keys so opening another module cannot change this one.
        self._view_settings = QSettings("OSCamPatchManager", "OSCamPatchManager")
        self._view_settings.setFallbacksEnabled(False)
        self._view_key = preference_key(type(self).__name__)
        self._view_size = font_size(
            self._view_settings.value(self._view_key, DEFAULT_FONT_PT)
        )
        self._view_ready = False
        label, smaller, larger, reset = _TEXT.get(
            getattr(self, "language", "en"), _TEXT["en"]
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(6)
        tools = QWidget(self)
        tools.setObjectName("moduleViewTools")
        row = QHBoxLayout(tools)
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)

        self._view_minus = QPushButton("A−", tools)
        self._view_plus = QPushButton("A+", tools)
        # The middle button doubles as a reset and shows the current value.
        self._view_reset = QPushButton(tools)
        for button, description in (
            (self._view_minus, smaller),
            (self._view_plus, larger),
            (self._view_reset, reset),
        ):
            button.setToolTip(description)
            button.setAccessibleName(description)
            button.setAutoDefault(False)
            button.setDefault(False)
            button.setStyleSheet("font-size: 12pt;")
        self._view_minus.clicked.connect(lambda: self._set_view_size(self._view_size - 1))
        self._view_plus.clicked.connect(lambda: self._set_view_size(self._view_size + 1))
        self._view_reset.clicked.connect(lambda: self._set_view_size(DEFAULT_FONT_PT))
        self._view_label = QLabel(label, tools)
        self._view_label.setStyleSheet("font-size: 12pt;")
        row.addWidget(self._view_label)
        row.addWidget(self._view_minus)
        row.addWidget(self._view_reset)
        row.addWidget(self._view_plus)
        outer.addWidget(tools)

        self._view_scroll = QScrollArea(self)
        self._view_scroll.setObjectName("moduleViewScroll")
        self._view_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._view_scroll.setWidgetResizable(True)
        self._view_scroll.viewport().setObjectName("moduleViewViewport")
        self._view_scroll.setStyleSheet(
            "QScrollArea#moduleViewScroll, QWidget#moduleViewViewport "
            "{ background: transparent; border: 0; }"
        )
        self._view_content = QWidget()
        self._view_content.setObjectName("moduleViewContent")
        self._view_scroll.setWidget(self._view_content)
        outer.addWidget(self._view_scroll, 1)
        layout = QVBoxLayout(self._view_content)
        layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        self._update_view_controls()
        return layout

    def _update_view_controls(self):
        self._view_reset.setText(f"{self._view_size} pt")
        self._view_minus.setEnabled(self._view_size > MIN_FONT_PT)
        self._view_plus.setEnabled(self._view_size < MAX_FONT_PT)

    def _set_view_size(self, value):
        self._view_size = font_size(value)
        self._apply_view_size()
        self._view_settings.setValue(self._view_key, self._view_size)
        self._view_settings.sync()

    def _apply_view_size(self):
        size = self._view_size
        # A local rule overrides inherited global font sizes only. The modules'
        # own colours, families, weights and state-dependent rules stay intact.
        self._view_content.setStyleSheet(
            f"QWidget {{ font-size: {size}pt; }} "
            "QWidget#moduleViewContent { background: transparent; } "
            f'QLabel[moduleViewHeading="true"] {{ font-size: {min(MAX_FONT_PT, size + 2)}pt; }} '
        )
        for label in self._view_content.findChildren(QLabel):
            # Leave the Patch Radar traffic light and icon/pixmap labels alone.
            pixmap = label.pixmap()
            if label is getattr(self, "lamp", None) or (
                pixmap is not None and not pixmap.isNull()
            ):
                continue
            label.setWordWrap(True)
        for form in self._view_content.findChildren(QFormLayout):
            form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        for editor in (self._view_content.findChildren(QTextEdit) +
                       self._view_content.findChildren(QPlainTextEdit)):
            editor.ensurePolished()
            font = QFont(editor.font())
            font.setPointSize(size)
            editor.document().setDefaultFont(font)
        for table in self._view_content.findChildren(QTableView):
            table.ensurePolished()
            metrics = QFontMetrics(table.font())
            header = table.verticalHeader()
            header.setDefaultSectionSize(
                max(header.minimumSectionSize(), metrics.height() + 14)
            )
        # Invalidate the content minimum when zooming down as well as up.
        self._view_content.layout().invalidate()
        self._view_content.layout().activate()
        self._view_content.updateGeometry()
        self._update_view_controls()

    def showEvent(self, event):
        if hasattr(self, "_view_content"):
            if not self._view_ready:
                self._apply_view_size()
                self._view_ready = True
            screen = self.screen()
            if screen is not None:
                area = screen.availableGeometry()
                width = max(1, area.width() - 40)
                height = max(1, area.height() - 60)
                self.setMinimumSize(min(self.minimumWidth(), width),
                                    min(self.minimumHeight(), height))
                self.resize(min(self.width(), width), min(self.height(), height))
        super().showEvent(event)
