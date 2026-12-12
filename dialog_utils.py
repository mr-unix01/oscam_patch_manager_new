"""Adaptive sizing for secondary Qt dialogs."""

from PyQt6.QtWidgets import QApplication


def resize_dialog(dialog, width_ratio=0.70, height_ratio=0.85,
                  max_width=1500, max_height=1000):

    parent = dialog.parentWidget()
    screen = parent.screen() if parent else dialog.screen()

    if screen is None:
        screen = QApplication.primaryScreen()

    if screen is None:
        return

    area = screen.availableGeometry()

    available_width = max(1, area.width() - 40)
    available_height = max(1, area.height() - 60)

    width = min(int(area.width() * width_ratio),
                max_width, available_width)

    height = min(int(area.height() * height_ratio),
                 max_height, available_height)

    dialog.setMinimumSize(
        min(dialog.minimumWidth(), width),
        min(dialog.minimumHeight(), height)
    )

    dialog.resize(width, height)


from PyQt6.QtCore import QObject, QEvent
from PyQt6.QtWidgets import QMessageBox, QLabel, QDialogButtonBox


class MessageBoxStyleFilter(QObject):

    def eventFilter(self, obj, event):
        try:
            if (
                isinstance(obj, QMessageBox)
                and event.type() in (
                    QEvent.Type.Polish,
                    QEvent.Type.Show
                )
            ):
                self.style_message_box(obj)
        except Exception:
            pass

        return False

    def style_message_box(self, msg):
        import themes
        from icons import lucide_icon
        from ui_style import connection_palette, key_qss

        palette = connection_palette(msg, themes.current_diff_colors)

        # Informazione e domanda nel colore del tema.
        # Avviso ed errore mantengono i colori originali.
        themed_icon = {
            QMessageBox.Icon.Information: "info",
            QMessageBox.Icon.Question: "circle-help",
        }.get(msg.icon())
        if themed_icon:
            msg.setIconPixmap(
                lucide_icon(themed_icon, palette["accent"]).pixmap(48, 48)
            )

        screen = msg.screen() or QApplication.primaryScreen()
        if screen is None:
            return

        area = screen.availableGeometry()
        label_width = min(400, int(area.width() * 0.45))

        for name in (
            "qt_msgbox_label",
            "qt_msgbox_informativelabel"
        ):
            label = msg.findChild(QLabel, name)

            if label is not None:
                label.setWordWrap(True)
                label.setMinimumWidth(
                    max(label.minimumWidth(), label_width)
                )
                self.set_font(label)

        # Conferme uniformi per l'edizione italiana
        from PyQt6.QtCore import Qt

        yes_buttons = [
            b for b in msg.buttons()
            if msg.buttonRole(b) == QMessageBox.ButtonRole.YesRole
        ]
        no_buttons = [
            b for b in msg.buttons()
            if msg.buttonRole(b) == QMessageBox.ButtonRole.NoRole
        ]

        if len(yes_buttons) == 1 and len(no_buttons) == 1:
            yes_btn = yes_buttons[0]
            no_btn = no_buttons[0]
            yes_btn.setText("Sì")
            no_btn.setText("No")

            box = msg.findChild(QDialogButtonBox)
            if box is not None:
                box.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                box.setStyleSheet(
                    box.styleSheet() +
                    "\nQDialogButtonBox { button-layout: 0; }"
                )

        for button in msg.buttons():
            button.setMinimumHeight(
                max(button.minimumHeight(), 46)
            )
            button.setMinimumWidth(
                max(button.minimumWidth(), 110)
            )
            self.set_font(button, bold=True)
            button.setStyleSheet(
                key_qss(palette["colors"]) +
                "QPushButton { font-size: 18px; font-weight: bold; }"
            )

        button_box = msg.findChild(QDialogButtonBox)

        if button_box is not None:
            button_box.setCenterButtons(True)

        layout = msg.layout()
        if layout is not None:
            layout.setContentsMargins(20, 20, 20, 20)
            layout.setSpacing(12)

    def set_font(self, widget, bold=False):
        if widget.property("_dialog_font_applied"):
            return

        style = widget.styleSheet()
        rule = "font-size: 18px;"

        if bold:
            rule += " font-weight: bold;"

        if "{" in style:
            selector = "QLabel" if isinstance(widget, QLabel) else "QPushButton"
            style += f"\n{selector} {{ {rule} }}"
        else:
            style += "; " + rule

        widget.setStyleSheet(style)
        widget.setProperty("_dialog_font_applied", True)


def install_message_box_style():
    app = QApplication.instance()

    if app is None:
        return

    if not hasattr(app, "_message_box_style_filter"):
        app._message_box_style_filter = MessageBoxStyleFilter(app)
        app.installEventFilter(app._message_box_style_filter)


def set_qt_language(language):
    from PyQt6.QtCore import QTranslator, QLibraryInfo

    app = QApplication.instance()
    if app is None:
        return

    previous = getattr(app, "_qt_language_translator", None)

    if previous is not None:
        app.removeTranslator(previous)
        previous.deleteLater()
        app._qt_language_translator = None

    language = str(language).lower()[:2]
    language = {"gr": "el"}.get(language, language)

    if language == "en":
        return

    path = QLibraryInfo.path(
        QLibraryInfo.LibraryPath.TranslationsPath
    )

    translator = QTranslator(app)

    if translator.load(f"qtbase_{language}", path):
        app.installTranslator(translator)
        app._qt_language_translator = translator
    else:
        translator.deleteLater()
