"""Integrated OSCam WebIF manager."""

import json
import shutil
import socket
import uuid
import ipaddress

from concurrent.futures import ThreadPoolExecutor

from PyQt6.QtCore import Qt, QProcess, QSettings, QTimer, QUrl
from PyQt6.QtGui import QDesktopServices, QFont, QIntValidator
from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout,
    QFormLayout, QLabel, QPushButton, QLineEdit,
    QComboBox, QSpinBox, QListWidget,
    QListWidgetItem, QScrollArea, QMessageBox
)


class WebIFStore:

    def __init__(self):
        self.settings = QSettings(
            "speedy005", "OSCamPatchManager"
        )
        self.key = "webif/boxes"

    def load(self):
        try:
            data = json.loads(
                self.settings.value(self.key, "[]", type=str)
            )
            return data if isinstance(data, list) else []
        except (ValueError, TypeError):
            return []

    def save(self, boxes):
        self.settings.setValue(
            self.key,
            json.dumps(boxes, ensure_ascii=False)
        )
        self.settings.sync()

        if self.settings.status() != QSettings.Status.NoError:
            raise OSError("Impossibile salvare i box.")


def webif_url(box):
    url = QUrl()
    url.setScheme(box["protocol"].lower())
    url.setHost(box["host"])
    port = box.get("port")
    if type(port) is not int or not 1 <= port <= 65535:
        return QUrl()
    url.setPort(port)
    url.setPath("/")
    return url


def open_in_browser(url):
    """Open url in a new Firefox window, else in the default browser."""
    for name in ("firefox", "firefox-esr"):
        program = shutil.which(name)

        if program:
            # Detached: Firefox stays open when the manager is closed.
            started, _pid = QProcess.startDetached(
                program, ["--new-tab", url.toString()]
            )

            if started:
                return True

    return QDesktopServices.openUrl(url)


def check_port(host, port):
    try:
        with socket.create_connection(
            (host, port), timeout=2
        ):
            return True
    except OSError:
        return False


def apply_webif_theme(dialog, colors):
    bg = colors.get("bg", "#37699C")
    fg = colors.get("fg", "#FFFFFF")
    hover = colors.get("hover", "#FFFFFF")
    window_bg = colors.get("window_bg", "#111620")

    dialog.setStyleSheet(f"""
        QDialog, QScrollArea {{
            background-color: {window_bg};
            color: {fg};
        }}
        QLabel {{
            color: {fg};
        }}
        QPushButton, QLineEdit, QComboBox, QSpinBox {{
            background-color: {bg};
            color: {fg};
            border: 1px solid {hover};
            border-radius: 6px;
            padding: 8px 12px;
        }}
        QPushButton {{
            font-weight: bold;
        }}
        QPushButton:hover {{
            background-color: {hover};
            color: {bg};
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
    """)


