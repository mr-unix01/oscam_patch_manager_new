
import hashlib
import os
import re
import shutil
import stat
import tempfile
from pathlib import Path

SPEEDY_FILES = {
    "run_speedy.py": 65536,
    "speedy-installer.pyz": 2097152,
}


def publish_native_no_replace(source, target):
    import ctypes
    import sys

    if os.name == "nt":
        os.rename(source, target)
        return

    if sys.platform != "linux":
        raise OSError("Unsupported publication platform")

    libc = ctypes.CDLL(None, use_errno=True)
    rename = getattr(libc, "renameat2", None)

    if rename is None:
        raise OSError("Exclusive directory publication unavailable")

    rename.argtypes = [
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_int,
        ctypes.c_char_p,
        ctypes.c_uint,
    ]
    rename.restype = ctypes.c_int

    result = rename(
        -100, os.fsencode(source),
        -100, os.fsencode(target),
        1,
    )

    if result != 0:
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), str(target))


def is_wsl():
    import sys

    if sys.platform != "linux":
        return False

    try:
        release = Path(
            "/proc/sys/kernel/osrelease"
        ).read_text(encoding="utf-8").casefold()
    except OSError:
        return False

    return "microsoft" in release or "wsl" in release


def publish_windows_from_wsl(source, target):
    import base64
    import errno
    import shutil
    import subprocess
    from pathlib import PureWindowsPath

    powershell = shutil.which("powershell.exe")
    converter = shutil.which("wslpath")

    if not powershell or not converter:
        raise OSError("WSL Windows interoperability unavailable")

    def convert(path):
        result = subprocess.run(
            [converter, "-w", str(path)],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )

        value = result.stdout.rstrip("\r\n")
        parsed = PureWindowsPath(value)

        if (
            not parsed.is_absolute()
            or not re.fullmatch(r"[A-Za-z]:", parsed.drive)
            or "\n" in value
            or "\r" in value
        ):
            raise ValueError("Unsupported Windows volume")

        return value

    source_win = convert(source)
    target_win = convert(target)

    if (
        PureWindowsPath(source_win).parent
        != PureWindowsPath(target_win).parent
    ):
        raise ValueError("Publication requires a common parent")

    def literal(value):
        return "'" + value.replace("'", "''") + "'"

    script = (
        "$ErrorActionPreference = 'Stop'\n"
        "try {\n"
        "    [System.IO.Directory]::Move("
        + literal(source_win)
        + ", "
        + literal(target_win)
        + ")\n"
        "    exit 0\n"
        "} catch {\n"
        "    [Console]::Error.WriteLine("
        "$_.Exception.Message)\n"
        "    exit 1\n"
        "}\n"
    )

    encoded = base64.b64encode(
        script.encode("utf-16-le")
    ).decode("ascii")

    result = subprocess.run(
        [
            powershell,
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            encoded,
        ],
        capture_output=True,
        timeout=30,
    )

    if result.returncode != 0:
        if os.path.lexists(target):
            raise FileExistsError(
                errno.EEXIST,
                os.strerror(errno.EEXIST),
                str(target),
            )

        raise OSError(
            "Windows directory publication failed"
        )

    if os.path.lexists(source) or not target.is_dir():
        raise OSError(
            "Windows publication postcondition failed"
        )


def publish_directory_no_replace(source, target):
    import errno

    try:
        publish_native_no_replace(source, target)
        return

    except OSError as exc:
        # Keine Ausweichmethode bei vorhandenen Zielen,
        # fehlenden Berechtigungen oder anderen Fehlern.
        if exc.errno not in (
            errno.EINVAL,
            errno.ENOSYS,
            errno.EOPNOTSUPP,
        ):
            raise

        if not is_wsl():
            raise

        if os.path.lexists(target):
            raise FileExistsError(
                errno.EEXIST,
                os.strerror(errno.EEXIST),
                str(target),
            )

        if not source.is_dir() or source.is_symlink():
            raise

    publish_windows_from_wsl(source, target)


