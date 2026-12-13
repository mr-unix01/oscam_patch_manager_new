"""Generazione e firma delle release ufficiali."""

import hashlib
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from update_security import verify_update, version_tuple

version = sys.argv[1]
version_tuple(version)

tag = f"v{version}"
output = Path(sys.argv[2]).expanduser().resolve()
output.mkdir(parents=True, exist_ok=True)

key = (
    Path.home()
    / ".config/oscam-patch-manager/keys/update_private.pem"
)

commit = subprocess.check_output(
    ["git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}"],
    text=True
).strip()

stored_version = subprocess.check_output(
    ["git", "show", f"{commit}:version.txt"],
    text=True
).strip()

if stored_version != version:
    raise RuntimeError("Versione del tag non corrispondente.")

names = ("update.zip", "manifest.json", "manifest.sig")

if any((output / name).exists() for name in names):
    raise RuntimeError("Pacchetto già esistente nella destinazione.")

with tempfile.TemporaryDirectory(dir=output) as directory:
    tmp = Path(directory)
    package = tmp / "update.zip"
    manifest = tmp / "manifest.json"
    signature = tmp / "manifest.sig"

    subprocess.run([
        "git", "archive",
        "--format=zip",
        f"--prefix=oscam-patch-manager-{version}/",
        f"--output={package}",
        commit
    ], check=True)

    manifest.write_text(json.dumps({
        "format": "oscam-patch-manager-update-v1",
        "version": version,
        "sha256": hashlib.sha256(package.read_bytes()).hexdigest()
    }, indent=2) + "\n", encoding="utf-8")

    subprocess.run([
        "openssl", "pkeyutl", "-sign", "-rawin",
        "-inkey", str(key),
        "-in", str(manifest),
        "-out", str(signature)
    ], check=True)

    verify_update(
        package.read_bytes(),
        manifest.read_bytes(),
        signature.read_bytes(),
        version
    )

    for name in names:
        (tmp / name).replace(output / name)

print(f"Release {version} firmata e verificata.")
print(f"Pacchetti disponibili in: {output}")
