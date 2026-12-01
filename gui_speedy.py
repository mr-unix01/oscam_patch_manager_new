"""Speedy OSCam Build Tool GUI integration.

Independent integration for installation status,
managed installation and application startup.
"""


_SPEEDY_DIRECTORY_WRAPPER = '\ndef prepare_speedy_directories(home):\n    """Create missing private installer directories only."""\n    import os\n    import stat\n    from pathlib import Path\n\n    home = Path(home)\n    uid = os.getuid()\n\n    if uid == 0:\n        raise PermissionError("Root execution rejected.")\n\n    if not home.is_absolute() or home.resolve() != home:\n        raise PermissionError("Unsafe home directory.")\n\n    flags = (\n        os.O_RDONLY\n        | os.O_DIRECTORY\n        | os.O_NOFOLLOW\n        | os.O_CLOEXEC\n    )\n\n    def verify(fd, private=False):\n        info = os.fstat(fd)\n\n        if (\n            not stat.S_ISDIR(info.st_mode)\n            or info.st_uid != uid\n            or info.st_mode & 0o022\n        ):\n            raise PermissionError("Unsafe directory ownership or mode.")\n\n        if private and stat.S_IMODE(info.st_mode) != 0o700:\n            raise PermissionError("Private directory mode required.")\n\n    def open_child(parent, name, private=False):\n        try:\n            fd = os.open(name, flags, dir_fd=parent)\n        except FileNotFoundError:\n            try:\n                os.mkdir(name, 0o700, dir_fd=parent)\n            except FileExistsError:\n                pass\n\n            fd = os.open(name, flags, dir_fd=parent)\n\n        try:\n            verify(fd, private)\n            return fd\n        except BaseException:\n            os.close(fd)\n            raise\n\n    descriptors = []\n\n    try:\n        root = os.open(home, flags)\n        descriptors.append(root)\n        verify(root)\n\n        local = open_child(root, ".local")\n        descriptors.append(local)\n\n        opt = open_child(local, "opt")\n        descriptors.append(opt)\n\n        install = open_child(opt, "speedy", private=True)\n        descriptors.append(install)\n\n        downloads = open_child(\n            opt, "speedy-downloads", private=True\n        )\n        descriptors.append(downloads)\n\n    finally:\n        for fd in reversed(descriptors):\n            os.close(fd)\n\n\nimport os\nimport pwd\nimport sys\nfrom pathlib import Path\n\ntry:\n    home = Path(pwd.getpwuid(os.getuid()).pw_dir)\n\n    if (\n        not home.is_relative_to(Path("/home"))\n        or home == Path("/home")\n        or os.environ.get("HOME") != str(home)\n    ):\n        raise PermissionError("Unsafe production home.")\n\n    prepare_speedy_directories(home)\n\nexcept (OSError, ValueError, KeyError) as exc:\n    print(\n        "Speedy directory preparation failed: " + str(exc),\n        file=sys.stderr\n    )\n    raise SystemExit(13)\n\nos.execv(\n    "/usr/bin/python3",\n    [\n        "/usr/bin/python3",\n        "-I", "-S", "-B",\n        *sys.argv[1:],\n    ]\n)\n'

