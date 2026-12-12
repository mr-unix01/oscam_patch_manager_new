"""OSCam Patch Manager module fragment: Patch cleanup, creation, backup, and application."""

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

from git_manager import find_git_executable, git_command
from paths import (
    PATCH_MODIFIER,
    PLUGIN_DIR,
    STREAMREPO,
    PATCH_EMU_GIT_DIR,
    EMU_SOURCE_DIR,
    EMU_SOURCE_URL,
    PATCHED_EMU_GIT_DIR,
    PATCH_FILE,
    get_selected_stream_repo_url,
    is_valid_git_repository,
)


import os
import subprocess
import re

repo = STREAMREPO
commit = "51f78f6ecb4ec5a0c06b2a6106b1744cfdc893e9"

print("[DEBUG] Repository:", repo)
print("[DEBUG] Repository existiert:", os.path.isdir(repo))
print("[DEBUG] Git-Verzeichnis:", os.path.isdir(os.path.join(repo, ".git")))

result = subprocess.run(
    [
        find_git_executable(),
        "-C", repo,
        "show",
        f"{commit}:globals.h",
    ],
    capture_output=True,
    text=True,
    encoding="utf-8",
    errors="replace",
)

def git_command(
    args,
    cwd=None,
    allowed_returncodes=(0,),
    timeout=600,
    env=None
):
    """
    Sicherer Git-Aufruf ohne shell=True.

    env:
        Optionales Environment für Git.
        Wird unter anderem für GIT_ASKPASS und
        temporäre GitHub-Credentials verwendet.
    """

    import os
    import subprocess

    git_executable = find_git_executable()

    command = [
        git_executable
    ] + [
        str(arg)
        for arg in args
    ]

    # ------------------------------------------------------------
    # Environment
    # ------------------------------------------------------------
    if env is None:
        env = os.environ.copy()

    try:

        result = subprocess.run(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=timeout,
            env=env
        )

    except FileNotFoundError as exc:

        raise RuntimeError(
            "Impossibile avviare Git.\n\n"
            f"Percorso Git:\n{git_executable}"
        ) from exc

    except subprocess.TimeoutExpired as exc:

        raise RuntimeError(
            "Il comando Git è stato interrotto per "
            "superamento del tempo limite."
        ) from exc

    except OSError as exc:

        raise RuntimeError(
            "Errore durante l’avvio di Git:\n"
            f"{exc}"
        ) from exc

    if result.returncode not in allowed_returncodes:

        stderr = (
            result.stderr or ""
        ).strip()

        stdout = (
            result.stdout or ""
        ).strip()

        error_text = (
            stderr
            or stdout
            or f"Codice di uscita Git: {result.returncode}"
        )

        # --------------------------------------------------------
        # Sicherheitsfilter
        #
        # Falls ein Secret versehentlich in einer Git-Fehlermeldung
        # auftaucht, wird es vor der Weitergabe entfernt.
        # --------------------------------------------------------
        try:

            token = str(
                env.get(
                    "OSC_GITHUB_TOKEN",
                    ""
                )
                or ""
            )

            username = str(
                env.get(
                    "OSC_GITHUB_USERNAME",
                    ""
                )
                or ""
            )

            if token:

                error_text = error_text.replace(
                    token,
                    "***TOKEN***"
                )

            if username and token:

                error_text = error_text.replace(
                    f"{username}:{token}",
                    f"{username}:***TOKEN***"
                )

        except Exception:
            pass

        raise RuntimeError(
            "Comando Git non riuscito:\n\n"
            + " ".join(command)
            + "\n\n"
            + error_text
        )

    return result

# ============================================================
# KOMPATIBILITÄTS-ALIAS
# ============================================================

def _git_command(
    args,
    cwd=None,
    allowed_returncodes=(0,),
    timeout=600,
    env=None
):
    """
    Kompatibilitäts-Wrapper für ältere Funktionen,
    die noch _git_command() verwenden.
    """

    return git_command(
        args,
        cwd=cwd,
        allowed_returncodes=allowed_returncodes,
        timeout=timeout,
        env=env,
    )

from translations import TEXTS
from workers import safe_play

def get_patch_header(
    streamboard_repo=None,
    emu_repo=None,
    lang="de",
    modifier=None,
    streamboard_commit=None,
    log=print,
    emu_commit=None,
):
    """
    Erstellt den OSCam-Emu-Patch-Header.

    Format:
        # patch version: 2.26.09-11968-802 (51f78f6e)

    - OSCam-Version und Streamboard-Revision stammen aus CS_VERSION
      der globals.h des exakten Streamboard-Commits.
    - Die Emulator-Version stammt aus EMU_VERSION.
    - Commit-Hash und Datum stammen aus demselben Streamboard-Commit.
    - Der Commit wird nicht fest codiert.
    """

    import os
    import re
    import subprocess
    from datetime import datetime

    # ============================================================
    # LOGGING
    # ============================================================

    def write_log(message):
        try:
            log(str(message))
        except Exception:
            try:
                print(str(message))
            except Exception:
                pass

    # ============================================================
    # REPOSITORY-PFADE
    # ============================================================

    if streamboard_repo is None:
        streamboard_repo = STREAMREPO

    if emu_repo is None:
        emu_repo = EMU_SOURCE_DIR

    streamboard_repo = os.path.abspath(
        os.path.expandvars(
            os.path.expanduser(str(streamboard_repo))
        )
    )

    emu_repo = os.path.abspath(
        os.path.expandvars(
            os.path.expanduser(str(emu_repo))
        )
    )

    if not os.path.isdir(streamboard_repo):
        raise RuntimeError(
            "Repository Streamboard inesistente:\n"
            f"{streamboard_repo}"
        )

    if not os.path.isdir(emu_repo):
        raise RuntimeError(
            "Repository OSCam-Emu inesistente:\n"
            f"{emu_repo}"
        )

    # ============================================================
    # GIT-FUNKTION ERMITTELN
    # ============================================================

    git_function = globals().get("_git_command")

    if not callable(git_function):
        git_function = globals().get("git_command")

    def git(args, cwd, allowed_returncodes=(0,)):
        """
        Führt Git über die vorhandene Projektfunktion aus.
        Verwendet subprocess als Fallback.
        """

        write_log(
            f"[PATCH HEADER] Git: {' '.join(map(str, args))}"
        )

        if callable(git_function):
            result = git_function(
                args,
                cwd=cwd,
                allowed_returncodes=allowed_returncodes,
            )

            if result is None:
                raise RuntimeError(
                    f"Git non ha restituito risultati: {args}"
                )

            if result.returncode not in allowed_returncodes:
                raise RuntimeError(
                    f"Comando Git non riuscito: {args}\n"
                    f"{result.stderr or result.stdout or ''}"
                )

            return result

        # Fallback: Git direkt aufrufen, falls keine Projektfunktion
        # verfügbar ist.
        result = subprocess.run(
            ["git", *map(str, args)],
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
            check=False,
        )

        if result.returncode not in allowed_returncodes:
            raise RuntimeError(
                f"Comando Git non riuscito: {args}\n"
                f"{result.stderr or result.stdout or ''}"
            )

        return result

    # ============================================================
    # SPRACHE UND MODIFIER
    # ============================================================

    active_modifier = str(
        modifier or PATCH_MODIFIER or "unknown"
    ).strip()

    try:
        lang_dict = TEXTS.get(
            str(lang).lower(),
            TEXTS.get("en", {}),
        )
    except Exception:
        lang_dict = {}

    if not isinstance(lang_dict, dict):
        lang_dict = {}

    # ============================================================
    # EXAKTEN STREAMBOARD-COMMIT FESTLEGEN
    # ============================================================
    #
    # Vorrang hat der Commit, auf dem der Patch basiert.
    # Wenn keiner übergeben wurde, wird das lokale HEAD verwendet.
    #
    # WICHTIG:
    # Für den jeweils aktuellen Server-Commit muss create_patch()
    # den aktuellen Remote-HEAD ermitteln und hier übergeben.
    # Diese Funktion verändert den Patch-Basis-Commit nicht.
    # ============================================================

    exact_stream_commit = str(
        streamboard_commit or ""
    ).strip().lower()

    if not exact_stream_commit:
        result = git(
            ["rev-parse", "HEAD"],
            streamboard_repo,
        )
        exact_stream_commit = (
            result.stdout or ""
        ).strip().lower()

    if not re.fullmatch(
        r"[0-9a-f]{40}",
        exact_stream_commit,
    ):
        raise RuntimeError(
            "ID del commit Streamboard non valido:\n"
            f"{exact_stream_commit!r}"
        )

    git(
        [
            "cat-file",
            "-e",
            f"{exact_stream_commit}^{{commit}}",
        ],
        streamboard_repo,
    )

    commit = exact_stream_commit[:8]

    write_log(
        f"[PATCH HEADER] Streamboard-Commit: "
        f"{exact_stream_commit}"
    )

    # ============================================================
    # DATEI AUS DEM EXAKTEN COMMIT LESEN
    # ============================================================

    def read_git_file(commit_ref, filename):
        result = git(
            ["show", f"{commit_ref}:{filename}"],
            streamboard_repo,
        )

        content = result.stdout or ""

        if not content.strip():
            raise RuntimeError(
                f"{filename} è vuoto o non leggibile."
            )

        return content

    # ============================================================
    # OSCAM-VERSION UND STREAMBOARD-REVISION
    # ============================================================
    #
    # Beispiel:
    # CS_VERSION "2.26.09-11968"
    # version = "2.26.09"
    # revision = "11968"
    #
    # Die Revision wird direkt aus CS_VERSION übernommen.
    # git describe wird absichtlich nicht verwendet.
    # ============================================================

    globals_content = read_git_file(
        exact_stream_commit,
        "globals.h",
    )

    version_match = re.search(
        r'^\s*#\s*define\s+CS_VERSION\s+"([^"]+)"',
        globals_content,
        re.MULTILINE,
    )

    if not version_match:
        raise RuntimeError(
            "CS_VERSION non trovato in globals.h.\n"
            f"Commit: {exact_stream_commit}"
        )

    cs_version = version_match.group(1).strip()
    parts = cs_version.split("-", 1)

    version = parts[0].strip()
    revision = parts[1].strip() if len(parts) > 1 else ""

    if not version or not revision:
        raise RuntimeError(
            f"Formato CS_VERSION non valido: {cs_version!r}"
        )

    if not revision.isdigit():
        raise RuntimeError(
            "La revisione Streamboard in CS_VERSION "
            f"non è numerica: {revision!r}"
        )

    write_log(
        f"[PATCH HEADER] Versione OSCam: {version}"
    )
    write_log(
        f"[PATCH HEADER] Revisione Streamboard: {revision}"
    )
    write_log(
        f"[PATCH HEADER] CS_VERSION: {cs_version}"
    )

    # ============================================================
    # EMULATOR-VERSION SEPARAT ERMITTELN
    # ============================================================

    emu_rev = None

    emu_header = os.path.join(
        emu_repo,
        "module-emulator-osemu.h",
    )

    if emu_commit:
        emu_content = git(
            ["show", f"{emu_commit}:module-emulator-osemu.h"],
            emu_repo,
        ).stdout

        emu_match = re.search(
            r'(?m)^\s*#\s*define[ \t]+EMU_VERSION[ \t]+"?(\d+)"?[ \t\r]*$',
            emu_content,
        )

        if not emu_match:
            raise RuntimeError(
                "EMU_VERSION non trovata nel commit integrato."
            )

        emu_rev = emu_match.group(1)

    elif os.path.isfile(emu_header):
        try:
            with open(
                emu_header,
                "r",
                encoding="utf-8",
                errors="replace",
            ) as handle:
                emu_content = handle.read()

            emu_match = re.search(
                r'^\s*#\s*define\s+EMU_VERSION\s+"?([^"\r\n]+)"?',
                emu_content,
                re.MULTILINE,
            )

            if emu_match:
                emu_rev = emu_match.group(1).strip()

        except OSError as exc:
            write_log(
                f"[PATCH HEADER] Versione Emu non leggibile: {exc}"
            )

    # Fallback: Wenn keine EMU_VERSION definiert ist, die
    # Kurz-ID des aktuellen lokalen Emu-HEADs verwenden.
    if not emu_rev:
        result = git(
            ["rev-parse", "--short=8", "HEAD"],
            emu_repo,
        )
        emu_rev = (
            result.stdout or ""
        ).strip()

    if not emu_rev:
        raise RuntimeError(
            "Impossibile determinare la versione OSCam-Emu."
        )

    write_log(
        f"[PATCH HEADER] Versione emulatore: {emu_rev}"
    )

    # ============================================================
    # DATUM DES EXAKTEN STREAMBOARD-COMMITS
    # ============================================================

    result = git(
        [
            "show",
            "-s",
            "--format=%cI",
            exact_stream_commit,
        ],
        streamboard_repo,
    )

    commit_date = (result.stdout or "").strip()

    if not commit_date:
        raise RuntimeError(
            "Git non ha restituito la data del commit."
        )

    try:
        dt = datetime.fromisoformat(
            commit_date.replace("Z", "+00:00")
        )
        patch_date = dt.strftime("%Y-%m-%d")
    except ValueError as exc:
        raise RuntimeError(
            f"Data del commit non valida: {commit_date!r}"
        ) from exc

    # ============================================================
    # MODIFIER-DATUM
    # ============================================================

    mod_date = datetime.now().strftime("%d/%m/%Y")

    # ============================================================
    # HEADER-LABELS
    # ============================================================

    version_label = lang_dict.get(
        "patch_version_header",
        "patch version",
    )

    date_label = lang_dict.get(
        "patch_date",
        "patch date",
    )

    modifier_label = lang_dict.get(
        "patch_modified_by",
        "patch modified by",
    )

    # ============================================================
    # HEADER ERZEUGEN
    # ============================================================

    
    header = (
        f"{version_label}: "
        f"{version}-{revision}-{emu_rev} ({commit})\n"
        f"{date_label}: {patch_date}\n"
        f"{modifier_label} "
        f"{active_modifier} ({mod_date})\n"
        f"patch base commit: {exact_stream_commit}\n"
    )


    write_log(
        "[PATCH HEADER] Intestazione generata correttamente:"
    )
    write_log(header)

    return header

def ensure_git_repository(
    repo_dir,
    repo_url,
    description="Repository",
    clone_timeout=1200,
    depth=None,
    log=print,
    branch=None,
):
    """
    Stellt sicher, dass ein gültiges Git-Repository vorhanden ist.

    Verhalten:
      - Gültiges Repository vorhanden: weiterverwenden.
      - Verzeichnis fehlt: Repository klonen.
      - Verzeichnis existiert, ist aber leer: Repository klonen.
      - Nicht leerer, ungültiger Ordner: Fehler melden, nichts löschen.

    Unterstützt Windows und Linux. Verwendet kein shell=True.
    """
    import os
    import subprocess

    if not repo_dir:
        raise RuntimeError(
            f"{description}: percorso del repository mancante."
        )

    if not repo_url:
        raise RuntimeError(
            f"{description}: URL del repository mancante."
        )

    repo_dir = os.path.abspath(
        os.path.expanduser(
            os.path.expandvars(str(repo_dir))
        )
    )

    git_executable = find_git_executable()

    if not git_executable:
        raise RuntimeError("Git non trovato.")

    def is_valid_git_repo(path):
        return is_valid_git_repository(path)

    # --------------------------------------------------------
    # Verifica del repository esistente
    # --------------------------------------------------------

    if is_valid_git_repo(repo_dir):
        log(
            f"[GIT] Repository {description} già presente: "
            f"{repo_dir}"
        )
        return repo_dir

    # --------------------------------------------------------
    # Verifica del percorso di destinazione
    # --------------------------------------------------------

    if os.path.exists(repo_dir):
        if not os.path.isdir(repo_dir):
            raise RuntimeError(
                f"{description}: il percorso del repository "
                f"non è una cartella:\n{repo_dir}"
            )

        try:
            has_entries = any(os.scandir(repo_dir))
        except OSError as exc:
            raise RuntimeError(
                f"{description}: impossibile leggere la cartella:\n"
                f"{repo_dir}\n{exc}"
            ) from exc

        if has_entries:
            raise RuntimeError(
                f"{description}: la cartella non è un "
                f"repository Git valido e non è vuota:\n\n"
                f"{repo_dir}\n\n"
                "Esegui un backup del contenuto e verifica manualmente "
                "la cartella. Nessun file verrà eliminato automaticamente."
            )

    # --------------------------------------------------------
    # Creazione della cartella superiore
    # --------------------------------------------------------

    parent_dir = os.path.dirname(repo_dir)

    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)

    def cleanup_failed_clone():
        import shutil
        import stat
        import time

        def handle_remove_error(func, path, exc_info):
            try:
                os.chmod(path, stat.S_IWRITE)
                func(path)
            except OSError:
                raise

        last_error = None

        for attempt in range(10):
            try:
                if os.path.islink(repo_dir):
                    os.remove(repo_dir)
                elif os.path.isdir(repo_dir):
                    shutil.rmtree(
                        repo_dir,
                        onerror=handle_remove_error,
                    )
                elif os.path.exists(repo_dir):
                    os.remove(repo_dir)

                if not os.path.lexists(repo_dir):
                    return

                last_error = "La cartella di destinazione è ancora presente."

            except OSError as exc:
                last_error = str(exc)

            time.sleep(0.5)

        raise RuntimeError(
            f"{description}: la cartella della clonazione non riuscita "
            f"non può essere eliminata: {repo_dir}\n"
            f"Ultimo errore: {last_error}"
        )

    # --------------------------------------------------------
    # Preparazione della clonazione Git
    # --------------------------------------------------------

    command = [
        git_executable,
        "clone",
        "--no-checkout",
    ]

    if branch:
        command.extend([
            "--branch",
            str(branch),
        ])

    if depth is not None:
        try:
            depth_value = int(depth)
        except (TypeError, ValueError):
            depth_value = 0

        if depth_value > 0:
            command.extend([
                "--depth",
                str(depth_value),
            ])

    command.extend([
        str(repo_url),
        repo_dir,
    ])

    log(
        f"[GIT] Repository {description} assente – clonazione in corso:\n"
        f"      URL: {repo_url}\n"
        f"      Destinazione: {repo_dir}\n"
        f"      Profondità della clonazione: "
        f"{depth if depth is not None else 'completa'}"
    )

    # --------------------------------------------------------
    # Esecuzione della clonazione
    # --------------------------------------------------------

    try:
        import os
        import signal

        popen_kwargs = {
            "cwd": parent_dir or None,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "stdin": subprocess.DEVNULL,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "shell": False,
        }

        if os.name == "nt":
            popen_kwargs["creationflags"] = subprocess.CREATE_NEW_PROCESS_GROUP
        else:
            popen_kwargs["start_new_session"] = True

        process = subprocess.Popen(command, **popen_kwargs)

        try:
            stdout, stderr = process.communicate(timeout=clone_timeout)
        except subprocess.TimeoutExpired:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/F", "/T", "/PID", str(process.pid)],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    check=False,
                )
            else:
                os.killpg(process.pid, signal.SIGKILL)

            try:
                stdout, stderr = process.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                stdout, stderr = process.communicate()

            raise subprocess.TimeoutExpired(
                command, clone_timeout, output=stdout, stderr=stderr
            )

        class CloneResult:
            pass

        result = CloneResult()
        result.returncode = process.returncode
        result.stdout = stdout
        result.stderr = stderr

    except subprocess.TimeoutExpired as exc:
        cleanup_failed_clone()
        import os
        lang = os.environ.get("LANG", "de").lower()[:2]
        if lang == "en":
            timeout_message = (
                f"{description}: clonazione Git interrotta dopo "
                f"{clone_timeout} secondi per superamento del tempo limite.\n"
                f"URL: {repo_url}\n"
                f"Destinazione: {repo_dir}"
            )
        else:
            timeout_message = (
                f"{description}: clonazione Git interrotta dopo "
                f"{clone_timeout} secondi per superamento del tempo limite.\n"
                f"URL: {repo_url}\n"
                f"Destinazione: {repo_dir}"
            )
        raise RuntimeError(timeout_message) from exc

    except OSError as exc:
        cleanup_failed_clone()
        raise RuntimeError(
            f"{description}: impossibile avviare la clonazione Git.\n"
            f"{exc}"
        ) from exc

    if result.returncode != 0:
        cleanup_failed_clone()
        details = (
            result.stderr
            or result.stdout
            or "Errore Git sconosciuto"
        ).strip()

        raise RuntimeError(
            f"{description}: clonazione Git non riuscita.\n\n"
            f"Repository: {repo_url}\n"
            f"Destinazione: {repo_dir}\n\n"
            f"{details}"
        )

    # --------------------------------------------------------
    # Verifica del risultato
    # --------------------------------------------------------

    if not is_valid_git_repo(repo_dir):
        cleanup_failed_clone()
        raise RuntimeError(
            f"{description}: dopo la clonazione non è stato trovato un "
            f"repository Git valido:\n{repo_dir}"
        )

    # Verifica del commit scaricato e checkout separato.
    def clone_git(*args):
        result = subprocess.run(
            [git_executable, *args],
            cwd=repo_dir,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=clone_timeout,
            shell=False
        )

        if result.returncode != 0:
            raise RuntimeError(
                result.stderr.strip()
                or result.stdout.strip()
                or "Operazione Git non riuscita."
            )

        return result.stdout.strip()

    try:
        log("[GIT] Trasferimento degli oggetti completato.")

        expected_commit = clone_git(
            "rev-parse", "--verify", "HEAD^{commit}"
        )

        import re

        if not re.fullmatch(r"[0-9a-f]{40}", expected_commit):
            raise RuntimeError("Commit scaricato non valido.")

        log("[GIT] Commit verificato: " + expected_commit)
        log("[GIT] Estrazione dei sorgenti in corso...")

        clone_git("reset", "--hard", expected_commit)

        actual_commit = clone_git(
            "rev-parse", "--verify", "HEAD^{commit}"
        )

        if actual_commit != expected_commit:
            raise RuntimeError(
                "Il commit estratto non coincide con quello scaricato."
            )

        log("[GIT] Estrazione dei sorgenti verificata.")

    except Exception as exc:
        cleanup_failed_clone()
        raise RuntimeError(
            f"{description}: estrazione dei sorgenti non riuscita: {exc}"
        ) from exc

    log(
        f"[GIT] Repository {description} clonato correttamente: {repo_dir}"
    )

    return repo_dir



