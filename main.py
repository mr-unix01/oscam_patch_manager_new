#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Public launcher for OSCam Patch Manager. Run: python main.py"""
import os
import platform
import faulthandler
import signal
import sys

# Scala grafica predefinita
os.environ.setdefault("QT_SCALE_FACTOR", "0.75")

if hasattr(signal, "SIGUSR1"):
    faulthandler.register(signal.SIGUSR1, file=sys.stderr, all_threads=True)

if platform.system() == "Windows":
    os.environ.setdefault("QT_QUICK_BACKEND", "software")
    os.environ.setdefault("QT_OPENGL", "software")
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")

# PyQt-Fehler aus Signal- und Event-Callbacks sichtbar machen
import traceback

def _qt_exception_hook(exc_type, exc_value, exc_tb):
    print(
        "\\n========== UNBEHANDELTE PYTHON-AUSNAHME IN QT ==========\\n",
        file=sys.__stderr__,
        flush=True,
    )
    traceback.print_exception(
        exc_type, exc_value, exc_tb, file=sys.__stderr__
    )
    print(
        "\\n========== ENDE DES FEHLERBERICHTS ==========\\n",
        file=sys.__stderr__,
        flush=True,
    )

sys.excepthook = _qt_exception_hook

# Il ripristino deve precedere l'importazione di startup, GUI e paths.
if __name__ == "__main__":
    try:
        from pathlib import Path
        from update_recovery import recover_at_startup

        recovered = recover_at_startup(Path(__file__).resolve().parent)
        if recovered:
            print(f"[UPDATE] Aggiornamento interrotto ripristinato: {recovered} file.", flush=True)
    except Exception as exc:
        print(
            f"[UPDATE] Avvio bloccato: impossibile recuperare l'aggiornamento.\n{exc}",
            file=sys.stderr, flush=True,
        )
        raise SystemExit(1)

from startup import main

if __name__ == "__main__":
    main()