class ManageBoxesDialog(QDialog):

    def __init__(self, parent=None, colors=None):
        super().__init__(parent)

        self.store = WebIFStore()
        self.boxes = self.store.load()
        self.current_id = None

        self.setWindowTitle("Gestisci box WebIF")
        self.resize(1000, 550)

        root = QVBoxLayout(self)

        title = QLabel("GESTIONE BOX WEBIF")
        title.setFont(QFont("Segoe UI", 20, QFont.Weight.Bold))
        root.addWidget(title)

        content = QHBoxLayout()

        self.box_list = QListWidget()
        self.box_list.currentItemChanged.connect(
            self.load_selected
        )
        content.addWidget(self.box_list, 1)

        form = QFormLayout()

        self.name = QLineEdit()
        self.host = QLineEdit()

        self.protocol = QComboBox()
        self.protocol.addItems(["HTTP", "HTTPS"])

        self.port = QLineEdit()
        self.port.setValidator(QIntValidator(1, 65535, self.port))

        form.addRow("Nome box", self.name)
        form.addRow("Host / IP", self.host)
        form.addRow("Protocollo", self.protocol)
        form.addRow("Porta WebIF", self.port)

        content.addLayout(form, 2)
        root.addLayout(content, 1)

        buttons = QHBoxLayout()

        for label, callback in [
            ("Nuovo", self.new_box),
            ("Salva", self.save_box),
            ("Elimina", self.delete_box),
            ("Importa profili", self.import_profiles),
            ("Chiudi", self.accept),
        ]:
            button = QPushButton(label)
            from icons import set_lucide_icon

            box_icons = {
                "Nuovo": "plus",
                "Salva": "save",
                "Elimina": "trash-2",
                "Importa profili": "download",
                "Chiudi": "x",
            }

            set_lucide_icon(button, box_icons[label])
            button.clicked.connect(callback)
            buttons.addWidget(button)

        root.addLayout(buttons)

        apply_webif_theme(self, colors or {})
        self.refresh()

    def refresh(self):
        self.box_list.blockSignals(True)
        self.box_list.clear()
        selected = None

        for box in sorted(
            self.boxes,
            key=lambda b: b["name"].casefold()
        ):
            item = QListWidgetItem(box["name"])
            from icons import lucide_icon
            item.setIcon(lucide_icon("server", "#00FFFF"))
            item.setData(
                Qt.ItemDataRole.UserRole, box["id"]
            )
            self.box_list.addItem(item)

            if box["id"] == self.current_id:
                selected = item

        self.box_list.blockSignals(False)

        if selected:
            self.box_list.setCurrentItem(selected)
        elif self.box_list.count():
            self.box_list.setCurrentRow(0)
        else:
            self.new_box()

    def load_selected(self, item, previous=None):
        if item is None:
            return

        box_id = item.data(Qt.ItemDataRole.UserRole)

        for box in self.boxes:
            if box["id"] == box_id:
                self.current_id = box_id
                self.name.setText(box["name"])
                self.host.setText(box["host"])
                self.protocol.setCurrentText(box["protocol"])
                self.port.setText(str(box.get("port") or ""))
                break

    def new_box(self):
        self.current_id = None
        self.box_list.setCurrentRow(-1)
        self.name.clear()
        self.host.clear()
        self.protocol.setCurrentText("HTTP")
        self.port.clear()
        self.name.setFocus()

    def save_box(self):
        name = self.name.text().strip()
        host = self.host.text().strip()

        try:
            ipaddress.ip_address(host)
            valid_host = True
        except ValueError:
            valid_host = bool(host) and all(
                c.isalnum() or c in ".-" for c in host
            )

        if not name or not valid_host:
            QMessageBox.warning(
                self, "WebIF",
                "Inserire nome e indirizzo validi."
            )
            return

        if not self.port.hasAcceptableInput():
            QMessageBox.warning(
                self, "WebIF",
                "Inserire una porta WebIF valida (1-65535)."
            )
            return

        box = {
            "id": self.current_id or uuid.uuid4().hex,
            "name": name,
            "host": host,
            "protocol": self.protocol.currentText(),
            "port": int(self.port.text()),
        }

        if not webif_url(box).isValid():
            QMessageBox.warning(
                self, "WebIF", "Indirizzo non valido."
            )
            return

        updated = [
            b for b in self.boxes
            if b["id"] != box["id"]
        ]
        updated.append(box)

        try:
            self.store.save(updated)
        except OSError as exc:
            QMessageBox.warning(self, "WebIF", str(exc))
            return

        self.boxes = updated
        self.current_id = box["id"]
        self.refresh()

    def delete_box(self):
        if not self.current_id:
            return

        answer = QMessageBox.question(
            self, "Elimina box",
            "Eliminare il box selezionato?",
            QMessageBox.StandardButton.Yes |
            QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No
        )

        if answer != QMessageBox.StandardButton.Yes:
            return

        updated = [
            b for b in self.boxes
            if b["id"] != self.current_id
        ]

        try:
            self.store.save(updated)
        except OSError as exc:
            QMessageBox.warning(self, "WebIF", str(exc))
            return

        self.boxes = updated
        self.current_id = None
        self.refresh()

    def import_profiles(self):
        try:
            from connection_profiles import ProfileStore
            profiles = ProfileStore().load()
        except Exception as exc:
            QMessageBox.warning(self, "WebIF", str(exc))
            return

        updated = list(self.boxes)
        existing = {b["host"] for b in updated}
        count = 0

        for profile in profiles:
            host = profile.get("host", "")

            if not host or host in existing:
                continue

            updated.append({
                "id": uuid.uuid4().hex,
                "name": profile["name"],
                "host": host,
                "protocol": "HTTP",
                "port": None,
            })

            existing.add(host)
            count += 1

        try:
            self.store.save(updated)
        except OSError as exc:
            QMessageBox.warning(self, "WebIF", str(exc))
            return

        self.boxes = updated
        self.refresh()

        QMessageBox.information(
            self, "WebIF",
            f"Profili importati: {count}\n"
            "Verificare le porte WebIF dei box."
        )


