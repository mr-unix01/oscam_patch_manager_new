"""Main-window accessibility, independent of the update and patch engines.

100% keeps the existing responsive layout. Other zoom levels scale the
layout's public widgets, not the native Qt internals or the modal modules.
"""
import re

from PyQt6.QtCore import QEvent, QObject, QSettings, QSize, Qt, QTimer
from PyQt6.QtGui import QFont, QTextCursor, QTextFormat
from PyQt6.QtWidgets import (
    QAbstractButton, QAbstractScrollArea, QAbstractSpinBox, QCheckBox, QComboBox, QDialog,
    QDialogButtonBox, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLayout,
    QLineEdit, QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSlider,
    QVBoxLayout, QWidget,
)


MIN_SCALE, MAX_SCALE = 50, 200
CONSOLE_BASE_PT = 14.0
CONSOLE_MIN_HEIGHT = 180
_MAX_SIZE = 16777215
_SCALE_KEY = "interface/scale_percent"
_BANNER_KEY = "interface/show_build_banner"
_MARK = "/* IT view scale */"
_END = "/* end IT view scale */"
_OVERRIDE = re.compile(r"\n" + re.escape(_MARK) + r".*?" + re.escape(_END), re.S)
_HTML_SIZE = re.compile(r"(font-size\s*:\s*)(\d+(?:\.\d+)?)(px|pt)\b", re.I)


def scale_percent(value):
    try:
        return max(MIN_SCALE, min(MAX_SCALE, int(value)))
    except (ValueError, TypeError, OverflowError):
        return 100


def read_preferences(settings):
    return (scale_percent(settings.value(_SCALE_KEY, 100)),
            str(settings.value(_BANNER_KEY, True)).lower() not in ("false", "0"))


def write_preferences(settings, percent, show_banner):
    settings.setValue(_SCALE_KEY, scale_percent(percent))
    settings.setValue(_BANNER_KEY, bool(show_banner))
    settings.sync()


def scale_markup(text, percent):
    """Scale explicit sizes in the revision badge/banner, not its colours."""
    if percent == 100:
        return text
    def replace(match):
        value = float(match[2]) * percent / 100
        return f"{match[1]}{max(1., value):.2f}{match[3]}"
    return _HTML_SIZE.sub(replace, text)


def strip_override(sheet):
    return _OVERRIDE.sub("", sheet)


def font_override(sheet, selector, points, padding=None):
    """Append one reversible local rule; never re-scale existing overrides."""
    sheet = strip_override(sheet)
    rule = f"font-size: {points:.2f}pt;"
    if padding is not None:
        rule += f" padding: {padding}px;"
    if "{" in sheet:
        rule = f"{selector} {{ {rule} }}"
    else:
        rule = ";" + rule if sheet.strip() else rule
    return sheet + "\n" + _MARK + "\n" + rule + "\n" + _END


