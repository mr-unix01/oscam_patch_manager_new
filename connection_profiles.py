"""Shared connection profiles for SSH/Telnet and FTP/SFTP."""

import json
import uuid

from keyring.backends.SecretService import Keyring
from keyring.errors import PasswordDeleteError

KEYRING_SERVICE = "OSCamPatchManager.connections"


def password_store():
    return Keyring()


def get_profile_password(profile_id):
    return password_store().get_password(
        KEYRING_SERVICE, profile_id
    ) or ""


def delete_profile_password(profile_id):
    try:
        password_store().delete_password(
            KEYRING_SERVICE, profile_id
        )
    except PasswordDeleteError:
        pass

from PyQt6.QtCore import Qt, QSettings
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLabel, QLineEdit, QComboBox,
    QSpinBox, QPushButton, QListWidget,
    QListWidgetItem, QMessageBox, QCheckBox
)


class ProfileStore:

    def __init__(self):
        self.settings = QSettings(
            "speedy005", "OSCamPatchManager"
        )
        self.key = "connections/profiles"

    def load(self):
        raw = self.settings.value(
            self.key, "[]", type=str
        )

        try:
            profiles = json.loads(raw)
            return profiles if isinstance(profiles, list) else []
        except (ValueError, TypeError):
            return []

    def save(self, profiles):
        self.settings.setValue(
            self.key,
            json.dumps(profiles, ensure_ascii=False)
        )
        self.settings.sync()

        if self.settings.status() != QSettings.Status.NoError:
            raise OSError("Impossibile salvare i profili.")


