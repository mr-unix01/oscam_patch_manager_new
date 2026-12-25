"""Test offline degli aggiornamenti incrementali: nessuna chiave reale o rete."""

import hashlib
import json
import os
import shutil
import subprocess
import stat
import sys
import tempfile
import types
import unittest
import zipfile
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import (
    Encoding, PublicFormat, PrivateFormat, NoEncryption,
)
import update_security as security
import update_delta as delta
import update_recovery as recovery

BASE = "2.2.50"
TARGET = "2.2.51"


def make_archive(version, files):
    output = BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        for name, (content, mode) in files.items():
            info = zipfile.ZipInfo(f"oscam-patch-manager-{version}/{name}")
            info.create_system = 3
            info.external_attr = (stat.S_IFREG | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, content)
    return output.getvalue()


def version_files(version):
    return {
        "version.txt": ((version + "\n").encode(), 0o644),
        "paths.py": (f'APP_VERSION = "{version}"\n'.encode(), 0o644),
    }


class FakeResponse:
    def __init__(self, content=None):
        self.content = content
        self.status_code = 404 if content is None else 200

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def raise_for_status(self):
        if self.status_code != 200:
            raise OSError("HTTP 404")

    def iter_content(self, chunk_size):
        for start in range(0, len(self.content), chunk_size):
            yield self.content[start:start + chunk_size]