def open_speedy_oscam_build(self, **kwargs):
    """Check the managed Speedy installation asynchronously."""
    import json
    import os
    from pathlib import Path
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QMessageBox

    title = "Speedy OSCam Build Tool"

    current = getattr(self, "_speedy_status_process", None)

    if (
        current is not None
        or getattr(self, "_speedy_install_process", None)
            is not None
        or getattr(self, "_speedy_start_process", None)
            is not None
    ):
        return

    runner = (
        Path(__file__).resolve().parent
        / "speedy_oscam_build"
        / "run_speedy.py"
    )

    archive = runner.parent / "speedy-installer.pyz"

    if not runner.is_file() or not archive.is_file():
        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Speedy-Erstinstaller fehlt.')
        )
        return

    if os.name == "nt":
        program = "wsl.exe"
        arguments = [
            "--exec", "/bin/sh", "-c",
            (
                'runner=$(wslpath -a "$1") || exit 1; '
                'exec /usr/bin/python3 -I -S -B -c "$2" "$runner" '
                'status --patch-manager-root '
                '"$HOME/.local/opt/speedy"'
            ),
            "speedy-status",
            str(runner),
            _SPEEDY_DIRECTORY_WRAPPER,
        ]
    elif os.name == "posix":
        program = "/usr/bin/python3"
        arguments = [
            "-I", "-S", "-B",
            "-c", _SPEEDY_DIRECTORY_WRAPPER,
            str(runner),
            "status",
            "--patch-manager-root",
            str(Path.home() / ".local/opt/speedy"),
        ]
    else:
        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Nicht unterstuetztes Betriebssystem.')
        )
        return

    process = QProcess(self)
    self._speedy_status_process = process

    button = getattr(
        self, "btn_speedy_oscam_build", None
    )

    if button is not None:
        button.setEnabled(False)

    def cleanup():
        if self._speedy_status_process is not process:
            return False

        self._speedy_status_process = None

        if button is not None:
            button.setEnabled(True)

        process.deleteLater()
        return True

    def failed(error):
        if error != QProcess.ProcessError.FailedToStart:
            return

        message = process.errorString()

        if cleanup():
            QMessageBox.warning(
                self, title,
                _speedy_gui_text(self, 'Statuspruefung fehlgeschlagen: ')
                + message
            )

    def finished(exit_code, exit_status):
        stdout = bytes(
            process.readAllStandardOutput()
        ).decode("utf-8", errors="replace")

        stderr = bytes(
            process.readAllStandardError()
        ).decode("utf-8", errors="replace")

        if not cleanup():
            return

        if exit_status != QProcess.ExitStatus.NormalExit:
            QMessageBox.warning(
                self, title,
                _speedy_gui_text(self, 'Statusprozess wurde abgebrochen.')
            )
            return

        try:
            result = json.loads(stdout)

            if not isinstance(result, dict):
                raise ValueError("Invalid status")

            status = result.get("status")
            reason = result.get("reason", "")

        except (ValueError, TypeError):
            QMessageBox.warning(
                self, title,
                _speedy_gui_text(self, 'Speedy-Status nicht verfuegbar.\n')
                + (stderr or stdout)[:2000]
            )
            return

        if status == "not_installed":
            if (
                exit_code != 10
                or result.get("schema") != 1
                or result.get("action") != "install"
                or result.get("reason") != "installation_required"
                or result.get("startup_authorized") is not False
                or result.get("production_authorized") is not False
                or result.get("installation_performed") is not False
                or result.get("network_performed") is not False
            ):
                QMessageBox.warning(
                    self, title,
                    _speedy_gui_text(self, 'Ungueltiger Installationsstatus.')
                )
                return

            offer_speedy_installation(self)
        elif (
            status == "ready"
            and exit_code == 0
            and result.get("startup_authorized") is True
            and result.get("production_authorized") is True
        ):
            if not is_speedy_start_status(result, exit_code):
                QMessageBox.warning(
                    self, title,
                    _speedy_gui_text(self, 'Ungueltige Speedy-Startfreigabe.')
                )
                return

            offer_speedy_start(self)
        else:
            QMessageBox.warning(
                self, title,
                _speedy_gui_text(self, 'Speedy-Status: ') + str(status)
                + _speedy_gui_text(self, '\nGrund: ') + str(reason)
            )

    process.errorOccurred.connect(failed)
    process.finished.connect(finished)

    process.start(program, arguments)


# Enabled only after explicit release approval.
SPEEDY_RELEASE_ENABLED = True


