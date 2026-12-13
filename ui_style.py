"""OSCam Patch Manager: stile grafico "pannello ricevitore".

Solo aspetto: nessuna funzione cambia. I colori dei tasti derivano sempre dal
tema colore selezionato (bg / fg / hover / active, piu' "accent" opzionale).
"""
import colorsys
import re
from pathlib import Path

from PyQt6.QtGui import QColor, QTextCursor
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QLabel,
    QTextEdit,
    QWidget,
)

CHASSIS = "#12151a"
PANEL = "#1a1f26"
EDGE = "#323b47"
TEXT = "#e7ebf0"
MUTED = "#8a96a6"
GOLD = "#d4a94e"
GOLD_HI = "#f0cd7a"
DISPLAY = "#090b0e"
VFD = "#ffb52e"
VFD_DIM = "#d4a94e"
MARKER = "/* pannello-ricevitore */"

# Regola gia' presente in gui.py (aggiunta in coda allo stile della finestra):
# fissa il carattere base dei tasti a 12 pt, da cui parte l'adattamento del
# testo in _fit_all_button_texts. Va mantenuta identica.
NEON_STYLE = """
        QPushButton {
            background-color: #3d3d3d !important;
            color: #EAFF00 !important;
            border: 1px solid #555 !important;
            border-radius: 8px !important;
            padding: 5px !important;
            font-weight: bold !important;
            font-size: 12pt !important;
        }
        QPushButton:hover {
            background-color: #4d4d4d !important;
            border: 1px solid #EAFF00 !important;
            color: white !important;
        }
"""


def _c(color, fallback="#2f2f2f"):
    q = QColor(str(color))
    return q if q.isValid() else QColor(fallback)


def lighter(color, factor):
    return _c(color).lighter(int(factor)).name()


def darker(color, factor):
    return _c(color).darker(int(factor)).name()


def blend(a, b, ratio):
    """Miscela a verso b (ratio 0..1)."""
    ca, cb = _c(a), _c(b)
    mix = lambda x, y: round(x + (y - x) * ratio)
    return QColor(mix(ca.red(), cb.red()), mix(ca.green(), cb.green()), mix(ca.blue(), cb.blue())).name()


def _luma(color):
    q = _c(color)
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    return 0.2126 * ch(q.red()) + 0.7152 * ch(q.green()) + 0.0722 * ch(q.blue())


def contrast(a, b):
    la, lb = _luma(a), _luma(b)
    return (max(la, lb) + 0.05) / (min(la, lb) + 0.05)


def accent_for(colors):
    """Colore d'accento del tema: 'accent' se presente, altrimenti il primo
    tra fg, hover e bg che si legge bene sul fondo scuro dei pannelli."""
    colors = colors or {}
    explicit = colors.get("accent")
    if explicit and _c(explicit).isValid():
        return _c(explicit).name()
    for key in ("fg", "hover", "bg"):
        cand = colors.get(key)
        if cand and contrast(cand, PANEL) >= 3.0:
            return _c(cand).name()
    return GOLD


def icon_color_for(colors):
    """Colore delle icone sui tasti: accento esplicito del tema, altrimenti il
    colore del testo (che il tema sceglie leggibile sullo sfondo dei tasti)."""
    colors = colors or {}
    explicit = colors.get("accent")
    if explicit and _c(explicit).isValid():
        return _c(explicit).name()
    return _c(colors.get("fg", colors.get("text", TEXT))).name()


def selection_for(colors):
    """Colore di selezione (righe, testo selezionato): il colore piu' vivace
    del tema tra accento, bg e hover, attenuato sul fondo scuro dei pannelli."""
    colors = colors or {}
    best, best_sat = accent_for(colors), -1.0
    for key in ("accent", "bg", "hover", "fg"):
        cand = colors.get(key)
        if not cand or not _c(cand).isValid():
            continue
        q = _c(cand)
        if q.valueF() < 0.35:
            continue
        if q.saturationF() > best_sat + 0.05:
            best, best_sat = q.name(), q.saturationF()
    return blend(PANEL, best, 0.45)