class RevisionLabel(QLabel):
    """Keep the original rich text so repeated scaling is not cumulative."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self._raw_text = ""
        self._percent = 100

    def setText(self, text):
        self._raw_text = str(text)
        super().setText(scale_markup(self._raw_text, self._percent))

    def set_scale(self, percent):
        percent = scale_percent(percent)
        if percent != self._percent:
            self._percent = percent
            super().setText(scale_markup(self._raw_text, percent))


class ProgressBanner(QLabel):
    """A clipped child of the progress bar, not a floating window overlay."""
    def __init__(self, progress, show_optional=True, percent=100):
        super().__init__(progress)
        self._progress = progress
        self._show_optional = bool(show_optional)
        self._requested = False
        self._optional = True
        self._percent = scale_percent(percent)
        self._raw_style = ""
        self.setObjectName("final_label")
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        progress.installEventFilter(self)
        self.setGeometry(progress.rect())
        super().hide()

    def eventFilter(self, obj, event):
        if obj is self._progress and event.type() == QEvent.Type.Resize:
            self.setGeometry(self._progress.rect())
        return False

    def setStyleSheet(self, sheet):
        self._raw_style = sheet
        super().setStyleSheet(scale_markup(sheet, self._percent))

    def set_scale(self, percent):
        self._percent = scale_percent(percent)
        super().setStyleSheet(scale_markup(self._raw_style, self._percent))

    def _sync(self):
        self.setGeometry(self._progress.rect())
        self.setVisible(self._requested and
                        (not self._optional or self._show_optional))
        if not self.isHidden():
            self.raise_()

    @property
    def requested(self):
        return self._requested

    @property
    def important_requested(self):
        return self._requested and not self._optional

    def present(self, optional=True):
        self._optional = bool(optional)
        self._requested = True
        self._sync()

    def hide(self):
        self._requested = False
        super().hide()

    def set_preference(self, show_optional):
        self._show_optional = bool(show_optional)
        self._sync()


def progress_banner(owner):
    progress = getattr(owner, "progress_bar", None)
    if progress is None:
        return None
    old = getattr(owner, "final_label", None)
    if isinstance(old, ProgressBanner) and old.parentWidget() is progress:
        return old
    if old is not None:
        old.hide()
        old.deleteLater()
    controller = getattr(owner, "_view_scale", None)
    show = controller.show_banner if controller else True
    percent = controller.percent if controller else 100
    owner.final_label = ProgressBanner(progress, show, percent)
    return owner.final_label


class ConsoleScale(QObject):
    """Use one readable document size for old and new rich-text log entries.

    Set an explicit uniform point size so widget styles and Qt's rich-text
    defaults cannot produce a second, inconsistent scale. Colours, families,
    anchors, emphasis, images and block formatting are preserved. No HTML
    roundtrip. Changes are batched after the original insertion completes.
    """
    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor
        self.document = editor.document()
        self._points = CONSOLE_BASE_PT
        self._busy = False
        self._range = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.flush)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setSingleShot(True)
        self._scroll_timer.timeout.connect(self._restore_scroll)
        self._scroll_target = None
        self.document.contentsChange.connect(self._changed)

    def _changed(self, position, removed, added):
        if self._busy:
            return
        # A capped console can discard leading blocks. Pending offsets then
        # become invalid, so conservatively revisit the retained document.
        if removed:
            position, added = 0, self.document.characterCount()
        end = position + max(added, 1)
        if self._range is not None:
            position = min(position, self._range[0])
            end = max(end, self._range[1])
        self._range = position, end
        self._timer.start(0)

    def apply(self, percent):
        self._points = max(9., CONSOLE_BASE_PT * scale_percent(percent) / 100)
        self._scroll_timer.stop()
        bar = self.editor.verticalScrollBar()
        previous_position = bar.value()
        at_bottom = previous_position >= bar.maximum()
        fraction = previous_position / max(1, bar.maximum())
        font = QFont(self.editor.font())
        font.setPointSizeF(self._points)
        self._busy = True
        try:
            if self.editor.font() != font:
                self.editor.setFont(font)
            if self.document.defaultFont() != font:
                self.document.setDefaultFont(font)
        finally:
            self._busy = False
        self._range = 0, self.document.characterCount()
        self.flush()
        # Preserve the end-of-log view across font and layout changes.
        self._scroll_target = (at_bottom, fraction)
        self._restore_scroll()
        self._scroll_timer.start(0)

    def _restore_scroll(self):
        if self._scroll_target is None:
            return
        at_bottom, fraction = self._scroll_target
        bar = self.editor.verticalScrollBar()
        bar.setValue(bar.maximum() if at_bottom else round(bar.maximum() * fraction))

    def flush(self):
        if self._busy or self._range is None:
            return
        self._timer.stop()
        start, end = self._range
        self._range = None
        max_pos = max(0, self.document.characterCount() - 1)
        block = self.document.findBlock(min(max_pos, max(0, start)))
        properties = (QTextFormat.Property.FontPointSize,
                      QTextFormat.Property.FontPixelSize,
                      QTextFormat.Property.FontSizeAdjustment)
        changes = []
        while block.isValid() and block.position() <= end:
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.isValid():
                    fmt = fragment.charFormat()
                    if not fmt.isImageFormat() and (
                            fmt.fontPointSize() != self._points or
                            any(fmt.hasProperty(prop) for prop in properties[1:])):
                        for prop in properties:
                            fmt.clearProperty(prop)
                        fmt.setFontPointSize(self._points)
                        changes.append((fragment.position(), fragment.length(), fmt))
                it += 1
            block = block.next()
        if not changes:
            return

        scrollbar = self.editor.verticalScrollBar()
        value = scrollbar.value()
        at_bottom = value >= scrollbar.maximum()
        cursor = QTextCursor(self.document)
        self._busy = True
        cursor.beginEditBlock()
        try:
            for position, length, fmt in changes:
                cursor.setPosition(position)
                cursor.setPosition(position + length, QTextCursor.MoveMode.KeepAnchor)
                cursor.setCharFormat(fmt)
        finally:
            cursor.endEditBlock()
            self._busy = False
        scrollbar.setValue(scrollbar.maximum() if at_bottom else value)


class ResponsiveLogoLabel(QLabel):
    """An already rendered pixmap must not determine the next layout size."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(0, 0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)


