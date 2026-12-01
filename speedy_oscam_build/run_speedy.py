
"""Checksum-pinned Speedy bootstrap runner."""

import hashlib
import io
import os
import runpy
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

ARCHIVE_SHA256 = (
    '5e9ba5730230ec61e69cb5d93d26e20fb9ff2c1095d668ac31e9ba02d9798a7f'
)


def run():
    if not sys.flags.isolated or not sys.flags.no_site:
        raise RuntimeError("Isolated Python required.")

    if os.geteuid() == 0:
        raise RuntimeError("Root execution refused.")

    archive = (
        Path(__file__).resolve().parent
        / "speedy-installer.pyz"
    )

    with archive.open("rb") as stream:
        raw = stream.read(2 * 1024 * 1024 + 1)

    if len(raw) > 2 * 1024 * 1024:
        raise RuntimeError("Archive too large.")

    if hashlib.sha256(raw).hexdigest() != ARCHIVE_SHA256:
        raise RuntimeError("Archive integrity mismatch.")

    with tempfile.TemporaryDirectory(
        prefix="speedy-bootstrap-",
        dir="/tmp",
    ) as temporary:

        root = Path(temporary)
        root.chmod(0o700)

        with zipfile.ZipFile(io.BytesIO(raw)) as bundle:
            seen = set()
            count = 0
            total = 0

            for item in bundle.infolist():
                name = item.filename
                clean = name.rstrip("/")

                if (
                    not clean
                    or name.startswith("/")
                    or "\\" in name
                    or any(
                        part in ("", ".", "..")
                        for part in clean.split("/")
                    )
                    or name in seen
                ):
                    raise RuntimeError("Unsafe archive path.")

                seen.add(name)

                kind = stat.S_IFMT(
                    item.external_attr >> 16
                )

                if item.is_dir():
                    if kind not in (0, stat.S_IFDIR):
                        raise RuntimeError(
                            "Unsafe directory entry."
                        )
                    continue

                if kind not in (0, stat.S_IFREG):
                    raise RuntimeError("Unsafe archive entry.")

                count += 1
                total += item.file_size

                if count > 426 or total > 8 * 1024 * 1024:
                    raise RuntimeError("Archive limits exceeded.")

                path = root / clean

                path.parent.mkdir(
                    mode=0o700,
                    parents=True,
                    exist_ok=True,
                )

                with path.open("xb") as stream:
                    stream.write(bundle.read(item))

                path.chmod(0o600)

            if count != 426:
                raise RuntimeError("Archive inventory mismatch.")

        if not (root / "VERSION").is_file():
            raise RuntimeError("Missing version file.")

        if not (root / "__main__.py").is_file():
            raise RuntimeError("Missing entry point.")

        arguments = sys.argv[1:]

        # The managed start command replaces its process
        # using execve. Run it in a child so the temporary
        # bootstrap directory can be cleaned afterwards.
        import subprocess

        code = (
            "import runpy,sys;"
            "root=sys.argv[1];"
            "sys.path.insert(0,root);"
            "sys.argv=[root+'/__main__.py']+sys.argv[2:];"
            "runpy.run_path(root+'/__main__.py',"
            "run_name='__main__')"
        )

        return subprocess.call(
            [
                "/usr/bin/python3",
                "-I", "-S", "-B",
                "-c", code,
                str(root),
                *arguments,
            ],
            cwd=root,
        )


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except Exception as exc:
        print(
            "Speedy bootstrap refused: " + str(exc),
            file=sys.stderr,
        )
        raise SystemExit(1)
