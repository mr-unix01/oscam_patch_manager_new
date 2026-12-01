"""Integrated SSH/Telnet terminal for OSCam Patch Manager."""

import os
import pty
import signal
import shutil
import codecs
import fcntl
import termios
import struct
import html
import pyte

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont, QKeySequence
from PyQt6.QtWidgets import (
    QApplication, QDialog, QVBoxLayout, QHBoxLayout,
    QLabel, QLineEdit, QComboBox, QSpinBox,
    QPushButton, QTextEdit, QMessageBox, QMenu
)


class TerminalView(QTextEdit):

    def __init__(self, sender):
        super().__init__()
        self.sender = sender
        self.setReadOnly(True)
        self.setUndoRedoEnabled(False)
        self.setFont(QFont("Monospace", 14))
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)

    def contextMenuEvent(self, event):
        menu = QMenu(self)

        copy_action = menu.addAction("Copia")
        copy_action.setEnabled(self.textCursor().hasSelection())
        copy_action.triggered.connect(self.copy)

        paste_action = menu.addAction("Incolla")
        paste_action.setEnabled(bool(QApplication.clipboard().text()))
        paste_action.triggered.connect(
            lambda: self.sender(QApplication.clipboard().text())
        )

        menu.addSeparator()

        select_action = menu.addAction("Seleziona tutto")
        select_action.triggered.connect(self.selectAll)

        menu.exec(event.globalPos())

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()

        if (
            event.matches(QKeySequence.StandardKey.Paste)
            or (
                modifiers & Qt.KeyboardModifier.ControlModifier
                and modifiers & Qt.KeyboardModifier.ShiftModifier
                and key == Qt.Key.Key_V
            )
        ):
            self.sender(QApplication.clipboard().text())
            return

        if (
            modifiers & Qt.KeyboardModifier.ControlModifier
            and modifiers & Qt.KeyboardModifier.ShiftModifier
            and key == Qt.Key.Key_C
        ):
            self.copy()
            return

        keys = {
            Qt.Key.Key_Return: "\r",
            Qt.Key.Key_Enter: "\r",
            Qt.Key.Key_Backspace: "\x7f",
            Qt.Key.Key_Tab: "\t",
            Qt.Key.Key_Escape: "\x1b",
            Qt.Key.Key_Up: "\x1b[A",
            Qt.Key.Key_Down: "\x1b[B",
            Qt.Key.Key_Right: "\x1b[C",
            Qt.Key.Key_Left: "\x1b[D",
            Qt.Key.Key_Home: "\x1b[H",
            Qt.Key.Key_End: "\x1b[F",
            Qt.Key.Key_Delete: "\x1b[3~",
            Qt.Key.Key_PageUp: "\x1b[5~",
            Qt.Key.Key_PageDown: "\x1b[6~",
        }

        if key in keys:
            self.sender(keys[key])
        elif (
            modifiers & Qt.KeyboardModifier.ControlModifier
            and Qt.Key.Key_A <= key <= Qt.Key.Key_Z
        ):
            self.sender(chr(key - Qt.Key.Key_A + 1))
        elif event.text():
            self.sender(event.text())


