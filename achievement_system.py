"""OSCam Patch Manager - Achievement System."""

import json
import os
import threading
from datetime import datetime

from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QLabel, QProgressBar,
    QScrollArea, QWidget, QPushButton, QHBoxLayout
)
from PyQt6.QtCore import Qt, QSettings


_DATA_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "achievements.json")
_LOCK = threading.Lock()

ACHIEVEMENTS = [
    {
        "id": "first_patch",
        "title_de": "Erster Patch",
        "title_en": "First Patch",
        "title_it": "Prima patch",
        "description_de": "Erstelle deinen ersten Patch.",
        "description_en": "Create your first patch.",
        "description_it": "Crea la tua prima patch.",
        "event": "patch_created",
        "target": 1,
        "icon": "🏆",
    },
    {
        "id": "patches_10",
        "title_de": "Patch-Sammler",
        "title_en": "Patch Collector",
        "title_it": "Collezionista di patch",
        "description_de": "Erstelle 10 Patches.",
        "description_en": "Create 10 patches.",
        "description_it": "Crea 10 patch.",
        "event": "patch_created",
        "target": 10,
        "icon": "🧩",
    },
    {
        "id": "patches_50",
        "title_de": "Patch-Profi",
        "title_en": "Patch Expert",
        "title_it": "Esperto di patch",
        "description_de": "Erstelle 50 Patches.",
        "description_en": "Create 50 patches.",
        "description_it": "Crea 50 patch.",
        "event": "patch_created",
        "target": 50,
        "icon": "💎",
    },
    {
        "id": "first_build",
        "title_de": "Build erfolgreich",
        "title_en": "Successful Build",
        "title_it": "Prima compilazione riuscita",
        "description_de": "Schließe deinen ersten Build erfolgreich ab.",
        "description_en": "Complete your first successful build.",
        "description_it": "Completa la tua prima compilazione.",
        "event": "build_success",
        "target": 1,
        "icon": "🔨",
    },
    {
        "id": "builds_10",
        "title_de": "Build-Meister",
        "title_en": "Build Master",
        "title_it": "Maestro di compilazione",
        "description_de": "Schließe 10 Builds erfolgreich ab.",
        "description_en": "Complete 10 successful builds.",
        "description_it": "Completa 10 compilazioni con successo.",
        "event": "build_success",
        "target": 10,
        "icon": "hammer",
    },
]


def _load_data():
    try:
        with open(_DATA_FILE, "r", encoding="utf-8") as handle:
            data = json.load(handle)
        if not isinstance(data, dict):
            raise ValueError("Invalid achievement data")
    except (OSError, ValueError, json.JSONDecodeError):
        data = {}

    data.setdefault("counts", {})
    data.setdefault("unlocked", {})
    data.setdefault("history", [])
    return data


