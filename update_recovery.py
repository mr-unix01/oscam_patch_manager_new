"""Ripristino persistente degli aggiornamenti firmati.

Adattamento per il ramo italiano del concetto di journal introdotto in 2.7.0.
Non modifica la firma delle release né il backup ZIP dell'utente.
"""
import hashlib
import io
import json
import os
import re
import shutil
import stat
import time
from pathlib import Path

STORE_NAME = ".update-recovery"
ACTIVE = "active"
PREPARING = "preparing"
COMPLETED = "completed"
MAX_ENTRIES = 10_000
MAX_JOURNAL = 8 * 1024**2

# Ulteriore barriera indipendente dal filtro dell'installatore.
PROTECTED_DIRS = {"backup", ".git", "oscam-emu-git", "streamboard-git",
                  "__pycache__", ".venv", "venv"}
PROTECTED_FILES = {"config.json", "settings.json", "github_config.json",
                   "github_upload_config.json", "install_counter.txt",
                   "oscam_rev.txt", "readme.md", "noto_color_emoji.zip",
                   "oscam_emu_toolkit2.png", "oscam-patch-generator.png",
                   "speedy_oscam_managert.png", "final-oscam-emu-patch-maker.png",
                   "final-englisch.png", "speedy_banner.png"}


class RecoveryError(RuntimeError):
    pass


class RecoveryBusyError(OSError):
    """Il blocco del sistema operativo non è disponibile."""