def make_scroll_content(window):
    """Keep the existing layout, but allow access to every control if needed."""
    outer = QVBoxLayout(window)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    scroll = QScrollArea(window)
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    content = QWidget()
    layout = QVBoxLayout(content)
    layout.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
    scroll.setWidget(content)
    outer.addWidget(scroll)
    return scroll, content, layout


def _walk(layout, widgets, layouts):
    layouts.append(layout)
    for index in range(layout.count()):
        item = layout.itemAt(index)
        nested = item.layout()
        widget = item.widget()
        if nested is not None:
            _walk(nested, widgets, layouts)
        elif widget is not None:
            if widget.layout() is not None and not isinstance(widget, (QAbstractScrollArea, QAbstractButton, QComboBox, QAbstractSpinBox, QLineEdit)):
                _walk(widget.layout(), widgets, layouts)
            widgets.append(widget)  # Children before their containers.


def _selector(widget):
    for cls in (QAbstractButton, QAbstractSpinBox, QComboBox, QGroupBox,
                QLabel, QLineEdit, QProgressBar):
        if isinstance(widget, cls):
            return widget.metaObject().className()
    return None


def _font_points(widget):
    font = widget.font()
    if font.pointSizeF() > 0:
        return font.pointSizeF()
    if font.pixelSize() > 0:
        return font.pixelSize() * 72 / max(1, widget.logicalDpiY())
    return 11.


