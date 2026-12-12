"""Verifica delle regole Auto-Fix firmate con Ed25519."""

import json
from pathlib import Path

TRUSTED_PUBLIC_KEY = b'-----BEGIN PUBLIC KEY-----\nMCowBQYDK2VwAyEAZmv2VXby74biKu//R7RyAJxrTbWJwUV/870bpWJfuOA=\n-----END PUBLIC KEY-----\n'

SUPPORTED_RULES = {
    "globals.h": "CS_VERSION",
    "module-webif.c": "WEBIF_READER_SAVE",
}


def load_verified_rules(directory=None):
    """Carica esclusivamente regole autentiche e supportate."""

    if directory is None:
        directory = Path(__file__).resolve().parent / "autofix"

    directory = Path(directory)

    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import (
            Ed25519PublicKey,
        )

        data = (directory / "rules.json").read_bytes()
        signature = (directory / "rules.sig").read_bytes()

        key = serialization.load_pem_public_key(TRUSTED_PUBLIC_KEY)

        if not isinstance(key, Ed25519PublicKey):
            raise ValueError("Chiave pubblica non valida.")

        key.verify(signature, data)

        archive = json.loads(data)

        if archive.get("schema") != 1:
            raise ValueError("Schema delle regole non supportato.")

        rules = archive.get("rules")

        if not isinstance(rules, dict):
            raise ValueError("Archivio delle regole non valido.")

        for filename, rule in rules.items():
            if SUPPORTED_RULES.get(filename) != rule:
                raise ValueError("Regola Auto-Fix non supportata.")

        return rules

    except ImportError as exc:
        raise RuntimeError(
            "Libreria cryptography non disponibile. "
            "Eseguire nuovamente l'installer del programma "
            "per installare le dipendenze mancanti."
        ) from exc

    except Exception as exc:
        raise RuntimeError(
            "Verifica delle regole Auto-Fix non riuscita."
        ) from exc