def key_qss(colors, telemetry=False):
    """Stile 'tasto con rilievo' per i QPushButton, derivato dal tema."""
    colors = colors or {}
    fg = colors.get("fg", colors.get("text", TEXT))
    bg = colors.get("bg", "#2F2F2F")
    hover = colors.get("hover", "#444444")
    active = colors.get("active", "#222222")
    accent = accent_for(colors)
    top = lighter(bg, 114)
    bot = darker(bg, 112)
    edge = blend(bg, accent, 0.30)
    hi = blend(bg, "#ffffff", 0.22)
    lo = darker(bg, 260)
    pad = "3px 8px" if telemetry else "5px"
    pad_pressed = "4px 8px 2px 8px" if telemetry else "6px 5px 4px 5px"
    checked = ""
    if telemetry:
        checked = f"""
        QPushButton:checked {{ color: #FF0000; border-color: #FF0000 #FF0000 #7a1010 #FF0000; }}
        QPushButton:checked:hover {{ color: #FF0000; border-color: #FF0000; }}"""
    # Gli spessori dei bordi restano uguali in tutti gli stati (1/2/3/2 px = 4 px
    # in verticale e in orizzontale come prima): cosi' sizeHint e adattamento del
    # testo dei tasti non cambiano.
    return f"""
        QPushButton {{ color: {fg}; font-weight: bold; padding: {pad};
            border-style: solid; border-width: 1px 2px 3px 2px;
            border-color: {hi} {edge} {lo} {edge};
            border-radius: 7px;
            background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 {top}, stop:1 {bot}); }}
        QPushButton:hover {{ color: {fg}; background-color: {hover}; border-color: {accent}; }}
        QPushButton:pressed {{ color: {fg}; background-color: {active}; padding: {pad_pressed};
            border-color: {lo} {edge} {hi} {edge}; }}
        QPushButton:disabled {{ color: #777777; background-color: {active}; border-color: {edge}; }}{checked}
        QToolTip {{ color: {TEXT}; background-color: {PANEL}; border: 1px solid {accent}; padding: 5px; }}
    """


def window_qss(accent, selection=None):
    selection = selection or blend(PANEL, accent, 0.45)
    return f"""{MARKER}
        QWidget {{ background-color: {CHASSIS}; color: {TEXT}; }}
        QGroupBox {{
            background-color: {PANEL};
            border: 1px solid {EDGE};
            border-left: 4px solid {accent};
            border-radius: 6px;
            margin-top: 13px;
            padding: 10px 8px 8px 8px;
            font-weight: 800;
            color: {accent};
        }}
        QGroupBox::title {{
            subcontrol-origin: margin;
            left: 14px;
            padding: 0 8px;
            color: {accent};
            letter-spacing: 1px;
        }}
        QToolTip {{
            background: {PANEL}; color: {TEXT};
            border: 1px solid {accent}; padding: 7px; border-radius: 4px;
        }}
        QAbstractItemView, QLineEdit, QTextEdit, QPlainTextEdit {{
            selection-background-color: {selection};
            selection-color: #ffffff;
        }}
    """ + NEON_STYLE


# ---------------------------------------------------------------------------
# Filtro colori: nel tema Classics ogni blu/ciano scritto a mano nei file
# (finestre, lettore musicale, meteo, FTP, SSH ...) diventa oro. Il verde, il
# rosso e l'arancio (stati OK / errore / avviso) non vengono toccati, ne' le
# barre di avanzamento. Con un altro tema i colori originali tornano al loro
# posto: la stringa originale resta salvata nella proprieta' "_rcl_orig".
# ---------------------------------------------------------------------------
_STATE = {"win": None, "hue": None, "sat": 0.6, "installed": False}
_HEX6 = re.compile(r"#([0-9a-fA-F]{6})(?![0-9a-fA-F])")
_RGBA = re.compile(r"rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(,\s*[0-9.]+%?\s*)?\)")
_NAMED = {
    "cyan": (0, 255, 255), "aqua": (0, 255, 255), "blue": (0, 0, 255),
    "dodgerblue": (30, 144, 255), "deepskyblue": (0, 191, 255),
    "skyblue": (135, 206, 235), "lightskyblue": (135, 206, 250),
    "lightblue": (173, 216, 230), "royalblue": (65, 105, 225),
    "steelblue": (70, 130, 180), "navy": (0, 0, 128),
    "darkblue": (0, 0, 139), "midnightblue": (25, 25, 112),
    "cornflowerblue": (100, 149, 237), "mediumblue": (0, 0, 205),
}
_NAME_RE = re.compile(r"(?<![\w#.-])(" + "|".join(_NAMED) + r")(?![\w-])", re.IGNORECASE)


