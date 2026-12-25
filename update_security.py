"""Verifica crittografica degli aggiornamenti del programma."""

import ast
import hashlib
import hmac
import json
import re
import stat
import zipfile
from io import BytesIO

PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAROpm1w57YGEOJ2jxjtUlKpDAaYkfMLN6xarHzdjPFws=
-----END PUBLIC KEY-----
"""


def _verify_zip_members(members, root):
    if len(members) > 10_000 or sum(m.file_size for m in members) > 512 * 1024**2:
        raise ValueError("Archivio troppo grande.")

    seen = set()
    paths = {}
    for member in members:
        name = member.orig_filename
        directory = member.is_dir()
        parts = (name[:-1] if directory else name).split("/")
        kind = stat.S_IFMT(member.external_attr >> 16)
        if (
            parts[0] != root
            or (len(parts) == 1 and not directory)
            or any(
                part in ("", ".", "..")
                or part.endswith((".", " "))
                or any(ord(c) < 32 or c in '\\/:*?"<>|' for c in part)
                or re.fullmatch(r"(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", part, re.I)
                for part in parts
            )
            or kind not in (0, stat.S_IFDIR if directory else stat.S_IFREG)
            or member.flag_bits & 1
        ):
            raise ValueError(f"Elemento ZIP non sicuro: {name!r}")

        canonical = tuple(part.casefold() for part in parts)
        if canonical in seen:
            raise ValueError(f"Elemento ZIP duplicato: {name!r}")
        seen.add(canonical)

        for depth in range(1, len(parts) + 1):
            prefix = canonical[:depth]
            identity = (tuple(parts[:depth]), depth < len(parts) or directory)
            if paths.setdefault(prefix, identity) != identity:
                raise ValueError(f"Percorsi ZIP in conflitto: {name!r}")


def verify_archive(package, expected_version):
    """Controlla struttura e versione dello ZIP senza estrarlo."""
    root = f"oscam-patch-manager-{expected_version}"
    try:
        with zipfile.ZipFile(BytesIO(package)) as archive:
            _verify_zip_members(archive.infolist(), root)

            def read_version_file(filename):
                member = archive.getinfo(f"{root}/{filename}")
                if member.is_dir() or member.file_size > 1024**2:
                    raise ValueError(f"File di versione non valido: {filename}")
                return archive.read(member).decode("utf-8-sig")

            if read_version_file("version.txt").strip() != expected_version:
                raise ValueError("Versione interna di version.txt non corrispondente.")

            tree = ast.parse(read_version_file("paths.py"))
            versions = [
                node.value for node in tree.body
                if isinstance(node, ast.Assign)
                and any(
                    isinstance(target, ast.Name) and target.id == "APP_VERSION"
                    for target in node.targets
                )
            ]
            if (
                len(versions) != 1
                or not isinstance(versions[0], ast.Constant)
                or versions[0].value != expected_version
            ):
                raise ValueError("Versione interna di paths.py non corrispondente.")

            if archive.testzip() is not None:
                raise ValueError("Archivio ZIP danneggiato.")

    except (zipfile.BadZipFile, KeyError, SyntaxError, UnicodeError,
            RuntimeError, NotImplementedError, OSError, EOFError) as exc:
        raise ValueError("Archivio ZIP non valido o incompleto.") from exc


def verify_manifest_signature(manifest, signature):
    """Verifica la firma del manifesto con la chiave pubblica ufficiale."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.serialization import load_pem_public_key
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key = load_pem_public_key(PUBLIC_KEY)

    if not isinstance(key, Ed25519PublicKey):
        raise ValueError("Chiave pubblica non valida.")

    try:
        key.verify(signature, manifest)
    except InvalidSignature as exc:
        raise ValueError("Firma aggiornamento non valida.") from exc



def verify_update(package, manifest, signature, expected_version):
    """Verifica firma, versione e integrità del pacchetto."""
    verify_manifest_signature(manifest, signature)
    data = json.loads(manifest)

    if not isinstance(data, dict):
        raise ValueError("Manifesto non valido.")

    if data.get("format") != "oscam-patch-manager-update-v1":
        raise ValueError("Formato aggiornamento non riconosciuto.")

    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", expected_version):
        raise ValueError("Versione non valida.")

    if data.get("version") != expected_version:
        raise ValueError("Versione aggiornamento non corrispondente.")

    expected_hash = data.get("sha256", "")

    if not isinstance(expected_hash, str) or not re.fullmatch(
        r"[0-9a-f]{64}", expected_hash
    ):
        raise ValueError("SHA256 non valido.")

    actual_hash = hashlib.sha256(package).hexdigest()

    if not hmac.compare_digest(actual_hash, expected_hash):
        raise ValueError("Integrità SHA256 non valida.")

    verify_archive(package, expected_version)
    return True


RELEASE_URL = (
    "https://github.com/mr-unix01/"
    "oscam_patch_manager_new/releases/download"
)

API_URL = (
    "https://api.github.com/repos/mr-unix01/"
    "oscam_patch_manager_new/releases/latest"
)


def version_tuple(version):
    """Converte una versione in una tupla confrontabile."""
    if not isinstance(version, str) or not re.fullmatch(
        r"[0-9]+\.[0-9]+\.[0-9]+", version
    ):
        raise ValueError("Versione non valida.")
    return tuple(map(int, version.split(".")))


def latest_release_version():
    """Recupera la versione dell'ultima release pubblicata."""
    import requests

    response = requests.get(API_URL, timeout=(15, 30))
    response.raise_for_status()

    tag = response.json()["tag_name"]
    version = tag.removeprefix("v")
    version_tuple(version)
    return version


def download_verified_update(expected_version, current_version, *, project_dir=None, report=None):
    """Scarica e verifica il pacchetto prima dell'installazione."""
    import requests

    if expected_version is None:
        expected_version = latest_release_version()

    if version_tuple(expected_version) <= version_tuple(current_version):
        raise ValueError(
            "Installazione di una versione uguale o precedente bloccata."
        )

    base = f"{RELEASE_URL}/v{expected_version}"

    def download(filename):
        response = requests.get(
            f"{base}/{filename}", timeout=(15, 120)
        )
        response.raise_for_status()
        return response.content

    # Il chiamante storico (senza project_dir) continua a scaricare
    # esattamente il pacchetto completo ufficiale.
    if project_dir is not None:
        from update_delta import download_delta, DeltaUnavailable

        try:
            if report:
                report("Ricerca aggiornamento incrementale firmato...")
            package = download_delta(base, current_version, expected_version, project_dir)
        except DeltaUnavailable as exc:
            if report:
                report(f"{exc} Download del pacchetto completo...")
        else:
            if report:
                report("Pacchetto incrementale verificato e ricostruito.")
            return package

    manifest = download("manifest.json")
    signature = download("manifest.sig")
    package = download("update.zip")

    verify_update(package, manifest, signature, expected_version)

    return package