class ViewScale(QObject):
    def __init__(self, owner, content, editor, settings=None):
        super().__init__(owner)
        self.owner = owner
        self.content = content
        self.settings = settings if settings is not None else QSettings(
            "speedy005", "OSCamPatchManager")
        self.saved_percent, self.show_banner = read_preferences(self.settings)
        self.percent = 100
        self.console = ConsoleScale(editor)
        self.editor = editor
        self._widgets = {}
        self._layouts = {}
        self._busy = False
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self.refresh)

    @property
    def active(self):
        return self.percent != 100

    def restore(self):
        self.apply(self.saved_percent, self.show_banner, save=False)

    def apply(self, percent, show_banner, *, save=True):
        self.percent = scale_percent(percent)
        self.show_banner = bool(show_banner)
        self.console.apply(self.percent)
        self.refresh()
        label = getattr(self.owner, "status_label", None)
        if isinstance(label, RevisionLabel):
            label.set_scale(self.percent)
        banner = getattr(self.owner, "final_label", None)
        if isinstance(banner, ProgressBanner):
            banner.set_scale(self.percent)
            banner.set_preference(self.show_banner)
        self.update_caption()
        if save:
            write_preferences(self.settings, self.percent, self.show_banner)
        # Update the image's existing aspect-ratio-aware rendering.
        fit = getattr(self.owner, "_fit_header_logo", None)
        if callable(fit):
            QTimer.singleShot(0, fit)

    def update_caption(self):
        button = getattr(self.owner, "ui_scale_button", None)
        if button is not None:
            text, title, *_ = view_text(self.owner)
            button.setText(f"{text} {self.percent}%")
            button.setToolTip(title + " (Ctrl+0)")

    def request_refresh(self):
        if self.active and not self._busy and not self._timer.isActive():
            self._timer.start(0)

    def eventFilter(self, obj, event):
        if (self.active and not self._busy and
                event.type() == QEvent.Type.StyleChange and
                _MARK not in obj.styleSheet()):
            self.request_refresh()
        return False

    def _length(self, n):
        if n == _MAX_SIZE:
            return n
        return max(0, min(_MAX_SIZE, round(n * self.percent / 100)))

    @staticmethod
    def _limits(widget, minimum, maximum):
        maximum = QSize(max(minimum.width(), maximum.width()),
                        max(minimum.height(), maximum.height()))
        if widget.minimumSize() == minimum and widget.maximumSize() == maximum:
            return
        # Unset old bounds first so Qt cannot clamp one new bound to the other.
        widget.setMinimumSize(0, 0)
        widget.setMaximumSize(maximum)
        widget.setMinimumSize(minimum)

    @staticmethod
    def _capture_layout(layout):
        margins = layout.contentsMargins()
        spacing = (layout.horizontalSpacing(), layout.verticalSpacing()
                   ) if isinstance(layout, QGridLayout) else (layout.spacing(),)
        return (margins.left(), margins.top(), margins.right(), margins.bottom()), spacing

    def _layout_metrics(self, layout, state, scaled):
        margins, spacing = state
        def size(n):
            return self._length(n) if scaled and n >= 0 else n
        layout.setContentsMargins(*(size(n) for n in margins))
        if isinstance(layout, QGridLayout):
            layout.setHorizontalSpacing(size(spacing[0]))
            layout.setVerticalSpacing(size(spacing[1]))
        else:
            layout.setSpacing(size(spacing[0]))

    def refresh(self):
        if self._busy:
            return
        self._timer.stop()
        self._busy = True
        try:
            widgets, layouts = [], []
            _walk(self.content.layout(), widgets, layouts)
            widgets = list(dict.fromkeys(widgets))
            layouts = list(dict.fromkeys(layouts))

            if not self.active:
                for widget in widgets:
                    state = self._widgets.get(widget)
                    if state is None:
                        continue
                    widget.removeEventFilter(self)
                    # The receiver-theme recolour hook keeps an original
                    # stylesheet for later restoration. Remove zoom there as
                    # well, otherwise switching themes can resurrect it.
                    original = widget.property("_rcl_orig")
                    if isinstance(original, str) and _MARK in original:
                        clean = strip_override(original)
                        widget.setProperty("_rcl_orig", clean)
                        widget.setStyleSheet(clean)
                    else:
                        clean = strip_override(widget.styleSheet())
                        if clean != widget.styleSheet():
                            widget.setStyleSheet(clean)
                    self._limits(widget, state[0], state[1])
                    if state[3] is not None:
                        widget.setIconSize(state[3])
                for layout in layouts:
                    if layout in self._layouts:
                        self._layout_metrics(layout, self._layouts[layout], False)
                self._widgets.clear()
                self._layouts.clear()
                self.content.layout().invalidate()
                self.content.layout().activate()
                self.content.updateGeometry()
                return

            # Capture the unscaled state once, before modifying anything.
            self._widgets = {w: s for w, s in self._widgets.items() if w in widgets}
            self._layouts = {l: s for l, s in self._layouts.items() if l in layouts}
            for widget in widgets:
                if widget not in self._widgets:
                    widget.ensurePolished()
                    self._widgets[widget] = (
                        widget.minimumSize(), widget.maximumSize(),
                        _font_points(widget),
                        widget.iconSize() if isinstance(widget, QAbstractButton) else None,
                    )
                    if _selector(widget):
                        widget.installEventFilter(self)
            for layout in layouts:
                if layout not in self._layouts:
                    self._layouts[layout] = self._capture_layout(layout)
                self._layout_metrics(layout, self._layouts[layout], True)

            for widget in widgets:
                base_min, base_max, base_font, base_icon = self._widgets[widget]
                lo = QSize(self._length(base_min.width()), self._length(base_min.height()))
                hi = QSize(self._length(base_max.width()), self._length(base_max.height()))
                selector = _selector(widget)
                if selector and widget is not self.editor:
                    points = max(8.5 if isinstance(widget, QAbstractButton) else 7.5,
                                 base_font * self.percent / 100)
                    sheet = font_override(
                        widget.styleSheet(), selector, points,
                        max(1, self._length(5)) if isinstance(widget, QPushButton) else None,
                    )
                    if sheet != widget.styleSheet():
                        widget.setStyleSheet(sheet)

                if base_icon is not None:
                    widget.setIconSize(QSize(max(12, self._length(base_icon.width())),
                                             max(12, self._length(base_icon.height()))))

                # Native size hints prevent clipped text at 50% and 200%.
                if isinstance(widget, (QAbstractButton, QComboBox, QAbstractSpinBox,
                                       QLineEdit, QProgressBar)):
                    hint = widget.sizeHint()
                    lo = lo.expandedTo(QSize(max(0, hint.width()),
                                             max(0, hint.height())))
                if widget is self.editor:
                    # At high zoom let the outer view scroll instead of
                    # compressing the log to just one or two lines.
                    lo.setHeight(max(lo.height(), self._length(CONSOLE_MIN_HEIGHT)))
                # Containers with fixed dimensions must grow if their children
                # require more space. Their parent's layout/scroll area handles
                # the extra width and height.
                if widget.layout() is not None:
                    widget.layout().invalidate()
                    lo = lo.expandedTo(widget.layout().minimumSize())
                self._limits(widget, lo, hi)
                widget.updateGeometry()
            self.content.layout().invalidate()
            self.content.layout().activate()
            self.content.updateGeometry()
        finally:
            self._busy = False