def load_github_config(*args, **kwargs):
    """Lazy bridge to patch_format to avoid an import cycle."""
    from patch_format import load_github_config as _impl
    return _impl(*args, **kwargs)

from paths import TEMP_REPO

def clean_patch_folder(
    gui_instance=None,
    info_widget=None,
    progress_callback=None,
    clear_streamboard=False
):
    """
    Löscht die Dateien und temporären Ordner der Patch-Erstellung.

    GELÖSCHT:
        - oscam-emu.patch
        - oscam-emu.patch.alt
        - oscam-emu.patch.zip
        - oscam-emu.zip
        - oscam-emu-git/
        - TEMP_PATCH_GIT/ (falls vorhanden)

    NICHT GELÖSCHT:
        - streamboard-git/ (geschütztes Repository)
    """
    import traceback
    print("[CLEAN CALLER]\n" + "".join(traceback.format_stack(limit=12)), flush=True)
    import os
    import shutil
    import stat

    from PyQt6.QtWidgets import QTextEdit, QApplication

    # ---------------------------------------------------------
    # GUI
    # ---------------------------------------------------------

    if gui_instance and hasattr(gui_instance, "hide_final_label"):
        try:
            gui_instance.hide_final_label()
        except Exception:
            pass

    widget = (
        info_widget
        or getattr(gui_instance, "info_text", None)
    )

    lang = str(
        getattr(gui_instance, "LANG", "de")
    ).lower()

    is_de = lang.startswith("de")

    pbar = getattr(
        gui_instance,
        "progress_bar",
        None
    )

    # ---------------------------------------------------------
    # Fortschrittsanzeige
    # ---------------------------------------------------------

    def update_progress(value, text=None):
        if pbar:
            try:
                pbar.setValue(value)
                pbar.setFormat(text if text else "%p%")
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

    # ---------------------------------------------------------
    # Logging
    # ---------------------------------------------------------

    def log(text, level="info"):
        if (
            gui_instance
            and hasattr(gui_instance, "append_info")
        ):
            try:
                gui_instance.append_info(
                    widget,
                    text,
                    level
                )
                QApplication.processEvents()
                return
            except Exception:
                pass

        if isinstance(widget, QTextEdit):
            color = {
                "success": "green",
                "warning": "orange",
                "error": "red"
            }.get(level, "gray")

            try:
                widget.append(
                    f'<span style="color:{color}">'
                    f'{text}'
                    f'</span>'
                )
                QApplication.processEvents()
            except Exception:
                pass

    # ---------------------------------------------------------
    # Schreibschutz entfernen
    # ---------------------------------------------------------

    def remove_readonly(func, path, exc_info):
        try:
            os.chmod(
                path,
                stat.S_IWRITE | stat.S_IREAD
            )
            func(path)
        except Exception:
            pass

    # ---------------------------------------------------------
    # START
    # ---------------------------------------------------------

    start_text = (
        "🧹 Pulizia della cartella patch..."
        if is_de
        else "🧹 Pulizia della cartella patch..."
    )

    update_progress(5, start_text)
    log(start_text, "info")
    # Startsound
    try:
        sound_manager = getattr(
            gui_instance,
            "sound_manager",
            None
        )

        if sound_manager and sound_manager.enabled:
            sound_manager.play_start()
    except Exception as exc:
        print(f"[WARN] clean_patch Errore del suono di avvio: {exc}")
    # ---------------------------------------------------------
    # ZU LÖSCHENDE DATEIEN UND ORDNER
    # ---------------------------------------------------------

    targets = []

    # ---------------------------------------------------------
    # oscam-emu.patch
    # ---------------------------------------------------------

    patch_path = globals().get("PATCH_FILE")

    if not patch_path:
        patch_path = os.path.join(
            PLUGIN_DIR,
            "oscam-emu.patch"
        )

    patch_path = os.path.abspath(patch_path)

    targets.append((patch_path, "file"))

    # ---------------------------------------------------------
    # oscam-emu.patch.alt
    # ---------------------------------------------------------

    patch_alt_path = os.path.join(
        os.path.dirname(patch_path),
        "oscam-emu.patch.alt"
    )

    targets.append((patch_alt_path, "file"))

    # ---------------------------------------------------------
    # oscam-emu.patch.zip
    # ---------------------------------------------------------

    patch_zip_path = os.path.join(
        os.path.dirname(patch_path),
        "oscam-emu.patch.zip"
    )

    targets.append((patch_zip_path, "file"))

    # ---------------------------------------------------------
    # oscam-emu.zip
    # ---------------------------------------------------------

    zip_path = globals().get("ZIP_FILE")

    if not zip_path:
        zip_path = os.path.join(
            PLUGIN_DIR,
            "oscam-emu.zip"
        )

    targets.append((zip_path, "file"))

    # ---------------------------------------------------------
    # oscam-emu-patched/
    # ---------------------------------------------------------

    emu_git_path = PATCH_EMU_GIT_DIR

    if emu_git_path:
        targets.append((emu_git_path, "folder"))

    # ---------------------------------------------------------
    # oscam-emu-patched/
    # ---------------------------------------------------------

    emu_patched_path = PATCHED_EMU_GIT_DIR

    if emu_patched_path:
        targets.append((emu_patched_path, "folder"))

    # ---------------------------------------------------------
    # streamboard-git/ nur beim Button "Patch-Ordner leeren"
    # ---------------------------------------------------------

    if clear_streamboard and TEMP_REPO:
        targets.append((TEMP_REPO, "folder"))
        log(
            "[CLEAN] streamboard-git contrassegnato per l'eliminazione.",
            "info"
        )

    # ---------------------------------------------------------
    # TEMP_PATCH_GIT/ (falls vorhanden)
    # ---------------------------------------------------------

    temp_patch_git_path = globals().get("TEMP_PATCH_GIT")

    if temp_patch_git_path:
        targets.append((temp_patch_git_path, "folder"))

    # ---------------------------------------------------------
    # Doppelte Pfade entfernen
    # ---------------------------------------------------------

    unique_targets = []
    seen = set()

    for path, target_type in targets:
        if not path:
            continue

        path = os.path.abspath(path)

        normalized_path = os.path.normcase(
            os.path.normpath(path)
        )

        if normalized_path in seen:
            continue

        seen.add(normalized_path)
        unique_targets.append((path, target_type))

    targets = unique_targets

    # ---------------------------------------------------------
    # LÖSCHEN
    # ---------------------------------------------------------

    deleted_count = 0
    failed_count = 0
    total = len(targets)

    for index, (path, target_type) in enumerate(
        targets,
        start=1
    ):
        name = os.path.basename(path)

        try:
            if not os.path.lexists(path):
                log(
                    f"ℹ️ {name} non trovato" if is_de else f"ℹ️ {name} non trovato",
                    "info"
                )
            else:
                log(
                    f"🗑️ Eliminazione: {name}" if is_de else f"🗑️ Eliminazione: {name}",
                    "info"
                )

                if target_type == "folder":
                    if os.path.islink(path):
                        os.remove(path)
                    elif os.path.isdir(path):
                        shutil.rmtree(
                            path,
                            onerror=remove_readonly
                        )
                    else:
                        raise RuntimeError(
                            ("Il percorso non è una cartella." if is_de else "Il percorso non è una cartella.")
                        )

                else:
                    if (
                        os.path.isdir(path)
                        and not os.path.islink(path)
                    ):
                        raise RuntimeError(
                            ("Il percorso del file punta a una cartella." if is_de else "Il percorso del file punta a una cartella.")
                        )

                    try:
                        os.chmod(
                            path,
                            stat.S_IWRITE | stat.S_IREAD
                        )
                    except Exception:
                        pass

                    os.remove(path)

                if os.path.lexists(path):
                    raise RuntimeError(
                        ("Eliminazione non riuscita." if is_de else "Eliminazione non riuscita.")
                    )

                deleted_count += 1

                log(
                    f"✓ Eliminato: {name}" if is_de else f"✓ Eliminato: {name}",
                    "success"
                )

        except Exception as error:
            failed_count += 1

            log(
                (
                    f"❌ Impossibile eliminare: {name} — {error}"
                    if is_de
                    else f"❌ Impossibile eliminare: {name} — {error}"
                ),
                "error"
            )

        progress = 10 + int(
            85 * index / max(total, 1)
        )

        update_progress(progress)


    # ---------------------------------------------------------
    # ABSCHLUSS
    # ---------------------------------------------------------

    if failed_count == 0:
        final_text = (
            "✅ Cartella patch completamente pulita "
            f"({deleted_count} elementi rimossi)"
            if is_de
            else
            "✅ Cartella patch completamente pulita "
            f"({deleted_count} elementi rimossi)"
        )

        log(final_text, "success")
        update_progress(100, final_text)

        try:
            sound_manager = getattr(
                gui_instance,
                "sound_manager",
                None
            )

            if sound_manager and sound_manager.enabled:
                sound_manager.play_success()
            else:
                play_cross_platform_sound("success")

        except Exception as exc:
            print(
                f"[WARN] clean_patch Errore del suono di successo: {exc}"
            )

        return True

    final_text = (
        f"⚠️ Pulizia parzialmente non riuscita "
        f"({failed_count} errori, "
        f"{deleted_count} elementi rimossi)"
        if is_de
        else
        f"⚠️ Pulizia parzialmente non riuscita "
        f"({failed_count} errori, "
        f"{deleted_count} elementi rimossi)"
    )

    log(final_text, "warning")
    update_progress(100, final_text)

    try:
        sound_manager = getattr(
            gui_instance,
            "sound_manager",
            None
        )

        if sound_manager and sound_manager.enabled:
            error_sound = getattr(
                sound_manager,
                "error_sound",
                None
            )

            if error_sound:
                error_sound.play()
            else:
                play_cross_platform_sound("error")
        else:
            play_cross_platform_sound("error")

    except Exception as exc:
        print(
            f"[WARN] clean_patch Errore del suono di avviso: {exc}"
        )

    return False

def get_streamboard_version():
    """
    Liest die OSCam-Version direkt aus globals.h
    des aktuellen Streamboard-Repositories.

    Erwartet z.B.:

        #define CS_VERSION "2.26.09-11968"

    Rückgabe:

        2.26.09-11968

    Falls die Version nicht gefunden werden kann:

        unbekannt
    """

    import os
    import re

    globals_file = os.path.join(STREAMREPO, "globals.h")

    if not os.path.isfile(globals_file):
        return "unbekannt"

    try:
        with open(
            globals_file,
            "r",
            encoding="utf-8",
            errors="replace"
        ) as handle:
            content = handle.read()

        match = re.search(
            r'#define\s+CS_VERSION\s+"([^"]+)"',
            content
        )

        if not match:
            return "unbekannt"

        version = match.group(1).strip()

        if not version:
            return "unbekannt"

        return version

    except Exception:
        return "unbekannt"


# ============================================================
# GIT-REPOSITORY HILFSFUNKTIONEN
# ============================================================



