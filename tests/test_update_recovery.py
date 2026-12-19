"""Test del journal persistente, senza GUI né accesso alla rete."""
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

# Eseguibile anche dalla directory principale del progetto.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import update_recovery as recovery


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.old = self.root / "start_linux.sh"
        self.old.write_bytes(b"versione precedente")
        self.old.chmod(0o755)
        self.new = self.root / "new.py"
        self.config = self.root / "config.json"
        self.config.write_bytes(b'{"keep": true}')
        self.module_dir = Path(recovery.__file__).parent

    def lock(self):
        lock = recovery.UpdateLock(self.root)
        lock.acquire()
        self.addCleanup(lock.release)
        return lock

    def interrupted(self):
        script = """
import io, os, sys
from pathlib import Path
from update_recovery import UpdateLock, prepare_update, install_file
root = Path(sys.argv[1])
lock = UpdateLock(root)
lock.acquire()
prepare_update(lock, [root / "start_linux.sh", root / "new.py"])
install_file(lock, root / "start_linux.sh", io.BytesIO(b"aggiornato"), 0o644)
install_file(lock, root / "new.py", io.BytesIO(b"file nuovo"), 0o644)
os._exit(73)
"""
        result = subprocess.run(
            [sys.executable, "-c", script, str(self.root)],
            cwd=self.module_dir, check=False,
        )
        self.assertEqual(result.returncode, 73)
        self.assertEqual(self.old.read_bytes(), b"aggiornato")
        self.assertTrue(self.new.is_file())

    def test_interruzione_e_recupero(self):
        self.interrupted()
        self.assertEqual(recovery.recover_at_startup(self.root), 2)
        self.assertEqual(self.old.read_bytes(), b"versione precedente")
        if os.name == "posix":
            self.assertEqual(self.old.stat().st_mode & 0o777, 0o755)
        self.assertFalse(self.new.exists())
        self.assertEqual(self.config.read_bytes(), b'{"keep": true}')
        self.assertEqual(recovery.recover_at_startup(self.root), 0)

    def test_aggiornamento_completato(self):
        lock = self.lock()
        recovery.prepare_update(lock, [self.old, self.new])
        recovery.install_file(lock, self.old, io.BytesIO(b"nuova"), 0o755)
        recovery.install_file(lock, self.new, io.BytesIO(b"aggiunta"), 0o644)
        recovery.commit_update(lock)
        lock.release()
        self.assertEqual(recovery.recover_at_startup(self.root), 0)
        self.assertEqual(self.old.read_bytes(), b"nuova")
        self.assertEqual(self.new.read_bytes(), b"aggiunta")

    def test_backup_manomesso_rifiutato(self):
        self.interrupted()
        active = self.root / "backup" / recovery.STORE_NAME / recovery.ACTIVE
        (active / "00000.bak").write_bytes(b"alterato")
        with self.assertRaises(recovery.RecoveryError):
            recovery.recover_at_startup(self.root)
        self.assertEqual(self.old.read_bytes(), b"aggiornato")
        self.assertTrue(active.is_dir())

    def test_blocco_concorrente(self):
        lock = self.lock()
        with self.assertRaises(OSError):
            recovery.recover_at_startup(self.root)
        lock.release()
        self.assertEqual(recovery.recover_at_startup(self.root), 0)

    def test_preparazione_incompleta(self):
        lock = self.lock()
        stage = lock.store / recovery.PREPARING
        stage.mkdir(mode=0o700)
        (stage / "parziale").write_bytes(b"parziale")
        lock.release()
        self.assertEqual(recovery.recover_at_startup(self.root), 0)
        self.assertFalse(stage.exists())
        self.assertEqual(self.old.read_bytes(), b"versione precedente")

    def test_configurazione_non_modificabile(self):
        lock = self.lock()
        with self.assertRaises(recovery.RecoveryError):
            recovery.prepare_update(lock, [self.config])
        self.assertFalse((lock.store / recovery.ACTIVE).exists())

    @unittest.skipUnless(os.name == "posix", "Symlink POSIX")
    def test_symlink_rifiutato(self):
        lock = self.lock()
        link = self.root / "link.py"
        link.symlink_to(self.old)
        with self.assertRaises(recovery.RecoveryError):
            recovery.prepare_update(lock, [link])
        self.assertTrue(link.is_symlink())

    def test_interruzione_prima_della_sostituzione(self):
        lock = self.lock()
        recovery.prepare_update(lock, [self.old])
        recovery._copy_durable(io.BytesIO(b"temporaneo"), lock.store / recovery.ACTIVE / "incoming.tmp", 0o755)
        lock.release()
        self.assertEqual(recovery.recover_at_startup(self.root), 1)
        self.assertEqual(self.old.read_bytes(), b"versione precedente")


if __name__ == "__main__":
    unittest.main()