class DeltaTests(unittest.TestCase):
    def setUp(self):
        self.key = Ed25519PrivateKey.generate()
        key_patch = patch.object(
            security, "PUBLIC_KEY",
            self.key.public_key().public_bytes(Encoding.PEM, PublicFormat.SubjectPublicKeyInfo)
        )
        key_patch.start()
        self.addCleanup(key_patch.stop)
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        stable = b"".join(hashlib.sha256(str(i).encode()).digest() for i in range(4096))
        self.base_files = {
            **version_files(BASE), "assets/stable.bin": (stable, 0o644),
            "modify.py": (b"old\n", 0o644), "start_linux.sh": (b"#!/bin/sh\n", 0o644),
            "obsolete.txt": (b"old file\n", 0o644),
        }
        self.target_files = {
            **version_files(TARGET), "assets/stable.bin": (stable, 0o644),
            "modify.py": (b"new\n", 0o644), "start_linux.sh": (b"#!/bin/sh\n", 0o755),
            "new.py": (b"new file\n", 0o644),
        }
        for name, (content, mode) in self.base_files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            path.chmod(mode)
        (self.root / "config.json").write_text('{"local": true}')
        self.base_package = make_archive(BASE, self.base_files)
        self.full_package = make_archive(TARGET, self.target_files)
        self.delta, self.manifest = delta.create_delta(
            self.base_package, self.full_package, BASE, TARGET
        )
        self.signature = self.key.sign(self.manifest)
        full_manifest = json.dumps({
            "format": "oscam-patch-manager-update-v1", "version": TARGET,
            "sha256": hashlib.sha256(self.full_package).hexdigest(),
        }).encode()
        z, m, s = delta.delta_names(BASE)
        self.responses = {
            z: self.delta, m: self.manifest, s: self.signature,
            "update.zip": self.full_package, "manifest.json": full_manifest,
            "manifest.sig": self.key.sign(full_manifest),
        }
        self.requests = []
        mock_requests = types.SimpleNamespace(get=self.get)
        requests_patch = patch.dict(sys.modules, {"requests": mock_requests})
        requests_patch.start()
        self.addCleanup(requests_patch.stop)

    def get(self, url, **kwargs):
        name = url.rsplit("/", 1)[-1]
        self.requests.append(name)
        return FakeResponse(self.responses.get(name))

    def verify(self, manifest=None, signature=None, base=BASE, target=TARGET):
        return delta.verify_delta_manifest(
            self.manifest if manifest is None else manifest,
            self.signature if signature is None else signature,
            base, target,
        )

    def download(self, current=BASE):
        return security.download_verified_update(TARGET, current, project_dir=self.root)

    def assert_target(self, package):
        with zipfile.ZipFile(BytesIO(package)) as archive:
            prefix = f"oscam-patch-manager-{TARGET}/"
            actual = {
                info.filename[len(prefix):]: (
                    archive.read(info), (info.external_attr >> 16) & 0o777
                )
                for info in archive.infolist() if not info.is_dir()
            }
        self.assertEqual(actual, self.target_files)

    def test_only_changed_files_and_mode_changes(self):
        self.assertLess(len(self.delta), len(self.full_package) // 10)
        with zipfile.ZipFile(BytesIO(self.delta)) as archive:
            names = {name.split("/", 1)[1] for name in archive.namelist()}
        self.assertEqual(names, {"paths.py", "version.txt", "modify.py", "new.py", "start_linux.sh"})

    def test_reconstruct_exact_target(self):
        self.assert_target(self.download())
        self.assertNotIn("update.zip", self.requests)
        self.assertEqual((self.root / "modify.py").read_bytes(), b"old\n")
        self.assertEqual((self.root / "config.json").read_text(), '{"local": true}')

    def test_fallback_for_modified_unchanged_file(self):
        (self.root / "assets/stable.bin").write_bytes(b"modified")
        self.assertEqual(self.download(), self.full_package)
        self.assertIn("update.zip", self.requests)

    def test_fallback_for_same_size_modified_file(self):
        p = self.root / "assets/stable.bin"
        content = p.read_bytes()
        p.write_bytes(bytes([content[0] ^ 1]) + content[1:])
        self.assertEqual(self.download(), self.full_package)

    def test_fallback_for_missing_file(self):
        (self.root / "assets/stable.bin").unlink()
        self.assertEqual(self.download(), self.full_package)

    def test_fallback_for_symlink(self):
        p = self.root / "assets/stable.bin"
        other = self.root / "other.bin"
        p.rename(other)
        try:
            p.symlink_to(other)
        except OSError:
            self.skipTest("Symlink non disponibile")
        self.assertEqual(self.download(), self.full_package)

    def test_fallback_for_missing_delta(self):
        self.responses.pop(delta.delta_names(BASE)[1])
        self.assertEqual(self.download(), self.full_package)

    def test_fallback_for_unlisted_base(self):
        self.assertEqual(self.download(current="2.2.49"), self.full_package)

    def test_full_api_backwards_compatible(self):
        self.assertEqual(
            security.download_verified_update(TARGET, BASE), self.full_package
        )
        self.assertEqual(self.requests, ["manifest.json", "manifest.sig", "update.zip"])

    def test_modified_manifest_blocked_without_fallback(self):
        self.responses[delta.delta_names(BASE)[1]] += b" "
        with self.assertRaises(ValueError):
            self.download()
        self.assertNotIn("update.zip", self.requests)

    def test_wrong_signature_blocked(self):
        self.responses[delta.delta_names(BASE)[2]] = Ed25519PrivateKey.generate().sign(self.manifest)
        with self.assertRaises(ValueError):
            self.download()
        self.assertNotIn("update.zip", self.requests)

    def test_missing_signature_blocked(self):
        self.responses.pop(delta.delta_names(BASE)[2])
        with self.assertRaises(OSError):
            self.download()
        self.assertNotIn("update.zip", self.requests)

    def test_modified_delta_blocked_without_fallback(self):
        self.responses[delta.delta_names(BASE)[0]] += b"tampered"
        with self.assertRaises(ValueError):
            self.download()
        self.assertNotIn("update.zip", self.requests)

    def test_wrong_base_or_target_blocked(self):
        for base, target in (("2.2.49", TARGET), (BASE, "2.2.52")):
            with self.assertRaises(ValueError):
                self.verify(base=base, target=target)

    def test_downgrade_and_same_version_blocked(self):
        for current in (TARGET, "2.2.52"):
            with self.assertRaises(ValueError):
                self.download(current)
        self.assertEqual(self.requests, [])

    def signed_inventory(self, transform):
        data = json.loads(self.manifest)
        transform(data)
        manifest = json.dumps(data).encode()
        return self.verify(manifest, self.key.sign(manifest))

    def test_unsafe_inventory_paths_blocked(self):
        for name in ("../escape", "/absolute", "a\\escape", "aux.txt", "a/../b", "ASSETS/STABLE.BIN"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.signed_inventory(lambda d: d["files"].update({name: d["files"]["modify.py"]}))

    def test_duplicate_json_keys_blocked(self):
        manifest = b'{"version":"2.2.51",' + self.manifest[1:]
        with self.assertRaises(ValueError):
            self.verify(manifest, self.key.sign(manifest))

    def test_inconsistent_signed_inventory_blocked(self):
        data = self.signed_inventory(lambda d: d["files"]["modify.py"].update(sha256="0" * 64))
        with self.assertRaises(ValueError):
            delta.reconstruct_update(self.delta, data, TARGET, self.root)

    def test_missing_version_marker_blocked(self):
        with self.assertRaises(ValueError):
            self.signed_inventory(lambda d: d["files"].pop("paths.py"))

    def test_signer_with_real_git_tags(self):
        if not shutil.which("git") or not shutil.which("openssl"):
            self.skipTest("Git oppure OpenSSL non disponibile")
        with tempfile.TemporaryDirectory() as directory:
            tmp = Path(directory)
            repo = tmp / "repo"
            scripts = tmp / "scripts"
            home = tmp / "home"
            output = tmp / "output"
            for path in (repo, scripts, home):
                path.mkdir()
            source = Path(security.__file__).parent
            for name in ("sign_release.py", "update_security.py", "update_delta.py"):
                shutil.copyfile(source / name, scripts / name)
            with (scripts / "update_security.py").open("a", encoding="utf-8") as file:
                file.write("\nPUBLIC_KEY = " + repr(security.PUBLIC_KEY) + "\n")
            keyfile = home / ".config/oscam-patch-manager/keys/update_private.pem"
            keyfile.parent.mkdir(parents=True)
            keyfile.write_bytes(self.key.private_bytes(
                Encoding.PEM, PrivateFormat.PKCS8, NoEncryption()
            ))
            keyfile.chmod(0o600)
            env = dict(os.environ, HOME=str(home), USERPROFILE=str(home))
            def git(*args):
                subprocess.run(
                    ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
                    cwd=repo, env=env, check=True, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )

            git("init", "-q")
            for version, files in ((BASE, self.base_files), (TARGET, self.target_files)):
                for name, (content, mode) in files.items():
                    path = repo / name
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(content)
                    path.chmod(mode)
                if version == TARGET:
                    (repo / "obsolete.txt").unlink()
                git("add", "-A")
                git("commit", "-qm", version)
                git("tag", "v" + version)
            subprocess.run(
                [sys.executable, str(scripts / "sign_release.py"), TARGET,
                 str(output), "--delta-from", BASE],
                cwd=repo, env=env, check=True, capture_output=True,
            )
            full = (output / "update.zip").read_bytes()
            self.assertTrue(security.verify_update(
                full, (output / "manifest.json").read_bytes(),
                (output / "manifest.sig").read_bytes(), TARGET
            ))
            z, m, sig = delta.delta_names(BASE)
            manifest_data = delta.verify_delta_manifest(
                (output / m).read_bytes(), (output / sig).read_bytes(), BASE, TARGET
            )
            rebuilt = delta.reconstruct_update(
                (output / z).read_bytes(), manifest_data, TARGET, self.root
            )
            with zipfile.ZipFile(BytesIO(full)) as archive:
                expected = delta._inventory(archive, TARGET)
            with zipfile.ZipFile(BytesIO(rebuilt)) as archive:
                self.assertEqual(delta._inventory(archive, TARGET), expected)

    def test_install_and_recovery_with_reconstructed_archive(self):
        package = self.download()
        lock = recovery.UpdateLock(self.root)
        lock.acquire()
        try:
            with zipfile.ZipFile(BytesIO(package)) as archive:
                items = [(i, self.root / i.filename.split("/", 1)[1]) for i in archive.infolist()]
                recovery.prepare_update(lock, [target for _, target in items])
                for i, target in items:
                    with archive.open(i) as source:
                        recovery.install_file(lock, target, source, (i.external_attr >> 16) & 0o777)
                self.assertEqual((self.root / "version.txt").read_text().strip(), TARGET)
                self.assertEqual((self.root / "modify.py").read_bytes(), b"new\n")
                recovery.rollback_update(lock)
            self.assertEqual((self.root / "version.txt").read_text().strip(), BASE)
            self.assertEqual((self.root / "modify.py").read_bytes(), b"old\n")
            self.assertFalse((self.root / "new.py").exists())
            self.assertEqual((self.root / "config.json").read_text(), '{"local": true}')
        finally:
            lock.release()


if __name__ == "__main__":
    unittest.main()