def build_speedy_install_command(
    runner, *, windows, home=None
):
    """Build the installer command without executing it."""
    from pathlib import Path

    runner = str(runner)

    if windows:
        return (
            "wsl.exe",
            [
                "--exec", "/bin/sh", "-c",
                (
                    'runner=$(wslpath -a "$1") || exit 1; '
                    'exec /usr/bin/python3 -I -S -B -c "$2" "$runner" '
                    'install --confirm-installation '
                    '--download-control-root '
                    '"$HOME/.local/opt/speedy-downloads" '
                    '--native-installation-parent '
                    '"$HOME/.local/opt/speedy"'
                ),
                "speedy-install",
                runner,
                _SPEEDY_DIRECTORY_WRAPPER,
            ],
        )

    home = Path(home)

    if not home.is_absolute():
        raise ValueError("Invalid home directory.")

    return (
        "/usr/bin/python3",
        [
            "-I", "-S", "-B",
            "-c", _SPEEDY_DIRECTORY_WRAPPER,
            runner,
            "install",
            "--confirm-installation",
            "--download-control-root",
            str(home / ".local/opt/speedy-downloads"),
            "--native-installation-parent",
            str(home / ".local/opt/speedy"),
        ],
    )


def offer_speedy_installation(self):
    """Offer installation only after release approval."""
    import os
    from pathlib import Path
    from PyQt6.QtWidgets import QMessageBox

    title = "Speedy OSCam Build Tool"

    if SPEEDY_RELEASE_ENABLED is not True:
        QMessageBox.information(
            self, title,
            _speedy_gui_text(self, 'Speedy OSCam Build Tool ist noch nicht installiert.\n\nDie GitHub-Installation wird nach der Release-Freigabe aktiviert.')
        )
        return

    if getattr(self, "_speedy_install_process", None) is not None:
        return

    from icons import set_lucide_icon

    msg = QMessageBox(self)
    msg.setWindowTitle(title)
    msg.setIcon(QMessageBox.Icon.Question)
    msg.setText(
        "Speedy OSCam Build Tool non è ancora installato.\n\n"
        "Vuoi scaricare, verificare e installare Speedy da GitHub?"
    )
    msg.setStandardButtons(
        QMessageBox.StandardButton.Yes |
        QMessageBox.StandardButton.No
    )
    msg.setDefaultButton(QMessageBox.StandardButton.No)
    msg.setEscapeButton(QMessageBox.StandardButton.No)
    msg.setStyleSheet("QLabel#qt_msgbox_label { font-size: 18px; min-width: 420px; }")

    for standard, label, icon in (
        (QMessageBox.StandardButton.Yes, "Sì", "check"),
        (QMessageBox.StandardButton.No, "No", "x"),
    ):
        button = msg.button(standard)
        button.setText(label)
        button.setMinimumSize(120, 40)
        set_lucide_icon(button, icon)

    answer = msg.exec()

    if answer != QMessageBox.StandardButton.Yes:
        return

    runner = (
        Path(__file__).resolve().parent
        / "speedy_oscam_build"
        / "run_speedy.py"
    )

    if not runner.is_file():
        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Speedy-Erstinstaller fehlt.')
        )
        return

    if os.name not in ("nt", "posix"):
        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Nicht unterstuetztes Betriebssystem.')
        )
        return

    program, arguments = build_speedy_install_command(
        runner,
        windows=os.name == "nt",
        home=Path.home(),
    )

    run_speedy_installation(self, program, arguments)


def run_speedy_installation(self, program, arguments):
    """Execute the confirmed installation asynchronously."""
    import json
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QMessageBox

    if SPEEDY_RELEASE_ENABLED is not True:
        return

    if getattr(self, "_speedy_install_process", None) is not None:
        return

    title = "Speedy OSCam Build Tool"
    process = QProcess(self)
    self._speedy_install_process = process

    button = getattr(
        self, "btn_speedy_oscam_build", None
    )

    original_text = button.text() if button is not None else ""

    if button is not None:
        button.setEnabled(False)
        button.setText(_speedy_gui_text(self, 'Speedy - Installation ...'))

    def cleanup():
        if self._speedy_install_process is not process:
            return False

        self._speedy_install_process = None

        if button is not None:
            button.setText(original_text)
            button.setEnabled(True)

        process.deleteLater()
        return True

    def failed(error):
        if error != QProcess.ProcessError.FailedToStart:
            return

        message = process.errorString()

        if cleanup():
            QMessageBox.warning(
                self, title,
                _speedy_gui_text(self, 'Installation konnte nicht gestartet werden:\n') + message
            )

    def finished(exit_code, exit_status):
        stdout = bytes(
            process.readAllStandardOutput()
        ).decode("utf-8", errors="replace")

        stderr = bytes(
            process.readAllStandardError()
        ).decode("utf-8", errors="replace")

        if not cleanup():
            return

        result = None

        try:
            result = json.loads(stdout)
        except (ValueError, TypeError):
            pass

        if (
            exit_status == QProcess.ExitStatus.NormalExit
            and exit_code == 0
            and isinstance(result, dict)
            and result.get("status") == "github_workflow_completed"
        ):
            QMessageBox.information(
                self, title,
                _speedy_gui_text(self, 'Installationsworkflow abgeschlossen.\nDie Installation wird jetzt erneut geprueft.')
            )

            open_speedy_oscam_build(self)
            return

        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Speedy-Installation nicht abgeschlossen.\n\n')
            + (stderr or stdout)[-2000:]
        )

    process.errorOccurred.connect(failed)
    process.finished.connect(finished)
    process.start(program, arguments)