def _shift(r, g, b):
    """(r,g,b) 0-255 blu/ciano -> stesso chiaro/scuro ma con la tinta del tema."""
    h, sat, val = colorsys.rgb_to_hsv(r / 255.0, g / 255.0, b / 255.0)
    if sat < 0.40 or not (160.0 <= h * 360.0 <= 262.0):
        return None
    # Blu molto scuri (sfondi di terminali, riquadri): grigio quasi neutro
    # invece di un marrone sporco; blu chiari e ciano: tinta del tema.
    new_sat = 0.06 if val < 0.45 else min(sat, _STATE["sat"])
    nr, ng, nb = colorsys.hsv_to_rgb(_STATE["hue"], new_sat, val)
    return round(nr * 255), round(ng * 255), round(nb * 255)


def _active():
    win = _STATE["win"]
    if win is None or _STATE["hue"] is None:
        return False
    try:
        return MARKER in win.styleSheet()
    except RuntimeError:  # finestra gia' distrutta
        return False


def recolor(text):
    """Sostituisce i blu/ciano di una stringa di stile o di HTML."""
    if not text or not isinstance(text, str):
        return text
    if "#" not in text and "rgb" not in text and not _NAME_RE.search(text):
        return text

    def hex_sub(match):
        v = match.group(1)
        out = _shift(int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
        return match.group(0) if out is None else "#%02x%02x%02x" % out

    def rgb_sub(match):
        out = _shift(int(match.group(1)), int(match.group(2)), int(match.group(3)))
        if out is None:
            return match.group(0)
        alpha = match.group(4) or ""
        name = "rgba" if alpha else "rgb"
        return "%s(%d,%d,%d%s)" % (name, out[0], out[1], out[2], alpha.strip())

    def name_sub(match):
        out = _shift(*_NAMED[match.group(1).lower()])
        return match.group(0) if out is None else "#%02x%02x%02x" % out

    text = _HEX6.sub(hex_sub, text)
    text = _RGBA.sub(rgb_sub, text)
    return _NAME_RE.sub(name_sub, text)


def _install_hooks():
    if _STATE["installed"]:
        return
    _STATE["installed"] = True
    orig_sheet = QWidget.setStyleSheet

    def set_style_sheet(self, sheet):
        if (
            self is _STATE["win"]
            and _STATE["hue"] is not None
            and isinstance(sheet, str)
            and MARKER not in sheet
        ):
            # TEMA ha sostituito lo stile della finestra (Matrix, chiaro,
            # scuro): i colori originali tornano com'erano.
            orig_sheet(self, sheet)
            _STATE["hue"] = None
            _sync_recolor(False)
            return
        if (
            self is not _STATE["win"]
            and _active()
            and isinstance(sheet, str)
            and "QProgressBar" not in sheet
        ):
            new = recolor(sheet)
            if new != sheet:
                try:
                    self.setProperty("_rcl_orig", sheet)
                except Exception:
                    pass
                sheet = new
        orig_sheet(self, sheet)

    QWidget.setStyleSheet = set_style_sheet

    def wrap_text(cls, name):
        orig = getattr(cls, name)

        def method(self, text, *args, **kwargs):
            if _active() and isinstance(text, str) and "color" in text.lower():
                text = recolor(text)
            return orig(self, text, *args, **kwargs)

        setattr(cls, name, method)

    for method_name in ("append", "insertHtml", "setHtml"):
        wrap_text(QTextEdit, method_name)
    wrap_text(QLabel, "setText")
    # La console scrive con QTextCursor.insertHtml (append_info).
    wrap_text(QTextCursor, "insertHtml")


def _set_recolor_hue(win, colors):
    """Il filtro e' attivo solo se il tema ha un accento esplicito (Classics)."""
    accent = (colors or {}).get("accent")
    q = QColor(accent) if accent else None
    _STATE["win"] = win
    if q is not None and q.isValid():
        _STATE["hue"] = max(q.hsvHueF(), 0.0)
        _STATE["sat"] = max(min(q.hsvSaturationF(), 0.7), 0.35)
        _install_hooks()
        return True
    _STATE["hue"] = None
    return False


def _sync_recolor(enabled):
    """Da chiamare dopo aver applicato lo stile alla finestra."""
    if enabled:
        # Ritocca anche cio' che e' stato creato prima dell'attivazione.
        for widget in QApplication.allWidgets():
            if widget.property("_rcl_orig") is None:
                sheet = widget.styleSheet()
                if sheet and "QProgressBar" not in sheet and recolor(sheet) != sheet:
                    widget.setStyleSheet(sheet)
    else:
        for widget in QApplication.allWidgets():
            original = widget.property("_rcl_orig")
            if original is not None:
                widget.setProperty("_rcl_orig", None)
                widget.setStyleSheet(original)


def is_receiver_style(win):
    return MARKER in win.styleSheet()


# Verdi scuri scritti a mano nel Centro controllo (riquadri e strisce
# "APRI MODULO"): con l'aspetto a pannello diventano grigi come il resto.
_GREEN_SURFACES = {
    "#17231f": lambda: PANEL,
    "#30443a": lambda: EDGE,
    "#1b2b24": lambda: blend(PANEL, EDGE, 0.35),
    "#526b5b": lambda: blend(EDGE, MUTED, 0.35),
}


def neutral_surfaces(sheet, parent=None):
    """Sostituisce i verdi scuri fissi con i grigi del pannello ricevitore.

    Vale solo quando la finestra principale usa l'aspetto a pannello:
    con Matrix o con i temi chiaro/scuro resta tutto com'era.
    """
    win = parent if parent is not None else _STATE.get("win")
    try:
        if win is None or not is_receiver_style(win.window()):
            return sheet
    except Exception:
        return sheet
    return re.sub(
        r"#[0-9a-fA-F]{6}\b",
        lambda m: _GREEN_SURFACES[m.group(0).lower()]()
        if m.group(0).lower() in _GREEN_SURFACES
        else m.group(0),
        sheet,
    )


def apply_surfaces(win, colors=None, force=False):
    """Pannelli, intestazione, display e console. Non tocca i tasti.

    Dopo un cambio tema Chiaro/Scuro/Matrix (che sostituisce lo stile della
    finestra) il look standard non viene riapplicato da solo: serve force=True.
    """
    if not force and not is_receiver_style(win):
        return
    if colors is None:
        try:
            import themes
            colors = themes.current_diff_colors
        except Exception:
            colors = {}
    accent = accent_for(colors)

    selection = selection_for(colors)
    recolor_on = _set_recolor_hue(win, colors)
    sheet = window_qss(accent, selection)
    win.setStyleSheet(recolor(sheet) if recolor_on else sheet)
    _sync_recolor(recolor_on)

    header = getattr(win, "header_widget", None)
    if header is not None:
        header.setStyleSheet(
            f"""
            QFrame {{
                background-color: qlineargradient(x1:0, y1:0, x2:0, y2:1,
                    stop:0 {lighter(PANEL, 125)}, stop:1 {PANEL});
                border: 1px solid {EDGE};
                border-bottom: 3px solid {accent};
                border-radius: 8px;
            }}
            QLabel {{
                background-color: transparent;
                border: none;
                font-weight: bold;
            }}
            """
        )
        for panel in header.findChildren(QWidget):
            if panel.objectName() == "blackHeaderPanel":
                panel.setStyleSheet("QWidget#blackHeaderPanel { background-color: transparent; border: none; }")

    clock = getattr(win, "digital_clock", None)
    if clock is not None:
        clock.setStyleSheet(
            f"color: {VFD}; background-color: {DISPLAY}; border: 1px solid #000000; "
            f"border-radius: 5px; padding: 2px 8px;"
        )
        shadow = QGraphicsDropShadowEffect(clock)
        shadow.setBlurRadius(10)
        shadow.setOffset(0, 0)
        shadow.setColor(QColor(VFD))
        clock.setGraphicsEffect(shadow)
    date = getattr(win, "date_label", None)
    if date is not None:
        date.setStyleSheet(
            f"color: {VFD_DIM}; background-color: {DISPLAY}; border: 1px solid #000000; "
            f"border-radius: 5px; padding: 1px 8px;"
        )

    for name, css in (
        ("version_label", f"color: {lighter(accent, 125)}; background: transparent; margin-bottom: 5px;"),
        ("by_label", f"color: {TEXT}; background: transparent;"),
        ("patched_by_label", f"color: {MUTED}; background: transparent;"),
    ):
        label = getattr(win, name, None)
        if label is not None:
            label.setStyleSheet(css)

    console = getattr(win, "info_text", None)
    if console is not None:
        console.setStyleSheet(
            f"""
            QTextEdit#liveConsole {{
                background-color: #090b0e; color: #b9f7ff;
                border: 1px solid {EDGE}; border-radius: 6px;
                padding: 10px; selection-background-color: {selection};
            }}
            """
        )


def connection_palette(dialog, colors):
    colors = dict(colors or {})
    root = dialog
    while root.parentWidget() is not None:
        root = root.parentWidget()

    sheet = root.styleSheet().lower().replace(" ", "")
    light = MARKER.replace(" ", "") not in sheet and "background-color:#f5f5f5" in sheet
    matrix = MARKER.replace(" ", "") not in sheet and "color:#00ff00;" in sheet

    if matrix:
        colors = {
            "bg": "#101810",
            "fg": "#00ff00",
            "hover": "#153515",
            "active": "#081708",
            "accent": "#00ff00",
        }

    window = "#f5f5f5" if light else ("#000000" if matrix else CHASSIS)
    panel = "#ffffff" if light else ("#071007" if matrix else DISPLAY)
    text = "#222222" if light else ("#00ff00" if matrix else TEXT)
    edge = "#c2c2c2" if light else ("#236623" if matrix else EDGE)
    accent = accent_for(colors)

    if light:
        while contrast(accent, panel) < 3.0:
            accent = darker(accent, 125)

    selection = blend(panel, accent, 0.30) if light else selection_for(colors)
    selected_text = max(
        ("#ffffff", "#151515"),
        key=lambda c: contrast(c, selection)
    )

    return dict(
        colors=colors, window=window, panel=panel,
        text=text, edge=edge, accent=accent,
        selection=selection, selected_text=selected_text,
        alternate=blend(panel, accent, 0.055),
        field=blend(panel, edge, 0.16)
    )


# Percorso assoluto della spunta delle caselle.
CHECK_ICON = (Path(__file__).resolve().parent / "assets" / "checkbox-check.svg").as_posix()


def connection_dialog_qss(p):
    window, panel, text, edge = (
        p[k] for k in ("window", "panel", "text", "edge")
    )
    accent, selection, selected_text = (
        p[k] for k in ("accent", "selection", "selected_text")
    )
    field, alternate = p["field"], p["alternate"]

    return f"""
        QDialog, QWidget {{
            background-color: {window};
            color: {text};
        }}
        QLabel, QCheckBox {{
            background: transparent;
            color: {text};
        }}
        QLineEdit, QComboBox, QSpinBox {{
            background-color: {field};
            color: {text};
            border: 1px solid {edge};
            border-radius: 6px;
            padding: 6px;
            selection-background-color: {selection};
            selection-color: {selected_text};
        }}
        QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{
            border-color: {accent};
        }}
        QAbstractItemView, QTextEdit {{
            background-color: {panel};
            alternate-background-color: {alternate};
            color: {text};
            border: 1px solid {edge};
            border-radius: 6px;
            selection-background-color: {selection};
            selection-color: {selected_text};
        }}
        QTreeWidget::item {{ padding: 4px; }}
        QListWidget::item {{ padding: 8px; }}
        QAbstractItemView::item:selected {{
            background-color: {selection};
            color: {selected_text};
        }}
        QHeaderView::section {{
            background-color: {field};
            color: {text};
            padding: 6px;
            font-weight: bold;
            border: 1px solid {edge};
        }}
        QCheckBox {{ spacing: 8px; }}
        QCheckBox::indicator {{
            width: 20px;
            height: 20px;
            border: 1px solid {edge};
            border-radius: 3px;
            background-color: {panel};
        }}
        QCheckBox::indicator:checked {{
            background-color: {accent};
            border: 1px solid {accent};
            image: url("{CHECK_ICON}");
        }}
        QCheckBox::indicator:hover {{
            border-color: {accent};
        }}
        QTextEdit {{ padding: 6px; }}
    """ + key_qss(p["colors"])
