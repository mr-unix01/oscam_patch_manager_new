"""Verifica crittografica degli aggiornamenti del programma."""

import hashlib
import hmac
import json
import re

PUBLIC_KEY = b"""-----BEGIN PUBLIC KEY-----
MCowBQYDK2VwAyEAROpm1w57YGEOJ2jxjtUlKpDAaYkfMLN6xarHzdjPFws=
-----END PUBLIC KEY-----
"""


def verify_update(package, manifest, signature, expected_version):
    """Verifica firma, versione e integrità del pacchetto."""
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


def download_verified_update(expected_version, current_version):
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

    manifest = download("manifest.json")
    signature = download("manifest.sig")
    package = download("update.zip")

    verify_update(package, manifest, signature, expected_version)

    return package