class SSHTerminalDialog(QDialog):

    def __init__(self, parent=None, language="it", colors=None):
        super().__init__(parent)

        self.language = language
        self.colors = colors or {}
        self.pid = None
        self.fd = None
        self.profile_credentials = None
        self.pending_password = ""
        self.auth_buffer = ""

        self.columns = 100
        self.rows = 28
        self.screen = pyte.Screen(self.columns, self.rows)
        self.stream = pyte.Stream(self.screen)
        self.decoder = codecs.getincrementaldecoder("utf-8")(
            errors="replace"
        )

        self.setWindowTitle("Terminale SSH / Telnet")
        self.resize(1250, 750)
        self.setMinimumSize(750, 450)

        self.build_ui()
        self.apply_theme()

        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.read_terminal)

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        title = QLabel("TERMINALE SSH / TELNET")
        title.setStyleSheet(
            "font-size: 23px; font-weight: bold;"
        )
        root.addWidget(title)

        connection = QHBoxLayout()

        self.protocol = QComboBox()
        self.protocol.addItems(["SSH", "Telnet"])

        self.host = QLineEdit()
        self.host.setPlaceholderText("192.168.1.100")

        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(22)

        self.username = QLineEdit("root")

        connection.addWidget(QLabel("Protocollo"))
        connection.addWidget(self.protocol)
        connection.addWidget(QLabel("Host / IP"))
        connection.addWidget(self.host, 1)
        connection.addWidget(QLabel("Porta"))
        connection.addWidget(self.port)
        connection.addWidget(QLabel("Utente"))
        connection.addWidget(self.username)

        self.profiles_button = QPushButton("Profili")
        from icons import set_lucide_icon
        set_lucide_icon(self.profiles_button, "bookmark")
        self.profiles_button.clicked.connect(self.open_profiles)
        connection.addWidget(self.profiles_button)

        root.addLayout(connection)

        self.status = QLabel("Disconnesso")
        root.addWidget(self.status)

        self.terminal = TerminalView(self.send_terminal)
        root.addWidget(self.terminal, 1)

        buttons = QHBoxLayout()

        self.connect_button = QPushButton("Connetti")
        from icons import set_lucide_icon
        set_lucide_icon(self.connect_button, "plug")
        self.disconnect_button = QPushButton("Disconnetti")
        from icons import set_lucide_icon
        set_lucide_icon(self.disconnect_button, "unplug")
        self.clear_button = QPushButton("Pulisci console")
        from icons import set_lucide_icon
        set_lucide_icon(self.clear_button, "trash-2")
        self.close_button = QPushButton("Chiudi")
        from icons import set_lucide_icon
        set_lucide_icon(self.close_button, "x")

        self.disconnect_button.setEnabled(False)

        self.connect_button.clicked.connect(self.connect_remote)
        self.disconnect_button.clicked.connect(self.disconnect_remote)
        self.clear_button.clicked.connect(self.clear_terminal)
        self.close_button.clicked.connect(self.close)
        self.protocol.currentTextChanged.connect(self.change_protocol)

        buttons.addWidget(self.connect_button)
        buttons.addWidget(self.disconnect_button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch(1)
        buttons.addWidget(self.close_button)

        root.addLayout(buttons)

        self.terminal.clear()

    def change_protocol(self, protocol):
        self.port.setValue(22 if protocol == "SSH" else 23)
        self.username.setEnabled(protocol == "SSH")

    def open_profiles(self):
        from connection_profiles import ConnectionProfilesDialog

        if getattr(self, "connected", False):
            return

        if getattr(self, "pid", None) is not None:
            return

        if getattr(self, "worker", None) is not None:
            return

        dialog = ConnectionProfilesDialog(
            self,
            colors=self.colors,
            mode="terminal"
        )

        if not dialog.exec():
            return

        profile = dialog.selected_profile

        if not profile:
            return

        self.host.setText(profile["host"])
        self.username.setText(profile["username"])
        self.protocol.setCurrentText(
            profile["terminal_protocol"]
        )
        self.port.setValue(profile["terminal_port"])

        self.profile_credentials = (
            self.protocol.currentText(),
            self.host.text().strip(),
            self.port.value(),
            self.username.text().strip(),
            getattr(dialog, "selected_password", "")
        )

    def apply_theme(self):
        bg = self.colors.get("bg", "#101810")
        fg = self.colors.get("fg", "#39FF14")
        hover = self.colors.get("hover", "#00FF41")
        window_bg = self.colors.get("window_bg", "#111620")

        self.terminal_fg = "#EEEEEE"
        self.terminal_bg = "#0B1017"

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {window_bg};
                color: {fg};
            }}
            QLabel {{ color: {fg}; }}
            QTextEdit {{
                background-color: #0B1017;
                color: #EEEEEE;
                border: 1px solid #35465A;
                border-radius: 7px;
                padding: 6px;
            }}
            QLineEdit, QComboBox, QSpinBox {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 7px;
                padding: 6px;
            }}
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 6px;
                padding: 7px 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {hover};
                color: {bg};
            }}
            QPushButton:disabled {{
                color: #777777;
            }}
        """)

    def connect_remote(self):
        if self.pid is not None:
            return

        host = self.host.text().strip()
        user = self.username.text().strip()
        port = str(self.port.value())
        protocol = self.protocol.currentText()

        if not host or host.startswith("-") or any(
            c.isspace() for c in host
        ):
            QMessageBox.warning(
                self, "Connessione", "Indirizzo host non valido."
            )
            return

        executable = shutil.which(
            "ssh" if protocol == "SSH" else "telnet"
        )

        if not executable:
            QMessageBox.warning(
                self, "Errore", "Client di sistema non disponibile."
            )
            return

        if protocol == "SSH":
            if not user or any(c.isspace() for c in user):
                QMessageBox.warning(
                    self, "Connessione", "Utente non valido."
                )
                return

            args = [
                executable, "-tt", "-p", port,
                "-o", "ConnectTimeout=10",
                "-o", "StrictHostKeyChecking=ask",
                "-l", user, "--", host
            ]
        else:
            args = [executable, host, port]

        self.pending_password = ""
        self.auth_buffer = ""

        if self.profile_credentials:
            credentials = self.profile_credentials

            if credentials[:4] == (
                protocol, host, int(port), user
            ):
                self.pending_password = credentials[4]

        self.screen.reset()
        self.decoder.reset()
        self.stream = pyte.Stream(self.screen)

        try:
            pid, fd = pty.fork()
        except OSError as exc:
            QMessageBox.warning(self, "Errore", str(exc))
            return

        if pid == 0:
            try:
                env = os.environ.copy()
                env["TERM"] = "xterm"
                os.execve(executable, args, env)
            except Exception:
                os._exit(127)

        self.pid = pid
        self.fd = fd

        os.set_blocking(fd, False)

        fcntl.ioctl(
            fd, termios.TIOCSWINSZ,
            struct.pack("HHHH", self.rows, self.columns, 0, 0)
        )

        self.status.setText(
            f"Sessione {protocol}: {host}:{port}"
        )

        self.connect_button.setEnabled(False)
        self.disconnect_button.setEnabled(True)
        self.protocol.setEnabled(False)

        self.timer.start()
        self.terminal.setFocus()
        self.render_terminal()

    def send_terminal(self, text):
        if self.fd is not None:
            try:
                os.write(self.fd, text.encode("utf-8"))
            except OSError:
                pass

    def read_terminal(self):
        if self.fd is None:
            return

        changed = False

        for _ in range(32):
            try:
                data = os.read(self.fd, 8192)

                if not data:
                    self.disconnect_remote()
                    break

                decoded = self.decoder.decode(data)
                self.stream.feed(decoded)
                self.handle_authentication(decoded)
                changed = True

            except BlockingIOError:
                break

            except OSError:
                self.disconnect_remote()
                break

        if changed:
            self.render_terminal()

    def handle_authentication(self, text):
        if not self.pending_password or self.fd is None:
            return

        self.auth_buffer = (
            self.auth_buffer + text
        )[-2048:]

        prompt = self.auth_buffer.rstrip().lower()

        if not prompt.endswith("password:"):
            return

        try:
            flags = termios.tcgetattr(self.fd)

            if flags[3] & termios.ECHO:
                return

            password = self.pending_password
            self.pending_password = ""
            self.auth_buffer = ""

            self.send_terminal(password + "\r")

        except OSError:
            self.pending_password = ""

    def render_terminal(self):
        palette = {
            "black": "#000000",
            "red": "#e05050",
            "green": "#40d060",
            "brown": "#c0a040",
            "yellow": "#ffff55",
            "blue": "#6090ff",
            "magenta": "#d060d0",
            "cyan": "#40d0d0",
            "white": "#eeeeee",
        }

        def color(value, default):
            if value == "default":
                return default
            if value in palette:
                return palette[value]
            if len(value) == 6 and all(
                c in "0123456789abcdefABCDEF" for c in value
            ):
                return "#" + value
            return default

        lines = []

        for y in range(self.rows):
            row = self.screen.buffer[y]
            line = []

            for x in range(self.columns):
                char = row[x]

                fg = color(char.fg, self.terminal_fg)
                bg = color(char.bg, self.terminal_bg)

                if char.reverse or (
                    x == self.screen.cursor.x
                    and y == self.screen.cursor.y
                    and self.fd is not None
                ):
                    fg, bg = bg, fg

                weight = "bold" if char.bold else "normal"

                line.append(
                    f'<span style="color:{fg};'
                    f'background-color:{bg};'
                    f'font-weight:{weight}">'
                    f'{html.escape(char.data or " ")}</span>'
                )

            lines.append("".join(line))

        self.terminal.setHtml(
            '<pre style="font-family:monospace;'
            'font-size:14pt; margin:0;">'
            + "\n".join(lines)
            + "</pre>"
        )

        cursor = self.terminal.textCursor()
        cursor.movePosition(cursor.MoveOperation.Start)

        for _ in range(self.screen.cursor.y):
            cursor.movePosition(cursor.MoveOperation.Down)

        self.terminal.setTextCursor(cursor)
        self.terminal.ensureCursorVisible()

    def clear_terminal(self):
        self.screen.reset()
        self.render_terminal()

    def disconnect_remote(self):
        self.timer.stop()
        self.pending_password = ""
        self.auth_buffer = ""

        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

        if self.pid is not None:
            try:
                os.kill(self.pid, signal.SIGHUP)
            except ProcessLookupError:
                pass

            try:
                os.waitpid(self.pid, os.WNOHANG)
            except ChildProcessError:
                pass

            self.pid = None

        self.status.setText("Disconnesso")
        self.connect_button.setEnabled(True)
        self.disconnect_button.setEnabled(False)
        self.protocol.setEnabled(True)

    def closeEvent(self, event):
        self.disconnect_remote()
        super().closeEvent(event)
