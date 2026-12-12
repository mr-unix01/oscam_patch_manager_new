"""Gestione centralizzata delle icone SVG Lucide."""

from pathlib import Path
from functools import lru_cache

from PyQt6.QtCore import QByteArray, Qt
from PyQt6.QtGui import QIcon, QPixmap, QPainter, QColor, QPalette
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QAbstractButton, QLabel

ICON_DIR = Path(__file__).resolve().parent / "assets" / "lucide"


@lru_cache(maxsize=256)
def lucide_icon(name, color="#ffffff"):
    """Crea un'icona Lucide nelle principali risoluzioni."""
    path = ICON_DIR / f"{name}.svg"
    svg = path.read_text(encoding="utf-8")
    svg = svg.replace("currentColor", QColor(color).name())

    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))

    if not renderer.isValid():
        raise ValueError(f"SVG non valido: {name}")

    icon = QIcon()

    for size in (16, 20, 22, 24, 28, 32, 48, 64, 96):
        pixmap = QPixmap(size, size)
        pixmap.fill(Qt.GlobalColor.transparent)

        painter = QPainter(pixmap)
        renderer.render(painter)
        painter.end()

        icon.addPixmap(pixmap)

    return icon


def _default_icon_color():
    """Colore predefinito delle icone: quello del tema attivo.

    Se il tema non e' disponibile resta il ciano di prima."""
    try:
        import themes
        import ui_style
        return ui_style.accent_for(themes.current_diff_colors)
    except Exception:
        return "#00FFFF"


def set_lucide_icon(button, name, color=None):
    """Assegna un'icona senza modificare il layout."""
    button.ensurePolished()
    button.setProperty("lucide_name", name)
    button.setProperty("lucide_color", color or "")

    if button.property("lucide_keep_palette"):
        foreground = color or button.palette().color(
            QPalette.ColorRole.ButtonText
        ).name()
    else:
        foreground = color or _default_icon_color()

    button.setIcon(lucide_icon(name, foreground))


def refresh_lucide_icons(root):
    """Aggiorna le icone dopo un cambio di tema."""
    for button in root.findChildren(QAbstractButton):
        name = button.property("lucide_name")

        if name:
            color = button.property("lucide_color") or None
            set_lucide_icon(button, name, color)

    for label in root.findChildren(QLabel):
        name = getattr(label, "_lucide_label_name", None)
        if name:
            set_lucide_label(label, name, label._lucide_color_source)



def set_lucide_label(label, name, color_source):
    """Icona Lucide per le etichette QLabel."""
    label._lucide_label_name = name
    label._lucide_color_source = color_source
    color_source.ensurePolished()
    color = _default_icon_color()
    label.setPixmap(lucide_icon(name, color).pixmap(20, 20))