# Enabled only after explicit release approval.
SPEEDY_START_ENABLED = True


def is_speedy_start_status(result, exit_code):
    """Accept only a verified managed launcher status."""
    return (
        isinstance(result, dict)
        and type(exit_code) is int
        and exit_code == 0
        and type(result.get("schema")) is int
        and result.get("schema") == 1
        and result.get("status") == "ready"
        and result.get("action") == "start"
        and result.get("reason") == "local_startup_verified"
        and result.get("startup_authorized") is True
        and result.get("production_authorized") is True
        and result.get("startup_performed") is False
        and result.get("installation_performed") is False
        and result.get("network_performed") is False
        and isinstance(result.get("version"), str)
        and bool(result.get("version"))
    )


def build_speedy_start_command(
    runner, *, windows, home=None
):
    """Build the protected launcher command."""
    from pathlib import Path

    runner = str(runner)

    if windows:
        return (
            "wsl.exe",
            [
                "--exec", "/bin/sh", "-c",
                (
                    'runner=$(wslpath -a "$1") || exit 1; '
                    'exec /usr/bin/python3 -I -S -B "$runner" '
                    'start --patch-manager-root '
                    '"$HOME/.local/opt/speedy"'
                ),
                "speedy-start",
                runner,
            ],
        )

    home = Path(home)

    if not home.is_absolute():
        raise ValueError("Invalid home directory.")

    return (
        "/usr/bin/python3",
        [
            "-I", "-S", "-B",
            runner,
            "start",
            "--patch-manager-root",
            str(home / ".local/opt/speedy"),
        ],
    )


def offer_speedy_start(self):
    """Start only through the protected managed launcher."""
    import os
    from pathlib import Path
    from PyQt6.QtWidgets import QMessageBox

    title = "Speedy OSCam Build Tool"

    if SPEEDY_START_ENABLED is not True:
        QMessageBox.information(
            self, title,
            _speedy_gui_text(self, 'Speedy ist verifiziert installiert.\nDie Startaktion wird nach der Release-Freigabe aktiviert.')
        )
        return

    if any(
        getattr(self, name, None) is not None
        for name in (
            "_speedy_status_process",
            "_speedy_install_process",
            "_speedy_start_process",
        )
    ):
        return

    runner = (
        Path(__file__).resolve().parent
        / "speedy_oscam_build"
        / "run_speedy.py"
    )

    archive = runner.parent / "speedy-installer.pyz"

    if not runner.is_file() or not archive.is_file():
        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Speedy-Erstinstaller fehlt.')
        )
        return

    if os.name not in ("nt", "posix"):
        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Nicht unterstuetztes Betriebssystem.')
        )
        return

    program, arguments = build_speedy_start_command(
        runner,
        windows=os.name == "nt",
        home=Path.home(),
    )

    run_speedy_start(self, program, arguments)


