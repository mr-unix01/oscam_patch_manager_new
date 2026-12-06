"""OSCam Patch Manager module fragment: Repository upload and remote integration."""

# Explicit module imports (kept broad for compatibility with legacy callbacks).
import ctypes
import glob
import importlib.util
import io
import json
import locale
import os
import platform
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from PyQt6.QtCore import QDateTime, QEasingCurve, QObject, QPoint, QPropertyAnimation, QRect, QSize, QThread, QTime, QTimer, QUrl, Qt, pyqtProperty, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPen, QPolygon, QTextCursor
from PyQt6.QtWidgets import QApplication, QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout, QFrame, QGraphicsColorizeEffect, QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLayout, QLineEdit, QMessageBox, QProgressBar, QPushButton, QSizePolicy, QSlider, QTextEdit, QVBoxLayout, QWidget, QWidgetItem
from datetime import datetime, timezone

from translations import TEXTS
from workers import safe_play
from patch_format import load_github_config
from paths import PATCH_EMU_GIT_DIR

# ===================== GITHUB UPLOAD OSCAM-EMU FOLDER =====================

def github_upload_oscam_emu_folder(
    gui_instance=None,
    info_widget=None,
    progress_callback=None
):
    """
    Sicherer Upload aus PATCH_EMU_GIT_DIR über einen temporären Klon.
    Das Quellrepository wird niemals verändert.
    """

    import io
    import os
    import shutil
    import subprocess
    import tarfile
    import re
    import tempfile

    from PyQt6.QtWidgets import QApplication, QTextEdit

    target_url = ""
    source_dir = os.path.abspath(os.path.expanduser(str(PATCH_EMU_GIT_DIR or "")))

    widget = info_widget or getattr(gui_instance, "info_text", None)
    pbar = getattr(gui_instance, "progress_bar", None)
    lang = str(getattr(gui_instance, "LANG", "de")).lower()[:2]
    is_de = lang == "de"

    temp_root = None
    askpass_dir = None
    env = None
    last_progress = 0

    def tr(key, de_text, en_text):
        try:
            value = TEXTS.get(lang, {}).get(key)
            if value:
                return value
        except Exception:
            pass
        return de_text if is_de else en_text

    def log(message, level="info"):
        try:
            if gui_instance and hasattr(gui_instance, "append_info"):
                gui_instance.append_info(widget, str(message), level)
            elif isinstance(widget, QTextEdit):
                color = {
                    "success": "#39FF14",
                    "warning": "orange",
                    "error": "red"
                }.get(level, "gray")
                widget.append(
                    f'<span style="color:{color}">{message}</span>'
                )
        except Exception:
            pass

        try:
            QApplication.processEvents()
        except Exception:
            pass

    def progress(value, message=None, error=False):
        nonlocal last_progress
        last_progress = value

        try:
            if pbar:
                color = "#FF0000" if error else "#00FFFF"
                pbar.setStyleSheet(
                    "QProgressBar {"
                    "border:2px solid #444;border-radius:8px;"
                    "background:#0A0A0A;color:white;"
                    "text-align:center;font-weight:bold;"
                    "min-height:35px;}"
                    f"QProgressBar::chunk {{background:{color};}}"
                )
                pbar.setValue(int(value))
                pbar.setFormat(message or f"{value}%")
                pbar.show()
        except Exception:
            pass

        if progress_callback:
            try:
                progress_callback(value)
            except Exception:
                pass

        try:
            QApplication.processEvents()
        except Exception:
            pass

    def run_git(args, cwd, check=True):
        result = subprocess.run(
            ["git"] + list(args),
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace"
        )
        if check and result.returncode != 0:
            message = (result.stderr or result.stdout or "Errore Git sconosciuto").strip()
            raise RuntimeError(message)
        return result

    def remote_sha(cwd, branch):
        result = run_git(
            ["ls-remote", target_url, f"refs/heads/{branch}"],
            cwd
        )
        for line in result.stdout.splitlines():
            fields = line.split()
            if len(fields) >= 2 and fields[1] == f"refs/heads/{branch}":
                return fields[0]
        return None

    def cleanup():
        nonlocal temp_root, askpass_dir, env

        if env is not None:
            for key in (
                "OSC_GITHUB_USERNAME",
                "OSC_GITHUB_TOKEN",
                "GIT_USERNAME",
                "GIT_ASKPASS"
            ):
                env.pop(key, None)

        if temp_root and os.path.isdir(temp_root):
            shutil.rmtree(temp_root, ignore_errors=True)

        if askpass_dir and os.path.isdir(askpass_dir):
            shutil.rmtree(askpass_dir, ignore_errors=True)

        temp_root = None
        askpass_dir = None
        env = None

    def play_sound(success):
        try:
            safe_play("complete.oga" if success else "dialog-error.oga")
        except Exception:
            pass

    try:
        if gui_instance and hasattr(gui_instance, "hide_final_label"):
            try:
                gui_instance.hide_final_label()
            except Exception:
                pass

        progress(5, "⏳ Preparazione del caricamento su GitHub...")

        cfg = load_github_config(include_token=True)
        if not isinstance(cfg, dict):
            raise RuntimeError("Configurazione GitHub non valida.")

        username = str(cfg.get("username") or "").strip()
        token = str(cfg.get("token") or "").strip()
        user_name = str(cfg.get("user_name") or "").strip()
        user_email = str(cfg.get("user_email") or "").strip()
        target_url = str(cfg.get("emu_upload_repo_url") or "").strip()
        branch = str(cfg.get("emu_upload_branch") or "master").strip()

        if not target_url:
            raise RuntimeError(
                "Configura il repository EMU di destinazione "
                "nelle impostazioni GitHub."
            )

        if not re.fullmatch(
            r"https://github\.com/[A-Za-z0-9-]+/[A-Za-z0-9_.-]+/?",
            target_url
        ):
            raise RuntimeError("URL del repository GitHub di destinazione non valido.")

        if not username or not token:
            raise RuntimeError("Nome utente o token GitHub mancante nella configurazione.")

        if not user_name or not user_email:
            raise RuntimeError("user.name o user.email di Git mancante nella configurazione.")

        if not source_dir or not os.path.isdir(source_dir):
            raise RuntimeError(f"Cartella sorgente inesistente: {source_dir}")

        if any(c.isspace() for c in branch):
            raise RuntimeError("Ramo Git non valido.")

        check_branch = subprocess.run(
            ["git", "check-ref-format", "--branch", branch],
            cwd=source_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if check_branch.returncode != 0:
            raise RuntimeError("Il ramo Git configurato non è valido.")

        # Sicherstellen, dass die Quelle tatsächlich ein Git-Repository ist.
        source_top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=source_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if source_top.returncode != 0:
            raise RuntimeError("La cartella sorgente OSCam-Emu non è un repository Git.")

        if os.path.realpath(source_top.stdout.strip()) != os.path.realpath(source_dir):
            raise RuntimeError("La cartella sorgente configurata non è la radice del repository.")

        # Inhaltliche Änderungen und unversionierte Dateien nicht stillschweigend hochladen.
        diff_check = subprocess.run(
            ["git", "diff", "--ignore-space-at-eol", "--quiet", "HEAD", "--"],
            cwd=source_dir
        )
        if diff_check.returncode != 0:
            raise RuntimeError(
                "Il repository sorgente contiene modifiche. "
                "Caricamento interrotto per motivi di sicurezza."
            )

        untracked = subprocess.run(
            ["git", "ls-files", "--others", "--exclude-standard"],
            cwd=source_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if untracked.returncode != 0:
            raise RuntimeError("Impossibile verificare i file non tracciati.")
        if untracked.stdout.strip():
            raise RuntimeError(
                "Il repository sorgente contiene file non tracciati. "
                "Verificali prima di procedere."
            )

        source_head = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=source_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True
        )
        if source_head.returncode != 0:
            raise RuntimeError("Impossibile determinare il commit sorgente.")
        source_head = source_head.stdout.strip()

        # Verifica dei sorgenti rispetto alla patch validata.
        import re
        from paths import PATCH_FILE

        with open(PATCH_FILE, "rb") as handle:
            patch_data = handle.read()

        body_match = re.search(rb"(?m)^diff --git ", patch_data)

        if not body_match:
            raise RuntimeError("Corpo della patch non trovato.")

        patch_header = patch_data[:body_match.start()]

        def required_header_sha(name):
            prefix = name + b":"
            entries = [
                line.strip()
                for line in patch_header.splitlines()
                if line.strip().lower().startswith(prefix)
            ]

            if len(entries) != 1:
                raise RuntimeError(
                    "Intestazione della patch mancante o ambigua: "
                    + name.decode("ascii")
                    + ". Rigenerare e applicare la patch."
                )

            match = re.fullmatch(
                re.escape(prefix) + rb"\s*([0-9a-f]{40})",
                entries[0]
            )

            if not match:
                raise RuntimeError(
                    "SHA non valido nell'intestazione: "
                    + name.decode("ascii")
                )

            return match.group(1).decode("ascii")

        expected_source_tree = required_header_sha(
            b"patch validated tree"
        )
        expected_source_base = required_header_sha(
            b"patch base commit"
        )

        source_info = subprocess.run(
            ["git", "show", "-s", "--format=%T%n%P", source_head],
            cwd=source_dir,
            capture_output=True,
            text=True,
            check=True,
            timeout=60
        ).stdout.strip().splitlines()

        if source_info != [
            expected_source_tree,
            expected_source_base
        ]:
            raise RuntimeError(
                "Caricamento interrotto: l'albero dei sorgenti "
                "o il commit di base non corrispondono alla patch validata."
            )

        log(
            "Albero dei sorgenti e base OSCam verificati.",
            "success"
        )

        # ASKPASS ausschließlich im temporären Verzeichnis.
        temp_root = tempfile.mkdtemp(prefix="oscam_emu_upload_")
        askpass_dir = os.path.join(temp_root, "askpass")
        os.makedirs(askpass_dir)

        askpass_script = os.path.join(askpass_dir, "askpass.py")
        with open(askpass_script, "w", encoding="utf-8") as handle:
            handle.write(
                "import os, sys\n"
                "p = ' '.join(sys.argv[1:]).lower()\n"
                "if 'username' in p or 'user' in p:\n"
                "    print(os.environ.get('OSC_GITHUB_USERNAME', ''), end='')\n"
                "else:\n"
                "    print(os.environ.get('OSC_GITHUB_TOKEN', ''), end='')\n"
            )

        if os.name == "nt":
            askpass = os.path.join(askpass_dir, "askpass.cmd")
            with open(askpass, "w", encoding="utf-8") as handle:
                handle.write(
                    "@echo off\r\n"
                    f'"{sys.executable}" "{askpass_script}" %*\r\n'
                )
        else:
            askpass = os.path.join(askpass_dir, "askpass.sh")
            with open(askpass, "w", encoding="utf-8") as handle:
                handle.write(
                    "#!/bin/sh\n"
                    f'exec "{sys.executable}" "{askpass_script}" "$@"\n'
                )
            os.chmod(askpass, 0o700)

        env = os.environ.copy()
        env.update({
            "OSC_GITHUB_USERNAME": username,
            "OSC_GITHUB_TOKEN": token,
            "GIT_USERNAME": username,
            "GIT_ASKPASS": askpass,
            "GIT_ASKPASS_REQUIRE": "force",
            "GIT_TERMINAL_PROMPT": "0"
        })

        progress(15, "🔎 Verifica della destinazione GitHub...")
        log(f"Sorgente: {source_dir}")
        log(f"Destinazione GitHub: {target_url}")
        log(f"Branch: {branch}")

        initial_sha = remote_sha(temp_root, branch)
        if not initial_sha:
            raise RuntimeError(
                f"Il ramo GitHub '{branch}' non esiste. "
                "Nessun nuovo ramo verrà creato automaticamente."
            )

        # Separate Arbeitskopie – niemals im Quellrepository arbeiten.
        repo_dir = os.path.join(temp_root, "github_worktree")

        progress(25, "📥 Clonazione temporanea del repository GitHub...")
        run_git(
            [
                "clone",
                "-c", "core.autocrlf=false",
                "-c", "core.eol=lf",
                "--branch", branch,
                "--single-branch",
                target_url,
                repo_dir
            ],
            temp_root
        )

        cloned_head = run_git(["rev-parse", "HEAD"], repo_dir).stdout.strip()
        if cloned_head != initial_sha:
            raise RuntimeError(
                "Il repository GitHub è cambiato durante la clonazione. "
                "Riavvia il caricamento."
            )

        # Trasferimento diretto degli oggetti Git.
        progress(40, "Preparazione dei sorgenti OSCam-Emu...")

        run_git(
            ["fetch", "--no-tags", source_dir, source_head],
            repo_dir
        )

        def tree_entries(commit):
            result = subprocess.run(
                ["git", "ls-tree", "-r", "-z", commit],
                cwd=repo_dir,
                env=env,
                capture_output=True,
                check=True,
                timeout=120
            )

            entries = {}

            for entry in result.stdout.split(b"\0"):
                if entry:
                    metadata, path = entry.split(b"\t", 1)
                    entries[path] = metadata

            return entries

        source_entries = tree_entries(source_head)
        target_entries = tree_entries(initial_sha)

        # Conservazione dei file specifici del repository GitHub.
        expected = {
            path: metadata
            for path, metadata in source_entries.items()
            if not path.startswith(b".github/")
        }

        for path, metadata in target_entries.items():
            if (
                path in (b"README.md", b"oscam-emu-banner.png")
                or path.startswith(b".github/")
            ):
                expected[path] = metadata

        # Operazioni eseguite esclusivamente nel clone temporaneo.
        run_git(["read-tree", "--empty"], repo_dir)

        index_data = b"".join(
            metadata + b"\t" + path + b"\0"
            for path, metadata in sorted(expected.items())
        )

        subprocess.run(
            ["git", "update-index", "-z", "--index-info"],
            cwd=repo_dir,
            env=env,
            input=index_data,
            capture_output=True,
            check=True,
            timeout=120
        )

        expected_tree = run_git(
            ["write-tree"], repo_dir
        ).stdout.strip()

        if tree_entries(expected_tree) != expected:
            raise RuntimeError(
                "L'albero Git da pubblicare non corrisponde "
                "ai sorgenti verificati."
            )

        log(
            "Albero Git e SHA dei file verificati.",
            "success"
        )

        staged = run_git(
            ["diff", "--cached", "--quiet"],
            repo_dir,
            check=False
        )

        if staged.returncode not in (0, 1):
            raise RuntimeError(
                "Impossibile verificare l'indice Git."
            )

        ancestry = run_git(
            [
                "merge-base", "--is-ancestor",
                expected_source_base, initial_sha
            ],
            repo_dir,
            check=False
        )

        if ancestry.returncode not in (0, 1):
            raise RuntimeError(
                "Verifica della cronologia OSCam non riuscita."
            )

        if staged.returncode == 0:
            if ancestry.returncode == 0:
                progress(100, "Repository GitHub già aggiornato.")
                log(
                    "Sorgenti e cronologia OSCam già aggiornati.",
                    "success"
                )
                play_sound(True)
                return

            log(
                "Sorgenti identici: integrazione della cronologia OSCam."
            )

        progress(65, "Creazione del commit da caricare...")

        current_head = run_git(
            ["rev-parse", "HEAD"], repo_dir
        ).stdout.strip()

        if current_head != initial_sha:
            raise RuntimeError(
                "Il commit locale di destinazione è cambiato."
            )

        local_commit = run_git(
            [
                "-c", f"user.name={user_name}",
                "-c", f"user.email={user_email}",
                "commit-tree", expected_tree,
                "-p", initial_sha,
                "-p", source_head,
                "-m", "Update OSCam-Emu source"
            ],
            repo_dir
        ).stdout.strip()

        actual_parents = run_git(
            ["show", "-s", "--format=%P", local_commit],
            repo_dir
        ).stdout.strip().split()

        if actual_parents != [initial_sha, source_head]:
            raise RuntimeError(
                "Cronologia del commit da pubblicare non valida."
            )

        ancestry_check = run_git(
            [
                "merge-base", "--is-ancestor",
                expected_source_base, local_commit
            ],
            repo_dir,
            check=False
        )

        if ancestry_check.returncode != 0:
            raise RuntimeError(
                "Impossibile verificare la cronologia originale OSCam."
            )

        actual_tree = run_git(
            ["rev-parse", local_commit + "^{tree}"],
            repo_dir
        ).stdout.strip()

        if actual_tree != expected_tree:
            raise RuntimeError(
                "L'albero del commit non corrisponde a quello verificato."
            )

        run_git(
            ["update-ref", "HEAD", local_commit, initial_sha],
            repo_dir
        )

        log("Cronologia originale OSCam conservata.", "success")
        log(f"Commit di base OSCam: {expected_source_base}", "success")

        # Unmittelbar vor dem Push prüfen, ob das Ziel noch unverändert ist.
        progress(80, "🔐 Nuova verifica dello stato di GitHub prima del push...")
        current_sha = remote_sha(temp_root, branch)
        if current_sha != initial_sha:
            raise RuntimeError(
                "Il repository GitHub è cambiato nel frattempo. "
                "Push interrotto per evitare sovrascritture."
            )

        progress(90, "Trasferimento delle modifiche su GitHub...")
        run_git(
            ["push", "origin", f"HEAD:refs/heads/{branch}"],
            repo_dir
        )

        # Remote-Ergebnis verifizieren.
        progress(96, "🔍 Verifica del caricamento...")
        final_sha = remote_sha(temp_root, branch)
        if final_sha != local_commit:
            raise RuntimeError(
                "Il push è stato eseguito, ma la verifica finale "
                "di GitHub non corrisponde al commit locale."
            )

        progress(
            100,
            tr(
                "github_upload_success",
                "✅ OSCam-Emu caricato correttamente su GitHub!",
                "✅ OSCam-Emu caricato correttamente su GitHub!"
            )
        )
        log(f"Commit GitHub: {final_sha}", "success")
        log("Il repository sorgente locale non è stato modificato.", "success")
        play_sound(True)

    except Exception as exc:
        message = str(exc)
        try:
            if "token" in locals() and token:
                message = message.replace(token, "***TOKEN***")
            if "username" in locals() and username and token:
                message = message.replace(
                    f"{username}:{token}",
                    f"{username}:***TOKEN***"
                )
        except Exception:
            pass

        progress(
            last_progress,
            tr(
                "github_upload_failed",
                "❌ Caricamento su GitHub non riuscito",
                "❌ Caricamento su GitHub non riuscito"
            ),
            error=True
        )
        log(f"Errore di caricamento: {message}", "error")
        play_sound(False)

    finally:
        cleanup()


# =====================
# GITHUB CONFIG DIALOG
# =====================

# Kompatibilitäts-Export: Die GUI verwendet run_bash aus diesem Modul.
# Die Implementierung liegt zentral in patch_format, damit sie nicht dupliziert wird.
from patch_format import run_bash  # noqa: E402