class ConnectionProfilesDialog(QDialog):

    def __init__(self, parent=None, colors=None, mode="terminal"):
        super().__init__(parent)

        self.colors = colors or {}
        self.mode = mode
        self.store = ProfileStore()
        self.profiles = self.store.load()
        self.current_id = None
        self.selected_profile = None

        self.setWindowTitle("Gestore profili")
        self.resize(1050, 680)
        self.setMinimumSize(750, 450)

        self.build_ui()
        self.apply_theme()
        self.refresh_profiles()

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        title = QLabel("GESTORE PROFILI")
        title.setStyleSheet(
            "font-size:23px; font-weight:bold;"
        )
        root.addWidget(title)

        content = QHBoxLayout()

        left = QVBoxLayout()
        left.addWidget(QLabel("Connessioni salvate"))

        self.profile_list = QListWidget()
        self.profile_list.currentItemChanged.connect(
            self.load_selected
        )
        self.profile_list.itemDoubleClicked.connect(
            lambda _: self.select_profile()
        )

        left.addWidget(self.profile_list)

        content.addLayout(left, 1)

        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setSpacing(12)

        self.name = QLineEdit()
        self.host = QLineEdit()
        self.username = QLineEdit("root")

        self.password = QLineEdit()
        self.password.setEchoMode(
            QLineEdit.EchoMode.Password
        )

        self.show_password = QCheckBox("Mostra password")
        self.remember_password = QCheckBox("Memorizza password")

        self.show_password.toggled.connect(
            lambda checked: self.password.setEchoMode(
                QLineEdit.EchoMode.Normal if checked
                else QLineEdit.EchoMode.Password
            )
        )

        self.terminal_protocol = QComboBox()
        self.terminal_protocol.addItems([
            "SSH", "Telnet"
        ])

        self.terminal_port = QSpinBox()
        self.terminal_port.setRange(1, 65535)
        self.terminal_port.setValue(22)

        self.file_protocol = QComboBox()
        self.file_protocol.addItems([
            "SFTP", "FTP"
        ])

        self.file_port = QSpinBox()
        self.file_port.setRange(1, 65535)
        self.file_port.setValue(22)

        self.terminal_protocol.currentTextChanged.connect(
            lambda protocol: self.terminal_port.setValue(
                22 if protocol == "SSH" else 23
            )
        )

        self.file_protocol.currentTextChanged.connect(
            lambda protocol: self.file_port.setValue(
                22 if protocol == "SFTP" else 21
            )
        )

        self.remote_directory = QLineEdit("/")
        self.local_directory = QLineEdit()

        form.addRow("Nome profilo", self.name)
        form.addRow("Host / IP", self.host)
        form.addRow("Utente", self.username)
        form.addRow("Password", self.password)
        form.addRow("", self.show_password)
        form.addRow("", self.remember_password)
        form.addRow("Protocollo terminale", self.terminal_protocol)
        form.addRow("Porta terminale", self.terminal_port)
        form.addRow("Protocollo file", self.file_protocol)
        form.addRow("Porta file", self.file_port)
        form.addRow("Cartella remota", self.remote_directory)
        form.addRow("Cartella locale", self.local_directory)

        content.addWidget(form_widget, 2)
        root.addLayout(content, 1)

        buttons = QHBoxLayout()

        for label, callback in [
            ("Nuovo", self.new_profile),
            ("Salva", self.save_profile),
            ("Elimina", self.delete_profile),
            ("Seleziona", self.select_profile),
            ("Chiudi", self.reject),
        ]:
            button = QPushButton(label)

            from icons import set_lucide_icon
            profile_icons = {
                "Nuovo": "plus",
                "Salva": "save",
                "Elimina": "trash-2",
                "Seleziona": "check",
                "Chiudi": "x",
            }

            set_lucide_icon(button, profile_icons[label])
            button.clicked.connect(callback)
            buttons.addWidget(button)

        root.addLayout(buttons)

    def apply_theme(self):
        bg = self.colors.get("bg", "#37699C")
        fg = self.colors.get("fg", "#FFFFFF")
        hover = self.colors.get("hover", "#FFFFFF")
        window_bg = self.colors.get(
            "window_bg", "#111620"
        )

        self.setStyleSheet(f"""
            QDialog {{
                background-color: {window_bg};
                color: {fg};
            }}
            QLabel, QCheckBox {{
                color: {fg};
            }}
            QCheckBox {{
                spacing: 8px;
            }}
            QCheckBox::indicator {{
                width: 20px;
                height: 20px;
                border: 1px solid #FFFFFF;
                border-radius: 3px;
                background-color: #0B1017;
            }}
            QCheckBox::indicator:checked {{
                background-color: #37699C;
                border: 1px solid #FFFFFF;
                image: url(:/qt-project.org/styles/commonstyle/images/checkboxchecked-16.png);
            }}
            QCheckBox::indicator:hover {{
                border: 2px solid #FFFFFF;
            }}
            QListWidget {{
                background-color: #0B1017;
                color: #EEEEEE;
                border: 1px solid #35465A;
                border-radius: 6px;
            }}
            QListWidget::item {{
                padding: 8px;
            }}
            QListWidget::item:selected {{
                background-color: {bg};
                color: {fg};
            }}
            QLineEdit, QComboBox, QSpinBox {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 6px;
                padding: 6px;
            }}
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 6px;
                padding: 8px 13px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background-color: {hover};
                color: {bg};
            }}
        """)

    def refresh_profiles(self):
        self.profile_list.blockSignals(True)
        self.profile_list.clear()

        selected = None

        for profile in sorted(
            self.profiles,
            key=lambda p: p["name"].lower()
        ):
            item = QListWidgetItem(profile["name"])
            from icons import lucide_icon
            item.setIcon(lucide_icon("server", "#00FFFF"))

            item.setData(
                Qt.ItemDataRole.UserRole,
                profile["id"]
            )

            self.profile_list.addItem(item)

            if profile["id"] == self.current_id:
                selected = item

        self.profile_list.blockSignals(False)

        if selected is not None:
            self.profile_list.setCurrentItem(selected)
        elif self.profile_list.count():
            self.profile_list.setCurrentRow(0)
        else:
            self.new_profile()

    def load_selected(self, item, previous=None):
        if item is None:
            return

        profile_id = item.data(Qt.ItemDataRole.UserRole)

        profile = next(
            (
                p for p in self.profiles
                if p["id"] == profile_id
            ),
            None
        )

        if profile is None:
            return

        self.current_id = profile["id"]

        self.password.clear()
        self.show_password.setChecked(False)
        self.remember_password.setChecked(False)

        try:
            password = get_profile_password(self.current_id)
            self.password.setText(password)
            self.remember_password.setChecked(bool(password))
        except Exception as exc:
            QMessageBox.warning(
                self, "Portachiavi", str(exc)
            )

        self.name.setText(profile["name"])
        self.host.setText(profile["host"])
        self.username.setText(
            profile.get("username", "root")
        )

        self.terminal_protocol.setCurrentText(
            profile.get("terminal_protocol", "SSH")
        )
        self.terminal_port.setValue(
            profile.get("terminal_port", 22)
        )

        self.file_protocol.setCurrentText(
            profile.get("file_protocol", "SFTP")
        )
        self.file_port.setValue(
            profile.get("file_port", 22)
        )

        self.remote_directory.setText(
            profile.get("remote_directory", "/")
        )
        self.local_directory.setText(
            profile.get("local_directory", "")
        )

    def new_profile(self):
        self.current_id = None
        self.profile_list.clearSelection()
        self.profile_list.setCurrentRow(-1)

        self.name.clear()
        self.host.clear()
        self.username.setText("root")
        self.password.clear()
        self.show_password.setChecked(False)
        self.remember_password.setChecked(False)

        self.terminal_protocol.setCurrentText("SSH")
        self.terminal_port.setValue(22)

        self.file_protocol.setCurrentText("SFTP")
        self.file_port.setValue(22)

        self.remote_directory.setText("/")
        self.local_directory.clear()

        self.name.setFocus()

    def save_profile(self):
        name = self.name.text().strip()
        host = self.host.text().strip()
        username = self.username.text().strip()

        if (
            not name or not host or not username
            or host.startswith("-")
            or any(c.isspace() for c in host)
        ):
            QMessageBox.warning(
                self, "Profili",
                "Controllare nome, host e utente."
            )
            return

        if any(
            p["name"].casefold() == name.casefold()
            and p["id"] != self.current_id
            for p in self.profiles
        ):
            QMessageBox.warning(
                self, "Profili",
                "Esiste già un profilo con questo nome."
            )
            return

        profile = {
            "id": self.current_id or uuid.uuid4().hex,
            "name": name,
            "host": host,
            "username": username,
            "terminal_protocol":
                self.terminal_protocol.currentText(),
            "terminal_port":
                self.terminal_port.value(),
            "file_protocol":
                self.file_protocol.currentText(),
            "file_port":
                self.file_port.value(),
            "remote_directory":
                self.remote_directory.text().strip() or "/",
            "local_directory":
                self.local_directory.text().strip(),
        }

        updated = [
            p for p in self.profiles
            if p["id"] != profile["id"]
        ]
        updated.append(profile)

        try:
            self.store.save(updated)
            if self.remember_password.isChecked():
                if self.password.text():
                    password_store().set_password(
                        KEYRING_SERVICE,
                        profile["id"],
                        self.password.text()
                    )
                else:
                    delete_profile_password(profile["id"])
            else:
                delete_profile_password(profile["id"])
        except Exception as exc:
            QMessageBox.warning(
                self, "Profili", str(exc)
            )
            return

        self.profiles = updated
        self.current_id = profile["id"]

        self.refresh_profiles()

    def delete_profile(self):
        if not self.current_id:
            return

        answer = QMessageBox.question(
            self, "Elimina profilo",
            f"Eliminare il profilo {self.name.text()}?",
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        updated = [
            p for p in self.profiles
            if p["id"] != self.current_id
        ]

        try:
            self.store.save(updated)
        except Exception as exc:
            QMessageBox.warning(
                self, "Profili", str(exc)
            )
            return

        try:
            delete_profile_password(self.current_id)
        except Exception as exc:
            QMessageBox.warning(
                self, "Portachiavi", str(exc)
            )

        self.profiles = updated
        self.current_id = None
        self.refresh_profiles()

    def select_profile(self):
        profile = next(
            (
                p for p in self.profiles
                if p["id"] == self.current_id
            ),
            None
        )

        if profile is None:
            QMessageBox.information(
                self, "Profili",
                "Selezionare un profilo salvato."
            )
            return

        self.selected_profile = dict(profile)
        self.selected_password = self.password.text()
        self.accept()
