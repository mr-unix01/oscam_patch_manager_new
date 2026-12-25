"""Pacchetti incrementali firmati: ricostruzione verificata senza scritture locali."""

import hashlib
import hmac
import json
import os
import re
import stat
import zipfile
from io import BytesIO
from pathlib import Path

from update_security import (
    _verify_zip_members, verify_archive, verify_manifest_signature, version_tuple,
)

FORMAT = "oscam-patch-manager-delta-v1"
MAX_MANIFEST = 4 * 1024**2
MAX_PACKAGE = 520 * 1024**2
HASH = re.compile(r"[0-9a-f]{64}")


class DeltaUnavailable(Exception):
    """Il pacchetto completo è necessario (delta assente o base locale diversa)."""


def _digest(data):
    return hashlib.sha256(data).hexdigest()


def _root(version):
    return f"oscam-patch-manager-{version}/"


def delta_names(base_version):
    version_tuple(base_version)
    prefix = f"delta-from-{base_version}"
    return (prefix + ".zip", prefix + ".json", prefix + ".sig")


def _unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Chiave duplicata nel manifesto incrementale.")
        result[key] = value
    return result


def _entry(name, meta):
    info = zipfile.ZipInfo(name)
    info.create_system = 3
    info.external_attr = (stat.S_IFREG | meta["mode"]) << 16
    info.compress_type = zipfile.ZIP_DEFLATED
    info.file_size = meta["size"]
    return info


def _meta(archive, info):
    content = archive.read(info)
    return {
        "size": len(content),
        "sha256": _digest(content),
        "mode": (info.external_attr >> 16) & 0o777,
    }


def _inventory(archive, version):
    prefix = _root(version)
    return {
        info.filename[len(prefix):]: _meta(archive, info)
        for info in archive.infolist() if not info.is_dir()
    }