def run_speedy_start(self, program, arguments):
    """Run the managed launcher asynchronously."""
    from PyQt6.QtCore import QProcess
    from PyQt6.QtWidgets import QMessageBox

    if SPEEDY_START_ENABLED is not True:
        return

    if any(
        getattr(self, name, None) is not None
        for name in (
            "_speedy_status_process",
            "_speedy_install_process",
            "_speedy_start_process",
        )
    ):
        return

    title = "Speedy OSCam Build Tool"
    process = QProcess(self)
    self._speedy_start_process = process

    button = getattr(
        self, "btn_speedy_oscam_build", None
    )

    original_text = (
        button.text() if button is not None else ""
    )

    if button is not None:
        button.setEnabled(False)
        button.setText(_speedy_gui_text(self, 'Speedy - aktiv ...'))

    output_tail = bytearray()

    def collect_output():
        output_tail.extend(
            bytes(process.readAllStandardOutput())
        )
        output_tail.extend(
            bytes(process.readAllStandardError())
        )

        if len(output_tail) > 8192:
            del output_tail[:-8192]

    def cleanup():
        if self._speedy_start_process is not process:
            return False

        self._speedy_start_process = None

        if button is not None:
            button.setText(original_text)
            button.setEnabled(True)

        process.deleteLater()
        return True

    def failed(error):
        if error != QProcess.ProcessError.FailedToStart:
            return

        message = process.errorString()

        if cleanup():
            QMessageBox.warning(
                self, title,
                _speedy_gui_text(self, 'Speedy konnte nicht gestartet werden:\n')
                + message
            )

    def finished(exit_code, exit_status):
        collect_output()

        if not cleanup():
            return

        if (
            exit_status == QProcess.ExitStatus.NormalExit
            and exit_code == 0
        ):
            return

        QMessageBox.warning(
            self, title,
            _speedy_gui_text(self, 'Speedy wurde nicht erfolgreich ausgefuehrt.\n\n')
            + bytes(output_tail).decode(
                "utf-8", errors="replace"
            )[-2000:]
        )

    process.readyReadStandardOutput.connect(collect_output)
    process.readyReadStandardError.connect(collect_output)
    process.errorOccurred.connect(failed)
    process.finished.connect(finished)

    process.start(program, arguments)