def _save_data(data):
    temp_file = _DATA_FILE + ".tmp"
    with open(temp_file, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
    os.replace(temp_file, _DATA_FILE)


def record_event(event, details=None):
    """Record an achievement event. Safe to call from a worker thread."""
    unlocked_now = []

    with _LOCK:
        data = _load_data()
        counts = data.setdefault("counts", {})
        counts[event] = int(counts.get(event, 0)) + 1

        data.setdefault("history", []).append({
            "event": event,
            "details": str(details or ""),
            "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        })
        data["history"] = data["history"][-200:]

        unlocked = data.setdefault("unlocked", {})
        for item in ACHIEVEMENTS:
            if item["event"] != event:
                continue
            if counts[event] >= item["target"] and item["id"] not in unlocked:
                unlocked[item["id"]] = datetime.now().astimezone().isoformat(timespec="seconds")
                unlocked_now.append(item["id"])

        _save_data(data)

    return unlocked_now


def get_progress():
    with _LOCK:
        data = _load_data()

    result = []
    counts = data.get("counts", {})
    unlocked = data.get("unlocked", {})

    for item in ACHIEVEMENTS:
        current = int(counts.get(item["event"], 0))
        result.append({
            **item,
            "current": current,
            "unlocked": item["id"] in unlocked,
            "unlocked_at": unlocked.get(item["id"]),
        })

    return result


class AchievementDialog(QDialog):
    def __init__(self, parent=None, language="de"):
        super().__init__(parent)
        self.language = str(language).lower()[:2]
        is_de = self.language == "de"
        is_it = self.language == "it"

        self.setWindowTitle("Traguardi OSCam" if is_it else "OSCam Achievement-System")
        self.resize(800, 750)
        self.setMinimumSize(680, 650)

        # Gespeicherte Größe und Position des Erfolgsfensters wiederherstellen.
        self._geometry_settings = QSettings(
            "speedy005", "OSCamPatchManager"
        )
        saved_geometry = self._geometry_settings.value(
            "achievement/geometry_v2"
        )
        if saved_geometry:
            self.restoreGeometry(saved_geometry)

        layout = QVBoxLayout(self)

        title = QLabel("🏆 Traguardi OSCam" if is_it else "🏆 OSCam Achievement-System")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 20px; font-weight: bold; padding: 12px;")
        layout.addWidget(title)

        self.summary = QLabel()
        self.summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.summary.setStyleSheet("font-size: 16px; font-weight: bold; border: none;")
        layout.addWidget(self.summary)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        content = QWidget()
        self.items_layout = QVBoxLayout(content)
        self.items_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        close_button = QPushButton("Chiudi" if is_it else "Schließen" if is_de else "Close")
        from icons import set_lucide_icon
        set_lucide_icon(close_button, "x")
        close_button.setFixedSize(200, 42)
        close_button.clicked.connect(self.accept)
        buttons.addWidget(close_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)

        self.refresh()
        from dialog_utils import resize_dialog
        resize_dialog(self, 0.50, 0.85, 900, 900)

    def _save_dialog_geometry(self):
        """Speichert Größe und Position des Erfolgsfensters."""
        try:
            self._geometry_settings.setValue(
                "achievement/geometry_v2", self.saveGeometry()
            )
            self._geometry_settings.sync()
        except Exception as exc:
            print(f"[ACHIEVEMENT] Geometrie konnte nicht gespeichert werden: {exc}",
                  flush=True)

    def done(self, result):
        # Wird auch beim Klick auf „Schließen“ (accept) aufgerufen.
        self._save_dialog_geometry()
        super().done(result)

    def closeEvent(self, event):
        self._save_dialog_geometry()
        super().closeEvent(event)

    def refresh(self):
        is_de = self.language == "de"
        is_it = self.language == "it"
        progress = get_progress()
        unlocked_count = sum(1 for item in progress if item["unlocked"])

        self.summary.setText(
            f"{unlocked_count} / {len(progress)} traguardi sbloccati" if is_it else
            f"{unlocked_count} / {len(progress)} Erfolge freigeschaltet"
            if is_de else
            f"{unlocked_count} / {len(progress)} achievements unlocked"
        )

        while self.items_layout.count():
            child = self.items_layout.takeAt(0)
            widget = child.widget()
            if widget is not None:
                widget.deleteLater()

        for item in progress:
            card = QWidget()
            card.setObjectName("achievementCard")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 8, 14, 8)
            card_layout.setSpacing(4)

            title_text = item["title_it"] if is_it else item["title_de"] if is_de else item["title_en"]
            description = item["description_it"] if is_it else item["description_de"] if is_de else item["description_en"]
            status = "SBLOCCATO" if is_it else "FREIGESCHALTET" if is_de else "UNLOCKED"
            locked = "Non ancora sbloccato" if is_it else "Noch gesperrt" if is_de else "Locked"

            symbol = "" if item["icon"] == "hammer" else item["icon"] + "  "
            heading = QLabel(f'{symbol}{title_text}  {"✓" if item["unlocked"] else "🔒"}')
            heading.setStyleSheet("font-weight: bold; font-size: 17px; border: none;")

            if item["icon"] == "hammer":
                from icons import lucide_icon
                from PyQt6.QtWidgets import QHBoxLayout

                title_row = QHBoxLayout()
                title_row.setContentsMargins(0, 0, 0, 0)
                title_row.setSpacing(6)

                icon_label = QLabel()
                icon_label.setFixedSize(20, 20)
                icon_label.setPixmap(lucide_icon("hammer", "#00FFFF").pixmap(20, 20))
                title_row.addWidget(icon_label)
                title_row.addWidget(heading, 1)
                card_layout.addLayout(title_row)
            else:
                card_layout.addWidget(heading)

            description_label = QLabel(description)
            description_label.setStyleSheet("font-size: 15px; border: none;")
            card_layout.addWidget(description_label)

            target = item["target"]
            current = min(item["current"], target)
            bar = QProgressBar()
            bar.setRange(0, target)
            bar.setValue(current)
            bar.setMinimumHeight(22)
            bar.setFormat(f"{current} / {target}")
            card_layout.addWidget(bar)

            state = QLabel(status if item["unlocked"] else locked)
            state.setStyleSheet(
                "color: #4ade80; font-weight: bold; border: none;"
                if item["unlocked"] else "color: #9ca3af; border: none;"
            )
            card_layout.addWidget(state)

            card.setStyleSheet(
                "QWidget#achievementCard { border: 1px solid palette(mid); border-radius: 8px; }"
            )
            self.items_layout.addWidget(card)

        self.items_layout.addStretch(1)