# Standalone text for this small dialog: the fork already supports these six
# language codes. No changes are necessary in its existing translation table.
_LABELS = {
    "it": ("Scala", "Dimensione interfaccia", "Mostra «Cosa compiliamo oggi?»",
           "Predefinita", "Applica", "Annulla"),
    "en": ("Scale", "Interface size", "Show the build-today banner",
           "Default", "Apply", "Cancel"),
    "de": ("Skala", "Oberflächengröße", "„Was bauen wir heute?“ anzeigen",
           "Standard", "Anwenden", "Abbrechen"),
    "pl": ("Skala", "Rozmiar interfejsu", "Pokaż baner kompilacji",
           "Domyślnie", "Zastosuj", "Anuluj"),
    "tr": ("Ölçek", "Arayüz boyutu", "Derleme başlığını göster",
           "Varsayılan", "Uygula", "İptal"),
    "gr": ("Κλίμακα", "Μέγεθος διεπαφής", "Εμφάνιση μηνύματος μεταγλώττισης",
           "Προεπιλογή", "Εφαρμογή", "Ακύρωση"),
}


def view_text(owner):
    lang = str(getattr(owner, "LANG", "it")).lower()[:2]
    return _LABELS.get("gr" if lang == "el" else lang, _LABELS["en"])


def show_scale_dialog(owner):
    controller = owner._view_scale
    _, title, banner_text, reset_text, apply_text, cancel_text = view_text(owner)
    dialog = QDialog(owner)
    dialog.setWindowTitle(title)
    dialog.setMinimumWidth(380)
    layout = QVBoxLayout(dialog)
    row = QHBoxLayout()
    slider = QSlider(Qt.Orientation.Horizontal, dialog)
    slider.setRange(MIN_SCALE, MAX_SCALE)
    slider.setSingleStep(1)
    slider.setPageStep(10)
    slider.setMinimumWidth(220)
    slider.setValue(controller.percent)
    value = QLabel(f"{slider.value()}%", dialog)
    value.setMinimumWidth(55)
    slider.setAccessibleName(title)
    slider.valueChanged.connect(lambda n: value.setText(f"{n}%"))
    row.addWidget(slider, 1)
    row.addWidget(value)
    layout.addLayout(row)
    banner = QCheckBox(banner_text, dialog)
    banner.setChecked(controller.show_banner)
    layout.addWidget(banner)
    reset = QPushButton(reset_text, dialog)
    reset.clicked.connect(lambda: slider.setValue(100))
    layout.addWidget(reset)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok |
                               QDialogButtonBox.StandardButton.Cancel, dialog)
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText(apply_text)
    buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(cancel_text)
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    layout.addWidget(buttons)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        controller.apply(slider.value(), banner.isChecked())
        if not controller.active:
            owner._fit_all_button_texts()
            owner._fit_header_controls()