_SPEEDY_GUI_TEXTS = {'Speedy-Erstinstaller fehlt.': {'de': 'Speedy-Erstinstaller fehlt.', 'en': 'Speedy installer is missing.', 'it': 'Programma di installazione Speedy mancante.', 'gr': 'Λείπει το πρόγραμμα εγκατάστασης Speedy.', 'pl': 'Brak instalatora Speedy.', 'tr': 'Speedy yükleyicisi eksik.'}, 'Nicht unterstuetztes Betriebssystem.': {'de': 'Nicht unterstuetztes Betriebssystem.', 'en': 'Unsupported operating system.', 'it': 'Sistema operativo non supportato.', 'gr': 'Μη υποστηριζόμενο λειτουργικό σύστημα.', 'pl': 'Nieobsługiwany system operacyjny.', 'tr': 'Desteklenmeyen işletim sistemi.'}, 'Statuspruefung fehlgeschlagen: ': {'de': 'Statuspruefung fehlgeschlagen: ', 'en': 'Status check failed: ', 'it': 'Controllo dello stato non riuscito: ', 'gr': 'Αποτυχία ελέγχου κατάστασης: ', 'pl': 'Sprawdzanie stanu nie powiodło się: ', 'tr': 'Durum denetimi başarısız: '}, 'Statusprozess wurde abgebrochen.': {'de': 'Statusprozess wurde abgebrochen.', 'en': 'Status process was cancelled.', 'it': 'Controllo dello stato annullato.', 'gr': 'Ο έλεγχος κατάστασης ακυρώθηκε.', 'pl': 'Anulowano sprawdzanie stanu.', 'tr': 'Durum işlemi iptal edildi.'}, 'Speedy-Status nicht verfuegbar.\n': {'de': 'Speedy-Status nicht verfuegbar.\n', 'en': 'Speedy status unavailable.\n', 'it': 'Stato di Speedy non disponibile.\n', 'gr': 'Η κατάσταση του Speedy δεν είναι διαθέσιμη.\n', 'pl': 'Stan Speedy jest niedostępny.\n', 'tr': 'Speedy durumu kullanılamıyor.\n'}, 'Ungueltiger Installationsstatus.': {'de': 'Ungueltiger Installationsstatus.', 'en': 'Invalid installation status.', 'it': 'Stato di installazione non valido.', 'gr': 'Μη έγκυρη κατάσταση εγκατάστασης.', 'pl': 'Nieprawidłowy stan instalacji.', 'tr': 'Geçersiz kurulum durumu.'}, 'Ungueltige Speedy-Startfreigabe.': {'de': 'Ungueltige Speedy-Startfreigabe.', 'en': 'Invalid Speedy startup authorization.', 'it': 'Autorizzazione di avvio Speedy non valida.', 'gr': 'Μη έγκυρη άδεια εκκίνησης Speedy.', 'pl': 'Nieprawidłowe zezwolenie na uruchomienie Speedy.', 'tr': 'Geçersiz Speedy başlatma yetkisi.'}, 'Speedy-Status: ': {'de': 'Speedy-Status: ', 'en': 'Speedy status: ', 'it': 'Stato di Speedy: ', 'gr': 'Κατάσταση Speedy: ', 'pl': 'Stan Speedy: ', 'tr': 'Speedy durumu: '}, '\nGrund: ': {'de': '\nGrund: ', 'en': '\nReason: ', 'it': '\nMotivo: ', 'gr': '\nΑιτία: ', 'pl': '\nPowód: ', 'tr': '\nNeden: '}, 'Speedy OSCam Build Tool ist noch nicht installiert.\n\nDie GitHub-Installation wird nach der Release-Freigabe aktiviert.': {'de': 'Speedy OSCam Build Tool ist noch nicht installiert.\n\nDie GitHub-Installation wird nach der Release-Freigabe aktiviert.', 'en': 'Speedy OSCam Build Tool is not installed yet.\n\nGitHub installation will be enabled after release approval.', 'it': "Speedy OSCam Build Tool non è ancora installato.\n\nL'installazione da GitHub sarà abilitata dopo l'approvazione del rilascio.", 'gr': 'Το Speedy OSCam Build Tool δεν έχει εγκατασταθεί ακόμη.\n\nΗ εγκατάσταση από το GitHub θα ενεργοποιηθεί μετά την έγκριση της έκδοσης.', 'pl': 'Speedy OSCam Build Tool nie jest jeszcze zainstalowany.\n\nInstalacja z GitHub zostanie włączona po zatwierdzeniu wydania.', 'tr': 'Speedy OSCam Build Tool henüz kurulmadı.\n\nGitHub kurulumu sürüm onayından sonra etkinleştirilecek.'}, 'Speedy OSCam Build Tool ist noch nicht installiert.\n\nSoll Speedy jetzt von GitHub heruntergeladen, geprueft und installiert werden?': {'de': 'Speedy OSCam Build Tool ist noch nicht installiert.\n\nSoll Speedy jetzt von GitHub heruntergeladen, geprueft und installiert werden?', 'en': 'Speedy OSCam Build Tool is not installed yet.\n\nDownload, verify and install Speedy from GitHub now?', 'it': 'Speedy OSCam Build Tool non è ancora installato.\n\nScaricare, verificare e installare Speedy da GitHub adesso?', 'gr': 'Το Speedy OSCam Build Tool δεν έχει εγκατασταθεί ακόμη.\n\nΝα γίνει τώρα λήψη, επαλήθευση και εγκατάσταση από το GitHub;', 'pl': 'Speedy OSCam Build Tool nie jest jeszcze zainstalowany.\n\nPobrać, zweryfikować i zainstalować Speedy z GitHub?', 'tr': 'Speedy OSCam Build Tool henüz kurulmadı.\n\nSpeedy şimdi GitHub üzerinden indirilsin, doğrulansın ve kurulsun mu?'}, 'Speedy - Installation ...': {'de': 'Speedy - Installation ...', 'en': 'Speedy - Installing ...', 'it': 'Speedy - Installazione ...', 'gr': 'Speedy - Εγκατάσταση ...', 'pl': 'Speedy - Instalacja ...', 'tr': 'Speedy - Kuruluyor ...'}, 'Installation konnte nicht gestartet werden:\n': {'de': 'Installation konnte nicht gestartet werden:\n', 'en': 'Installation could not be started:\n', 'it': "Impossibile avviare l'installazione:\n", 'gr': 'Δεν ήταν δυνατή η έναρξη εγκατάστασης:\n', 'pl': 'Nie można rozpocząć instalacji:\n', 'tr': 'Kurulum başlatılamadı:\n'}, 'Installationsworkflow abgeschlossen.\nDie Installation wird jetzt erneut geprueft.': {'de': 'Installationsworkflow abgeschlossen.\nDie Installation wird jetzt erneut geprueft.', 'en': 'Installation workflow completed.\nThe installation will now be checked again.', 'it': "Procedura di installazione completata.\nL'installazione sarà ora verificata nuovamente.", 'gr': 'Η διαδικασία εγκατάστασης ολοκληρώθηκε.\nΗ εγκατάσταση θα ελεγχθεί ξανά.', 'pl': 'Procedura instalacji zakończona.\nInstalacja zostanie ponownie sprawdzona.', 'tr': 'Kurulum işlemi tamamlandı.\nKurulum şimdi yeniden denetlenecek.'}, 'Speedy-Installation nicht abgeschlossen.\n\n': {'de': 'Speedy-Installation nicht abgeschlossen.\n\n', 'en': 'Speedy installation not completed.\n\n', 'it': 'Installazione di Speedy non completata.\n\n', 'gr': 'Η εγκατάσταση του Speedy δεν ολοκληρώθηκε.\n\n', 'pl': 'Instalacja Speedy nie została ukończona.\n\n', 'tr': 'Speedy kurulumu tamamlanmadı.\n\n'}, 'Speedy ist verifiziert installiert.\nDie Startaktion wird nach der Release-Freigabe aktiviert.': {'de': 'Speedy ist verifiziert installiert.\nDie Startaktion wird nach der Release-Freigabe aktiviert.', 'en': 'Speedy installation has been verified.\nStartup will be enabled after release approval.', 'it': "L'installazione di Speedy è stata verificata.\nL'avvio sarà abilitato dopo l'approvazione del rilascio.", 'gr': 'Η εγκατάσταση του Speedy έχει επαληθευτεί.\nΗ εκκίνηση θα ενεργοποιηθεί μετά την έγκριση της έκδοσης.', 'pl': 'Instalacja Speedy została zweryfikowana.\nUruchamianie zostanie włączone po zatwierdzeniu wydania.', 'tr': 'Speedy kurulumu doğrulandı.\nBaşlatma sürüm onayından sonra etkinleştirilecek.'}, 'Speedy - aktiv ...': {'de': 'Speedy - aktiv ...', 'en': 'Speedy - active ...', 'it': 'Speedy - attivo ...', 'gr': 'Speedy - ενεργό ...', 'pl': 'Speedy - aktywny ...', 'tr': 'Speedy - etkin ...'}, 'Speedy konnte nicht gestartet werden:\n': {'de': 'Speedy konnte nicht gestartet werden:\n', 'en': 'Speedy could not be started:\n', 'it': 'Impossibile avviare Speedy:\n', 'gr': 'Δεν ήταν δυνατή η εκκίνηση του Speedy:\n', 'pl': 'Nie można uruchomić Speedy:\n', 'tr': 'Speedy başlatılamadı:\n'}, 'Speedy wurde nicht erfolgreich ausgefuehrt.\n\n': {'de': 'Speedy wurde nicht erfolgreich ausgefuehrt.\n\n', 'en': 'Speedy did not run successfully.\n\n', 'it': 'Esecuzione di Speedy non riuscita.\n\n', 'gr': 'Η εκτέλεση του Speedy απέτυχε.\n\n', 'pl': 'Wykonanie Speedy nie powiodło się.\n\n', 'tr': 'Speedy başarıyla çalıştırılamadı.\n\n'}}

def _speedy_gui_text(owner, text):
    lang = str(getattr(owner, 'LANG', 'de')).lower()
    values = _SPEEDY_GUI_TEXTS.get(text, {})
    return values.get(lang, values.get('en', text))