def create_delta(base_package, full_package, base_version, target_version):
    """Da due ZIP dei tag crea il delta e il manifesto da firmare."""
    if version_tuple(base_version) >= version_tuple(target_version):
        raise ValueError("Versione di partenza del delta non valida.")
    verify_archive(base_package, base_version)
    verify_archive(full_package, target_version)
    prefix = _root(target_version)
    output = BytesIO()
    with zipfile.ZipFile(BytesIO(base_package)) as old, \
            zipfile.ZipFile(BytesIO(full_package)) as new:
        old_files = _inventory(old, base_version)
        files = _inventory(new, target_version)
        with zipfile.ZipFile(output, "w") as delta:
            for name, meta in sorted(files.items()):
                if name in ("version.txt", "paths.py") or old_files.get(name) != meta:
                    delta.writestr(_entry(prefix + name, meta), new.read(prefix + name))

    package = output.getvalue()
    verify_archive(package, target_version)
    manifest = (json.dumps({
        "format": FORMAT,
        "from_version": base_version,
        "version": target_version,
        "sha256": _digest(package),
        "files": files,
    }, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")
    if len(manifest) > MAX_MANIFEST:
        raise ValueError("Manifesto incrementale troppo grande.")
    return package, manifest


def verify_delta_manifest(manifest, signature, base_version, target_version):
    """Autentica inventario, versione di base e versione finale prima di leggere file."""
    if len(manifest) > MAX_MANIFEST or len(signature) != 64:
        raise ValueError("Dimensione del manifesto o della firma incrementale non valida.")
    verify_manifest_signature(manifest, signature)
    data = json.loads(manifest, object_pairs_hook=_unique_pairs)
    if (
        not isinstance(data, dict)
        or data.get("format") != FORMAT
        or data.get("from_version") != base_version
        or data.get("version") != target_version
        or version_tuple(base_version) >= version_tuple(target_version)
        or not isinstance(data.get("sha256"), str)
        or not HASH.fullmatch(data["sha256"])
    ):
        raise ValueError("Manifesto incrementale o versione non validi.")

    files = data.get("files")
    if (
        not isinstance(files, dict) or len(files) > 10_000
        or not {"paths.py", "version.txt"}.issubset(files)
    ):
        raise ValueError("Inventario dell'aggiornamento incrementale non valido.")

    members = []
    prefix = _root(target_version)
    for name, meta in files.items():
        if (
            not isinstance(name, str) or not name or name.endswith("/")
            or not isinstance(meta, dict)
            or set(meta) != {"size", "sha256", "mode"}
            or type(meta["size"]) is not int or not 0 <= meta["size"] <= 512 * 1024**2
            or type(meta["mode"]) is not int or not 0 <= meta["mode"] <= 0o777
            or not isinstance(meta["sha256"], str) or not HASH.fullmatch(meta["sha256"])
        ):
            raise ValueError("Elemento dell'inventario incrementale non valido.")
        members.append(_entry(prefix + name, meta))
    _verify_zip_members(members, prefix[:-1])
    return data


def verify_delta_archive(package, data, target_version):
    if len(package) > MAX_PACKAGE or not hmac.compare_digest(_digest(package), data["sha256"]):
        raise ValueError("Integrità SHA256 del delta non valida.")
    verify_archive(package, target_version)
    with zipfile.ZipFile(BytesIO(package)) as archive:
        for name, meta in _inventory(archive, target_version).items():
            if data["files"].get(name) != meta:
                raise ValueError("File incrementale diverso dall'inventario firmato.")


def _local_content(root, name, meta):
    """Non seguire collegamenti; leggere al massimo la dimensione firmata + 1."""
    path = root
    try:
        for part in name.split("/"):
            path = path / part
            attrs = path.lstat()
            # Rifiuta symlink e punti di reparse Windows, anche nelle cartelle.
            if stat.S_ISLNK(attrs.st_mode) or (
                getattr(attrs, "st_file_attributes", 0) & 0x400
            ):
                raise OSError("Collegamento simbolico")
        if not stat.S_ISREG(attrs.st_mode) or attrs.st_size != meta["size"]:
            raise OSError("File di base diverso")
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
        flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as file:
            opened = os.fstat(file.fileno())
            if not stat.S_ISREG(opened.st_mode) or opened.st_size != meta["size"]:
                raise OSError("File di base diverso")
            content = file.read(meta["size"] + 1)
    except OSError as exc:
        raise DeltaUnavailable("Installazione locale diversa dalla base incrementale.") from exc
    if len(content) != meta["size"] or not hmac.compare_digest(_digest(content), meta["sha256"]):
        raise DeltaUnavailable("Installazione locale diversa dalla base incrementale.")
    return content


def reconstruct_update(package, data, target_version, project_dir):
    """Ricostruisce tutti i file del target autenticato. Non modifica l'installazione."""
    verify_delta_archive(package, data, target_version)
    root = Path(project_dir).resolve()
    prefix = _root(target_version)
    result = BytesIO()
    with zipfile.ZipFile(BytesIO(package)) as delta, zipfile.ZipFile(result, "w") as full:
        present = {info.filename for info in delta.infolist() if not info.is_dir()}
        for name, meta in sorted(data["files"].items()):
            full_name = prefix + name
            content = (
                delta.read(full_name) if full_name in present
                else _local_content(root, name, meta)
            )
            full.writestr(_entry(full_name, meta), content)

    rebuilt = result.getvalue()
    verify_archive(rebuilt, target_version)
    return rebuilt


def download_delta(release_url, base_version, target_version, project_dir):
    """Il delta è opzionale; errori crittografici non attivano il ripiego."""
    import requests

    package_name, manifest_name, signature_name = delta_names(base_version)

    def download(name, limit, *, optional=False):
        with requests.get(
            f"{release_url}/{name}", timeout=(15, 120), stream=True
        ) as response:
            if optional and response.status_code == 404:
                raise DeltaUnavailable("Delta non disponibile per questa versione.")
            response.raise_for_status()
            content = BytesIO()
            for chunk in response.iter_content(chunk_size=65536):
                if content.tell() + len(chunk) > limit:
                    raise ValueError("File incrementale troppo grande.")
                content.write(chunk)
            return content.getvalue()

    manifest = download(manifest_name, MAX_MANIFEST, optional=True)
    signature = download(signature_name, 64)
    data = verify_delta_manifest(manifest, signature, base_version, target_version)
    package = download(package_name, MAX_PACKAGE)
    return reconstruct_update(package, data, target_version, project_dir)