class WebIFManagerDialog(QDialog):

    def __init__(self, parent=None, colors=None):
        super().__init__(parent)

        self.colors = colors or {}
        self.store = WebIFStore()
        self.executor = ThreadPoolExecutor(max_workers=8)
        self.pending = {}
        self.status_labels = {}

        self.setWindowTitle("WebIF OSCam - I miei box")
        self.resize(1250, 750)
        self.setMinimumSize(750, 450)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)

        title = QLabel("WEBIF OSCAM - I MIEI BOX")
        title.setFont(QFont("Segoe UI", 23, QFont.Weight.Bold))
        root.addWidget(title)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        root.addWidget(self.scroll, 1)

        note = QLabel(
            "Lo stato indica solo se la porta risponde. "
            "Le credenziali WebIF vengono richieste dal browser."
        )
        note.setWordWrap(True)
        root.addWidget(note)

        buttons = QHBoxLayout()

        refresh = QPushButton("Aggiorna stato")
        from icons import set_lucide_icon
        set_lucide_icon(refresh, "refresh-cw")
        refresh.clicked.connect(self.check_all)

        manage = QPushButton("Gestisci box...")
        from icons import set_lucide_icon
        set_lucide_icon(manage, "settings")
        manage.clicked.connect(self.manage_boxes)

        close = QPushButton("Chiudi")
        from icons import set_lucide_icon
        set_lucide_icon(close, "x")
        close.clicked.connect(self.close)

        buttons.addWidget(refresh)
        buttons.addWidget(manage)
        buttons.addStretch(1)
        buttons.addWidget(close)

        root.addLayout(buttons)

        apply_webif_theme(self, self.colors)

        self.poll_timer = QTimer(self)
        self.poll_timer.timeout.connect(self.poll_results)
        self.poll_timer.start(250)

        self.refresh_timer = QTimer(self)
        self.refresh_timer.timeout.connect(self.check_all)
        self.refresh_timer.start(30000)

        # finished covers Esc too, which does not send closeEvent.
        self.finished.connect(self.stop_checks)

        self.rebuild()

    def open_box(self, url):
        if not open_in_browser(url):
            QMessageBox.warning(
                self, "WebIF",
                "Impossibile aprire il browser. Indirizzo:\n"
                f"{url.toString()}"
            )

    def rebuild(self):
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setSpacing(10)

        self.boxes = sorted(
            self.store.load(),
            key=lambda b: b["name"].casefold()
        )
        self.status_labels.clear()

        for box in self.boxes:
            row = QHBoxLayout()

            url = webif_url(box)

            button = QPushButton(
                box["name"] + "\n" + (url.toString() if not url.isEmpty() else "Porta da configurare")
            )
            from icons import set_lucide_icon
            set_lucide_icon(button, "monitor")
            button.setEnabled(not url.isEmpty())
            button.setMinimumHeight(65)
            button.setFont(
                QFont("Segoe UI", 12, QFont.Weight.Bold)
            )
            button.clicked.connect(
                lambda checked=False, u=url:
                    self.open_box(u)
            )

            status = QLabel("● In attesa")
            status.setMinimumWidth(170)
            status.setStyleSheet("color: #AAAAAA;")

            self.status_labels[box["id"]] = status

            row.addWidget(button, 1)
            row.addWidget(status)
            layout.addLayout(row)

        if not self.boxes:
            layout.addWidget(
                QLabel("Nessun box salvato.")
            )

        layout.addStretch(1)
        self.scroll.setWidget(container)

        self.check_all()

    def manage_boxes(self):
        dialog = ManageBoxesDialog(self, self.colors)
        dialog.exec()
        self.rebuild()

    def check_all(self):
        for box in self.boxes:
            box_id = box["id"]
            port = box.get("port")

            if type(port) is not int or not 1 <= port <= 65535:
                label = self.status_labels.get(box_id)
                if label:
                    label.setText("Porta da configurare")
                    label.setStyleSheet("color: #FFAA00;")
                continue

            endpoint = (box["host"], port)

            if box_id in self.pending:
                continue

            label = self.status_labels.get(box_id)

            if label:
                label.setText("● Controllo...")
                label.setStyleSheet("color: #AAAAAA;")

            future = self.executor.submit(
                check_port, *endpoint
            )
            self.pending[box_id] = (future, endpoint)

    def poll_results(self):
        current = {
            b["id"]: (b["host"], b["port"])
            for b in self.boxes
        }

        for box_id, entry in list(self.pending.items()):
            future, endpoint = entry

            if not future.done():
                continue

            del self.pending[box_id]

            if current.get(box_id) != endpoint:
                continue

            label = self.status_labels.get(box_id)

            if label is None:
                continue

            try:
                online = future.result()
            except Exception:
                online = False

            if online:
                label.setText("● Raggiungibile")
                label.setStyleSheet(
                    "color: #39FF14; font-weight: bold;"
                )
            else:
                label.setText("● Non risponde")
                label.setStyleSheet(
                    "color: #FF5050; font-weight: bold;"
                )

    def stop_checks(self, _result=0):
        self.refresh_timer.stop()
        self.poll_timer.stop()
        self.executor.shutdown(
            wait=False, cancel_futures=True
        )