# ===================== PATCH FUNCTIONS =====================
def create_patch(
    gui_instance=None,
    info_widget=None,
    progress_callback=None
):
    import os
    import re
    import shutil
    import subprocess
    import tempfile

    
    
    # ============================================================
    # Sound – Windows + Linux
    # Start, Erfolg und Fehler
    # ============================================================

    import sys
    import os
    import subprocess
    import shutil

    def play_patch_sound(sound_type="start"):
        """Delegiert an die zentrale plattformübergreifende Soundfunktion."""
        return play_cross_platform_sound(sound_type)

    # ---------------------------------------------------------
    # STARTSOUND
    # ---------------------------------------------------------
    play_cross_platform_sound("start")



    try:
        from PyQt6.QtWidgets import QApplication
    except Exception:
        QApplication = None

    # ============================================================
    # Sprache
    # ============================================================

    current_lang = getattr(
        gui_instance,
        "LANG",
        "de"
    )

    current_lang = str(
        current_lang
    ).lower()[:2]

    is_de = current_lang == "de"
    print(
        f"[LANG-DEBUG] file={__file__!r}, "
        f"LANG={current_lang!r}, "
        f"GUI-Typ={type(gui_instance).__name__}, "
        f"GUI-LANG={getattr(gui_instance, 'LANG', None)!r}",
        flush=True
    )
    # ============================================================
    # Übersetzungen
    # ============================================================

    def tr(key, fallback_de, fallback_en):
        try:
            texts = globals().get(
                "TEXTS",
                {}
            )

            if isinstance(texts, dict):
                value = texts.get(key)

                if isinstance(value, dict):
                    value = value.get(
                        current_lang
                    )

                    if value:
                        return str(value)

                elif value:
                    return str(value)

        except Exception:
            pass

        return (
            fallback_de
            if is_de
            else fallback_en
        )

    # ============================================================
    # Progress-Bar ermitteln
    # ============================================================

    def get_progress_bar():

        if gui_instance is None:
            return None

        for name in (
            "progress_bar",
            "progressbar",
            "progressBar"
        ):

            try:
                widget = getattr(
                    gui_instance,
                    name,
                    None
                )

                if widget is not None:
                    return widget

            except Exception:
                pass

        return None

    progress_bar = get_progress_bar()

    # ============================================================
    # GUI Events
    # ============================================================

    def process_events():

        try:
            if QApplication is not None:
                QApplication.processEvents()

        except Exception:
            pass

    # ============================================================
    # Progress
    # ============================================================

    def set_progress(
        value=None,
        text=None
    ):

        try:

            if value is not None:

                value = max(
                    0,
                    min(
                        100,
                        int(value)
                    )
                )

                if progress_bar is not None:
                    progress_bar.setValue(
                        value
                    )

            if text is not None:

                if progress_bar is not None:
                    progress_bar.setFormat(
                        str(text)
                    )

            if progress_bar is not None:
                progress_bar.show()

        except Exception:
            pass

        try:

            if progress_callback is not None:

                if value is not None:
                    progress_callback(
                        value
                    )

                elif text is not None:

                    try:
                        progress_callback(
                            None,
                            text
                        )

                    except TypeError:
                        pass

        except Exception:
            pass

        process_events()

    # ============================================================
    # Logging
    # ============================================================

    def log(message):

        try:
            print(
                str(message)
            )

        except Exception:
            pass

        try:

            if gui_instance is not None:

                append_info = getattr(
                    gui_instance,
                    "append_info",
                    None
                )

                if callable(
                    append_info
                ):

                    append_info(
                        getattr(
                            gui_instance,
                            "info_text",
                            info_widget
                        ),
                        str(message),
                        "info"
                    )

        except Exception:
            pass

    # ============================================================
    # Git Wrapper
    # ============================================================

    def run_git(
        args,
        cwd,
        check=True,
        timeout=1200
    ):

        git_executable = find_git_executable()

        if not git_executable:
            raise RuntimeError(
                tr(
                    "git_missing",
                    "Git non è stato trovato.",
                    "Git non è stato trovato."
                )
            )

        command = [
            git_executable
        ] + list(args)

        result = subprocess.run(
            command,
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout
        )

        stdout = (
            result.stdout or ""
        ).strip()

        stderr = (
            result.stderr or ""
        ).strip()

        if check and result.returncode != 0:

            detail = (
                stderr
                or stdout
                or (
                    "Comando Git non riuscito"
                    if is_de
                    else
                    "Comando Git non riuscito"
                )
            )

            raise RuntimeError(
                "git "
                + " ".join(
                    str(x)
                    for x in args
                )
                + "\n"
                + detail
            )

        return stdout

    # ============================================================
    # Repository validieren
    # ============================================================

    def validate_git_repository(
        repo_dir,
        description
    ):

        if not os.path.isdir(
            repo_dir
        ):

            raise RuntimeError(
                f"{description}: "
                "Cartella del repository mancante."
            )

        if not is_valid_git_repository(repo_dir):
            raise RuntimeError(
                f"{description}: Repository Git non valido oppure "
                "la cartella principale Git non coincide con quella di destinazione"
                f". Operazione interrotta per motivi di sicurezza:\n"
                f"{os.path.realpath(repo_dir)}"
            )

    # ============================================================
    # Lokalen HEAD ermitteln
    # ============================================================

    def get_head(repo_dir):

        return run_git(
            [
                "rev-parse",
                "HEAD"
            ],
            cwd=repo_dir,
            check=True,
            timeout=60
        ).strip()

    # ============================================================
    # Remote-Branch ermitteln
    # ============================================================

    def get_remote_branch(repo_dir):

        branch = run_git(
            [
                "symbolic-ref",
                "--short",
                "HEAD"
            ],
            cwd=repo_dir,
            check=False,
            timeout=60
        ).strip()

        if branch:
            return (
                "origin/"
                + branch
            )

        return ""

    # ============================================================
    # Ausgewählten OSCam-Emu-Branch aktualisieren
    # ============================================================

    def update_emu_repository(repo_dir, branch):
        validate_git_repository(repo_dir, "OSCam-Emu")
        branch = str(branch or "master").strip() or "master"
        run_git(["fetch", "origin", branch], cwd=repo_dir, check=True, timeout=1200)
        remote_ref = f"origin/{branch}"
        if not run_git(["rev-parse", "--verify", remote_ref], cwd=repo_dir, check=False, timeout=60).strip():
            raise RuntimeError(f"Ramo OSCam-Emu non trovato: {branch}")
        local_branch = run_git(["symbolic-ref", "--short", "HEAD"], cwd=repo_dir, check=False, timeout=60).strip()
        if local_branch == branch:
            run_git(["reset", "--hard", remote_ref], cwd=repo_dir, check=True, timeout=1200)
        else:
            exists = run_git(["show-ref", "--verify", f"refs/heads/{branch}"], cwd=repo_dir, check=False, timeout=60).strip()
            if exists:
                run_git(["checkout", branch], cwd=repo_dir, check=True, timeout=1200)
                run_git(["reset", "--hard", remote_ref], cwd=repo_dir, check=True, timeout=1200)
            else:
                run_git(["checkout", "-B", branch, remote_ref], cwd=repo_dir, check=True, timeout=1200)
        return get_head(repo_dir)

    # ============================================================
    # Repository aktualisieren
    # ============================================================

    def update_repository(
        repo_dir,
        description
    ):

        validate_git_repository(repo_dir, description)

        log(
            f"[GIT] Aggiornamento di {description}..."
        )

        run_git(
            [
                "fetch",
                "--all",
                "--prune"
            ],
            cwd=repo_dir,
            check=True,
            timeout=1200
        )

        remote_branch = (
            get_remote_branch(
                repo_dir
            )
        )

        if remote_branch:

            remote_exists = run_git(
                [
                    "rev-parse",
                    "--verify",
                    remote_branch
                ],
                cwd=repo_dir,
                check=False,
                timeout=60
            )

            if remote_exists:

                log(
                    f"[GIT] {description}: "
                    f"aggiornamento a "
                    f"{remote_branch}"
                )

                run_git(
                    [
                        "reset",
                        "--hard",
                        remote_branch
                    ],
                    cwd=repo_dir,
                    check=True,
                    timeout=1200
                )

                return

        log(
            f"[GIT] {description}: "
            "nessun ramo remoto trovato – "
            "utilizzo dell'HEAD esistente."
        )

    # ============================================================
    # EXAKTEN STREAMBOARD-MASTER-HEAD ermitteln
    #
    # WICHTIG:
    # Die Patch-Basis kommt direkt von refs/heads/master
    # des Streamboard-Servers und NICHT vom lokalen HEAD.
    # ============================================================

    def get_remote_head(
        repo_url,
        description
    ):
        """Resolve master HEAD with short timeout and automatic mirror fallback."""
        nonlocal stream_url
        log("[GIT] " + tr(
            "stream_master_head",
            "Rilevamento dell'HEAD esatto di {description} (ramo master, timeout per sorgente: 35 s)...",
            "Rilevamento dell'HEAD esatto di {description} (ramo master, timeout per sorgente: 35 s)..."
        ).format(description=description))
        git_executable = find_git_executable()
        if not git_executable:
            raise RuntimeError(tr("git_missing", "Git non è stato trovato.", "Git non è stato trovato."))

        candidates = [str(repo_url).strip()]
        try:
            from paths import STREAM_REPO_CHOICES
            candidates.extend(
                str(url).strip() for url in STREAM_REPO_CHOICES.values()
                if str(url).strip() and str(url).strip() not in candidates
            )
        except Exception:
            pass
        errors = []
        for candidate in candidates:
            try:
                result = subprocess.run(
                    [git_executable, "ls-remote", "--exit-code", candidate, "refs/heads/master"],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                    encoding="utf-8", errors="replace", timeout=15, shell=False
                )
                stdout = (result.stdout or "").strip()
                stderr = (result.stderr or "").strip()
                if result.returncode != 0:
                    raise RuntimeError(stderr or stdout or f"git ls-remote: codice di uscita {result.returncode}")
                for line in stdout.splitlines():
                    parts = line.strip().split()
                    if len(parts) >= 2 and parts[1] == "refs/heads/master" and parts[0]:
                        if candidate != stream_url:
                            stream_url = candidate
                            log(f"[GIT] Passaggio automatico alla sorgente Streamboard alternativa: {candidate}")
                        return parts[0]
                raise RuntimeError("Nessun riferimento refs/heads/master restituito")
            except Exception as exc:
                errors.append(f"{candidate}: {exc}")
                log("[GIT] " + tr(
                    "stream_source_retry",
                    "Sorgente non raggiungibile, tentativo con la sorgente successiva: {candidate} ({error})",
                    "Sorgente non raggiungibile, tentativo con la sorgente successiva: {candidate} ({error})"
                ).format(candidate=candidate, error=exc))
        raise RuntimeError(
            f"Nessuna sorgente Streamboard ha restituito un HEAD del ramo master. " + " | ".join(errors)
        )

    # ============================================================
    # Remote URL synchronisieren
    # ============================================================

    def sync_emu_origin(
        repo_dir,
        repo_url
    ):

        validate_git_repository(repo_dir, "OSCam-Emu prima della modifica del remote")

        current_origin = run_git(
            [
                "remote",
                "get-url",
                "origin"
            ],
            cwd=repo_dir,
            check=False,
            timeout=60
        ).strip()

        # --------------------------------------------------------
        # Noch kein origin
        # --------------------------------------------------------

        if not current_origin:

            log(
                "[GIT] OSCam-Emu: "
                "origin mancante – aggiunta del remote."
            )

            run_git(
                [
                    "remote",
                    "add",
                    "origin",
                    repo_url
                ],
                cwd=repo_dir,
                check=True,
                timeout=60
            )

            return

        # --------------------------------------------------------
        # URL bereits korrekt
        # --------------------------------------------------------

        if current_origin == repo_url:

            log(
                tr(
                    "log_emu_origin_correct",
                    "[GIT] Il remote origin di OSCam-Emu è già corretto:",
                    "[GIT] Il remote origin di OSCam-Emu è già corretto:"
                )
            )

            log(
                f"       {current_origin}"
            )

            return

        # --------------------------------------------------------
        # URL ändern
        # --------------------------------------------------------

        log(
            "[GIT] Modifica del remote origin di OSCam-Emu:"
        )

        log(
            f"       precedente: {current_origin}"
        )

        log(
            f"       nuovo: {repo_url}"
        )

        run_git(
            [
                "remote",
                "set-url",
                "origin",
                repo_url
            ],
            cwd=repo_dir,
            check=True,
            timeout=60
        )

    # ============================================================
    # Exakten Streamboard-Commit in EMU-Repository verfügbar machen
    #
    # Kein Merge!
    # Nur das Commit-Objekt wird geholt.
    # ============================================================

    def import_streamboard_commit(
        emu_dir,
        stream_commit
    ):
        nonlocal stream_url

        validate_git_repository(emu_dir, "OSCam-Emu prima dell'importazione di Streamboard")

        remote_name = (
            "streamboard-current"
        )

        existing_url = run_git(
            [
                "remote",
                "get-url",
                remote_name
            ],
            cwd=emu_dir,
            check=False,
            timeout=60
        ).strip()

        # Eine zuvor erfolgreich ermittelte Fallback-Quelle beibehalten.
        stream_url = str(
            stream_url or get_selected_stream_repo_url()
        ).strip()

        # --------------------------------------------------------
        # Remote anlegen / URL korrigieren
        # --------------------------------------------------------

        if not existing_url:

            log(
                tr(
                    "log_add_streamboard_remote",
                    "[GIT] Aggiunta del remote Streamboard:",
                    "[GIT] Aggiunta del remote Streamboard:"
                )
            )

            log(
                f"       {stream_url}"
            )

            run_git(
                [
                    "remote",
                    "add",
                    remote_name,
                    stream_url
                ],
                cwd=emu_dir,
                check=True,
                timeout=60
            )

        elif existing_url != stream_url:

            log(
                "[GIT] Aggiornamento del remote Streamboard:"
            )

            log(
                f"       {stream_url}"
            )

            run_git(
                [
                    "remote",
                    "set-url",
                    remote_name,
                    stream_url
                ],
                cwd=emu_dir,
                check=True,
                timeout=60
            )

        # --------------------------------------------------------
        # Exakten HEAD holen
        # --------------------------------------------------------

        log(
            tr(
                "log_fetch_streamboard_commit",
                "[GIT] Recupero del commit Streamboard esatto richiesto "
                "nel repository OSCam-Emu...",
                "[GIT] Recupero del commit Streamboard esatto richiesto "
                "nel repository OSCam-Emu..."
            )
        )

        # WICHTIG: Nicht nur HEAD holen. Bei einer manuell
        # ausgewählten älteren Streamboard-Revision muss genau
        # diese SHA als Git-Objekt im EMU-Repository vorhanden sein.
        run_git(
            [
                "fetch",
                remote_name,
                stream_commit
            ],
            cwd=emu_dir,
            check=True,
            timeout=1200
        )

        # --------------------------------------------------------
        # Prüfen, ob der gewünschte Commit vorhanden ist
        # --------------------------------------------------------

        available = run_git(
            [
                "cat-file",
                "-e",
                stream_commit + "^{commit}"
            ],
            cwd=emu_dir,
            check=False,
            timeout=60
        )

        # cat-file liefert bei Erfolg normalerweise
        # keinen Text.
        #
        # Deshalb wird zusätzlich rev-parse verwendet.

        resolved = run_git(
            [
                "rev-parse",
                "--verify",
                stream_commit + "^{commit}"
            ],
            cwd=emu_dir,
            check=False,
            timeout=60
        ).strip()

        if not resolved:

            raise RuntimeError(
                "Impossibile trovare il commit Streamboard nel "
                "repository OSCam-Emu.\n"
                f"Atteso: {stream_commit}"
            )

        if resolved != stream_commit:

            raise RuntimeError(
                "Il commit Streamboard non è stato importato correttamente:\n"
                f"Atteso: {stream_commit}\n"
                f"Trovato: {resolved}"
            )

    # ============================================================
    # OSCam-Emu Metadaten an die tatsächlich ausgewählte Repo-URL
    # anpassen. Dadurch zeigt globals.h im erzeugten Patch wirklich
    # auf das Repo, das im Tool über "Repo URL" ausgewählt wurde.
    # ============================================================

    def normalize_emu_metadata(repo_dir, repo_url):
        import re

        globals_file = os.path.join(repo_dir, "globals.h")
        if not os.path.isfile(globals_file):
            return False

        raw_url = str(repo_url or "").strip()
        if not raw_url:
            return False

        canonical = raw_url[:-4] if raw_url.lower().endswith(".git") else raw_url
        canonical = canonical.rstrip("/")

        # Bei GitHub ist die Discussions-URL eindeutig aus der gewählten
        # Repository-URL ableitbar. Für andere Hosts bleibt BOARD_URL
        # unverändert, sofern sie nicht bereits auf dieses Repo zeigt.
        board_url = None
        m = re.match(r"^(https?://github\.com/[^/]+/[^/]+)(?:/)?$", canonical, re.I)
        if m:
            board_url = m.group(1) + "/discussions"

        try:
            with open(globals_file, "r", encoding="utf-8", errors="replace", newline="") as f:
                content = f.read()
        except Exception:
            return False

        original = content
        content = re.sub(
            r'(#define\s+SCM_URL\s+)"[^"]*"',
            lambda m: m.group(1) + '"' + canonical + '"',
            content,
            count=1,
        )

        if board_url:
            content = re.sub(
                r'(#define\s+BOARD_URL\s+)"[^"]*"',
                lambda m: m.group(1) + '"' + board_url + '"',
                content,
                count=1,
            )

        if content != original:
            with open(globals_file, "w", encoding="utf-8", newline="") as f:
                f.write(content)
            log("[EMU] globals.h sincronizzato con l'URL del repository selezionato:")
            log(f"      SCM_URL  = {canonical}")
            if board_url:
                log(f"      BOARD_URL = {board_url}")
            return True

        return False


    def repair_emu_webif_tls(repo_dir, target_dir):
        """
        Stellt die zeitbegrenzte WebIF-TLS- und Request-Verarbeitung
        aus dem Streamboard-Basis-Commit im temporären Ziel-Worktree wieder her.
        Das eigentliche Repository wird nicht verändert.
        """
        import re
        import subprocess

        if not stream_commit:
            raise RuntimeError(
                "Commit di base Streamboard mancante per la correzione WebIF-TLS."
            )

        result = subprocess.run(
            [
                find_git_executable(),
                "-C", stream_dir,
                "show",
                f"{stream_commit}:module-webif.c",
            ],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=60,
        )

        if result.returncode != 0:
            raise RuntimeError(
                "Impossibile leggere la versione di base di module-webif.c:\n"
                + result.stderr.decode("utf-8", errors="replace")
            )

        base_source = result.stdout.decode("utf-8", errors="replace")

        target_file = os.path.join(target_dir, "module-webif.c")

        with open(target_file, "r", encoding="utf-8", errors="replace") as f:
            current_source = f.read()

        # ---------------------------------------------------------
        # 1. Zeitbegrenzte Hilfsfunktionen aus der Basis übernehmen
        # ---------------------------------------------------------

        helper_match = re.search(
            r"(?ms)^static int32_t webif_remaining_ms\(.*?"
            r"(?=^static int32_t readRequest\()",
            base_source,
        )

        if not helper_match:
            raise RuntimeError(
                "Funzioni ausiliarie TLS non trovate nel commit di base."
            )

        helper_block = helper_match.group(0)

        helpers_present = (
            "static int32_t webif_remaining_ms(" in current_source
            and "static int32_t webif_wait(" in current_source
            and "static int32_t webif_ssl_accept(" in current_source
        )

        # Vorhandene Hilfsfunktionen nicht doppelt einfügen.
        helper_prefix = "" if helpers_present else helper_block

        # Allineamento del parser alla nuova interfaccia Streamboard.
        check_request_pattern = re.compile(
            r"(?ms)^static int8_t check_request\([^\n]*\)\n\{.*?^\}[ \t]*(?=\n|\Z)"
        )
        base_checks = list(check_request_pattern.finditer(base_source))
        target_checks = list(check_request_pattern.finditer(current_source))

        if len(base_checks) != 1 or len(target_checks) != 1:
            raise RuntimeError(
                "Impossibile individuare univocamente check_request nella base e nella destinazione."
            )

        base_check = base_checks[0]
        target_check = target_checks[0]

        if "int32_t *frame_len" not in base_check.group(0).splitlines()[0]:
            raise RuntimeError(
                "Interfaccia Streamboard prevista per check_request non trovata."
            )

        helper_prefix = check_request_pattern.sub("", helper_prefix)
        current_source = (
            current_source[:target_check.start()]
            + base_check.group(0)
            + current_source[target_check.end():]
        )

        # ---------------------------------------------------------
        # 2. readRequest aus der Basis übernehmen.
        #    Das größere EMU-Limit von 204800 Bytes bleibt erhalten.
        # ---------------------------------------------------------

        request_match = re.search(
            r"(?ms)^static int32_t readRequest\(.*?"
            r"(?=^static int32_t process_request\()",
            base_source,
        )

        if not request_match:
            raise RuntimeError(
                "Versione di base di readRequest non trovata."
            )

        request_block = request_match.group(0)

        max_size_pattern = re.compile(
            r"(?m)^([ \t]*)(?P<qualifier>const )?int32_t max_request_size = "
            r"cfg\.http_max_request_size > 0 \? "
            r"cfg\.http_max_request_size : 102400;[ \t]*$"
        )

        def emu_max_size(match):
            indent = match.group(1)
            qualifier = match.group("qualifier") or ""
            return (
                f"{indent}#ifdef WITH_EMU\n"
                f"{indent}{qualifier}int32_t max_request_size = "
                f"cfg.http_max_request_size > 0 ? "
                f"cfg.http_max_request_size : 204800;\n"
                f"{indent}#else\n"
                f"{indent}{qualifier}int32_t max_request_size = "
                f"cfg.http_max_request_size > 0 ? "
                f"cfg.http_max_request_size : 102400;\n"
                f"{indent}#endif"
            )

        request_block, max_replacements = max_size_pattern.subn(
            emu_max_size,
            request_block,
            count=1,
        )

        if max_replacements != 1:
            raise RuntimeError(
                "Impossibile modificare in sicurezza il limite di dimensione delle richieste."
            )

        current_request_match = re.search(
            r"(?ms)^static int32_t readRequest\(.*?"
            r"(?=^static int32_t process_request\()",
            current_source,
        )

        if not current_request_match:
            raise RuntimeError(
                "Impossibile identificare univocamente la funzione readRequest corrente."
            )

        current_source = (
            current_source[:current_request_match.start()]
            + helper_prefix
            + request_block
            + current_source[current_request_match.end():]
        )

        # ---------------------------------------------------------
        # 3. Nur den TLS-Zweig von serve_process aus der Basis nehmen
        # ---------------------------------------------------------

        def extract_tls_branch(source, description):
            function_start = source.find("static void *serve_process")

            if function_start < 0:
                raise RuntimeError(
                    f"serve_process mancante in {description}."
                )

            branch_start_match = re.search(
                r"(?m)^#ifdef WITH_SSL[ \t]*\n[ \t]*if\(ssl_active\)",
                source[function_start:],
            )

            if not branch_start_match:
                raise RuntimeError(
                    f"Ramo TLS mancante in {description}."
                )

            branch_start = (
                function_start + branch_start_match.start()
            )

            branch_end_match = re.search(
                r"(?m)^[ \t]*else[ \t]*\n#endif[ \t]*\n[ \t]*\{",
                source[branch_start:],
            )

            if not branch_end_match:
                raise RuntimeError(
                    f"Fine del ramo TLS mancante in {description}."
                )

            branch_end = branch_start + branch_end_match.start()

            return branch_start, branch_end

        base_start, base_end = extract_tls_branch(
            base_source, "versione di base"
        )

        current_start, current_end = extract_tls_branch(
            current_source, "versione di destinazione"
        )

        base_tls_branch = base_source[base_start:base_end]

        current_source = (
            current_source[:current_start]
            + base_tls_branch
            + current_source[current_end:]
        )

        # ---------------------------------------------------------
        # 4. Sicherheitsprüfungen vor dem Schreiben
        # ---------------------------------------------------------

        required_markers = [
            "static int32_t webif_remaining_ms(",
            "static int32_t webif_wait(",
            "static int32_t webif_ssl_accept(",
            "SSL_get_error(ssl, rc)",
            "webif_wait(fd, err == SSL_ERROR_WANT_WRITE",
            "int32_t request_ok = -1;",
            "if(request_ok >= 0)",
        ]

        for marker in required_markers:
            if marker not in current_source:
                raise RuntimeError(
                    "Verifica non riuscita. Marcatore TLS mancante: "
                    + marker
                )

        if "poll(&pfd, 1, -1)" in current_source:
            raise RuntimeError(
                "poll() senza limite di attesa ancora presente in module-webif.c."
            )

        if "int32_t max_request_size = cfg.http_max_request_size > 0 ? cfg.http_max_request_size : 204800;" not in current_source:
            raise RuntimeError(
                "Il limite EMU delle richieste di 204800 byte non è stato mantenuto."
            )

        with open(target_file, "w", encoding="utf-8", newline="") as f:
            f.write(current_source)

        log(
            "[EMU] WebIF-TLS e gestione delle richieste corretti nella "
            "directory di lavoro temporanea di destinazione."
        )
        log(
            "[EMU] L'handshake TLS e la lettura delle richieste utilizzano "
            "nuovamente un tempo di attesa limitato."
        )
        log(
            "[EMU] Limite delle richieste EMU: 204800 byte."
        )

    def prepare_validation_target(repo_dir, emu_commit, repo_url, base_commit):
        temp_dir = tempfile.mkdtemp(prefix="oscam_patch_expected_")
        run_git(
            ["worktree", "add", "--detach", temp_dir, emu_commit],
            cwd=repo_dir, check=True, timeout=1200
        )
        try:
            repair_emu_webif_tls(repo_dir, temp_dir)
            normalize_emu_metadata(temp_dir, repo_url)

            # Conserva il banner della base Streamboard.
            banner = "oscam-emu-banner.png"

            base_banner = run_git(
                ["ls-tree", base_commit, "--", banner],
                cwd=repo_dir, check=True, timeout=60
            ).strip()

            emu_banner = run_git(
                ["ls-tree", emu_commit, "--", banner],
                cwd=repo_dir, check=True, timeout=60
            ).strip()

            if base_banner or emu_banner:
                run_git(
                    [
                        "restore",
                        "--source=" + base_commit,
                        "--staged",
                        "--worktree",
                        "--", banner
                    ],
                    cwd=temp_dir, check=True, timeout=60
                )

            return temp_dir
        except Exception:
            try:
                run_git(["worktree", "remove", "--force", temp_dir], cwd=repo_dir, check=False, timeout=1200)
            except Exception:
                pass
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise

    # ============================================================
    # Patch validieren
    # ============================================================

    def validate_patch_with_git_apply(
        repo_dir,
        patch_file,
        base_commit=None
    ):
        """
        Prüft einen Patch gegen den EXAKTEN Basis-Commit.

        Niemals gegen den zufälligen aktuellen Working Tree prüfen:
        genau das hatte zuvor den globals.h-Fehler verursacht.
        """

        log(
            tr(
                "log_check_patch_apply",
                "[PATCH] Verifica della patch con git apply --check...",
                "[PATCH] Verifica della patch con git apply --check..."
            )
        )

        validation_worktree = None

        try:
            if base_commit:
                validation_worktree = tempfile.mkdtemp(
                    prefix="oscam_patch_applycheck_"
                )

                # Das Zielverzeichnis wird von git worktree add angelegt.
                # Daher den von mkdtemp erzeugten leeren Ordner entfernen.
                shutil.rmtree(
                    validation_worktree,
                    ignore_errors=True
                )

                run_git(
                    [
                        "worktree",
                        "add",
                        "--detach",
                        validation_worktree,
                        base_commit
                    ],
                    cwd=repo_dir,
                    check=True,
                    timeout=1200
                )

                validation_cwd = validation_worktree
            else:
                validation_cwd = repo_dir

            run_git(
                [
                    "apply",
                    "--check",
                    "--index",
                    "--binary",
                    "--whitespace=nowarn",
                    patch_file
                ],
                cwd=validation_cwd,
                check=True,
                timeout=1200
            )

            if base_commit:
                log(
                    "[PATCH] git apply --check: OK "
                    + tr(
                        "log_patch_apply_check_base",
                        f"(base {base_commit})",
                        f"(base {base_commit})"
                    )
                )
            else:
                log(
                    "[PATCH] git apply --check: OK"
                )

        finally:
            if validation_worktree:
                try:
                    run_git(
                        [
                            "worktree",
                            "remove",
                            "--force",
                            validation_worktree
                        ],
                        cwd=repo_dir,
                        check=False,
                        timeout=1200
                    )
                except Exception:
                    pass

                shutil.rmtree(
                    validation_worktree,
                    ignore_errors=True
                )

                try:
                    run_git(
                        [
                            "worktree",
                            "prune"
                        ],
                        cwd=repo_dir,
                        check=False,
                        timeout=1200
                    )
                except Exception:
                    pass


    # ============================================================
    # Patch gegen Zielzustand validieren
    #
    # Streamboard Worktree wird exakt auf den
    # REMOTE-HEAD-Commit gesetzt.
    # ============================================================

    def validate_applied_patch(
        stream_repo_dir,
        stream_commit,
        emu_repo_dir,
        emu_commit,
        patch_file,
        emu_repo_url=None
    ):

        temp_worktree = None

        try:

            temp_worktree = tempfile.mkdtemp(
                prefix="oscam_patch_validate_"
            )

            log(
                (
                    "[PATCH] Creazione della directory di lavoro temporanea di validazione..."
                    if is_de
                    else "[PATCH] Creazione della directory di lavoro temporanea di validazione..."
                )
            )

            run_git(
                [
                    "worktree",
                    "add",
                    "--detach",
                    temp_worktree,
                    stream_commit
                ],
                cwd=emu_repo_dir,
                check=True,
                timeout=1200
            )

            log(
                (
                    "[PATCH] Applicazione della patch nella directory di lavoro temporanea..."
                    if is_de
                    else "[PATCH] Applicazione della patch nella directory di lavoro temporanea..."
                )
            )

            run_git(
                [
                    "apply",
                    "--index",
                    "--binary",
                    "--whitespace=nowarn",
                    patch_file
                ],
                cwd=temp_worktree,
                check=True,
                timeout=1200
            )

            # ----------------------------------------------------
            # Erwarteten Zielzustand aus dem ausgewählten OSCam-Emu-
            # Repository aufbauen. globals.h wird dabei genauso auf
            # die ausgewählte Repo-URL synchronisiert wie beim Patch.
            # ----------------------------------------------------

            expected_worktree = prepare_validation_target(
                emu_repo_dir,
                emu_commit,
                emu_repo_url,
                stream_commit
            )


            try:
                # CS_VERSION im erwarteten Zielzustand genauso
                # angleichen wie im Ziel-Worktree der Patch-Erstellung.
                stream_globals = subprocess.run(
                    [
                        find_git_executable(),
                        "show",
                        f"{stream_commit}:globals.h"
                    ],
                    cwd=emu_repo_dir,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    check=True,
                    timeout=60
                ).stdout

                version_match = re.search(
                    rb'(?m)^#define\s+CS_VERSION\s+"([^"]+)"',
                    stream_globals
                )

                if not version_match:
                    raise RuntimeError(
                        "Impossibile trovare CS_VERSION nel commit di base Streamboard "
                        "durante la validazione."
                    )

                expected_globals = os.path.join(
                    expected_worktree,
                    "globals.h"
                )

                with open(expected_globals, "rb") as f:
                    expected_data = f.read()

                expected_data, replacements = re.subn(
                    rb'(?m)^(#define\s+CS_VERSION\s+")[^"]+(")',
                    lambda m: m.group(1) + version_match.group(1) + m.group(2),
                    expected_data,
                    count=1
                )

                if replacements != 1:
                    raise RuntimeError(
                        "Impossibile sostituire CS_VERSION nel "
                        "worktree di validazione atteso."
                    )

                with open(expected_globals, "wb") as f:
                    f.write(expected_data)

                run_git(["add", "-A"], cwd=expected_worktree, check=True, timeout=1200)

                differences = run_git(
                    [
                        "diff", "--cached", "--name-status",
                        "--no-renames",
                        "--", ".",
                        ":(exclude).github/**",
                        ":(exclude).gitlab/**"
                    ],
                    cwd=temp_worktree, check=True, timeout=1200
                ).strip()

                expected_diff = run_git(
                    [
                        "diff", "--cached", "--name-status",
                        "--no-renames",
                        "--", ".",
                        ":(exclude).github/**",
                        ":(exclude).gitlab/**"
                    ],
                    cwd=expected_worktree, check=True, timeout=1200
                ).strip()

                # Robuster Vergleich über den vollständigen Tree.
                tree_a = run_git(["write-tree"], cwd=temp_worktree, check=True, timeout=1200).strip()
                tree_b = run_git(["write-tree"], cwd=expected_worktree, check=True, timeout=1200).strip()

                if tree_a != tree_b:
                    changed_files = run_git(
                        ["diff", "--no-renames", "--name-status", tree_a, tree_b],
                        cwd=emu_repo_dir, check=True, timeout=1200
                    ).strip()

                    detailed_diff = run_git(
                        ["diff", "--no-ext-diff", "--stat", tree_a, tree_b],
                        cwd=emu_repo_dir, check=True, timeout=1200
                    ).strip()

                    raise RuntimeError(
                        "La patch applicata non corrisponde allo "
                        "stato finale atteso di OSCam-Emu.\n\n"
                        f"Patch-Tree:      {tree_a}\n"
                        f"Albero atteso: {tree_b}\n\n"
                        "File differenti:\n"
                        f"{changed_files or '<nessuno>'}\n\n"
                        "Riepilogo delle modifiche:\n"
                        f"{detailed_diff or '<nessuno>'}\n\n"
                        f"Stato della patch:\n{differences or '<nessuno>'}\n\n"
                        f"Stato atteso:\n{expected_diff or '<nessuno>'}"
                    )
            finally:
                try:
                    run_git(["worktree", "remove", "--force", expected_worktree], cwd=emu_repo_dir, check=False, timeout=1200)
                except Exception:
                    pass
                shutil.rmtree(expected_worktree, ignore_errors=True)

            log(
                tr(
                    "log_patch_target_state_ok",
                    "[PATCH] Stato finale dopo la patch: OK",
                    "[PATCH] Stato finale dopo la patch: OK"
                )
            )

            return tree_a

        finally:

            # ----------------------------------------------------
            # Worktree entfernen
            # ----------------------------------------------------

            if temp_worktree:

                try:

                    run_git(
                        [
                            "worktree",
                            "remove",
                            "--force",
                            temp_worktree
                        ],
                        cwd=emu_repo_dir,
                        check=False,
                        timeout=1200
                    )

                except Exception:
                    pass

                try:

                    if os.path.isdir(
                        temp_worktree
                    ):

                        shutil.rmtree(
                            temp_worktree,
                            ignore_errors=True
                        )

                except Exception:
                    pass

                try:

                    run_git(
                        [
                            "worktree",
                            "prune"
                        ],
                        cwd=emu_repo_dir,
                        check=False,
                        timeout=1200
                    )

                except Exception:
                    pass

    # ============================================================
    # Start
    # ============================================================

    patch_work_dir = None
    try:

        set_progress(
            0,
            tr(
                "patch_start",
                "Avvio della creazione della patch... %p%",
                "Avvio della creazione della patch... %p%"
            )
        )

        # --------------------------------------------------------
        # Git prüfen
        # --------------------------------------------------------

        git_executable = find_git_executable()

        if not git_executable:

            raise RuntimeError(
                tr(
                    "git_missing",
                    "Git non è stato trovato.",
                    "Git non è stato trovato."
                )
            )

        log(
            "[GIT] Git:"
        )

        log(
            f"       {git_executable}"
        )

        set_progress(
            5,
            tr(
                "git_detected",
                "Git rilevato – %p%",
                "Git rilevato – %p%"
            )
        )

        
        # ========================================================
        # Repository-Pfade
        # ========================================================

        stream_dir = os.path.abspath(
            STREAMREPO
        )

        emu_dir = os.path.abspath(EMU_SOURCE_DIR)

        patch_file = os.path.abspath(
            PATCH_FILE
        )

        if not os.path.isdir(stream_dir):
            log(
                tr(
                    "log_streamboard_directory",
                    f"[GIT] Cartella Streamboard: {stream_dir}",
                    f"[GIT] Cartella Streamboard: {stream_dir}"
                )
            )

        log(
            tr(
                "log_emu_directory",
                f"[GIT] Cartella OSCam-Emu: {emu_dir}",
                f"[GIT] Cartella OSCam-Emu: {emu_dir}"
            )
        )

        log(
            tr(
                "log_patch_file",
                f"[PATCH] File patch: {patch_file}",
                f"[PATCH] File patch: {patch_file}"
            )
        )


        if not patch_file:

            raise RuntimeError(
                "PATCH_FILE non definito."
            )

        patch_file = os.path.abspath(
            patch_file
        )

        # ========================================================
        # EMU URL aus GUI holen
        # ========================================================

        # Die Konfigurationsfunktion war in manchen Modulvarianten nur
        # innerhalb eines anderen Funktionsblocks definiert. Deshalb hier
        # bewusst robust und lokal auflösen, damit create_patch() nicht mit
        # NameError abbricht. Die aktuelle GUI-Auswahl hat Vorrang.
        emu_repo_url = ""
        emu_repo_branch = "master"
        if gui_instance is not None:
            emu_repo_url = str(
                getattr(gui_instance, "selected_emu_repo_url", "") or
                getattr(gui_instance, "EMUREPO", "") or ""
            ).strip()
            emu_repo_branch = str(
                getattr(gui_instance, "selected_emu_repo_branch", "") or "master"
            ).strip() or "master"
        if not emu_repo_url:
            try:
                cfg = load_github_config()
                emu_repo_url = str(cfg.get("emu_repo_url", "") or "").strip()
                emu_repo_branch = str(cfg.get("emu_branch", emu_repo_branch) or emu_repo_branch).strip() or emu_repo_branch
            except Exception:
                pass
        
        if not emu_repo_url:
            # Fallback auf die Hauptkonfiguration config.json
            try:
                from paths import CONFIG_FILE

                with open(CONFIG_FILE, "r", encoding="utf-8") as handle:
                    main_cfg = json.load(handle)

                emu_repo_url = str(
                    main_cfg.get("emu_repo_url", "") or
                    main_cfg.get("EMUREPO", "") or ""
                ).strip()

            except (OSError, ValueError, TypeError):
                pass

        if not emu_repo_url:
            emu_repo_url = str(
                globals().get("SELECTED_EMU_REPO_URL", "") or
                globals().get("EMUREPO_URL", "") or ""
            ).strip()

        if not emu_repo_url:
            raise RuntimeError(
                "URL del repository OSCam-Emu non configurato. Inserirlo nella finestra di configurazione GitHub."
            )

        # Die im GUI gewählte OSCam-Emu-Repo ist immer die verbindliche
        # Quelle für Create Patch. Eine ältere gespeicherte Config darf
        # die aktuelle Auswahl niemals überschreiben.
        if gui_instance is not None:
            try:
                gui_repo_url = str(
                    getattr(gui_instance, "selected_emu_repo_url", "") or
                    getattr(gui_instance, "EMUREPO", "") or ""
                ).strip()
                if gui_repo_url:
                    emu_repo_url = gui_repo_url

                gui_branch = str(
                    getattr(gui_instance, "selected_emu_repo_branch", "") or ""
                ).strip()
                if gui_branch:
                    emu_repo_branch = gui_branch

                gui_instance.selected_emu_repo_url = emu_repo_url
                gui_instance.selected_emu_repo_branch = emu_repo_branch
            except Exception:
                pass

        # Ripristina il ramo corretto in base al repository attivo.
        repository = emu_repo_url.lower().rstrip("/")
        if repository.endswith(".git"):
            repository = repository[:-4]

        branches = {
            "https://github.com/oscam-mirror/oscam-emu": "master",
            "https://github.com/speedy005/oscam-emu": "emu-802",
        }

        emu_repo_branch = branches.get(repository, emu_repo_branch)

        if gui_instance is not None:
            gui_instance.selected_emu_repo_branch = emu_repo_branch

        log(tr(
            "log_selected_emu_repo_url",
            "[GIT] URL del repository OSCam-Emu selezionato:",
            "[GIT] URL del repository OSCam-Emu selezionato:"
        ))
        log(f"       {emu_repo_url}")
        log(
            "[GIT] " + tr(
                "selected_emu_branch",
                "Ramo OSCam-Emu selezionato: {branch}",
                "Ramo OSCam-Emu selezionato: {branch}"
            ).format(branch=emu_repo_branch)
        )

        # ========================================================
        # Streamboard Repository URL
        # ========================================================

        stream_url = get_selected_stream_repo_url()

        stream_url = str(
            stream_url
        ).strip()

        
        # ========================================================
        # Streamboard Repository
        # ========================================================

        log(tr(
            "log_streamboard_repository",
            "[GIT] Repository Streamboard:",
            "[GIT] Repository Streamboard:"
        ))
        log(f"       {stream_dir}")

        # Repository klonen, wenn es fehlt oder der Ordner leer ist.
        # Keep network waits bounded. If the configured Streamboard mirror is
        # unreachable, try the other configured OSCam source URLs automatically.
        # Erst die ausgewählte Quelle versuchen. Nur wenn sie beim
        # Klonen fehlschlägt oder nicht erreichbar ist, auf den
        # expliziten speedy005 OSCam-Git-Mirror ausweichen.
        stream_candidates = []

        def _stream_candidate_key(url):
            key = str(url).strip().lower()
            key = re.sub(r"^[a-z][a-z0-9+.-]*://", "", key)
            if key.endswith(".git"):
                key = key[:-4]
            return key.rstrip("/")

        # Die ausdrücklich ausgewählte Quelle immer zuerst versuchen.
        if stream_url:
            selected_branch = (
                "master"
                if "github.com/speedy005/oscam-git" in stream_url.lower()
                else None
            )
            stream_candidates.append((stream_url, selected_branch))

        # Bekannte Quellen nur als Fallback ergänzen.
        fallback_candidates = [
            ("https://git.streamboard.tv/common/oscam.git", None),
            ("https://github.com/speedy005/oscam-git.git", "master"),
        ]

        existing_keys = {
            _stream_candidate_key(url)
            for url, _branch in stream_candidates
        }

        for candidate_url, candidate_branch in fallback_candidates:
            candidate_key = _stream_candidate_key(candidate_url)
            if candidate_key not in existing_keys:
                stream_candidates.append((candidate_url, candidate_branch))
                existing_keys.add(candidate_key)

        last_stream_error = None
        for candidate_url, candidate_branch in stream_candidates:
            try:
                log("[GIT] " + tr(
                    "stream_source_check",
                    "Verifica della sorgente Streamboard: {url}",
                    "Verifica della sorgente Streamboard: {url}"
                ).format(url=candidate_url))
                ensure_git_repository(
                    stream_dir,
                    candidate_url,
                    description="Streamboard",
                    clone_timeout=15,
                    log=log,
                    branch=candidate_branch,
                )
                stream_url = candidate_url
                if candidate_branch == "master":
                    log("[GIT] " + tr(
                        "stream_source_alternative",
                        "Utilizzo della sorgente Streamboard alternativa: {url}",
                        "Utilizzo della sorgente Streamboard alternativa: {url}"
                    ).format(url=stream_url))
                last_stream_error = None
                break
            except Exception as exc:
                last_stream_error = exc
                log("[GIT] " + tr(
                    "stream_source_failed",
                    "Errore della sorgente Streamboard: {url} ({error})",
                    "Errore della sorgente Streamboard: {url} ({error})"
                ).format(url=candidate_url, error=exc))
        if last_stream_error is not None:
            raise RuntimeError(
                "Nessuna sorgente Streamboard configurata è raggiungibile. "
                f"Ultimo errore: {last_stream_error}"
            )

        validate_git_repository(
            stream_dir,
            "Streamboard"
        )

        set_progress(
            10,
            tr(
                "stream_prepared",
                "Streamboard preparato – %p%",
                "Streamboard preparato – %p%"
            )
        )


        # ========================================================
        # Streamboard-Basis bestimmen
        #
        # Wenn der Benutzer über "Streamboard Revision" einen
        # Commit ausgewählt hat, wird EXAKT dieser Commit verwendet.
        # Andernfalls wird weiterhin der echte Remote-HEAD verwendet.
        #
        # WICHTIG:
        # Bei einer manuellen Auswahl darf update_repository() NICHT
        # aufgerufen werden, weil es die Auswahl wieder überschreiben
        # würde.
        # ========================================================

        selected_stream_commit = getattr(
            gui_instance,
            "selected_streamboard_commit",
            None
        ) if gui_instance is not None else None

        if not selected_stream_commit:
            selected_stream_commit = globals().get(
                "SELECTED_STREAMBOARD_COMMIT"
            )

        selected_stream_commit = str(
            selected_stream_commit or ""
        ).strip().lower()

        if selected_stream_commit:

            # Die manuell ausgewaehlte Commit-Revision muss aus
            # derselben Streamboard-Quelle stammen, die jetzt
            # fuer die Patch-Erstellung verwendet wird.
            selected_stream_repo_url = getattr(
                gui_instance,
                "selected_streamboard_commit_repo_url",
                None
            ) if gui_instance is not None else None

            if not selected_stream_repo_url:
                selected_stream_repo_url = globals().get(
                    "SELECTED_STREAMBOARD_COMMIT_REPO_URL"
                )

            def normalize_stream_repo_url(value):
                raw = str(value or "").strip()
                if not raw:
                    return ""

                raw = re.sub(
                    r"^[a-z][a-z0-9+.-]*://",
                    "",
                    raw,
                    flags=re.I
                )

                if raw.startswith("git@"):
                    raw = raw[4:]
                elif "@" in raw.split("/", 1)[0]:
                    raw = raw.split("@", 1)[1]

                if ":" in raw.split("/", 1)[0]:
                    host, repo_path = raw.split(":", 1)
                    raw = host + "/" + repo_path

                raw = raw.split("?", 1)[0].split("#", 1)[0]
                host, separator, repo_path = raw.partition("/")

                host = host.lower()
                repo_path = repo_path.rstrip("/")

                if repo_path.lower().endswith(".git"):
                    repo_path = repo_path[:-4]

                if (
                    host in ("git.streamboard.tv", "git.streamboard.info")
                    and repo_path == "common/oscam"
                ):
                    host = "git.streamboard.info"

                return host + ("/" + repo_path if separator else "")

            selected_source = normalize_stream_repo_url(
                selected_stream_repo_url
            )
            actual_source = normalize_stream_repo_url(stream_url)

            if not selected_source:
                raise RuntimeError(
                    "La provenienza della revisione "
                    "Streamboard selezionata manualmente è sconosciuta. "
                    "Selezionare nuovamente la revisione."
                )

            if selected_source != actual_source:
                raise RuntimeError(
                    "La revisione Streamboard selezionata proviene "
                    "da un repository differente.\n"
                    f"Sorgente selezionata: {selected_stream_repo_url}\n"
                    f"Sorgente corrente:   {stream_url}\n"
                    "Selezionare la stessa sorgente Streamboard "
                    "e ricaricare la revisione."
                )

            log(
                "[STREAMBOARD] Corrispondenza del repository della "
                "revisione manuale verificata correttamente."
            )

            if not re.fullmatch(
                r"[0-9a-f]{40}",
                selected_stream_commit
            ):
                raise RuntimeError(
                    "La revisione Streamboard selezionata non è uno "
                    "SHA Git valido di 40 caratteri."
                )

            stream_commit = selected_stream_commit

            log(
                "[STREAMBOARD] Revisione di base selezionata manualmente:"
            )

            log(
                f"             {stream_commit}"
            )

            # Exakten Commit lokal sicherstellen.
            local_stream_commit = run_git(
                [
                    "rev-parse",
                    "--verify",
                    stream_commit + "^{commit}"
                ],
                cwd=stream_dir,
                check=False,
                timeout=60
            ).strip()

            if local_stream_commit != stream_commit:

                log(
                    "[GIT] La revisione selezionata non è ancora "
                    "disponibile localmente – recupero direttamente da Streamboard."
                )

                run_git(
                    [
                        "fetch",
                        stream_url,
                        stream_commit
                    ],
                    cwd=stream_dir,
                    check=True,
                    timeout=120
                )

                local_stream_commit = run_git(
                    [
                        "rev-parse",
                        "--verify",
                        stream_commit + "^{commit}"
                    ],
                    cwd=stream_dir,
                    check=False,
                    timeout=60
                ).strip()

            if local_stream_commit != stream_commit:
                raise RuntimeError(
                    "Impossibile rendere disponibile localmente "
                    "la revisione Streamboard selezionata.\n"
                    f"Selezione: {stream_commit}\n"
                    f"Locale:   {local_stream_commit or '<non trovato>'}"
                )

            # Sicherstellen, dass der ausgewählte Zustand weiterhin
            # ausgecheckt ist. Es wird KEIN reset --hard und KEIN clean
            # ausgeführt.
            checked_out = run_git(
                [
                    "rev-parse",
                    "HEAD"
                ],
                cwd=stream_dir,
                check=False,
                timeout=60
            ).strip()

            if checked_out != stream_commit:
                run_git(
                    [
                        "checkout",
                        "--detach",
                        stream_commit
                    ],
                    cwd=stream_dir,
                    check=True,
                    timeout=1200
                )

            log(
                "[STREAMBOARD] Utilizzo del commit selezionato come "
                "base della patch – nessun ripiego sull'HEAD remoto."
            )

        else:

            # Keine manuelle Auswahl: den echten Streamboard Remote-HEAD
            # direkt vom Server ermitteln.
            # Avoid an unbounded full fetch before testing mirrors. Resolve the
            # exact remote SHA first; the code below fetches that exact commit.
            stream_commit = get_remote_head(
                stream_url,
                "Streamboard"
            )

            log(
                tr(
                "log_streamboard_remote_head",
                "[STREAMBOARD] HEAD remoto esatto:",
                "[STREAMBOARD] HEAD remoto esatto:"
            )
            )

            log(
                f"             {stream_commit}"
            )

            local_stream_commit = run_git(
                [
                    "rev-parse",
                    "--verify",
                    stream_commit + "^{commit}"
                ],
                cwd=stream_dir,
                check=False,
                timeout=60
            ).strip()

            if local_stream_commit != stream_commit:

                log(
                    "[GIT] " + tr(
                        "stream_head_missing",
                        "L'HEAD remoto esatto di Streamboard non è ancora disponibile localmente.",
                        "L'HEAD remoto esatto di Streamboard non è ancora disponibile localmente."
                    )
                )

                run_git(
                    [
                        "fetch",
                        stream_url,
                        stream_commit
                    ],
                    cwd=stream_dir,
                    check=True,
                    timeout=120
                )

                local_stream_commit = run_git(
                    [
                        "rev-parse",
                        "--verify",
                        stream_commit + "^{commit}"
                    ],
                    cwd=stream_dir,
                    check=False,
                    timeout=60
                ).strip()

            if local_stream_commit != stream_commit:

                raise RuntimeError(
                    "Impossibile rendere disponibile localmente "
                    "l'HEAD remoto esatto di Streamboard.\n"
                    f"Remote-HEAD: {stream_commit}\n"
                    f"Locale:       {local_stream_commit or '<non trovato>'}"
                )

        # Automatischen Streamboard-HEAD auf echten Quellcode pruefen.
        # Manche Mirrors enthalten kuenstliche Commits, deren Baum
        # nur oscam-emu.patch enthaelt. Diese werden uebersprungen.
        if not selected_stream_commit:
            log("[STREAMBOARD] Verifica della cronologia dei commit per individuare il codice sorgente effettivo...")

            history_result = subprocess.run(
                [
                    find_git_executable(),
                    "-C", stream_dir,
                    "rev-list",
                    "--first-parent",
                    stream_commit,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=False,
                timeout=120,
            )

            if history_result.returncode != 0:
                raise RuntimeError(
                    "Impossibile leggere la cronologia dei commit Streamboard: "
                    + (history_result.stderr or "")
                )

            source_commit = None
            skipped_commits = 0

            for candidate in history_result.stdout.splitlines():
                candidate = candidate.strip()
                if not candidate:
                    continue

                has_required_files = True
                for required_file in ("module-webif.c", "globals.h"):
                    check_result = subprocess.run(
                        [
                            find_git_executable(),
                            "-C", stream_dir,
                            "cat-file",
                            "-e",
                            f"{candidate}:{required_file}",
                        ],
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        check=False,
                        timeout=30,
                    )
                    if check_result.returncode != 0:
                        has_required_files = False
                        break

                if has_required_files:
                    source_commit = candidate
                    break

                skipped_commits += 1

            if not source_commit:
                raise RuntimeError(
                    "Nessun commit Streamboard contenente il codice sorgente effettivo trovato. "
                    "La cronologia non contiene alcun commit con "
                    "module-webif.c und globals.h."
                )

            if source_commit != stream_commit:
                log("[STREAMBOARD] Commit artificiali contenenti la patch ignorati: "
                    + str(skipped_commits))
                log("[STREAMBOARD] Utilizzo dell'ultimo commit contenente il codice sorgente effettivo: "
                    + source_commit)
                stream_commit = source_commit
            else:
                log("[STREAMBOARD] L'HEAD remoto contiene già il codice sorgente effettivo.")

        set_progress(
            25,
            tr(
                "stream_updated",
                "Base Streamboard pronta – %p%",
                "Base Streamboard pronta – %p%"
            )
        )

        # ========================================================
        # OSCam-Emu Repository
        # ========================================================

        log(
            tr(
                "log_emu_repository",
                "[GIT] Repository OSCam-Emu:",
                "[GIT] Repository OSCam-Emu:"
            )
        )

        log(
            f"       {emu_dir}"
        )

        # --------------------------------------------------------
        # Repository erzeugen, falls nicht vorhanden
        # --------------------------------------------------------

        if not os.path.isdir(emu_dir):
            log(tr(
                "log_emu_repo_missing",
                "[GIT] Repository OSCam-Emu mancante – clonazione...",
                "[GIT] Repository OSCam-Emu mancante – clonazione..."
            ))
        else:
            log("[GIT] Verifica della cartella OSCam-Emu esistente...")

        # Immer prüfen: Ein existierender Ordner ist nicht automatisch ein
        # Git-Repository. ensure_git_repository meldet nicht-leere ungültige
        # Ordner sicher, ohne Nutzerdaten automatisch zu löschen.
        ensure_git_repository(
            emu_dir,
            emu_repo_url,
            description="sorgente originale OSCam-Emu",
            clone_timeout=120
        )

        validate_git_repository(
            emu_dir,
            "OSCam-Emu"
        )

        # --------------------------------------------------------
        # URL aus GUI übernehmen
        # --------------------------------------------------------

        sync_emu_origin(
            emu_dir,
            emu_repo_url
        )

        set_progress(
            30,
            tr(
                "emu_repo_prepared",
                "Repository OSCam-Emu preparato – %p%",
                "Repository OSCam-Emu preparato – %p%"
            )
        )

        # ========================================================
        # OSCam-Emu-Basis bestimmen
        #
        # Wenn über "OSCam-Emu Revision" ein Commit ausgewählt wurde,
        # wird EXAKT dieser Commit verwendet. Andernfalls bleibt das
        # bisherige Branch-Verhalten unverändert.
        # ========================================================

        selected_emu_commit = None

        if gui_instance is not None:
            selected_emu_commit = getattr(
                gui_instance,
                "selected_emu_commit",
                None
            )

        if not selected_emu_commit:
            selected_emu_commit = globals().get(
                "SELECTED_EMU_COMMIT"
            )

        selected_emu_commit = str(
            selected_emu_commit or ""
        ).strip().lower()

        # Eine gespeicherte Revision gehört immer zu genau der Repo-URL,
        # aus der sie ausgewählt wurde. Nach einem Wechsel über den
        # "Repo URL"-Button wird deshalb niemals eine alte SHA verwendet.
        selected_emu_commit_repo_url = ""
        if gui_instance is not None:
            selected_emu_commit_repo_url = str(
                getattr(gui_instance, "selected_emu_commit_repo_url", "") or ""
            ).strip()
        if not selected_emu_commit_repo_url:
            selected_emu_commit_repo_url = str(
                globals().get("SELECTED_EMU_COMMIT_REPO_URL", "") or ""
            ).strip()

        if selected_emu_commit and selected_emu_commit_repo_url:
            if selected_emu_commit_repo_url.rstrip("/") != emu_repo_url.rstrip("/"):
                log(
                    "[OSCAM-EMU] La revisione memorizzata appartiene a un "
                    "altro URL del repository – selezione annullata.\n"
                )
                selected_emu_commit = ""
                if gui_instance is not None:
                    gui_instance.selected_emu_commit = None
                    gui_instance.selected_emu_commit_repo_url = ""
                globals()["SELECTED_EMU_COMMIT"] = ""
                globals()["SELECTED_EMU_COMMIT_REPO_URL"] = ""

        if selected_emu_commit:
            if not re.fullmatch(
                r"[0-9a-f]{40}",
                selected_emu_commit
            ):
                raise RuntimeError(
                    "La revisione OSCam-Emu selezionata non è uno "
                    "SHA Git valido di 40 caratteri."
                )

            log("[OSCAM-EMU] Utilizzo della revisione di base selezionata manualmente:")
            log(f"             {selected_emu_commit}")

            local_emu_commit = run_git(
                [
                    "rev-parse",
                    "--verify",
                    selected_emu_commit + "^{commit}"
                ],
                cwd=emu_dir,
                check=False,
                timeout=60
            ).strip()

            if local_emu_commit != selected_emu_commit:
                run_git(
                    [
                        "fetch",
                        "origin",
                        selected_emu_commit
                    ],
                    cwd=emu_dir,
                    check=True,
                    timeout=1200
                )

                local_emu_commit = run_git(
                    [
                        "rev-parse",
                        "--verify",
                        selected_emu_commit + "^{commit}"
                    ],
                    cwd=emu_dir,
                    check=False,
                    timeout=60
                ).strip()

            if local_emu_commit != selected_emu_commit:
                raise RuntimeError(
                    "Impossibile rendere disponibile localmente "
                    "la revisione OSCam-Emu selezionata."
                )

            checked_out_emu = run_git(
                [
                    "rev-parse",
                    "HEAD"
                ],
                cwd=emu_dir,
                check=False,
                timeout=60
            ).strip()

            if checked_out_emu != selected_emu_commit:
                run_git(
                    [
                        "checkout",
                        "--detach",
                        selected_emu_commit
                    ],
                    cwd=emu_dir,
                    check=True,
                    timeout=1200
                )

            emu_commit = selected_emu_commit

        else:
            # Keine manuelle OSCam-Emu-Auswahl:
            # immer den aktuellen Stand des über "Repo URL" gewählten
            # Repositories/Branches verwenden. Damit ist Create Patch
            # niemals von einer alten lokalen Revision abhängig.
            log(
                tr(
                    "log_no_fixed_revision",
                    "[OSCAM-EMU] Nessuna revisione fissa selezionata – "
                    "utilizzo dello stato corrente del repository attivo.",
                    "[OSCAM-EMU] Nessuna revisione fissa selezionata – "
                    "utilizzo dello stato corrente del repository attivo."
                )
            )
            emu_commit = update_emu_repository(
                emu_dir,
                emu_repo_branch
            )

        log(
            "[OSCAM-EMU] Commit:"
        )

        log(
            f"             {emu_commit}"
        )

        # Die URL-Normalisierung erfolgt weiter unten ausschließlich in
        # einem temporären Ziel-Worktree. Das eigentliche OSCam-Emu-Repo
        # bleibt dadurch sauber und der Patch bekommt nur die beabsichtigte
        # Metadatenänderung.

        set_progress(
            40,
            tr(
                "emu_updated",
                "OSCam-Emu aggiornato – %p%",
                "OSCam-Emu aggiornato – %p%"
            )
        )

        # ========================================================
        # Alten Patch sichern
        # ========================================================

        # Generazione separata dalla patch precedente.
        import tempfile as patch_tempfile

        published_patch_file = patch_file
        patch_work_dir = patch_tempfile.mkdtemp(
            prefix=".oscam-patch-",
            dir=os.path.dirname(published_patch_file)
        )
        patch_file = os.path.join(
            patch_work_dir,
            os.path.basename(published_patch_file)
        )

        # ========================================================
        # Exakten Streamboard Commit im EMU-Repo verfügbar machen
        # ========================================================

        log(
            tr(
                "log_import_streamboard_head",
                "[GIT] Importazione dell'esatto "
                "HEAD remoto Streamboard "
                "nel repository OSCam-Emu...",
                "[GIT] Importazione dell'esatto HEAD remoto Streamboard "
                "nel repository OSCam-Emu..."
            )
        )

        import_streamboard_commit(
            emu_dir,
            stream_commit
        )

        set_progress(
            50,
            tr(
                "stream_commit_imported",
                "Commit Streamboard esatto disponibile – %p%",
                "Commit Streamboard esatto disponibile – %p%"
            )
        )

        # ========================================================
        # Sicherheitsprüfung der Commit-Objekte
        # ========================================================

        stream_commit_verified = run_git(
            [
                "rev-parse",
                "--verify",
                stream_commit + "^{commit}"
            ],
            cwd=emu_dir,
            check=True,
            timeout=60
        ).strip()

        emu_commit_verified = run_git(
            [
                "rev-parse",
                "--verify",
                emu_commit + "^{commit}"
            ],
            cwd=emu_dir,
            check=True,
            timeout=60
        ).strip()

        if stream_commit_verified != stream_commit:

            raise RuntimeError(
                "Impossibile verificare con esattezza "
                "il commit Streamboard.\n"
                f"Atteso: {stream_commit}\n"
                f"Trovato: {stream_commit_verified}"
            )

        if emu_commit_verified != emu_commit:

            raise RuntimeError(
                "Impossibile verificare il commit OSCam-Emu."
            )

        # ========================================================
        # WICHTIGE ZUSATZPRÜFUNG
        #
        # Sicherstellen, dass der Commit im Streamboard-Repository
        # und im EMU-Repository identisch ist.
        # ========================================================

        stream_commit_in_stream_repo = run_git(
            [
                "rev-parse",
                "--verify",
                stream_commit + "^{commit}"
            ],
            cwd=stream_dir,
            check=True,
            timeout=60
        ).strip()

        if stream_commit_in_stream_repo != stream_commit:

            raise RuntimeError(
                "Il commit Streamboard nel "
                "repository Streamboard locale non coincide con "
                "l'HEAD remoto rilevato.\n"
                f"Remote-HEAD: {stream_commit}\n"
                f"Locale:      {stream_commit_in_stream_repo}"
            )

        # ========================================================
        # Patch erzeugen
        #
        # Basis:
        #     EXAKTER Streamboard Remote-HEAD
        #
        # Ziel:
        #     EXAKTER OSCam-Emu HEAD
        #
        # Kein Merge!
        # ========================================================

        # Integrazione verificata dei sorgenti prima della creazione della patch.
        import json as integration_json
        from pathlib import Path as IntegrationPath
        from oscam_source_integration import (
            integrate_source,
            integrate_with_reference,
            NoVerifiedCommonHistory
        )

        # Selezione automatica di un'installazione Git compatibile.
        from git_manager import (
            find_compatible_git,
            check_git_capabilities
        )

        selected_emu_source_commit = emu_commit
        git_exe = find_compatible_git()
        git_info = check_git_capabilities(git_exe)

        log("[GIT] Eseguibile selezionato: " + git_exe)
        log("[GIT] Versione: " + git_info["version"])
        log("[GIT] Funzionalità di integrazione verificate.")

        def integration_git(*args):
            result = subprocess.run(
                [git_exe, *args],
                cwd=emu_dir,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=1200
            )
            if result.returncode:
                raise RuntimeError(result.stdout + result.stderr)
            return result.stdout.strip()

        def canonical_repo(url):
            url = url.strip().rstrip("/")
            if url.endswith(".git"):
                url = url[:-4]
            return url

        try:
            integration = integrate_source(
                emu_dir, stream_commit, emu_commit,
                git=git_exe
            )
        except NoVerifiedCommonHistory:
            reference_file = (
                IntegrationPath(__file__).resolve().parent
                / "oscam_source_references.json"
            )

            references = integration_json.loads(
                reference_file.read_text(encoding="utf-8")
            )

            if references.get("schema_version") != 1:
                raise RuntimeError(
                    "Schema dei riferimenti sorgente sconosciuto."
                )

            matches = [
                entry for entry in references["references"]
                if canonical_repo(entry["emu_repository"])
                == canonical_repo(emu_repo_url)
                and entry["emu_commit"] == emu_commit
            ]

            if len(matches) != 1:
                raise RuntimeError(
                    "Nessun riferimento EMU verificato e univoco disponibile."
                )

            reference = matches[0]

            integration_git(
                "fetch", "--no-tags",
                reference["reference_repository"],
                reference["reference_commit"]
            )

            actual_base = integration_git(
                "merge-base", "--all",
                reference["reference_commit"],
                stream_commit
            )

            if actual_base != reference["verified_stream_base"]:
                raise RuntimeError(
                    "La base del riferimento verificato non coincide."
                )

            integration = integrate_with_reference(
                emu_dir,
                stream_commit,
                emu_commit,
                reference["reference_commit"],
                reference["emu_commit"],
                git=git_exe
            )

        integration_modes = {
            "already-integrated": "Sorgenti già integrati",
            "three-way-merge": "Unione Git a tre vie",
            "verified-reference-merge": "Unione con riferimento verificato"
        }

        log("[INTEGRAZIONE] Modalità: " + integration_modes.get(
            integration["mode"], integration["mode"]
        ))
        log("[INTEGRAZIONE] Base: " + integration["base"])
        log("[INTEGRAZIONE] Albero Git: " + integration["tree"])

        for integration_note in integration.get("notes", []):
            log("[INTEGRAZIONE] " + integration_note)

        if integration["mode"] != "already-integrated":
            emu_commit = integration_git(
                "-c", "user.name=OSCam Patch Manager",
                "-c", "user.email=integration@example.invalid",
                "commit-tree", integration["tree"],
                "-p", selected_emu_source_commit,
                "-p", stream_commit,
                "-m", "Integrazione dei sorgenti OSCam selezionati"
            )

            if integration_git(
                "rev-parse", emu_commit + "^{tree}"
            ) != integration["tree"]:
                raise RuntimeError(
                    "L'albero Git integrato non corrisponde."
                )

        log("[INTEGRAZIONE] Commit di destinazione: " + emu_commit)

        log(
            tr(
                "log_create_raw_patch",
                "[PATCH] Creazione della patch grezza:",
                "[PATCH] Creazione della patch grezza:"
            )
        )

        log(
            tr(
                "log_patch_base",
                f"        Base        : {stream_commit}",
                f"        Base        : {stream_commit}"
            )
        )

        log(
            tr(
                "log_patch_target",
                f"        Destinazione: {emu_commit}",
                f"        Destinazione: {emu_commit}"
            )
        )

        log(
            tr(
                "log_patch_mode",
                "        Modalità    : git diff --binary --full-index",
                "        Modalità    : git diff --binary --full-index"
            )
        )

        target_worktree_for_patch = None

        try:
            # Exakten OSCam-Emu-Zielcommit auschecken und NUR dort die
            # beabsichtigten SCM_URL/BOARD_URL-Anpassungen durchführen.
            # Damit ist der Patch reproduzierbar: Basis = stream_commit,
            # Ziel = emu_commit plus genau diese Metadatenänderung.
            target_worktree_for_patch = prepare_validation_target(
                emu_dir,
                emu_commit,
                emu_repo_url,
                stream_commit
            )

            log(
                tr(
                    "log_target_worktree_prepared",
                    "[PATCH] Directory di lavoro temporanea di destinazione preparata correttamente:",
                    "[PATCH] Directory di lavoro temporanea di destinazione preparata correttamente:"
                )
            )
            log(
                f"        {target_worktree_for_patch}"
            )

            # ========================================================
            # OSCAM-VERSION VOM STREAMBOARD-BASIS-COMMIT ÜBERNEHMEN
            # ========================================================

            stream_globals = subprocess.run(
                [
                    find_git_executable(),
                    "show",
                    f"{stream_commit}:globals.h"
                ],
                cwd=stream_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=True,
                timeout=60
            ).stdout

            version_match = re.search(
                rb'(?m)^#define\s+CS_VERSION\s+"([^"]+)"',
                stream_globals
            )

            if not version_match:
                raise RuntimeError(
                    "Impossibile trovare CS_VERSION in globals.h "
                    "del commit di base Streamboard."
                )

            stream_version = version_match.group(1)

            globals_file = os.path.join(
                target_worktree_for_patch,
                "globals.h"
            )

            with open(globals_file, "rb") as f:
                globals_data = f.read()

            globals_data, replacements = re.subn(
                rb'(?m)^(#define\s+CS_VERSION\s+")[^"]+(")',
                lambda m: m.group(1) + stream_version + m.group(2),
                globals_data,
                count=1
            )

            if replacements != 1:
                raise RuntimeError(
                    "Impossibile sostituire univocamente CS_VERSION nel "
                    "directory di lavoro temporanea di destinazione Emu."
                )

            with open(globals_file, "wb") as f:
                f.write(globals_data)

            log(
                f"[PATCH] Versione OSCam acquisita: "
                f"{stream_version.decode('ascii')}"
            )

            git_executable = find_git_executable()

            # Diff gegen den exakten Basis-Commit und den vorbereiteten
            # Ziel-Working-Tree. Die Metadatenänderung bleibt Bestandteil
            # des Patches, ohne den echten OSCam-Emu-Checkout zu verändern.
            result = subprocess.run(
                [
                    git_executable,
                    "diff",
                    "--binary",
                    "--full-index",
                    stream_commit,
                    "--"
                ],
                cwd=target_worktree_for_patch,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
                timeout=1200
            )

            patch_bytes = result.stdout or b""

            # Binär-Patches niemals über Text-Encoding schreiben.
            with open(patch_file, "wb") as binary_patch_output:
                binary_patch_output.write(patch_bytes)

            stderr = (
                result.stderr or b""
            ).decode("utf-8", errors="replace").strip()

        finally:
            if target_worktree_for_patch:
                try:
                    run_git(
                        [
                            "worktree",
                            "remove",
                            "--force",
                            target_worktree_for_patch
                        ],
                        cwd=emu_dir,
                        check=False,
                        timeout=1200
                    )
                except Exception:
                    pass

                shutil.rmtree(
                    target_worktree_for_patch,
                    ignore_errors=True
                )

                try:
                    run_git(
                        ["worktree", "prune"],
                        cwd=emu_dir,
                        check=False,
                        timeout=1200
                    )
                except Exception:
                    pass

        if result.returncode != 0:

            raise RuntimeError(
                "git diff non ha potuto generare la patch.\n"
                + (
                    stderr
                    if stderr
                    else
                    "Errore Git sconosciuto."
                )
            )

        if not os.path.isfile(
            patch_file
        ):

            raise RuntimeError(
                "File patch non generato."
            )

        raw_size = os.path.getsize(
            patch_file
        )

        if raw_size <= 0:

            raise RuntimeError(
                "La patch generata è vuota."
            )

        log(
            tr(
                "log_raw_patch_created",
                "[PATCH] Patch grezza generata:",
                "[PATCH] Patch grezza generata:"
            )
        )

        log(
            f"        {raw_size:,} byte"
            .replace(",", ".")
        )

        # ========================================================
        # Roh-Patch validieren
        # ========================================================

        validate_patch_with_git_apply(
            stream_dir,
            patch_file,
            base_commit=stream_commit
        )

        set_progress(
            65,
            tr(
                "patch_created",
                "Patch generata – %p%",
                "Patch generata – %p%"
            )
        )

        
        
        # ========================================================
        # Header erzeugen – ohne Kommentarzeichen (#)
        # ========================================================

        header_function = globals().get("get_patch_header")

        if not callable(header_function):
            raise RuntimeError(
                "La funzione get_patch_header() non è disponibile."
            )

        patch_header = header_function(
            streamboard_repo=stream_dir,
            emu_repo=emu_dir,
            lang=(
                getattr(gui_instance, "LANG", "de")
                if gui_instance is not None
                else "de"
            ),
            modifier=PATCH_MODIFIER,
            streamboard_commit=stream_commit,
            emu_commit=emu_commit,
        )

        if not patch_header or not str(patch_header).strip():
            raise RuntimeError(
                "get_patch_header() ha restituito un'intestazione vuota."
            )

        # Bereits vorhandene Header-Zeilen übernehmen.
        # Führende Kommentarzeichen werden entfernt.
        header_lines = []

        for line in str(patch_header).splitlines():
            line = line.strip()
            line = re.sub(r"^#+\s*", "", line)

            if line:
                header_lines.append(line)

        # Commit- und Repository-Informationen ergänzen.
        # Vorhandene Einträge werden nicht doppelt hinzugefügt.
        extra_header = [
            ("patch base commit:", stream_commit),
            ("patch target commit:", selected_emu_source_commit),
            ("patch integration commit:", emu_commit),
            ("patch integration base:", integration["base"]),
            ("patch integration tree:", integration["tree"]),
            ("patch streamboard url:", stream_url),
            ("patch emu repository url:", emu_repo_url),
            ("patch emu branch:", emu_repo_branch),
        ]

        for key, value in extra_header:
            prefix = key.lower()
            header_lines = [
                line for line in header_lines
                if not line.lower().startswith(prefix)
            ]
            header_lines.append(f"{key} {value}")

        patch_header = "\n".join(header_lines)


        # ========================================================
        # Patch-Body lesen
        # ========================================================

        if not os.path.isfile(patch_file):
            raise RuntimeError(
                "Il file patch non è stato generato oppure non esiste:\n"
                f"{patch_file}\n\n"
                "Verificare che entrambi i repository Git siano stati "
                "clonati correttamente e che la creazione della patch sia terminata."
            )

        with open(
            patch_file,
            "r",
            encoding="utf-8",
            errors="replace",
            newline="",
        ) as patch_input:
            patch_body = patch_input.read()

        if not patch_body.strip():
            raise RuntimeError(
                "Il contenuto della patch generata è vuoto."
            )

        # ========================================================
        # Finalen Patch schreiben
        # ========================================================

        final_patch = (
            patch_header
            + "\n\n"
            + patch_body.lstrip("\r\n")
        )

        with open(
            patch_file,
            "w",
            encoding="utf-8",
            newline="",
        ) as patch_output:
            patch_output.write(final_patch)

        log(tr(
            "log_patch_header_inserted",
            "[PATCH] Intestazione inserita.",
            "[PATCH] Intestazione inserita."
        ))
        log(
            tr(
                "log_patch_header",
                "[PATCH] Intestazione della patch:",
                "[PATCH] Intestazione della patch:"
            )
        )
        for line in header_lines:
            log(line)

        # ========================================================
        # Finalen Patch erneut validieren
        # ========================================================

        validate_patch_with_git_apply(
            stream_dir,
            patch_file,
            base_commit=stream_commit,
        )

        set_progress(
            80,
            tr(
                "patch_validated",
                "Patch verificata – %p%",
                "Patch verificata – %p%",
            ),
        )

        # ========================================================
        # Vollständige Zustandsprüfung
        #
        # Streamboard Remote-HEAD + Patch = OSCam-Emu Zielzustand
        # ========================================================

        log(
            tr(
                "log_check_applied_patch",
                "[PATCH] Verifica della patch applicata rispetto allo stato finale di OSCam-Emu...",
                "[PATCH] Verifica della patch applicata rispetto allo stato finale di OSCam-Emu..."
            )
        )

        validated_patch_tree = validate_applied_patch(
            stream_dir,
            stream_commit,
            emu_dir,
            emu_commit,
            patch_file,
            emu_repo_url,
        )

        if not re.fullmatch(r"[0-9a-f]{40}", validated_patch_tree):
            raise RuntimeError("Albero Git validato non valido.")

        with open(patch_file, "rb") as handle:
            final_patch_data = handle.read()

        body_match = re.search(rb"(?m)^diff --git ", final_patch_data)

        if not body_match:
            raise RuntimeError("Corpo della patch non trovato.")

        header = final_patch_data[:body_match.start()]
        body = final_patch_data[body_match.start():]

        if b"patch validated tree:" in header:
            raise RuntimeError("Intestazione dell'albero validato duplicata.")

        header_nl = b"\r\n" if b"\r\n" in header else b"\n"

        final_patch_data = (
            header.rstrip(b"\r\n")
            + header_nl
            + b"patch validated tree: "
            + validated_patch_tree.encode("ascii")
            + header_nl * 2
            + body
        )

        verified_lines = [
            line for line in final_patch_data.split(b"diff --git ", 1)[0].splitlines()
            if line.startswith(b"patch validated tree: ")
        ]

        if verified_lines != [
            b"patch validated tree: " + validated_patch_tree.encode("ascii")
        ]:
            raise RuntimeError(
                "Scrittura dell'intestazione dell'albero validato non riuscita."
            )

        final_patch_tmp = str(patch_file) + ".validated.tmp"

        with open(final_patch_tmp, "wb") as handle:
            handle.write(final_patch_data)

        if os.path.isfile(published_patch_file):
            backup_patch = published_patch_file + ".alt"
            staged_backup = patch_file + ".alt"

            shutil.copy2(published_patch_file, staged_backup)
            os.replace(staged_backup, backup_patch)

            log("[PATCH] Patch precedente salvata: " + backup_patch)

        os.replace(final_patch_tmp, published_patch_file)
        patch_file = published_patch_file

        log("[PATCH] Albero Git di destinazione validato: " + validated_patch_tree)

        set_progress(
            90,
            tr(
                "patch_final_validated",
                "Validazione finale della patch completata – %p%",
                "Validazione finale della patch completata – %p%",
            ),
        )

        # ========================================================
        # Endgröße
        # ========================================================

        final_size = os.path.getsize(patch_file)

        # ========================================================
        # Erfolg
        # ========================================================

        log("")
        log("========================================")
        log(
            tr(
                "patch_created_success",
                "PATCH CREATA CORRETTAMENTE",
                "PATCH CREATA CORRETTAMENTE"
            )
        )
        log("========================================")
        log(f"HEAD remoto Streamboard: {stream_commit}")
        log(f"Commit OSCam-Emu:        {emu_commit}")

        # ========================================================
        # Patch-Größe anzeigen
        # ========================================================

        size_kb = final_size / 1024

        log(
            f"📦 Dimensione della patch: {size_kb:,.2f} KB"
            .replace(",", "X").replace(".", ",").replace("X", ".")
        )

        # Revisions-Buttons auf der eigentlichen GUI aktualisieren
        if gui_instance is not None:
            try:
                actual_gui = getattr(
                    gui_instance,
                    "_gui",
                    gui_instance
                )

                actual_gui.display_streamboard_commit = stream_commit
                actual_gui.display_emu_commit = emu_commit
                actual_gui.update_revision_button_labels()

            except Exception as exc:
                log(
                    "[GUI] Impossibile aggiornare "
                    f"la visualizzazione delle revisioni: {exc}"
                )

        
        # ========================================================
        # Erfolgssound – Windows + Linux
        # ========================================================

        play_patch_sound("success")

        # Achievement unabhängig von der GUI und thread-sicher registrieren.
        try:
            from achievement_system import record_event
            record_event("patch_created", "Patch creata correttamente")
        except Exception as achievement_error:
            log(f"[ACHIEVEMENT] Registrazione non riuscita: {achievement_error}")

        return True

    # ============================================================
    # Fehlerbehandlung
    # ============================================================

    except Exception as exc:

        error_text = str(exc).strip()

        if not error_text:
            error_text = tr(
                "unknown_error",
                "Errore sconosciuto.",
                "Errore sconosciuto."
            )

        log("")
        log("========================================")
        log("ERRORE PATCH")
        log("========================================")
        log(error_text)
        log("========================================")

        set_progress(
            0,
            "❌ " + tr(
                "patch_error",
                "Errore durante la creazione della patch",
                "Errore durante la creazione della patch"
            )
        )

        # ========================================================
        # Fehler-Sound – Windows + Linux
        # ========================================================

        play_patch_sound("error")

        # ========================================================
        # Fehler ins Info-Fenster
        # ========================================================

        try:
            if gui_instance is not None:
                append_info = getattr(
                    gui_instance,
                    "append_info",
                    None
                )

                if callable(append_info):
                    append_info(
                        getattr(
                            gui_instance,
                            "info_text",
                            info_widget
                        ),
                        "❌ " + error_text,
                        "error"
                    )

        except Exception:
            pass

        return False
    finally:
        if patch_work_dir is not None:
            shutil.rmtree(patch_work_dir, ignore_errors=True)

def play_cross_platform_sound(sound_type="success"):
    """Play a notification sound on Windows or Linux, best-effort."""
    from sound_utils import sound_effects_enabled

    if not sound_effects_enabled():
        return

    import os
    import sys
    import shutil
    import subprocess

    sound_type = str(sound_type or "success").strip().lower()
    if sound_type not in ("start", "success", "error"):
        sound_type = "success"

    if sys.platform == "win32":
        try:
            import winsound
            flags = {
                "start": winsound.MB_ICONASTERISK,
                "success": winsound.MB_OK,
                "error": winsound.MB_ICONHAND,
            }
            winsound.MessageBeep(flags[sound_type])
            return True
        except Exception:
            pass

    base_dir = os.path.dirname(os.path.abspath(__file__))
    own_sounds = {
        "start": ("boot.wav", "glitch.wav"),
        "success": ("success.wav", "boot.wav"),
        "error": ("error.wav", "glitch.wav"),
    }

    # Prefer the application's own sounds on Linux.
    players = ("paplay", "pw-play", "aplay", "ffplay")
    for filename in own_sounds[sound_type]:
        sound_path = os.path.join(base_dir, "sounds", filename)
        if not os.path.isfile(sound_path):
            continue

        for player in players:
            executable = shutil.which(player)
            if not executable:
                continue
            try:
                command = [executable, sound_path]
                if player == "ffplay":
                    command = [
                        executable, "-nodisp", "-autoexit",
                        "-loglevel", "quiet", sound_path
                    ]
                subprocess.Popen(
                    command,
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                return True
            except Exception:
                continue

    # Fall back to desktop notification sounds if no project sound works.
    sound_names = {
        "start": ("message-new-instant.oga", "complete.oga"),
        "success": ("complete.oga", "complete.wav"),
        "error": ("dialog-error.oga", "dialog-warning.oga"),
    }[sound_type]

    sound_dirs = (
        "/usr/share/sounds/freedesktop/stereo",
        "/usr/share/sounds/gnome/default/alerts",
        "/usr/share/sounds",
        os.path.expanduser("~/.local/share/sounds"),
    )

    for sound_dir in sound_dirs:
        for filename in sound_names:
            sound_path = os.path.join(sound_dir, filename)
            if not os.path.isfile(sound_path):
                continue
            for player in players:
                executable = shutil.which(player)
                if not executable:
                    continue
                try:
                    command = [executable, sound_path]
                    if player == "ffplay":
                        command = [
                            executable, "-nodisp", "-autoexit",
                            "-loglevel", "quiet", sound_path
                        ]
                    subprocess.Popen(
                        command,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    return True
                except Exception:
                    continue

    return False


# ===================== backup_old_patch =====================

def backup_old_patch(
    self,
    make_backup=True,
    info_widget=None,
    progress_callback=None
):
    """
    Sichert den bisher im eingestellten Patch-Ordner vorhandenen
    Patch als:

        alt_oscam-emu.patch

    und kopiert anschließend den aktuell erzeugten Patch:

        PATCH_FILE

    als:

        oscam-emu.patch

    in den eingestellten Patch-Ordner.

    Jeder Kopiervorgang wird anschließend physisch überprüft.
    """

    # ---------------------------------------------------------
    # FINAL LABEL VERSTECKEN
    # ---------------------------------------------------------
    if hasattr(self, "hide_final_label"):
        try:
            self.hide_final_label()
        except Exception:
            pass

    import os
    import shutil
    import re

    try:
        import winsound
    except Exception:
        winsound = None

    from PyQt6.QtWidgets import (
        QTextEdit,
        QApplication,
    )
    from PyQt6.QtCore import QTimer

    # ---------------------------------------------------------
    # WIDGET / SPRACHE / PROGRESS
    # ---------------------------------------------------------
    widget = (
        info_widget
        if isinstance(info_widget, QTextEdit)
        else getattr(self, "info_text", None)
    )

    lang = getattr(
        self,
        "LANG",
        "de"
    ).lower()

    is_de = lang == "de"

    pbar = getattr(
        self,
        "progress_bar",
        None
    )

    # ---------------------------------------------------------
    # PROGRESSBAR STYLE
    # ---------------------------------------------------------
    STYLE_TEMPLATE = """
        QProgressBar {{
            border: 2px solid #444444;
            border-radius: 8px;
            background-color: #0A0A0A;
            color: black;
            text-align: center;
            font-weight: 900;
            font-size: 20px;
            min-height: 35px;
        }}

        QProgressBar::chunk {{
            background-color: {chunk_color};
            border-radius: 6px;
        }}
    """

    RAINBOW_GRADIENT = (
        "qlineargradient("
        "spread:pad, "
        "x1:0, y1:0, "
        "x2:1, y2:0, "
        "stop:0 #FF00FF, "
        "stop:0.5 #00FFFF, "
        "stop:1 #39FF14"
        ")"
    )

    # ---------------------------------------------------------
    # PROGRESS SETZEN
    # ---------------------------------------------------------
    def set_progress(value, text=None):
        if pbar:
            try:
                pbar.setStyleSheet(
                    STYLE_TEMPLATE.format(
                        chunk_color=RAINBOW_GRADIENT
                    )
                )

                pbar.setValue(int(value))

                if text is not None:
                    pbar.setFormat(str(text))

                pbar.show()

            except Exception:
                pass

        if progress_callback:
            try:
                progress_callback(int(value))
                QApplication.processEvents()
            except Exception:
                pass

    # ---------------------------------------------------------
    # PROGRESS FERTIG
    # ---------------------------------------------------------
    def finalize_pbar(text, visible_seconds=3):
        if not pbar:
            return

        try:
            pbar.setStyleSheet(
                STYLE_TEMPLATE.format(
                    chunk_color=RAINBOW_GRADIENT
                )
            )

            pbar.setValue(100)
            pbar.setFormat(text)
            pbar.show()

            QTimer.singleShot(
                visible_seconds * 1000,
                lambda: pbar.setStyleSheet(
                    STYLE_TEMPLATE.format(
                        chunk_color="transparent"
                    )
                )
            )

            QTimer.singleShot(
                visible_seconds * 1000,
                lambda: pbar.setValue(0)
            )

        except Exception:
            pass

    # ---------------------------------------------------------
    # LOG
    # ---------------------------------------------------------
    def log(text_key, level="info", **kwargs):
        template = (
            TEXTS
            .get(lang, {})
            .get(text_key, text_key)
        )

        try:
            text = template.format(**kwargs)
        except Exception:
            text = text_key

        if isinstance(widget, QTextEdit):
            try:
                self.append_info(
                    widget,
                    text,
                    level
                )
            except Exception:
                try:
                    widget.append(str(text))
                except Exception:
                    pass

    # ---------------------------------------------------------
    # FEHLER-HILFSFUNKTION
    # ---------------------------------------------------------
    def fail(message):
        print(
            f"[BACKUP OLD PATCH] FEHLER: {message}",
            flush=True
        )

        log(
            "patch_failed",
            "error",
            path=str(message)
        )

        is_it = str(getattr(self, "LANG", "de")).lower().startswith("it")

        widget = getattr(self, "info_text", None)
        if widget is not None:
            try:
                self.append_info(widget, str(message), "error")
            except Exception:
                widget.append(str(message))

        finalize_pbar(
            "❌ Errore!" if is_it else
            "❌ Fehler!" if is_de else "❌ Error!"
        )

        # ---------------------------------------------------------
        # FEHLERSOUND – WINDOWS UND LINUX
        # ---------------------------------------------------------
        play_cross_platform_sound("error")

        return False

    # ---------------------------------------------------------
    # START
    # ---------------------------------------------------------
    print(
        "[BACKUP OLD PATCH] START",
        flush=True
    )

    # ---------------------------------------------------------
    # STARTSOUND – WINDOWS UND LINUX
    # ---------------------------------------------------------
    play_cross_platform_sound("start")

    set_progress(
        10,
        "Vorbereiten..."
        if is_de
        else "Preparing..."
    )

    log(
        "backup_old_start",
        "info"
    )

    # ---------------------------------------------------------
    # AKTUELL ERZEUGTEN PATCH ERMITTELN
    # ---------------------------------------------------------
    new_patch = globals().get(
        "PATCH_FILE"
    )

    if not new_patch:
        return fail(
            "PATCH_FILE non è definito."
            if is_de
            else
            "PATCH_FILE is not defined."
        )

    new_patch = os.path.abspath(
        str(new_patch)
    )

    print(
        "[BACKUP OLD PATCH] Quelle:",
        flush=True
    )

    print(
        f"  {new_patch}",
        flush=True
    )

    # ---------------------------------------------------------
    # QUELLDATEI PRÜFEN
    # ---------------------------------------------------------
    if not os.path.isfile(new_patch):
        return fail(
            (
                "Nessuna patch disponibile. Crea o carica una patch "
                "prima di procedere con Backup/Rinnova S3.\n"
                f"File mancante: {new_patch}"
            )
            if str(getattr(self, "LANG", "de")).lower().startswith("it")
            else (
                f"Der aktuelle Patch wurde nicht gefunden:\n{new_patch}"
                if is_de else
                f"Patch corrente non trovata:\n{new_patch}"
            )
        )

    try:
        new_patch_size = os.path.getsize(new_patch)
    except Exception as exc:
        return fail(
            f"Größe des aktuellen Patches konnte nicht ermittelt "
            f"werden:\n{exc}"
        )

    if new_patch_size <= 0:
        return fail(
            f"Der aktuelle Patch ist leer:\n{new_patch}"
        )

    print(
        "[BACKUP OLD PATCH] Quellgröße:",
        f"{new_patch_size:,} Bytes".replace(",", "."),
        flush=True
    )

    # ---------------------------------------------------------
    # EINGESTELLTEN PATCH-ORDNER ERMITTELN
    # ---------------------------------------------------------
    target_dir = None

    # ---------------------------------------------------------
    # 1. GUI-ATTRIBUTE
    # ---------------------------------------------------------
    possible_attrs = (
        "OLD_PATCH_DIR",
        "old_patch_dir",
        "PATCH_DIR",
        "patch_dir",
        "OLD_PATCH_PATH",
        "old_patch_path",
    )

    for attr_name in possible_attrs:

        value = getattr(
            self,
            attr_name,
            None
        )

        if not value:
            continue

        value = str(value).strip()

        if not value:
            continue

        if os.path.splitext(value)[1].lower() == ".patch":
            value = os.path.dirname(value)

        target_dir = value

        print(
            "[BACKUP OLD PATCH] "
            f"Cartella di destinazione da self.{attr_name}: "
            f"{target_dir}",
            flush=True
        )

        break

    # ---------------------------------------------------------
    # 2. CURRENT_CONFIG
    # ---------------------------------------------------------
    if not target_dir:

        config = getattr(
            self,
            "current_config",
            None
        )

        if isinstance(config, dict):

            possible_keys = (
                "old_patch_dir",
                "OLD_PATCH_DIR",
                "patch_dir",
                "PATCH_DIR",
                "old_patch_path",
                "OLD_PATCH_PATH",
            )

            for key in possible_keys:

                value = config.get(key)

                if not value:
                    continue

                value = str(value).strip()

                if not value:
                    continue

                if os.path.splitext(value)[1].lower() == ".patch":
                    value = os.path.dirname(value)

                target_dir = value

                print(
                    "[BACKUP OLD PATCH] "
                    f"Cartella di destinazione dalla configurazione['{key}']: "
                    f"{target_dir}",
                    flush=True
                )

                break

    # ---------------------------------------------------------
    # 3. OLD_PATCH_FILE ALS FALLBACK
    # ---------------------------------------------------------
    if not target_dir:

        existing_old_patch = getattr(
            self,
            "OLD_PATCH_FILE",
            globals().get("OLD_PATCH_FILE")
        )

        if existing_old_patch:

            existing_old_patch = os.path.abspath(
                str(existing_old_patch)
            )

            target_dir = os.path.dirname(
                existing_old_patch
            )

            print(
                "[BACKUP OLD PATCH] "
                "Cartella di destinazione dal file OLD_PATCH_FILE esistente: "
                f"{target_dir}",
                flush=True
            )

    # ---------------------------------------------------------
    # KEIN ZIELORDNER
    # ---------------------------------------------------------
    if not target_dir:
        return fail(
            "Nessuna cartella di destinazione della patch configurata."
        )

    # ---------------------------------------------------------
    # ZIELORDNER ABSOLUT MACHEN
    # ---------------------------------------------------------
    target_dir = os.path.abspath(
        os.path.expanduser(
            target_dir
        )
    )

    # ---------------------------------------------------------
    # FESTE DATEINAMEN
    # ---------------------------------------------------------
    old_patch = os.path.join(
        target_dir,
        "oscam-emu.patch"
    )

    alt_patch = os.path.join(
        target_dir,
        "oscam-emu.patch.alt"
    )

    # ---------------------------------------------------------
    # ATTRIBUTE AKTUALISIEREN
    # ---------------------------------------------------------
    self.OLD_PATCH_DIR = target_dir
    self.OLD_PATCH_FILE = old_patch
    self.ALT_PATCH_FILE = alt_patch

    # ---------------------------------------------------------
    # AUSGABE
    # ---------------------------------------------------------
    print(
        "[BACKUP PATCH PRECEDENTE] Destinazione:",
        flush=True
    )

    print(
        f"  {target_dir}",
        flush=True
    )

    print(
        "[BACKUP OLD PATCH] Ziel-Patch:",
        flush=True
    )

    print(
        f"  {old_patch}",
        flush=True
    )

    print(
        "[BACKUP OLD PATCH] Backup-Datei:",
        flush=True
    )

    print(
        f"  {alt_patch}",
        flush=True
    )

    # ---------------------------------------------------------
    # ZIELORDNER ERSTELLEN
    # ---------------------------------------------------------
    try:

        os.makedirs(
            target_dir,
            exist_ok=True
        )

    except Exception as exc:
        return fail(
            f"Impossibile creare la cartella di destinazione:\n{exc}"
        )

    if not os.path.isdir(target_dir):
        return fail(
            f"La cartella di destinazione non esiste:\n{target_dir}"
        )

    # ---------------------------------------------------------
    # PATCH PRÜFEN
    # ---------------------------------------------------------
    set_progress(
        25,
        "Patch prüfen..."
        if is_de
        else "Checking patch..."
    )

    # ---------------------------------------------------------
    # ALTEN PATCH SICHERN
    # ---------------------------------------------------------
    set_progress(
        40,
        "Alten Patch sichern..."
        if is_de
        else "Backing up old patch..."
    )

    if make_backup and os.path.isfile(old_patch):

        try:

            old_patch_size = os.path.getsize(
                old_patch
            )

            print(
                "[BACKUP OLD PATCH] Alter Patch gefunden:",
                flush=True
            )

            print(
                f"  {old_patch}",
                flush=True
            )

            print(
                "[BACKUP OLD PATCH] Größe:",
                f"{old_patch_size:,} Bytes".replace(",", "."),
                flush=True
            )

            # -------------------------------------------------
            # KOPIEREN
            # -------------------------------------------------
            shutil.copy2(
                old_patch,
                alt_patch
            )

            # -------------------------------------------------
            # WICHTIG:
            # BACKUP PHYSISCH ÜBERPRÜFEN
            # -------------------------------------------------
            if not os.path.isfile(alt_patch):
                return fail(
                    "Backup wurde angeblich erstellt, "
                    "aber die Zieldatei existiert nicht:\n"
                    f"{alt_patch}"
                )

            backup_size = os.path.getsize(
                alt_patch
            )

            if backup_size != old_patch_size:
                return fail(
                    "Backup wurde erstellt, aber die "
                    "Dateigröße stimmt nicht überein.\n\n"
                    f"Quelle:\n"
                    f"{old_patch}\n"
                    f"{old_patch_size:,} Bytes\n\n"
                    f"Backup:\n"
                    f"{alt_patch}\n"
                    f"{backup_size:,} Bytes"
                    .replace(",", ".")
                )

            print(
                "[BACKUP OLD PATCH] "
                "Backup physisch verifiziert:",
                flush=True
            )

            print(
                f"  {alt_patch}",
                flush=True
            )

            print(
                "[BACKUP OLD PATCH] Backup-Größe:",
                f"{backup_size:,} Bytes".replace(",", "."),
                flush=True
            )

            # Erst JETZT Erfolg melden
            log(
                "backup_done",
                "success",
                path=alt_patch
            )

        except Exception as exc:

            print(
                "[BACKUP OLD PATCH] "
                f"Backup fehlgeschlagen: {exc}",
                flush=True
            )

            return fail(
                f"Backup konnte nicht erstellt werden:\n{exc}"
            )

    else:

        print(
            "[BACKUP OLD PATCH] "
            f"Keine alte Patch-Datei gefunden: {old_patch}",
            flush=True
        )

        log(
            "no_old_patch",
            "info"
        )

    # ---------------------------------------------------------
    # NEUEN PATCH INSTALLIEREN
    # ---------------------------------------------------------
    set_progress(
        65,
        "Neuen Patch installieren..."
        if is_de
        else "Installing new patch..."
    )

    try:

        # Falls Quelle und Ziel dieselbe Datei sind,
        # ist kein Kopieren notwendig.
        source_real = os.path.realpath(
            new_patch
        )

        target_real = os.path.realpath(
            old_patch
        )

        if source_real == target_real:

            print(
                "[BACKUP OLD PATCH] "
                "Quelle und Ziel sind identisch.",
                flush=True
            )

        else:

            shutil.copy2(
                new_patch,
                old_patch
            )

        # -----------------------------------------------------
        # NEUEN PATCH PHYSISCH ÜBERPRÜFEN
        # -----------------------------------------------------
        if not os.path.isfile(old_patch):
            return fail(
                "Der neue Patch wurde kopiert, "
                "aber die Zieldatei existiert nicht:\n"
                f"{old_patch}"
            )

        installed_size = os.path.getsize(
            old_patch
        )

        if installed_size != new_patch_size:
            return fail(
                "Der neue Patch wurde kopiert, "
                "aber die Dateigröße stimmt nicht überein.\n\n"
                f"Quelle:\n"
                f"{new_patch}\n"
                f"{new_patch_size:,} Bytes\n\n"
                f"Ziel:\n"
                f"{old_patch}\n"
                f"{installed_size:,} Bytes"
                .replace(",", ".")
            )

        print(
            "[BACKUP OLD PATCH] "
            "Neuer Patch physisch verifiziert:",
            flush=True
        )

        print(
            f"  {old_patch}",
            flush=True
        )

        print(
            "[BACKUP OLD PATCH] Größe:",
            f"{installed_size:,} Bytes".replace(",", "."),
            flush=True
        )

        set_progress(
            90,
            "Patch installiert..."
            if is_de
            else "Patch installed..."
        )

    except Exception as exc:

        print(
            "[BACKUP OLD PATCH] "
            f"Kopieren fehlgeschlagen: {exc}",
            flush=True
        )

        return fail(
            f"Neuer Patch konnte nicht installiert werden:\n{exc}"
        )

    # ---------------------------------------------------------
    # VERSION AUS HEADER LESEN
    # ---------------------------------------------------------
    patch_version = "???"

    try:

        with open(
            old_patch,
            "r",
            encoding="utf-8",
            errors="ignore"
        ) as handle:

            content = handle.read(2000)

        match = re.search(
            r"(?im)^\s*patch\s+version\s*:\s*(.+?)\s*$",
            content
        )

        if match:
            patch_version = (
                match.group(1)
                .strip()
            )

    except Exception as exc:

        print(
            "[BACKUP OLD PATCH] "
            f"Version konnte nicht gelesen werden: {exc}",
            flush=True
        )

    # ---------------------------------------------------------
    # ABSOLUTE ERFOLGSPRÜFUNG
    # ---------------------------------------------------------
    print(
        "",
        flush=True
    )

    print(
        "[BACKUP OLD PATCH] =============================",
        flush=True
    )

    print(
        "[BACKUP OLD PATCH] DATEI-CHECK:",
        flush=True
    )

    print(
        f"  Destinazione     : {target_dir}",
        flush=True
    )

    print(
        f"  Neuer Patch      : {old_patch}",
        flush=True
    )

    print(
        f"  Neuer Patch da?  : {os.path.isfile(old_patch)}",
        flush=True
    )

    print(
        f"  Neuer Patch Größe: "
        f"{os.path.getsize(old_patch):,} Bytes"
        .replace(",", "."),
        flush=True
    )

    print(
        f"  Backup           : {alt_patch}",
        flush=True
    )

    print(
        f"  Backup vorhanden?: "
        f"{os.path.isfile(alt_patch)}",
        flush=True
    )

    if os.path.isfile(alt_patch):
        print(
            f"  Backup Größe     : "
            f"{os.path.getsize(alt_patch):,} Bytes"
            .replace(",", "."),
            flush=True
        )

    print(
        "[BACKUP OLD PATCH] =============================",
        flush=True
    )

    # ---------------------------------------------------------
    # ERFOLGSMELDUNG
    # ---------------------------------------------------------
    log(
        "new_patch_installed",
        "success",
        path=(
            f"{old_patch} "
            f"(v: {patch_version})"
        )
    )

    # ---------------------------------------------------------
    # ERFOLGSSOUND – WINDOWS UND LINUX
    # ---------------------------------------------------------
    play_cross_platform_sound("success")

    

    # ---------------------------------------------------------
    # FERTIG
    # ---------------------------------------------------------
    finalize_pbar(
        "✅ Patch fertig!"
        if is_de
        else "✅ Patch done!"
    )

    print(
        "[BACKUP OLD PATCH] ERFOLGREICH",
        flush=True
    )

    print(
        "[BACKUP OLD PATCH] "
        f"Alte Datei -> {alt_patch}",
        flush=True
    )

    print(
        "[BACKUP OLD PATCH] "
        f"Neue Datei -> {old_patch}",
        flush=True
    )

    return True

def add_patch_header(
    patch_file,
    streamboard_repo,
    streamboard_commit,
    modified_by=None
):
    """
    Fügt den OSCam-Emu Patch-Header oben in PATCH_FILE ein.

    Der eigentliche Git-Diff bleibt unverändert.

    Format:

        patch version: 2.26.07-11966-802 (5905109e)
        patch date: 2026-08-01 06:43:54 UTC (+00:00)
        patch modified by speedy005 (01/08/2026)

        diff --git ...
    """

    import os
    import datetime

    # ============================================================
    # Patch prüfen
    # ============================================================

    if not os.path.isfile(patch_file):
        raise RuntimeError(
            "File patch non trovato:\n"
            f"{patch_file}"
        )

    # ============================================================
    # Streamboard-Version
    # ============================================================

    version = "unbekannt"

    version_func = globals().get(
        "get_streamboard_version"
    )

    if callable(version_func):

        try:
            version = version_func()

        except Exception:
            version = "unbekannt"

    if not version:
        version = "unbekannt"

    version = str(version).strip()

    # ============================================================
    # Commit
    # ============================================================

    commit_short = "unbekannt"

    git_func = globals().get(
        "git_command"
    )

    if not callable(git_func):
        git_func = globals().get(
            "_git_command"
        )

    if callable(git_func):

        try:

            result = git_func(
                [
                    "rev-parse",
                    "--short=8",
                    streamboard_commit
                ],
                cwd=streamboard_repo
            )

            commit_short = (
                getattr(
                    result,
                    "stdout",
                    ""
                )
                or ""
            ).strip()

        except Exception:
            pass

    # ============================================================
    # Commit-Datum
    # ============================================================

    commit_date = None

    if callable(git_func):

        try:

            result = git_func(
                [
                    "show",
                    "-s",
                    "--format=%cI",
                    streamboard_commit
                ],
                cwd=streamboard_repo
            )

            raw_date = (
                getattr(
                    result,
                    "stdout",
                    ""
                )
                or ""
            ).strip()

            if raw_date:

                dt = datetime.datetime.fromisoformat(
                    raw_date.replace(
                        "Z",
                        "+00:00"
                    )
                )

                # UTC erzwingen
                dt_utc = dt.astimezone(
                    datetime.timezone.utc
                )

                commit_date = (
                    dt_utc.strftime(
                        "%Y-%m-%d %H:%M:%S UTC"
                    )
                    + " (+00:00)"
                )

        except Exception:
            commit_date = None

    if not commit_date:

        dt_utc = datetime.datetime.now(
            datetime.timezone.utc
        )

        commit_date = (
            dt_utc.strftime(
                "%Y-%m-%d %H:%M:%S UTC"
            )
            + " (+00:00)"
        )

    # ============================================================
    # Bearbeiter
    # ============================================================

    if not modified_by:

        cfg_func = globals().get(
            "load_github_config"
        )

        if callable(cfg_func):

            try:

                cfg = cfg_func() or {}

                modified_by = (
                    cfg.get("user_name")
                    or cfg.get("username")
                    or "speedy005"
                )

            except Exception:

                modified_by = "speedy005"

        else:

            modified_by = "speedy005"

    modified_by = str(
        modified_by
    ).strip()

    # ============================================================
    # Patch lesen
    # ============================================================

    with open(
        patch_file,
        "r",
        encoding="utf-8",
        errors="replace"
    ) as f:

        patch_content = f.read()

    # ============================================================
    # Bereits vorhandenen Header entfernen
    #
    # Dadurch entstehen bei wiederholtem Erstellen keine
    # doppelten Header.
    # ============================================================

    lines = patch_content.splitlines(
        keepends=True
    )

    while (
        lines
        and not lines[0].strip()
    ):
        lines.pop(0)

    if (
        len(lines) >= 3
        and lines[0].lower().startswith(
            "patch version:"
        )
        and lines[1].lower().startswith(
            "patch date:"
        )
        and lines[2].lower().startswith(
            "patch modified by"
        )
    ):

        lines = lines[3:]

        while (
            lines
            and not lines[0].strip()
        ):
            lines.pop(0)

        patch_content = "".join(
            lines
        )

    # ============================================================
    # Header
    # ============================================================

    today = datetime.datetime.now().strftime(
        "%d/%m/%Y"
    )

    header = (
        f"patch version: {version} "
        f"({commit_short})\n"
        f"patch date: {commit_date}\n"
        f"patch modified by {modified_by} "
        f"({today})\n"
        f"\n"
    )

    # ============================================================
    # Patch schreiben
    # ============================================================

    with open(
        patch_file,
        "w",
        encoding="utf-8",
        newline="\n"
    ) as f:

        f.write(header)
        f.write(patch_content)

    return header.strip()



def _sync_validated_emu_upload_repo(source_dir, target_dir):
    """Übernimmt ein validiertes Git-Repository transaktionssicher."""
    source_dir = os.path.abspath(source_dir)
    target_dir = os.path.abspath(target_dir)

    if not os.path.isdir(source_dir):
        raise RuntimeError(f"Sorgente di sincronizzazione mancante: {source_dir}")

    if not os.path.exists(os.path.join(source_dir, ".git")):
        raise RuntimeError("Die Synchronisierungsquelle besitzt kein Git-Repository.")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    staging = target_dir + ".sync-tmp-" + stamp
    backup = target_dir + ".backup-" + stamp

    def head(path):
        result = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=path,
            capture_output=True,
            text=True,
            check=True,
            timeout=60,
        )
        return result.stdout.strip()

    source_head = head(source_dir)

    if os.path.exists(staging) or os.path.exists(backup):
        raise RuntimeError("Synchronisierungs-Ziel oder Backup existiert bereits.")

    moved_old = False

    try:
        shutil.copytree(source_dir, staging, symlinks=True)

        if not os.path.exists(os.path.join(staging, ".git")):
            raise RuntimeError("Cartella .git mancante nella copia temporanea.")

        if head(staging) != source_head:
            raise RuntimeError("HEAD Git della copia temporanea non corrispondente.")

        if os.path.exists(target_dir):
            os.replace(target_dir, backup)
            moved_old = True

        try:
            os.replace(staging, target_dir)
        except Exception:
            if moved_old and os.path.exists(backup):
                os.replace(backup, target_dir)
                moved_old = False
            raise

        if head(target_dir) != source_head:
            failed = target_dir + ".failed-" + stamp
            os.replace(target_dir, failed)
            if moved_old and os.path.exists(backup):
                os.replace(backup, target_dir)
                moved_old = False
            raise RuntimeError("HEAD Git non corrispondente dopo il trasferimento.")

        return source_head, backup if moved_old else ""

    except Exception:
        if os.path.exists(staging):
            shutil.rmtree(staging, ignore_errors=True)
        if moved_old and os.path.exists(backup) and not os.path.exists(target_dir):
            os.replace(backup, target_dir)
        raise


def patch_oscam_emu_git(
    gui_instance=None,
    info_widget=None,
    progress_callback=None
):
    """Mantiene protetta l'interfaccia durante le operazioni Git."""
    from PyQt6.QtCore import QObject, QEvent, QThread
    from PyQt6.QtWidgets import QApplication, QWidget

    app = QApplication.instance()

    if (
        app is None
        or QThread.currentThread() != app.thread()
        or not isinstance(gui_instance, QWidget)
    ):
        return _patch_oscam_emu_git_impl(
            gui_instance, info_widget, progress_callback
        )

    window = gui_instance.window()

    if getattr(window, "_oscam_patch_in_progress", False):
        return False

    class CloseGuard(QObject):
        def eventFilter(self, obj, event):
            if event.type() == QEvent.Type.Close:
                event.ignore()
                return True
            return super().eventFilter(obj, event)

    guard = CloseGuard(window)
    was_enabled = window.isEnabled()

    window._oscam_patch_in_progress = True
    window.installEventFilter(guard)

    try:
        window.setEnabled(False)

        return _patch_oscam_emu_git_impl(
            gui_instance, info_widget, progress_callback
        )
    finally:
        window.removeEventFilter(guard)
        window.setEnabled(was_enabled)
        window._oscam_patch_in_progress = False
        guard.deleteLater()


def _patch_oscam_emu_git_impl(
    gui_instance=None,
    info_widget=None,
    progress_callback=None
):
    """
    Klont das aktuelle Streamboard-OSCam, wendet den
    oscam-emu.patch an und übernimmt das fertige Git-
    Repository nach PATCHED_EMU_GIT_DIR.

    Die Fortschrittsanzeige läuft von 0 bis 100 %.

    Bei erfolgreichem Abschluss wird in der Progressbar
    ausschließlich der TEXTS-Eintrag

        patch_emu_git_success

    angezeigt.
    """

    from PyQt6.QtWidgets import QTextEdit, QApplication

    import os
    import shutil
    import subprocess
    import stat
    import time

    # ============================================================
    # GUI
    # ============================================================

    gui = gui_instance

    if gui and hasattr(gui, "hide_final_label"):
        try:
            gui.hide_final_label()
        except Exception:
            pass

    widget = (
        info_widget
        if isinstance(info_widget, QTextEdit)
        else getattr(gui, "info_text", None)
    )

    pbar = getattr(
        gui,
        "progress_bar",
        None
    )

    # ============================================================
    # SPRACHE
    # ============================================================

    lang = "de"

    try:
        lang = str(
            getattr(
                gui,
                "LANG",
                "de"
            )
        ).lower().strip()[:2]
    except Exception:
        lang = "de"

    if lang not in ("it", "de", "en"):
        lang = "it"

    # ============================================================
    # TEXTS
    # ============================================================

    from translations import TEXTS

    def tr(key, fallback_de, fallback_en=None):
        """
        Liest Texte aus TEXTS.

        Beispiel:
            TEXTS["de"]["patch_emu_git_success"]
        """

        if fallback_en is None:
            fallback_en = fallback_de

        try:
            language_dict = TEXTS.get(
                lang,
                {}
            )

            if isinstance(
                language_dict,
                dict
            ):
                value = language_dict.get(
                    key
                )

                if value:
                    return str(value)

        except Exception:
            pass

        return (
            fallback_en
            if lang == "en"
            else fallback_de
        )

    # ============================================================
    # PROGRESSBAR STYLE
    # ============================================================

    STYLE_BASE = """
        QProgressBar {{
            border: 2px solid #444444;
            border-radius: 8px;
            background-color: #0A0A0A;
            color: {text_color};
            text-align: center;
            font-weight: 900;
            font-size: 20px;
            min-height: 35px;
        }}

        QProgressBar::chunk {{
            background: {chunk_color};
            border-radius: 6px;
        }}
    """

    RAINBOW_GRADIENT = (
        "qlineargradient("
        "spread:pad, "
        "x1:0, y1:0, "
        "x2:1, y2:0, "
        "stop:0 #FF00FF, "
        "stop:0.5 #00FFFF, "
        "stop:1 #39FF14)"
    )

    ERROR_GRADIENT = (
        "qlineargradient("
        "spread:pad, "
        "x1:0, y1:0, "
        "x2:1, y2:0, "
        "stop:0 #800000, "
        "stop:1 #FF0000)"
    )

    # ============================================================
    # PROGRESS SETZEN
    # ============================================================

    def update_progress(
        value,
        text=None,
        error=False
    ):
        """
        Aktualisiert ausschließlich die Progressbar.

        Wichtig:
        Bei 100 % wird der übergebene Text als Abschlussmeldung
        angezeigt und nicht wieder überschrieben.
        """

        try:
            value = int(value)
        except Exception:
            value = 0

        value = max(
            0,
            min(
                100,
                value
            )
        )

        if pbar is not None:

            try:

                if error:

                    pbar.setStyleSheet(
                        STYLE_BASE.format(
                            text_color="#FF0000",
                            chunk_color=ERROR_GRADIENT
                        )
                    )

                else:

                    pbar.setStyleSheet(
                        STYLE_BASE.format(
                            text_color="black",
                            chunk_color=RAINBOW_GRADIENT
                        )
                    )

                pbar.setValue(
                    value
                )

                if text:
                    pbar.setFormat(
                        str(text)
                    )
                else:
                    pbar.setFormat(
                        f"{value}%"
                    )

                pbar.show()

            except Exception as progress_error:

                print(
                    "Errore della barra di avanzamento:",
                    progress_error,
                    flush=True
                )

        # --------------------------------------------------------
        # Externer Callback
        # --------------------------------------------------------

        if progress_callback is not None:

            try:
                progress_callback(
                    value
                )
            except Exception as callback_error:

                print(
                    "Progress-Callback-Fehler:",
                    callback_error,
                    flush=True
                )

        try:
            QApplication.processEvents()
        except Exception:
            pass

    # ============================================================
    # LOG
    # ============================================================

    def log(
        text,
        level="info"
    ):

        text = str(
            text
        )

        if gui and hasattr(
            gui,
            "append_info"
        ):

            try:

                gui.append_info(
                    widget,
                    text,
                    level
                )

            except Exception:
                pass

        elif isinstance(
            widget,
            QTextEdit
        ):

            color = {
                "success": "#39FF14",
                "warning": "orange",
                "error": "red"
            }.get(
                level,
                "gray"
            )

            try:

                widget.append(
                    f'<span style="color:{color}">'
                    f'{text}'
                    f'</span>'
                )

            except Exception:
                pass

        print(
            text,
            flush=True
        )

        try:
            QApplication.processEvents()
        except Exception:
            pass

    # ============================================================
    # SOUND
    # ============================================================

    def play_sound(success=True):
        """Legacy wrapper; routes old calls through the shared sound backend."""
        return play_cross_platform_sound(
            "success" if success else "error"
        )

    # ============================================================
    # GIT
    # ============================================================

    def _run_git_blocking(
        args,
        cwd,
        allowed_returncodes=(0,),
        timeout=600
    ):

        git_func = globals().get(
            "git_command"
        )

        if callable(
            git_func
        ):

            return git_func(
                args,
                cwd=cwd,
                allowed_returncodes=allowed_returncodes,
                timeout=timeout
            )

        git_func = globals().get(
            "_git_command"
        )

        if callable(
            git_func
        ):

            return git_func(
                args,
                cwd=cwd,
                allowed_returncodes=allowed_returncodes,
                timeout=timeout
            )

        result = subprocess.run(
            ["git"] + list(args),
            cwd=cwd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            shell=False,
            timeout=timeout
        )

        if result.returncode not in allowed_returncodes:

            error_text = (
                result.stderr.strip()
                or result.stdout.strip()
                or f"Codice di uscita Git: {result.returncode}"
            )

            raise RuntimeError(
                "Comando Git non riuscito:\n\n"
                + " ".join(
                    ["git"] + list(args)
                )
                + "\n\n"
                + error_text
            )

        return result

    def run_git(
        args,
        cwd,
        allowed_returncodes=(0,),
        timeout=600
    ):
        from PyQt6.QtCore import QThread, QEventLoop, Qt

        app = QApplication.instance()

        if app is None or QThread.currentThread() != app.thread():
            return _run_git_blocking(
                args, cwd, allowed_returncodes, timeout
            )

        class GitWorker(QThread):
            def __init__(self):
                super().__init__()
                self.result = None
                self.error = None

            def run(self):
                try:
                    self.result = _run_git_blocking(
                        args, cwd, allowed_returncodes, timeout
                    )
                except Exception as exc:
                    self.error = exc

        worker = GitWorker()
        loop = QEventLoop()

        worker.finished.connect(
            loop.quit,
            Qt.ConnectionType.QueuedConnection
        )

        worker.start()

        try:
            loop.exec()
        finally:
            worker.wait()

        if worker.error is not None:
            raise worker.error

        return worker.result

    # ============================================================
    # GIT OUTPUT
    # ============================================================

    def git_output(
        args,
        cwd
    ):

        result = run_git(
            args,
            cwd=cwd
        )

        return (
            getattr(
                result,
                "stdout",
                ""
            )
            or ""
        ).strip()

    # ============================================================
    # WINDOWS SICHERES LÖSCHEN
    # ============================================================

    def remove_readonly(
        func,
        path,
        exc_info
    ):

        try:
            os.chmod(
                path,
                stat.S_IWRITE
                | stat.S_IREAD
            )
        except Exception:
            pass

        func(
            path
        )

    # ============================================================
    # VERZEICHNIS LÖSCHEN
    # ============================================================

    def safe_remove_directory(
        directory,
        retries=5
    ):

        if not directory:
            raise RuntimeError(
                "Eliminazione annullata: percorso della cartella non specificato."
            )

        directory = os.path.abspath(
            os.path.expanduser(os.fspath(directory))
        )

        # Nur die beiden ausdrücklich vorgesehenen Arbeitsordner
        # dürfen durch diese Funktion gelöscht werden.
        allowed_names = {
            ".oscam_emu_patch_work",
            os.path.basename(patch_dir) + ".old",
        }

        expected_parent = os.path.normcase(
            os.path.realpath(plugin_dir)
        )
        actual_parent = os.path.normcase(
            os.path.realpath(os.path.dirname(directory))
        )

        if (
            os.path.basename(directory) not in allowed_names
            or actual_parent != expected_parent
            or os.path.islink(directory)
        ):
            raise RuntimeError(
                "Löschen aus Sicherheitsgründen verweigert. "
                "Der Pfad ist kein erlaubter temporärer Arbeits- "
                "oder Backup-Ordner:\n"
                f"{directory}"
            )

        if not os.path.exists(directory):
            return

        last_error = None

        # --------------------------------------------------------
        # Schreibschutz entfernen
        # --------------------------------------------------------

        try:

            subprocess.run(
                [
                    "attrib",
                    "-R",
                    "-S",
                    "-H",
                    f"{directory}\\*",
                    "/S",
                    "/D"
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                shell=False
            )

        except Exception:
            pass

        # --------------------------------------------------------
        # Dateien beschreibbar machen
        # --------------------------------------------------------

        try:

            for root, dirs, files in os.walk(
                directory
            ):

                for filename in files:

                    path = os.path.join(
                        root,
                        filename
                    )

                    try:

                        os.chmod(
                            path,
                            stat.S_IWRITE
                            | stat.S_IREAD
                        )

                    except Exception:
                        pass

        except Exception:
            pass

        # --------------------------------------------------------
        # Mehrfach versuchen
        # --------------------------------------------------------

        for attempt in range(
            1,
            retries + 1
        ):

            try:

                shutil.rmtree(
                    directory,
                    onerror=remove_readonly
                )

                if not os.path.exists(
                    directory
                ):
                    return

            except Exception as exc:

                last_error = exc

                if attempt < retries:

                    log(
                        f"⚠️ Eliminazione non riuscita "
                        f"(tentativo {attempt}/{retries})...",
                        "warning"
                    )

                    try:
                        QApplication.processEvents()
                    except Exception:
                        pass

                    time.sleep(
                        0.5
                    )

        raise RuntimeError(
            "Impossibile eliminare la cartella.\n\n"
            f"{directory}\n\n"
            f"Errore:\n{last_error}"
        )

    # ============================================================
    # START
    # ============================================================
    # Startsound – einheitlich für Windows und Linux.
    play_cross_platform_sound("start")


    temp_dir = None
    backup_dir = None

    try:

        # ========================================================
        # 0 %
        # ========================================================

        update_progress(
            0,
            tr(
                "patch_emu_git_start",
                "OSCam-Emu-Git Patch-Prozess wird gestartet...",
                "Starting OSCam-Emu Git patch process..."
            )
        )

        log(
            ""
        )

        log(
            "════════════════════════════════════════════"
        )

        log(
            "       APPLICAZIONE PATCH OSCAM-EMU GIT"
        )

        log(
            "════════════════════════════════════════════"
        )

        log(
            ""
        )

        # ========================================================
        # GLOBALE PFADE
        # ========================================================

        patch_dir = PATCHED_EMU_GIT_DIR

        stream_url = get_selected_stream_repo_url()

        patch_file = globals().get(
            "PATCH_FILE"
        )

        if not patch_dir:

            raise RuntimeError(
                "PATCHED_EMU_GIT_DIR non è definito."
            )

        if not patch_file:

            raise RuntimeError(
                "PATCH_FILE non è definito."
            )

        patch_dir = os.path.abspath(
            patch_dir
        )

        patch_file = os.path.abspath(
            patch_file
        )

        plugin_dir = os.path.dirname(
            patch_dir
        )

        temp_dir = os.path.join(
            plugin_dir,
            ".oscam_emu_patch_work"
        )

        # ========================================================
        # INFO
        # ========================================================

        log(
            f"📂 Cartella di destinazione: {patch_dir}"
        )

        log(
            f"🌐 Streamboard: {stream_url}"
        )

        log(
            f"📄 Patch: {patch_file}"
        )

        # ========================================================
        # PATCH PRÜFEN
        # ========================================================

        if not os.path.isfile(
            patch_file
        ):

            raise RuntimeError(
                "File patch non trovato:\n"
                f"{patch_file}"
            )

        # ========================================================
        # EXAKTE STREAMBOARD-BASIS AUS PATCH-HEADER LESEN
        # ========================================================

        with open(patch_file, "r", encoding="utf-8", errors="replace") as f:
            patch_text = f.read()

        base_match = re.search(
            r"(?im)^patch base commit:\s*([0-9a-f]{40})\s*$",
            patch_text
        )

        url_match = re.search(
            r"(?im)^patch streamboard url:\s*(https?://\S+)\s*$",
            patch_text
        )

        if not base_match or not url_match:
            raise RuntimeError(
                "L'intestazione della patch non contiene un commit "
                "di base Streamboard valido o un URL del repository."
            )

        patch_header = patch_text.split("diff --git ", 1)[0]

        validated_trees = [
            line.strip()
            for line in patch_header.splitlines()
            if line.strip().lower().startswith("patch validated tree:")
        ]

        expected_patch_tree = None

        if validated_trees:
            if len(validated_trees) != 1:
                raise RuntimeError(
                    "Intestazione dell'albero Git validato duplicata."
                )

            tree_match = re.fullmatch(
                r"patch validated tree:\s*([0-9a-f]{40})",
                validated_trees[0]
            )

            if not tree_match:
                raise RuntimeError(
                    "Intestazione dell'albero Git validato non valida."
                )

            expected_patch_tree = tree_match.group(1)
        else:
            log(
                "[PATCH] Patch precedente: albero Git validato non disponibile."
            )

        patch_base_commit = base_match.group(1)
        patch_streamboard_url = url_match.group(1)

        stream_url = patch_streamboard_url

        log(f"[PATCH] Sorgente Streamboard dall'intestazione: {stream_url}")
        log(f"[PATCH] Commit di base esatto: {patch_base_commit}")

        # ========================================================
        # GIT PRÜFEN
        # ========================================================

        update_progress(
            10,
            tr(
                "patch_emu_git_check_git",
                "🔎 Git wird geprüft...",
                "🔎 Checking Git..."
            )
        )

        run_git(
            [
                "--version"
            ],
            cwd=plugin_dir
        )

        # ========================================================
        # ARBEITSUMGEBUNG
        # ========================================================

        update_progress(
            15,
            tr(
                "patch_emu_git_prepare",
                "🧹 Arbeitsumgebung wird vorbereitet...",
                "🧹 Preparing workspace..."
            )
        )

        if os.path.exists(
            temp_dir
        ):

            safe_remove_directory(
                temp_dir
            )

        os.makedirs(
            temp_dir,
            exist_ok=True
        )

        # ========================================================
        # CLONAZIONE STREAMBOARD
        # ========================================================

        update_progress(
            25,
            tr(
                "patch_emu_git_clone",
                "🌐 Streamboard wird geklont...",
                "🌐 Cloning Streamboard..."
            )
        )

        log(
            "🌐 Clonazione del repository Streamboard..."
        )

        # Erst die gewählte Streamboard-Quelle versuchen,
        # bei Fehler oder Timeout den GitHub-Fallback verwenden.
        stream_candidates = list(dict.fromkeys([
            str(patch_streamboard_url).strip(),
            "https://github.com/speedy005/oscam-git.git",
        ]))

        last_clone_error = None

        for candidate_url in stream_candidates:
            log(f"🌐 Tentativo con la sorgente Streamboard: {candidate_url}")

            try:
                run_git(
                    [
                        "clone",
                        "--no-checkout",
                        "-c",
                        "http.sslVerify=true",
                        "-c", "core.autocrlf=false",
                        "-c", "core.eol=lf",
                        candidate_url,
                        "."
                    ],
                    cwd=temp_dir,
                    timeout=15
                )
                stream_url = candidate_url
                last_clone_error = None
                break

            except Exception as exc:
                last_clone_error = exc
                log(
                    f"⚠️ Sorgente Streamboard non disponibile: "
                    f"{candidate_url} ({exc})"
                )

                if candidate_url != stream_candidates[-1]:
                    if os.path.exists(temp_dir):
                        safe_remove_directory(temp_dir)
                    os.makedirs(temp_dir, exist_ok=True)

        if last_clone_error is not None:
            raise RuntimeError(
                "Impossibile clonare una sorgente Streamboard.\\n\\n"
                f"Ultimo URL provato:\\n{stream_candidates[-1]}\\n\\n"
                f"Cartella di lavoro:\\n{temp_dir}\\n\\n"
                f"Errore:\\n{last_clone_error}"
            ) from last_clone_error

        log(
            "✓ Streamboard clonato correttamente.",
            "success"
        )

        # ========================================================
        # ESTRAZIONE DEL COMMIT DI BASE ESATTO
        # ========================================================

        commit_check = subprocess.run(
            [
                find_git_executable(),
                "cat-file",
                "-e",
                f"{patch_base_commit}^{{commit}}"
            ],
            cwd=temp_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False
        )

        if commit_check.returncode != 0:
            log(
                "[PATCH] Commit di base assente nel clone. "
                "Recupero dalla sorgente indicata nell’intestazione..."
            )

            run_git(
                [
                    "fetch",
                    "--no-tags",
                    patch_streamboard_url
                ],
                cwd=temp_dir,
                timeout=300
            )

        run_git(
            [
                "checkout",
                "--detach",
                patch_base_commit
            ],
            cwd=temp_dir,
            timeout=120
        )

        stream_head = git_output(
            ["rev-parse", "HEAD"],
            cwd=temp_dir
        )

        if stream_head.lower() != patch_base_commit.lower():
            raise RuntimeError(
                "Impossibile selezionare il commit di base esatto della patch.\\n"
                f"Atteso: {patch_base_commit}\\n"
                f"Ottenuto: {stream_head}"
            )

        log(
            f"[PATCH] Commit di base esatto selezionato: {stream_head}",
            "success"
        )

        # ========================================================
        # NORMALIZZAZIONE DELLE TERMINAZIONI DI RIGA
        # ========================================================

        # Das gepatchte Repository wird später nach
        # PATCHED_EMU_GIT_DIR verschoben. Die lokale Git-
        # Einstellung wird dabei mit übernommen.
        run_git(
            [
                "config",
                "core.autocrlf",
                "false"
            ],
            cwd=temp_dir
        )

        log(
            "✓ Terminazioni Git: core.autocrlf=false",
            "success"
        )

        # ========================================================
        # STREAMBOARD HEAD
        # ========================================================

        update_progress(
            35,
            tr(
                "patch_emu_git_head",
                "📌 Aktuellen Streamboard-Stand ermitteln...",
                "📌 Determining current Streamboard revision..."
            )
        )

        stream_head = git_output(
            [
                "rev-parse",
                "HEAD"
            ],
            cwd=temp_dir
        )

        if not stream_head:

            raise RuntimeError(
                "Impossibile determinare "
                "HEAD di Streamboard."
            )

        log(
            f"✓ Streamboard HEAD: {stream_head}",
            "success"
        )

        # ========================================================
        # PATCH PRÜFEN
        # ========================================================

        update_progress(
            45,
            tr(
                "patch_emu_git_check_patch",
                "🔍 Patch wird geprüft...",
                "🔍 Checking patch..."
            )
        )

        try:

            run_git(
                [
                    "apply",
                    "--check",
                    "--index",
                    "--binary",
                    "--whitespace=nowarn",
                    patch_file
                ],
                cwd=temp_dir
            )

        except Exception as exc:

            raise RuntimeError(
                "La patch NON è compatibile con "
                "la revisione Streamboard corrente.\n\n"
                f"Streamboard HEAD:\n"
                f"{stream_head}\n\n"
                f"Patch:\n"
                f"{patch_file}\n\n"
                f"Errore Git:\n{exc}"
            ) from exc

        log(
            "✓ Verifica della patch riuscita.",
            "success"
        )

        # ========================================================
        # PATCH ANWENDEN
        # ========================================================

        update_progress(
            58,
            tr(
                "patch_emu_git_apply",
                "🔧 OSCam-Emu-Patch wird angewendet...",
                "🔧 Applying OSCam-Emu patch..."
            )
        )

        try:

            run_git(
                [
                    "apply",
                    "--index",
                    "--binary",
                    "--whitespace=nowarn",
                    patch_file
                ],
                cwd=temp_dir
            )

        except Exception as exc:

            raise RuntimeError(
                "Impossibile applicare "
                "la patch OSCam-Emu.\n\n"
                f"{exc}"
            ) from exc

        log(
            "✓ Patch OSCam-Emu applicata correttamente.",
            "success"
        )

        # ========================================================
        # STATUS
        # ========================================================

        update_progress(
            68,
            tr(
                "patch_emu_git_status",
                "📋 Änderungen werden ermittelt...",
                "📋 Checking changes..."
            )
        )

        status = git_output(
            [
                "status",
                "--short"
            ],
            cwd=temp_dir
        )

        if status:

            log(
                "File modificati:"
            )

            for line in status.splitlines():

                log(
                    f"  {line}"
                )

        else:

            log(
                "⚠️ Patch erzeugte keine Änderungen.",
                "warning"
            )

        # ========================================================
        # GIT CONFIG
        # ========================================================

        update_progress(
            75,
            tr(
                "patch_emu_git_config",
                "👤 Git wird konfiguriert...",
                "👤 Configuring Git..."
            )
        )

        cfg_func = globals().get(
            "load_github_config"
        )

        cfg = {}

        if callable(
            cfg_func
        ):

            try:

                cfg = cfg_func() or {}

            except Exception:
                cfg = {}

        user_name = (
            cfg.get(
                "user_name"
            )
            or "speedy005"
        )

        user_email = (
            cfg.get(
                "user_email"
            )
            or "patch@oscam.local"
        )

        run_git(
            [
                "config",
                "user.name",
                user_name
            ],
            cwd=temp_dir
        )

        run_git(
            [
                "config",
                "user.email",
                user_email
            ],
            cwd=temp_dir
        )

        # ========================================================
        # COMMIT
        # ========================================================

        update_progress(
            82,
            tr(
                "patch_emu_git_commit",
                "💾 Patch wird committed...",
                "💾 Committing patch..."
            )
        )

        actual_patch_base = git_output(
            ["rev-parse", "HEAD"], cwd=temp_dir
        ).strip()

        if actual_patch_base != patch_base_commit:
            raise RuntimeError(
                "Il commit di base della patch non corrisponde."
            )

        if expected_patch_tree is not None:
            actual_patch_tree = git_output(
                ["write-tree"], cwd=temp_dir
            ).strip()

            if actual_patch_tree != expected_patch_tree:
                raise RuntimeError(
                    "L'albero Git della patch non corrisponde. "
                    f"Atteso: {expected_patch_tree}; "
                    f"Ottenuto: {actual_patch_tree}"
                )

            log(
                "[PATCH] Albero Git validato confermato: "
                + actual_patch_tree
            )

        commit_message = (
            "Sync OSCam-Emu patch"
        )

        header_func = globals().get(
            "get_patch_header"
        )

        if callable(
            header_func
        ):

            try:

                header = header_func()

                if header:

                    first_line = (
                        str(header)
                        .splitlines()[0]
                        .strip()
                    )

                    if first_line:
                        commit_message = first_line

            except Exception:
                pass

        run_git(
            [
                "commit",
                "-m",
                commit_message,
                "--allow-empty"
            ],
            cwd=temp_dir
        )

        revision = git_output(
            [
                "rev-parse",
                "--short",
                "HEAD"
            ],
            cwd=temp_dir
        )

        log(
            f"✓ Commit: {revision}",
            "success"
        )

        # ========================================================
        # FERTIGES REPOSITORY ÜBERNEHMEN
        # ========================================================

        update_progress(
            88,
            tr(
                "patch_emu_git_replace",
                "📦 Acquisizione del repository finale...",
                "📦 Installing patched repository..."
            )
        )

        if os.path.exists(
            patch_dir
        ):

            backup_dir = (
                patch_dir
                + ".old"
            )

            if os.path.exists(
                backup_dir
            ):

                safe_remove_directory(
                    backup_dir
                )

            log(
                "📦 Backup del repository precedente..."
            )

            try:

                os.replace(
                    patch_dir,
                    backup_dir
                )

            except Exception as exc:

                raise RuntimeError(
                    "Das vorhandene "
                    "PATCHED_EMU_GIT_DIR konnte nicht "
                    "gesichert werden.\n\n"
                    f"{patch_dir}\n\n"
                    f"Fehler:\n{exc}"
                ) from exc

        # ========================================================
        # TEMP -> ZIEL
        # ========================================================

        try:

            os.replace(
                temp_dir,
                patch_dir
            )

            temp_dir = None

        except Exception:

            log(
                "⚠️ Trasferimento diretto non possibile – "
                "utilizzo della procedura di copia.",
                "warning"
            )

            try:

                shutil.copytree(
                    temp_dir,
                    patch_dir,
                    dirs_exist_ok=True
                )

                safe_remove_directory(
                    temp_dir
                )

                temp_dir = None

            except Exception as copy_exc:

                raise RuntimeError(
                    "Das fertige Patch-Repository konnte "
                    "nicht nach PATCHED_EMU_GIT_DIR "
                    "übernommen werden.\n\n"
                    f"Quelle:\n{temp_dir}\n\n"
                    f"Ziel:\n{patch_dir}\n\n"
                    f"Fehler:\n{copy_exc}"
                ) from copy_exc

        # ========================================================
        # ALTES BACKUP LÖSCHEN
        # ========================================================

        if backup_dir and os.path.exists(
            backup_dir
        ):

            try:

                safe_remove_directory(
                    backup_dir
                )

                backup_dir = None

            except Exception as exc:

                log(
                    "⚠️ Non è stato ancora possibile "
                    "rimuovere il vecchio repository:\n"
                    f"{exc}",
                    "warning"
                )

        # ========================================================
        # ZIEL VALIDIEREN
        # ========================================================

        update_progress(
            94,
            tr(
                "patch_emu_git_validate",
                "🔎 Repository wird geprüft...",
                "🔎 Validating repository..."
            )
        )

        if not os.path.isdir(
            patch_dir
        ):

            raise RuntimeError(
                "PATCHED_EMU_GIT_DIR non è stato creato:\n"
                f"{patch_dir}"
            )

        if not os.path.isdir(
            os.path.join(
                patch_dir,
                ".git"
            )
        ):

            raise RuntimeError(
                "Il repository risultante "
                "non contiene la cartella .git:\n"
                f"{patch_dir}"
            )

        final_head = git_output(
            [
                "rev-parse",
                "HEAD"
            ],
            cwd=patch_dir
        )

        if not final_head:

            raise RuntimeError(
                "Impossibile determinare "
                "HEAD finale del repository."
            )

        # Upload-Ordner erst nach erfolgreicher Validierung synchronisieren.
        update_progress(
            97,
            "🔄 Sincronizzazione sicura della cartella di caricamento..."
        )

        upload_head, upload_backup = _sync_validated_emu_upload_repo(
            patch_dir,
            PATCH_EMU_GIT_DIR
        )

        log(
            f"✓ Cartella di caricamento sincronizzata: {PATCH_EMU_GIT_DIR}",
            "success"
        )
        log(
            f"✓ Commit da caricare: {upload_head}",
            "success"
        )
        if upload_backup:
            log(
                f"🛡️ Backup della cartella di caricamento precedente: {upload_backup}",
                "success"
            )

        log(
            f"✓ Commit finale del repository: {final_head}",
            "success"
        )

        # ========================================================
        # GUI PFAD
        # ========================================================

        if gui:

            try:
                gui.patch_repo_dir = patch_dir
            except Exception:
                pass

        # ========================================================
        # ERFOLG
        # ========================================================

        success_text = tr(
            "patch_emu_git_success",
            "✅ Patch OSCam-Emu Git applicata correttamente",
            "✅ Patch OSCam-Emu Git applicata correttamente"
        )

        # --------------------------------------------------------
        # GANZ WICHTIG:
        # 100 % + Abschlussmeldung in EINEM Aufruf.
        #
        # Danach wird kein weiterer Fortschrittstext mehr gesetzt.
        # --------------------------------------------------------

        update_progress(
            100,
            success_text
        )

        log(
            ""
        )

        log(
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "success"
        )

        log(
            success_text,
            "success"
        )

        log(
            f"📂 Cartella di caricamento:\n{PATCH_EMU_GIT_DIR}",
            "success"
        )

        log(
            f"📌 Streamboard HEAD:\n{stream_head}",
            "success"
        )

        log(
            f"📌 Commit della patch:\n{revision}",
            "success"
        )

        log(
            "Il repository è pronto per il caricamento su GitHub.",
            "success"
        )

        log(
            "━━━━━━━━━━━━━━━━━━━━━━━━━━━━",
            "success"
        )

        play_sound(
            True
        )

        return True

    # ============================================================
    # FEHLER
    # ============================================================

    except Exception as exc:

        error_text = str(
            exc
        )

        log(
            ""
        )

        log(
            "════════════════════════════════════════════",
            "error"
        )

        log(
            "❌ APPLICAZIONE PATCH OSCAM-EMU GIT NON RIUSCITA",
            "error"
        )

        log(
            "════════════════════════════════════════════",
            "error"
        )

        log(
            error_text,
            "error"
        )

        failed_text = tr(
            "patch_emu_git_failed",
            "❌ OSCam-Emu-Git konnte nicht gepatcht werden",
            "❌ Applicazione della patch OSCam-Emu Git non riuscita"
        )

        update_progress(
            100,
            failed_text,
            error=True
        )

        # --------------------------------------------------------
        # TEMPORÄRES REPOSITORY AUFRÄUMEN
        # --------------------------------------------------------

        if temp_dir and os.path.exists(
            temp_dir
        ):

            try:

                safe_remove_directory(
                    temp_dir
                )

            except Exception as cleanup_exc:

                log(
                    "⚠️ Repository temporaneo "
                    "impossibile da eliminare:\n"
                    f"{cleanup_exc}",
                    "warning"
                )

        play_sound(
            False
        )

        return False
