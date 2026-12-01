"""Integrated FTP/SFTP client for OSCam Patch Manager."""

import os
import stat
import ftplib
import posixpath
import paramiko

from pathlib import Path
from icons import set_lucide_icon, lucide_icon
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel,
    QLineEdit, QComboBox, QSpinBox, QPushButton,
    QTreeWidget, QTreeWidgetItem, QMessageBox,
    QInputDialog, QSplitter, QProgressBar
)


class FTPWorker(QThread):

    result = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, operation):
        super().__init__()
        self.operation = operation

    def run(self):
        try:
            self.result.emit(self.operation())
        except Exception as exc:
            self.error.emit(str(exc))


class FTPClientDialog(QDialog):

    def __init__(self, parent=None, language="it", colors=None):
        super().__init__(parent)

        self.language = language
        self.colors = colors or {}

        self.ftp = None
        self.ssh = None
        self.sftp = None
        self.worker = None
        self.connected = False

        self.local_path = Path.home()
        self.remote_path = "/"

        self.setWindowTitle("Client FTP / SFTP")
        self.resize(1450, 850)
        self.setMinimumSize(1000, 600)

        self.build_ui()
        self.apply_theme()
        self.refresh_local()
        self.update_buttons()

    def build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(10)

        title = QLabel("CLIENT FTP / SFTP")
        title.setStyleSheet(
            "font-size:23px; font-weight:bold;"
        )
        root.addWidget(title)

        connection = QHBoxLayout()

        self.protocol = QComboBox()
        self.protocol.addItems(["SFTP", "FTP"])

        self.host = QLineEdit()
        self.host.setPlaceholderText("192.168.1.100")

        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(22)

        self.username = QLineEdit("root")

        self.password = QLineEdit()
        self.password.setEchoMode(
            QLineEdit.EchoMode.Password
        )

        for label, widget in [
            ("Protocollo", self.protocol),
            ("Host / IP", self.host),
            ("Porta", self.port),
            ("Utente", self.username),
            ("Password", self.password),
        ]:
            connection.addWidget(QLabel(label))
            connection.addWidget(widget)

        self.connect_button = QPushButton("Connetti")
        set_lucide_icon(self.connect_button, "plug")
        self.disconnect_button = QPushButton("Disconnetti")
        set_lucide_icon(self.disconnect_button, "unplug")

        self.connect_button.clicked.connect(
            self.connect_remote
        )
        self.disconnect_button.clicked.connect(
            self.disconnect_remote
        )

        self.protocol.currentTextChanged.connect(
            lambda protocol: self.port.setValue(
                22 if protocol == "SFTP" else 21
            )
        )

        connection.addWidget(self.connect_button)
        connection.addWidget(self.disconnect_button)

        self.profiles_button = QPushButton("Profili")
        set_lucide_icon(self.profiles_button, "bookmark")
        self.profiles_button.clicked.connect(self.open_profiles)
        connection.addWidget(self.profiles_button)

        root.addLayout(connection)

        transfer = QHBoxLayout()

        self.ftp_mode = QComboBox()
        self.ftp_mode.addItems([
            "Passiva (PASV)",
            "Attiva (PORT)"
        ])

        self.transfer_type = QComboBox()
        self.transfer_type.addItems([
            "Binario",
            "ASCII",
            "Automatico"
        ])

        transfer.addWidget(QLabel("Modalità FTP"))
        transfer.addWidget(self.ftp_mode)
        transfer.addWidget(QLabel("Trasferimento"))
        transfer.addWidget(self.transfer_type)
        transfer.addStretch(1)

        root.addLayout(transfer)

        self.protocol.currentTextChanged.connect(
            lambda _: self.update_buttons()
        )

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.local_tree = QTreeWidget()
        self.remote_tree = QTreeWidget()

        for tree in (self.local_tree, self.remote_tree):
            tree.setHeaderLabels(
                ["Nome", "Dimensione", "Permessi"]
            )
            tree.setRootIsDecorated(False)
            tree.setAlternatingRowColors(True)
            tree.setColumnWidth(0, 330)
            tree.setColumnWidth(1, 120)

        self.local_label = QLabel()
        self.remote_label = QLabel("/")

        for title, label, tree in [
            ("FILE LOCALI", self.local_label, self.local_tree),
            ("FILE REMOTI", self.remote_label, self.remote_tree),
        ]:
            panel = QDialog()
            panel.setWindowFlags(Qt.WindowType.Widget)

            layout = QVBoxLayout(panel)
            layout.setContentsMargins(0, 0, 0, 0)

            heading = QLabel(title)
            heading.setStyleSheet(
                "font-size:16px; font-weight:bold;"
            )

            layout.addWidget(heading)
            layout.addWidget(label)
            layout.addWidget(tree)

            splitter.addWidget(panel)

        splitter.setSizes([700, 700])
        root.addWidget(splitter, 1)

        self.local_tree.itemDoubleClicked.connect(
            self.open_local
        )
        self.remote_tree.itemDoubleClicked.connect(
            self.open_remote
        )

        buttons = QHBoxLayout()
        self.remote_buttons = []

        actions = [
            ("Carica →", self.upload),
            ("← Scarica", self.download),
            ("Nuova cartella", self.mkdir_remote),
            ("Rinomina", self.rename_remote),
            ("Elimina", self.delete_remote),
            ("Permessi CHMOD", self.chmod_remote),
            ("Aggiorna", self.refresh_all),
        ]

        action_icons = {
            "Carica →": "upload",
            "← Scarica": "download",
            "Nuova cartella": "folder-plus",
            "Rinomina": "pencil",
            "Elimina": "trash-2",
            "Permessi CHMOD": "shield-check",
            "Aggiorna": "refresh-cw",
        }

        for label, callback in actions:
            button = QPushButton(label)
            set_lucide_icon(button, action_icons[label])
            button.clicked.connect(callback)
            buttons.addWidget(button)
            self.remote_buttons.append(button)

        close_button = QPushButton("Chiudi")
        set_lucide_icon(close_button, "x")
        close_button.clicked.connect(self.close)
        buttons.addWidget(close_button)

        root.addLayout(buttons)

        self.progress = QProgressBar()
        self.progress.setRange(0, 0)
        self.progress.hide()
        root.addWidget(self.progress)

        self.status = QLabel("Disconnesso")
        root.addWidget(self.status)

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
            mode="file"
        )

        if not dialog.exec():
            return

        profile = dialog.selected_profile

        if not profile:
            return

        self.host.setText(profile["host"])
        self.username.setText(profile["username"])
        self.protocol.setCurrentText(
            profile["file_protocol"]
        )
        self.port.setValue(profile["file_port"])
        self.password.setText(
            getattr(dialog, "selected_password", "")
        )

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
            QLabel {{ color: {fg}; }}
            QLineEdit, QComboBox, QSpinBox {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 6px;
                padding: 6px;
            }}
            QTreeWidget {{
                background-color: #0B1017;
                alternate-background-color: #151C27;
                color: #EEEEEE;
                border: 1px solid #35465A;
                border-radius: 6px;
            }}
            QTreeWidget::item {{
                padding: 4px;
            }}
            QTreeWidget::item:selected {{
                background-color: {bg};
                color: {fg};
            }}
            QHeaderView::section {{
                background-color: {bg};
                color: {fg};
                padding: 6px;
                font-weight: bold;
                border: 1px solid #35465A;
            }}
            QPushButton {{
                background-color: {bg};
                color: {fg};
                border: 1px solid {hover};
                border-radius: 6px;
                padding: 7px 12px;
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

    def update_buttons(self):
        busy = self.worker is not None

        self.connect_button.setEnabled(
            not self.connected and not busy
        )
        self.disconnect_button.setEnabled(
            self.connected and not busy
        )

        for widget in (
            self.protocol, self.host, self.port,
            self.username, self.password
        ):
            widget.setEnabled(
                not self.connected and not busy
            )

        for button in self.remote_buttons:
            button.setEnabled(self.connected and not busy)

        is_ftp = self.protocol.currentText() == "FTP"

        self.ftp_mode.setEnabled(
            is_ftp and not self.connected and not busy
        )
        self.transfer_type.setEnabled(
            is_ftp and not busy
        )

        self.remote_tree.setEnabled(not busy)
        self.local_tree.setEnabled(not busy)

    def execute(self, operation, callback=None):
        if self.worker is not None:
            return

        self.worker = FTPWorker(operation)
        self.worker.result.connect(
            lambda result: callback(result)
            if callback else None
        )
        self.worker.error.connect(self.show_error)
        self.worker.finished.connect(self.worker_finished)

        self.progress.show()
        self.update_buttons()
        self.worker.start()

    def worker_finished(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()

        self.progress.hide()
        self.update_buttons()

    def show_error(self, message):
        self.status.setText("Errore")
        QMessageBox.warning(self, "FTP / SFTP", message)

    def connect_remote(self):
        protocol = self.protocol.currentText()
        host = self.host.text().strip()
        port = self.port.value()
        user = self.username.text().strip()
        password = self.password.text()
        passive = self.ftp_mode.currentIndex() == 0

        if not host or not user:
            self.show_error("Inserire host e utente.")
            return

        def operation():
            try:
                if protocol == "SFTP":
                    self.ssh = paramiko.SSHClient()
                    self.ssh.load_system_host_keys()
                    self.ssh.set_missing_host_key_policy(
                        paramiko.RejectPolicy()
                    )

                    self.ssh.connect(
                        host,
                        port=port,
                        username=user,
                        password=password or None,
                        timeout=10,
                        banner_timeout=15,
                        auth_timeout=15
                    )

                    self.sftp = self.ssh.open_sftp()
                    self.sftp.get_channel().settimeout(30)
                    self.remote_path = self.sftp.normalize(".")

                else:
                    self.ftp = ftplib.FTP()
                    self.ftp.connect(host, port, timeout=30)
                    self.ftp.login(user, password)
                    self.ftp.set_pasv(passive)
                    self.remote_path = self.ftp.pwd()

                return self.list_remote()

            except Exception:
                self.close_connections()
                raise

        def success(entries):
            self.connected = True
            self.password.clear()
            self.status.setText(
                f"Connesso tramite {protocol}: {host}:{port}"
            )
            self.populate_remote(entries)

        self.execute(operation, success)

    def close_connections(self):
        for connection in (
            self.sftp, self.ssh, self.ftp
        ):
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass

        self.sftp = None
        self.ssh = None
        self.ftp = None

    def disconnect_remote(self):
        if self.worker is not None:
            return

        self.close_connections()
        self.connected = False
        self.remote_tree.clear()
        self.remote_label.setText("/")
        self.status.setText("Disconnesso")
        self.update_buttons()

    def add_entry(self, tree, name, size, mode, directory):
        item = QTreeWidgetItem(
            [name, str(size), mode]
        )

        item.setData(
            0, Qt.ItemDataRole.UserRole, directory
        )

        item.setIcon(
            0, lucide_icon(
                "folder-open" if directory else "file-text",
                "#00FFFF"
            )
        )

        tree.addTopLevelItem(item)

    def refresh_local(self):
        try:
            entries = sorted(
                self.local_path.iterdir(),
                key=lambda p: (
                    not p.is_dir(), p.name.lower()
                )
            )

            self.local_tree.clear()
            self.local_label.setText(str(self.local_path))

            self.add_entry(
                self.local_tree, "..", "", "", True
            )

            for path in entries:
                try:
                    info = path.stat()
                    directory = path.is_dir()

                    self.add_entry(
                        self.local_tree,
                        path.name,
                        "" if directory else info.st_size,
                        f"{stat.S_IMODE(info.st_mode):04o}",
                        directory
                    )
                except OSError:
                    continue

        except OSError as exc:
            self.show_error(str(exc))

    def open_local(self, item, column):
        if not item.data(0, Qt.ItemDataRole.UserRole):
            return

        name = item.text(0)

        self.local_path = (
            self.local_path.parent if name == ".."
            else self.local_path / name
        )

        self.refresh_local()

    def list_remote(self):
        entries = []

        if self.sftp:
            for info in self.sftp.listdir_attr(
                self.remote_path
            ):
                directory = stat.S_ISDIR(info.st_mode)

                entries.append((
                    info.filename,
                    "" if directory else info.st_size,
                    f"{stat.S_IMODE(info.st_mode):04o}",
                    directory
                ))

        elif self.ftp:
            self.ftp.cwd(self.remote_path)

            try:
                for name, facts in self.ftp.mlsd():
                    kind = facts.get("type", "")

                    if kind not in ("dir", "file"):
                        continue

                    directory = kind == "dir"

                    entries.append((
                        name,
                        "" if directory else facts.get("size", ""),
                        facts.get("unix.mode", ""),
                        directory
                    ))

            except ftplib.error_perm:
                lines = []
                self.ftp.retrlines("LIST", lines.append)

                for line in lines:
                    parts = line.split(maxsplit=8)

                    if len(parts) != 9:
                        continue

                    permissions = parts[0]
                    name = parts[8]

                    if permissions[0] not in ("d", "-"):
                        continue

                    directory = permissions.startswith("d")

                    entries.append((
                        name,
                        "" if directory else parts[4],
                        permissions,
                        directory
                    ))

        return sorted(
            entries,
            key=lambda item: (
                not item[3], item[0].lower()
            )
        )

    def populate_remote(self, entries):
        self.remote_tree.clear()
        self.remote_label.setText(self.remote_path)

        self.add_entry(
            self.remote_tree, "..", "", "", True
        )

        for name, size, mode, directory in entries:
            if name not in (".", ".."):
                self.add_entry(
                    self.remote_tree,
                    name, size, mode, directory
                )

    def refresh_remote(self):
        if self.connected:
            self.execute(
                self.list_remote,
                self.populate_remote
            )

    def refresh_all(self):
        self.refresh_local()
        self.refresh_remote()

    def open_remote(self, item, column):
        if not self.connected:
            return

        if not item.data(0, Qt.ItemDataRole.UserRole):
            self.edit_remote(item.text(0))
            return

        name = item.text(0)
        target = posixpath.normpath(
            posixpath.join(self.remote_path, name)
        )

        def operation():
            previous = self.remote_path
            self.remote_path = target

            try:
                return self.list_remote()
            except Exception:
                self.remote_path = previous
                raise

        self.execute(operation, self.populate_remote)

    def edit_remote(self, name):
        from remote_editor import RemoteEditorDialog
        import io

        if name in (".", "..") or "/" in name:
            return

        source = posixpath.join(self.remote_path, name)

        def operation():
            limit = 2 * 1024 * 1024

            if self.sftp:
                with self.sftp.open(source, "rb") as stream:
                    data = stream.read(limit + 1)
            else:
                buffer = io.BytesIO()

                def receive(chunk):
                    if buffer.tell() + len(chunk) > limit:
                        raise ValueError("File troppo grande.")
                    buffer.write(chunk)

                self.ftp.retrbinary("RETR " + source, receive)
                data = buffer.getvalue()

            if len(data) > limit:
                raise ValueError("File troppo grande.")

            if b"\\x00" in data:
                raise ValueError("File binario non modificabile.")

            return data.decode("utf-8")

        def success(content):
            dialog = RemoteEditorDialog(
                self,
                filename=source,
                content=content,
                colors=self.colors,
                encoding="utf-8"
            )
            dialog.editor.setReadOnly(True)
            dialog.exec()

        self.execute(operation, success)

    def selected(self, tree):
        item = tree.currentItem()

        if item is None or item.text(0) == "..":
            return None

        return item

    def remote_name(self):
        item = self.selected(self.remote_tree)

        if item is None:
            return None

        return posixpath.join(
            self.remote_path, item.text(0)
        )

    def confirm(self, message):
        return QMessageBox.question(
            self, "Conferma", message,
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        ) == QMessageBox.StandardButton.Yes

    def use_ascii(self, filename):
        if self.protocol.currentText() != "FTP":
            return False

        mode = self.transfer_type.currentText()

        if mode == "ASCII":
            return True

        if mode == "Automatico":
            return Path(filename).suffix.lower() in {
                ".txt", ".conf", ".cfg", ".ini",
                ".server", ".user", ".dvbapi",
                ".srvid", ".srvid2", ".provid",
                ".sh", ".py", ".xml", ".json",
                ".log", ".csv", ".html", ".css"
            }

        return False

    def upload(self):
        item = self.selected(self.local_tree)

        if item is None:
            return

        source = self.local_path / item.text(0)

        if not source.is_file():
            self.show_error("Selezionare un file.")
            return

        target = posixpath.join(
            self.remote_path, source.name
        )

        if not self.confirm(
            f"Caricare {source.name}?\n"
            "Un file remoto con lo stesso nome "
            "potrebbe essere sovrascritto."
        ):
            return

        ascii_mode = self.use_ascii(source.name)

        def operation():
            if self.sftp:
                self.sftp.put(str(source), target)
            elif ascii_mode:
                with source.open("rb") as stream:
                    self.ftp.storlines(
                        "STOR " + target, stream
                    )
            else:
                with source.open("rb") as stream:
                    self.ftp.storbinary(
                        "STOR " + target, stream
                    )

            return self.list_remote()

        self.execute(operation, self.populate_remote)

    def download(self):
        item = self.selected(self.remote_tree)

        if item is None:
            return

        if item.data(0, Qt.ItemDataRole.UserRole):
            self.show_error("Selezionare un file.")
            return

        source = self.remote_name()
        name = item.text(0)

        if (
            name in (".", "..")
            or "/" in name
            or "\\" in name
        ):
            self.show_error("Nome file non valido.")
            return

        target = self.local_path / name

        if target.exists() and not self.confirm(
            f"Sovrascrivere {target.name}?"
        ):
            return

        ascii_mode = self.use_ascii(name)

        def operation():
            import tempfile

            fd, temp = tempfile.mkstemp(
                prefix=".ftp-download-",
                dir=str(target.parent)
            )
            os.close(fd)

            try:
                if self.sftp:
                    self.sftp.get(source, temp)
                elif ascii_mode:
                    with open(temp, "wb") as stream:
                        self.ftp.retrlines(
                            "RETR " + source,
                            lambda line: stream.write(
                                (line + "\n").encode(
                                    self.ftp.encoding
                                )
                            )
                        )
                else:
                    with open(temp, "wb") as stream:
                        self.ftp.retrbinary(
                            "RETR " + source,
                            stream.write
                        )

                os.replace(temp, target)

            finally:
                if os.path.exists(temp):
                    os.unlink(temp)

        self.execute(
            operation,
            lambda _: self.refresh_local()
        )

    def ask_name(self, title, initial=""):
        name, ok = QInputDialog.getText(
            self, title, "Nome:", text=initial
        )

        if not ok:
            return None

        name = name.strip()

        if (
            not name or name in (".", "..")
            or "/" in name or "\\" in name
            or "\n" in name or "\r" in name
        ):
            self.show_error("Nome non valido.")
            return None

        return name

    def mkdir_remote(self):
        name = self.ask_name("Nuova cartella")

        if not name:
            return

        target = posixpath.join(
            self.remote_path, name
        )

        def operation():
            if self.sftp:
                self.sftp.mkdir(target)
            else:
                self.ftp.mkd(target)

            return self.list_remote()

        self.execute(operation, self.populate_remote)

    def rename_remote(self):
        source = self.remote_name()

        if not source:
            return

        name = self.ask_name(
            "Rinomina", posixpath.basename(source)
        )

        if not name:
            return

        target = posixpath.join(
            self.remote_path, name
        )

        def operation():
            if self.sftp:
                self.sftp.rename(source, target)
            else:
                self.ftp.rename(source, target)

            return self.list_remote()

        self.execute(operation, self.populate_remote)

    def delete_remote(self):
        item = self.selected(self.remote_tree)
        source = self.remote_name()

        if item is None or not source:
            return

        directory = item.data(
            0, Qt.ItemDataRole.UserRole
        )

        if not self.confirm(f"Eliminare {source}?"):
            return

        def operation():
            if self.sftp:
                if directory:
                    self.sftp.rmdir(source)
                else:
                    self.sftp.remove(source)
            else:
                if directory:
                    self.ftp.rmd(source)
                else:
                    self.ftp.delete(source)

            return self.list_remote()

        self.execute(operation, self.populate_remote)

    def chmod_remote(self):
        source = self.remote_name()

        if not source:
            return

        item = self.selected(self.remote_tree)
        current = item.text(2)

        default = (
            current if current.isdigit() else "0755"
        )

        mode, ok = QInputDialog.getText(
            self, "Permessi CHMOD",
            "Permessi ottali:", text=default
        )

        if not ok:
            return

        mode = mode.strip()

        if (
            len(mode) not in (3, 4)
            or any(c not in "01234567" for c in mode)
        ):
            self.show_error("Permessi non validi.")
            return

        def operation():
            if self.sftp:
                self.sftp.chmod(source, int(mode, 8))
            else:
                self.ftp.sendcmd(
                    f"SITE CHMOD {mode} {source}"
                )

            return self.list_remote()

        self.execute(operation, self.populate_remote)

    def reject(self):
        if self.worker is not None:
            return

        self.close_connections()
        super().reject()

    def closeEvent(self, event):
        if self.worker is not None:
            event.ignore()
            return

        self.close_connections()
        super().closeEvent(event)