def _lstat(path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _sync_dir(path):
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def _private(path, *, directory, create=False, check_mode=True):
    if create and _lstat(path) is None:
        path.mkdir(mode=0o700)
        _sync_dir(path.parent)
    info = _lstat(path)
    if info is None or not (stat.S_ISDIR(info.st_mode) if directory
                            else stat.S_ISREG(info.st_mode)):
        raise RecoveryError(f"Elemento di ripristino non sicuro: {path}")
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise RecoveryError(f"Proprietario del ripristino non valido: {path}")
    if check_mode and os.name == "posix" and stat.S_IMODE(info.st_mode) != (0o700 if directory else 0o600):
        raise RecoveryError(f"Permessi del ripristino non sicuri: {path}")
    # Windows: rifiuta anche junction e altri reparse point.
    if getattr(info, "st_file_attributes", 0) & 0x400:
        raise RecoveryError(f"Collegamento non sicuro: {path}")
    return info


def _store(project, create=False):
    backup = project / "backup"
    if _lstat(backup) is None:
        if not create:
            return None
        backup.mkdir(mode=0o700)
        _sync_dir(project)
    info = _lstat(backup)
    if not stat.S_ISDIR(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise RecoveryError("Cartella backup non sicura.")
    store = backup / STORE_NAME
    if not create and _lstat(store) is None:
        return None
    if hasattr(os, "getuid") and info.st_uid != os.getuid():
        raise RecoveryError("La cartella backup appartiene a un altro utente.")
    _private(store, directory=True, create=create)
    return store


class UpdateLock:
    """Blocco del sistema operativo, rilasciato anche se il processo termina."""

    def __init__(self, project):
        self.project = Path(project).resolve(strict=True)
        self.store = None
        self.fd = None
        self.targets = None

    def acquire(self, *, create=True):
        self.store = _store(self.project, create=create)
        if self.store is None:
            return False
        path = self.store / "lock"
        flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
        if _lstat(path) is not None:
            _private(path, directory=False)
        fd = os.open(path, flags, 0o600)
        try:
            info = _private(path, directory=False)
            opened = os.fstat(fd)
            if (info.st_dev, info.st_ino) != (opened.st_dev, opened.st_ino):
                raise RecoveryError("Il file di blocco è cambiato.")
            try:
                if os.name == "nt":
                    import msvcrt
                    if opened.st_size == 0:
                        os.write(fd, b"0")
                    os.lseek(fd, 0, os.SEEK_SET)
                    msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                # Non confondere un lock occupato/non disponibile con permessi
                # errati di una cartella priva di transazioni.
                raise RecoveryBusyError(
                    "Blocco di aggiornamento non disponibile. Attendere la fine "
                    "dell'aggiornamento o verificare il file lock."
                ) from exc
        except BaseException:
            os.close(fd)
            raise
        self.fd = fd
        return True

    def release(self):
        if self.fd is not None:
            fd, self.fd = self.fd, None
            os.close(fd)
        self.targets = None


def _target(project, name, *, create=False):
    if not isinstance(name, str):
        raise RecoveryError("Percorso di ripristino non valido.")
    parts = name.split("/")
    if (
        any(not p or p in (".", "..") or p.endswith((".", " "))
            or any(ord(c) < 32 or c in '\\/:*?"<>|' for c in p)
            or re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", p, re.I)
            for p in parts)
        or any(p.casefold() in PROTECTED_DIRS or "s3" in p.casefold() or "s4" in p.casefold()
               for p in parts[:-1])
        or parts[-1].casefold() in PROTECTED_DIRS
        or parts[-1].casefold() in PROTECTED_FILES
        or parts[-1].casefold().endswith(".ini")
    ):
        raise RecoveryError(f"Percorso di ripristino non sicuro: {name!r}")
    parent = project
    for part in parts[:-1]:
        child = parent / part
        info = _lstat(child)
        if info is None and create:
            child.mkdir()
            _sync_dir(parent)
            info = child.lstat()
        if info is not None and (not stat.S_ISDIR(info.st_mode)
                                 or getattr(info, "st_file_attributes", 0) & 0x400):
            raise RecoveryError(f"Cartella di destinazione non sicura: {child}")
        parent = child
    target = parent / parts[-1]
    info = _lstat(target)
    if info is not None and (not stat.S_ISREG(info.st_mode)
                             or getattr(info, "st_file_attributes", 0) & 0x400):
        raise RecoveryError(f"File di destinazione non sicuro: {target}")
    return target, info


def _digest(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for chunk in iter(lambda: src.read(1024**2), b""):
            h.update(chunk)
    return h.hexdigest()


def _json(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _copy_durable(source, destination, mode=0o600):
    # Solo file nuovi, in una cartella privata. Non seguire collegamenti.
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as out:
        shutil.copyfileobj(source, out, length=1024**2)
        if os.name == "posix":
            os.fchmod(out.fileno(), mode)
        out.flush()
        os.fsync(out.fileno())


def _cleanup(store, name):
    path = store / name
    if _lstat(path) is not None:
        _private(path, directory=True)
        shutil.rmtree(path)
        _sync_dir(store)


def ensure_no_pending(lock):
    if lock.fd is None:
        raise RecoveryError("Blocco di aggiornamento non acquisito.")
    if _lstat(lock.store / ACTIVE) is not None:
        raise RecoveryError("Aggiornamento incompleto. Riavvia il programma per il ripristino.")
    _cleanup(lock.store, PREPARING)
    _cleanup(lock.store, COMPLETED)


def prepare_update(lock, targets):
    """Crea le copie prima di modificare qualunque file applicativo."""
    ensure_no_pending(lock)
    project, store = lock.project, lock.store
    stage = store / PREPARING
    stage.mkdir(mode=0o700)
    entries, seen = [], set()
    try:
        for target in targets:
            name = Path(target).relative_to(project).as_posix()
            target, info = _target(project, name)
            canonical = name.casefold()
            if canonical in seen or len(entries) >= MAX_ENTRIES:
                raise RecoveryError("Destinazioni duplicate o troppo numerose.")
            seen.add(canonical)
            entry = {"path": name, "exists": info is not None, "mode": None, "sha256": None}
            if info is not None:
                saved = stage / f"{len(entries):05d}.bak"
                flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
                with os.fdopen(os.open(target, flags), "rb") as src:
                    opened = os.fstat(src.fileno())
                    if not stat.S_ISREG(opened.st_mode) or (opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino):
                        raise RecoveryError(f"File cambiato durante il backup: {name}")
                    _copy_durable(src, saved)
                entry.update(mode=stat.S_IMODE(info.st_mode) & 0o777, sha256=_digest(saved))
            entries.append(entry)
        if not entries:
            raise RecoveryError("Nessuna destinazione da aggiornare.")
        payload = {"schema": 1, "project": str(project), "entries": entries}
        envelope = {"payload": payload, "sha256": hashlib.sha256(_json(payload)).hexdigest()}
        data = _json(envelope)
        if len(data) > MAX_JOURNAL:
            raise RecoveryError("Registro di ripristino troppo grande.")
        _copy_durable(io.BytesIO(data), stage / "journal.json")
        _sync_dir(stage)
        os.replace(stage, store / ACTIVE)
        _sync_dir(store)
        lock.targets = {entry["path"] for entry in entries}
    except BaseException:
        _cleanup(store, PREPARING)
        raise


def _read_entries(lock):
    active = lock.store / ACTIVE
    _private(active, directory=True)
    journal = active / "journal.json"
    if _private(journal, directory=False).st_size > MAX_JOURNAL:
        raise RecoveryError("Registro di ripristino troppo grande.")
    try:
        envelope = json.loads(journal.read_text(encoding="utf-8"))
        payload = envelope["payload"]
        if (envelope["sha256"] != hashlib.sha256(_json(payload)).hexdigest()
                or payload["schema"] != 1 or payload["project"] != str(lock.project)):
            raise ValueError("Registro non corrispondente al progetto.")
        entries = payload["entries"]
        if not isinstance(entries, list) or not 0 < len(entries) <= MAX_ENTRIES:
            raise ValueError("Elenco dei file non valido.")
        seen = set()
        allowed = {"journal.json", "incoming.tmp"}
        for n, entry in enumerate(entries):
            name = entry["path"]
            _target(lock.project, name)
            if name.casefold() in seen or type(entry["exists"]) is not bool:
                raise ValueError("Destinazione duplicata o non valida.")
            seen.add(name.casefold())
            if entry["exists"]:
                saved = active / f"{n:05d}.bak"
                allowed.add(saved.name)
                _private(saved, directory=False)
                if (type(entry["mode"]) is not int or not 0 <= entry["mode"] <= 0o777
                        or not isinstance(entry["sha256"], str)
                        or _digest(saved) != entry["sha256"]):
                    raise ValueError(f"Backup danneggiato: {name}")
            elif entry["mode"] is not None or entry["sha256"] is not None:
                raise ValueError("Dati inattesi per un file nuovo.")
        for item in active.iterdir():
            if item.name not in allowed:
                raise ValueError(f"File inatteso nel ripristino: {item.name}")
            _private(item, directory=False, check_mode=item.name != "incoming.tmp")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        raise RecoveryError(f"Registro di ripristino non valido: {exc}") from exc
    return entries


def _incoming(lock):
    path = lock.store / ACTIVE / "incoming.tmp"
    if _lstat(path) is not None:
        _private(path, directory=False, check_mode=False)
        path.unlink()
    return path


def install_file(lock, target, source, mode):
    """Scrive su staging privato, poi sostituisce atomicamente il file."""
    name = Path(target).relative_to(lock.project).as_posix()
    if lock.fd is None or lock.targets is None or name not in lock.targets:
        raise RecoveryError(f"Destinazione non registrata: {name}")
    target, _ = _target(lock.project, name, create=True)
    temp = _incoming(lock)
    _copy_durable(source, temp, mode)
    for attempt in range(4):
        try:
            os.replace(temp, target)
            break
        except PermissionError:
            if attempt == 3:
                raise
            time.sleep(0.5 * (attempt + 1))
    _sync_dir(target.parent)
    _sync_dir(temp.parent)


def _finish(lock):
    os.replace(lock.store / ACTIVE, lock.store / COMPLETED)
    _sync_dir(lock.store)
    # La pulizia non cambia l'esito della transazione.
    try:
        _cleanup(lock.store, COMPLETED)
    except OSError:
        pass


def commit_update(lock):
    if lock.fd is None or lock.targets is None:
        raise RecoveryError("Nessun aggiornamento in corso.")
    _finish(lock)
    lock.targets = None


def rollback_update(lock):
    entries = _read_entries(lock)  # verifica tutte le copie prima del ripristino
    lock.targets = {entry["path"] for entry in entries}
    for n in reversed(range(len(entries))):
        entry = entries[n]
        target, info = _target(lock.project, entry["path"], create=entry["exists"])
        if entry["exists"]:
            saved = lock.store / ACTIVE / f"{n:05d}.bak"
            with saved.open("rb") as src:
                install_file(lock, target, src, entry["mode"])
        elif info is not None:
            target.unlink()
            _sync_dir(target.parent)
    _finish(lock)
    lock.targets = None
    return len(entries)


def _pending_absent(project):
    """True soltanto se l'assenza di aggiornamenti in corso è verificabile."""
    try:
        backup = Path(project) / "backup"
        if _lstat(backup) is None:
            return True
        # .stat() verifica anche che eventuali symlink siano accessibili.
        # Non eseguiamo scritture attraverso collegamenti.
        if not stat.S_ISDIR(backup.stat().st_mode):
            return False
        store = backup / STORE_NAME
        if _lstat(store) is None:
            return True
        if not stat.S_ISDIR(store.stat().st_mode):
            return False
        return all(_lstat(store / name) is None for name in (ACTIVE, PREPARING))
    except OSError:
        # Non leggibile NON equivale ad assente: bloccare per sicurezza.
        return False


def recover_at_startup(project):
    """Ripristina prima di importare l'interfaccia o altri moduli applicativi."""
    lock = UpdateLock(project)
    try:
        try:
            if not lock.acquire(create=False):
                return 0
        except (RecoveryError, PermissionError) as exc:
            # Soltanto se possiamo accertare che non esistano transazioni
            # attive o in preparazione, l'avvio può proseguire in sola lettura
            # del registro. Un successivo aggiornamento resta bloccato finché
            # la cartella di ripristino non soddisfa i controlli originari.
            if not _pending_absent(lock.project):
                raise
            print(f"[UPDATE] Avviso: nessun ripristino in corso; "
                  f"cartella di ripristino non utilizzabile ({exc}).", flush=True)
            return 0
        _cleanup(lock.store, PREPARING)
        _cleanup(lock.store, COMPLETED)
        if _lstat(lock.store / ACTIVE) is not None:
            return rollback_update(lock)
        return 0
    finally:
        lock.release()