def provision_speedy_components(
    project_root,
    archive,
    archive_prefix,
    expected_hashes,
):

    import stat as _speedy_stat
    from pathlib import Path as _SpeedyPath

    for _speedy_name in (
        "speedy_oscam_build",
        "speedy_bootstrap",
    ):
        _speedy_path = _SpeedyPath(project_root) / _speedy_name

        try:
            _speedy_info = _speedy_path.lstat()
        except FileNotFoundError:
            continue

        if (
            not _speedy_stat.S_ISDIR(_speedy_info.st_mode)
            or _speedy_path.is_symlink()
            or getattr(
                _speedy_info, "st_file_attributes", 0
            ) & 0x400
            or (
                hasattr(_speedy_path, "is_junction")
                and _speedy_path.is_junction()
            )
        ):
            raise ValueError("Unsafe Speedy directory")

    root = Path(project_root).resolve(strict=True)

    if not root.is_dir():
        raise ValueError("Invalid project root")

    target = root / "speedy_oscam_build"
    legacy = root / "speedy_bootstrap"

    if os.path.lexists(target):
        if target.is_symlink() or not target.is_dir():
            raise ValueError("Unsafe Speedy directory")

        return "existing_preserved"

    if os.path.lexists(legacy):
        return migrate_legacy_speedy(root)

    if set(expected_hashes) != set(SPEEDY_FILES):
        raise ValueError("Invalid component inventory")

    if not all(
        isinstance(value, str)
        and re.fullmatch(r"[0-9a-f]{64}", value)
        for value in expected_hashes.values()
    ):
        raise ValueError("Invalid component hashes")

    prefix = (
        archive_prefix.rstrip("/")
        + "/speedy_oscam_build/"
    )

    entries = [
        item for item in archive.infolist()
        if item.filename.startswith(prefix)
        and item.filename != prefix
    ]

    expected_names = {
        prefix + name for name in SPEEDY_FILES
    }

    if (
        len(entries) != len(expected_names)
        or {item.filename for item in entries}
        != expected_names
    ):
        raise ValueError("Unexpected component inventory")

    verified = {}

    for item in entries:
        name = item.filename[len(prefix):]
        maximum = SPEEDY_FILES[name]
        mode = item.external_attr >> 16
        kind = stat.S_IFMT(mode)

        if (
            item.is_dir()
            or kind not in (0, stat.S_IFREG)
            or not 0 < item.file_size <= maximum
        ):
            raise ValueError("Unsafe component entry")

        with archive.open(item, "r") as stream:
            data = stream.read(maximum + 1)

        if len(data) != item.file_size:
            raise ValueError("Invalid component size")

        if hashlib.sha256(data).hexdigest() != expected_hashes[name]:
            raise ValueError("Component integrity failure")

        verified[name] = data

    staging = Path(tempfile.mkdtemp(
        prefix=".speedy-provision-",
        dir=root,
    ))

    try:
        for name, data in verified.items():
            path = staging / name

            with path.open("xb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())

        if os.path.lexists(legacy):
            return "legacy_preserved"

        publish_directory_no_replace(staging, target)

        return "provisioned"

    finally:
        if staging.exists():
            shutil.rmtree(staging)


def migrate_legacy_speedy(project_root):
    """Move only a recognized, unmodified legacy bootstrap."""
    import hashlib
    import os
    import stat
    from pathlib import Path

    root = Path(project_root).resolve(strict=True)
    target = root / "speedy_oscam_build"
    legacy = root / "speedy_bootstrap"

    expected = {
        "run_speedy.py":
            "fce813a68bf98ed197f6e2eebc133ddde05a9da8fe0c5a9b0fb2b3af7bd32660",
        "speedy-installer.pyz":
            "7c25870bd5138178912d3af102617138111318075a015d38a04ce998abefffef",
    }

    limits = {
        "run_speedy.py": 65536,
        "speedy-installer.pyz": 2097152,
    }

    def safe_directory(path):
        info = path.lstat()

        if (
            not stat.S_ISDIR(info.st_mode)
            or path.is_symlink()
            or getattr(info, "st_file_attributes", 0) & 0x400
            or getattr(path, "is_junction", lambda: False)()
        ):
            raise ValueError("Unsafe Speedy directory")

    for path in (target, legacy):
        if os.path.lexists(path):
            safe_directory(path)

    if os.path.lexists(target):
        return "existing_preserved"

    if not os.path.lexists(legacy):
        return "legacy_absent"

    def verified_inventory():
        safe_directory(legacy)

        entries = {
            child.name: child
            for child in legacy.iterdir()
        }

        if set(entries) != set(expected):
            return False

        for name, child in entries.items():
            info = child.lstat()

            if (
                not stat.S_ISREG(info.st_mode)
                or child.is_symlink()
                or info.st_nlink != 1
                or getattr(info, "st_file_attributes", 0) & 0x400
                or not 0 < info.st_size <= limits[name]
            ):
                return False

            with child.open("rb") as stream:
                data = stream.read(limits[name] + 1)

            if len(data) != info.st_size:
                return False

            if hashlib.sha256(data).hexdigest() != expected[name]:
                return False

        return True

    if not verified_inventory():
        return "legacy_preserved"

    if os.path.lexists(target):
        return "existing_preserved"

    if not verified_inventory():
        return "legacy_preserved"

    publish_directory_no_replace(legacy, target)

    return "legacy_migrated"
