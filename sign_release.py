"""Generazione e firma delle release ufficiali."""

import argparse
import hashlib
import json
import subprocess
import tempfile
from pathlib import Path

from update_security import verify_update, version_tuple
from update_delta import create_delta, delta_names, verify_delta_manifest, verify_delta_archive

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("version")
parser.add_argument("output")
parser.add_argument("--delta-from", metavar="VERSIONE", help="Crea anche il delta firmato dal tag indicato.")
args = parser.parse_args()
version = args.version
version_tuple(version)
if args.delta_from is not None and version_tuple(args.delta_from) >= version_tuple(version):
    parser.error("La versione di partenza deve precedere quella di destinazione.")

tag = f"v{version}"
output = Path(args.output).expanduser().resolve()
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
if args.delta_from is not None:
    base_commit = subprocess.check_output(
        ["git", "rev-parse", "--verify", f"refs/tags/v{args.delta_from}^{{commit}}"],
        text=True,
    ).strip()
    base_version = subprocess.check_output(
        ["git", "show", f"{base_commit}:version.txt"], text=True
    ).strip()
    if base_version != args.delta_from:
        raise RuntimeError("Versione del tag di partenza non corrispondente.")
    names += delta_names(args.delta_from)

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

    if args.delta_from is not None:
        base_archive = tmp / "base.zip"
        subprocess.run([
            "git", "archive", "--format=zip",
            f"--prefix=oscam-patch-manager-{base_version}/",
            f"--output={base_archive}", base_commit
        ], check=True)
        delta, delta_manifest = create_delta(
            base_archive.read_bytes(), package.read_bytes(), base_version, version
        )
        delta_zip_name, delta_manifest_name, delta_signature_name = delta_names(base_version)
        delta_zip = tmp / delta_zip_name
        signed_manifest = tmp / delta_manifest_name
        delta_signature = tmp / delta_signature_name
        delta_zip.write_bytes(delta)
        signed_manifest.write_bytes(delta_manifest)
        subprocess.run([
            "openssl", "pkeyutl", "-sign", "-rawin", "-inkey", str(key),
            "-in", str(signed_manifest), "-out", str(delta_signature)
        ], check=True)
        delta_info = verify_delta_manifest(
            delta_manifest, delta_signature.read_bytes(), base_version, version
        )
        verify_delta_archive(delta, delta_info, version)
        print(f"Delta {base_version} → {version} firmato e verificato ({len(delta):,} byte).")

    for name in names:
        (tmp / name).replace(output / name)

print(f"Release {version} firmata e verificata.")
print(f"Pacchetti disponibili in: {output}")
