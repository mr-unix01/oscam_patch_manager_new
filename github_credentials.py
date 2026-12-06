"""Secure GitHub credential storage."""

import json
import os
import sys
import tempfile
from pathlib import Path
from paths import GITHUB_CONF_FILE

SERVICE = "OSCamPatchManager-GitHub"
CONFIG = Path(GITHUB_CONF_FILE)


def _account():
    return str(CONFIG.resolve())


def _backend():
    if sys.platform.startswith("linux"):
        from keyring.backends.SecretService import Keyring
        return Keyring()

    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()

    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
        return Keyring()

    raise ValueError("Secure keyring unavailable")


def _read():
    if not CONFIG.exists():
        return {}

    data = json.loads(CONFIG.read_text(encoding="utf-8"))

    if not isinstance(data, dict):
        raise ValueError("Invalid GitHub configuration")

    return data


def load_github_config(include_token=False):
    data = _read()

    if not data:
        return {}

    legacy = str(data.pop("token", "") or "")

    defaults = {
        "repo_url": "",
        "branch": "master",
        "emu_repo_url": "",
        "emu_branch": "master",
        "emu_upload_repo_url": "",
        "emu_upload_branch": "master",
        "username": "",
        "user_name": "speedy005",
        "user_email": "patch@oscam.local",
    }

    for key, value in defaults.items():
        data.setdefault(key, value)

    if include_token:
        try:
            token = _backend().get_password(SERVICE, _account())
            data["token"] = token if token is not None else legacy
        except Exception:
            raise ValueError("GitHub keyring unavailable") from None

    return data


def _write(data):
    fd, filename = tempfile.mkstemp(
        prefix=".github-config-",
        suffix=".tmp",
        dir=CONFIG.parent
    )

    temporary = Path(filename)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")

        temporary.replace(CONFIG)

    finally:
        if temporary.exists():
            temporary.unlink()


def save_github_config(config):
    if "token" not in config:
        raise ValueError("Missing credential field")

    data = _read()
    data.update(config)
    token = str(data.pop("token", "") or "").strip()

    try:
        backend = _backend()
        account = _account()

        if token:
            backend.set_password(SERVICE, account, token)

            if backend.get_password(SERVICE, account) != token:
                raise ValueError("Keyring verification failed")

            _write(data)

        else:
            previous = backend.get_password(SERVICE, account)
            _write(data)

            if previous is not None:
                backend.delete_password(SERVICE, account)

            if backend.get_password(SERVICE, account) is not None:
                raise ValueError("Keyring deletion failed")

    except Exception:
        raise ValueError("GitHub credential storage failed") from None
