"""Integrazione verificata dei sorgenti OSCam."""

import os
import re
import subprocess
import tempfile


class IntegrationError(RuntimeError):
    pass


class NoVerifiedCommonHistory(IntegrationError):
    pass


_SHA = re.compile(r"[0-9a-f]{40}")
_VERSION_DEFINE = re.compile(
    rb'^#define[ \t]+CS_VERSION[ \t]+"([^"\r\n]*)"[ \t]*\r?\n?$'
)
_RESOLVABLE_FILE = "globals.h"


def _git_bytes(git, repo_dir, *args, env=None, data=None):
    return subprocess.run(
        [git, *args],
        cwd=repo_dir,
        input=data,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
        timeout=1200
    )


def _conflict_message(conflicts, stdout, stderr):
    files = ", ".join(conflicts) if conflicts else "file non identificati"
    return (
        "Integrazione dei sorgenti non riuscita: conflitto in "
        + files + ".\n"
        "Il conflitto non può essere risolto automaticamente "
        "in sicurezza. Scegli un'altra revisione."
    )


def _resolve_version_conflict(data):
    """Risolve un unico conflitto sulla sola riga CS_VERSION.

    Vince il lato Streamboard. Qualsiasi altra differenza non viene toccata
    e la funzione restituisce None.
    """
    lines = data.splitlines(keepends=True)
    result = []
    version = None
    hunks = 0
    index = 0

    while index < len(lines):
        line = lines[index]

        if line.startswith(b"<<<<<<< "):
            hunks += 1
            if hunks > 1:
                return None

            sections = {"ours": [], "base": [], "theirs": []}
            current = "ours"
            index += 1

            while index < len(lines):
                text = lines[index]
                if text.startswith(b"||||||| "):
                    current = "base"
                elif text.rstrip(b"\r\n") == b"=======":
                    current = "theirs"
                elif text.startswith(b">>>>>>> "):
                    break
                else:
                    sections[current].append(text)
                index += 1
            else:
                return None

            if any(len(sections[side]) != 1 for side in ("ours", "base", "theirs")):
                return None
            if not _VERSION_DEFINE.fullmatch(sections["base"][0]):
                return None

            ours_match = _VERSION_DEFINE.match(sections["ours"][0])
            theirs_match = _VERSION_DEFINE.match(sections["theirs"][0])

            if not ours_match or not theirs_match:
                return None

            version = theirs_match.group(1).decode("utf-8", errors="replace")
            result.append(sections["theirs"][0])

        elif (
            line.startswith((b">>>>>>> ", b"||||||| "))
            or line.rstrip(b"\r\n") == b"======="
        ):
            return None

        else:
            result.append(line)

        index += 1

    if hunks != 1 or version is None:
        return None

    return b"".join(result), version


def _merge_trees(repo_dir, git, ours, theirs, options=()):
    """Esegue git merge-tree e risolve solo il conflitto banale su CS_VERSION."""
    version = _git_bytes(git, repo_dir, "--version")
    match = re.search(rb"git version (\d+)\.(\d+)", version.stdout)

    if version.returncode != 0 or not match:
        raise IntegrationError(
            "Impossibile determinare la versione di Git."
        )

    if tuple(map(int, match.groups())) < (2, 38):
        detected = version.stdout.decode("utf-8", errors="replace").strip()
        raise IntegrationError(
            f"Versione di Git non compatibile: {detected}.\n"
            "È richiesto Git 2.38 o successivo.\n"
            "Aggiornare Git e riprovare."
        )

    merged = _git_bytes(
        git, repo_dir, "-c", "merge.conflictStyle=diff3",
        "merge-tree", "--write-tree", "-z", *options, ours, theirs
    )
    stdout = merged.stdout.decode("utf-8", errors="replace").replace("\0", "\n")
    stderr = merged.stderr.decode("utf-8", errors="replace")
    fields = merged.stdout.split(b"\0")
    tree = fields[0].decode("ascii", errors="replace")

    if merged.returncode == 0:
        if not _SHA.fullmatch(tree):
            raise IntegrationError("Albero Git integrato non valido.")
        return tree, []

    if merged.returncode != 1 or not _SHA.fullmatch(tree):
        raise IntegrationError(
            "Integrazione dei sorgenti non riuscita:\n" + stdout + stderr
        )

    # Il formato -z espone gli stadi dell'indice e i tipi di conflitto
    # separatamente dai messaggi localizzati. In caso di dubbio, non risolvere.
    conflicts = []
    stages = {}
    i = 1
    while i < len(fields) and fields[i]:
        entry = re.fullmatch(
            rb"([0-7]{6}) ([0-9a-f]{40}) ([123])\t(.+)", fields[i], re.DOTALL
        )
        if not entry:
            raise IntegrationError(_conflict_message(conflicts, stdout, stderr))
        mode, oid, stage, path = entry.groups()
        name = path.decode("utf-8", errors="replace")
        if name not in conflicts:
            conflicts.append(name)
        if path != b"globals.h" or stage in stages:
            raise IntegrationError(_conflict_message(conflicts, stdout, stderr))
        stages[stage] = (mode, oid)
        i += 1

    if (i >= len(fields) or set(stages) != {b"1", b"2", b"3"}
            or conflicts != [_RESOLVABLE_FILE]):
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    # Accetta soltanto un conflitto di contenuto; rifiuta modifiche/cancellazioni,
    # add/add, rinomine, conflitti di tipo e ogni altro messaggio inatteso.
    i += 1
    content_conflicts = 0
    while i < len(fields) and fields[i]:
        if i + 3 >= len(fields) or fields[i] != b"1":
            raise IntegrationError(_conflict_message(conflicts, stdout, stderr))
        path = fields[i + 1]
        kind = fields[i + 2]
        if kind == b"CONFLICT (contents)" and path == b"globals.h":
            content_conflicts += 1
        elif kind != b"Auto-merging":
            raise IntegrationError(_conflict_message(conflicts, stdout, stderr))
        i += 4
    if content_conflicts != 1 or fields[i:] != [b""]:
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    # Tutti e tre gli stadi devono essere blob regolari con lo stesso modo,
    # una sola definizione CS_VERSION e nessun marcatore di conflitto preesistente.
    modes = {mode for mode, _ in stages.values()}
    if len(modes) != 1 or not modes <= {b"100644", b"100755"}:
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))
    versions = {}
    for stage, (_, oid) in stages.items():
        original = _git_bytes(git, repo_dir, "cat-file", "blob", oid.decode("ascii"))
        source_lines = original.stdout.splitlines(keepends=True)
        definitions = [line for line in source_lines if _VERSION_DEFINE.fullmatch(line)]
        if (original.returncode or len(definitions) != 1 or any(
                re.match(rb"^(?:<{7,}|>{7,}|\|{7,}|={7,})(?:[ \t]|\r?$)", line)
                for line in source_lines)):
            raise IntegrationError(_conflict_message(conflicts, stdout, stderr))
        versions[stage] = definitions[0]

    blob = _git_bytes(
        git, repo_dir, "cat-file", "blob", tree + ":" + _RESOLVABLE_FILE
    )
    resolved = (
        None if blob.returncode else _resolve_version_conflict(blob.stdout)
    )

    if resolved is None:
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    content, version = resolved
    definitions = [line for line in content.splitlines(keepends=True)
                   if _VERSION_DEFINE.fullmatch(line)]
    if definitions != [versions[b"3"]]:
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    entry = _git_bytes(
        git, repo_dir, "ls-tree", tree, "--", _RESOLVABLE_FILE
    ).stdout.decode("utf-8", errors="replace").split()
    mode = entry[0] if entry else ""

    if mode not in ("100644", "100755"):
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    stored = _git_bytes(
        git, repo_dir, "hash-object", "-w", "--stdin", data=content
    )
    new_blob = stored.stdout.decode("ascii", errors="replace").strip()

    if stored.returncode or not _SHA.fullmatch(new_blob):
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    with tempfile.TemporaryDirectory(prefix="oscam_integrazione_") as temp:
        env = dict(os.environ)
        env["GIT_INDEX_FILE"] = os.path.join(temp, "index")

        for args in (
            ("read-tree", tree),
            (
                "update-index", "--cacheinfo",
                mode + "," + new_blob + "," + _RESOLVABLE_FILE
            ),
        ):
            step = _git_bytes(git, repo_dir, *args, env=env)
            if step.returncode:
                raise IntegrationError(
                    _conflict_message(conflicts, stdout, stderr)
                )

        written = _git_bytes(git, repo_dir, "write-tree", env=env)

    new_tree = written.stdout.decode("ascii", errors="replace").strip()

    if written.returncode or not _SHA.fullmatch(new_tree):
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    changed = _git_bytes(
        git, repo_dir, "diff-tree", "-r", "--name-only", tree, new_tree
    ).stdout.decode("utf-8", errors="replace").split()

    if changed != [_RESOLVABLE_FILE]:
        raise IntegrationError(_conflict_message(conflicts, stdout, stderr))

    return new_tree, [
        _RESOLVABLE_FILE
        + ": conflitto sulla sola riga CS_VERSION risolto con la versione "
        + "Streamboard (" + version + ")."
    ]


def integrate_source(repo_dir, stream_commit, emu_commit, git="git"):
    def run(*args):
        return subprocess.run(
            [git, *args],
            cwd=repo_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1200
        )

    for commit in (stream_commit, emu_commit):
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise IntegrationError("SHA del commit non valido.")

        result = run("rev-parse", "--verify", commit + "^{commit}")
        if result.returncode or result.stdout.strip() != commit:
            raise IntegrationError("Verifica del commit non riuscita: " + commit)

    ancestry = run(
        "merge-base", "--is-ancestor", stream_commit, emu_commit
    )

    if ancestry.returncode == 0:
        parents = run("show", "-s", "--format=%P", emu_commit)

        if parents.returncode:
            raise IntegrationError("Impossibile verificare la cronologia EMU.")

        parent_list = parents.stdout.strip().split()
        verified_base = None

        if parent_list == [stream_commit]:
            verified_base = stream_commit
        elif len(parent_list) == 2 and parent_list[1] == stream_commit:
            verified_base = stream_commit
        elif len(parent_list) == 2:
            patch_parent = run(
                "show", "-s", "--format=%P", parent_list[1]
            )
            if patch_parent.returncode == 0:
                patch_bases = patch_parent.stdout.strip().split()
                if len(patch_bases) == 1:
                    verified_base = patch_bases[0]

        if verified_base != stream_commit:
            raise IntegrationError(
                "La revisione OSCam selezionata è precedente a quella integrata "
                "oppure non è possibile verificarne la provenienza esatta."
            )

        result = run("rev-parse", emu_commit + "^{tree}")

        if result.returncode:
            raise IntegrationError(result.stderr)

        return {
            "tree": result.stdout.strip(),
            "base": stream_commit,
            "mode": "already-integrated",
            "notes": []
        }

    if ancestry.returncode != 1:
        raise IntegrationError(ancestry.stderr)

    base = run("merge-base", "--all", stream_commit, emu_commit)

    if base.returncode != 0:
        raise NoVerifiedCommonHistory(
            "Nessuna cronologia comune verificata. "
            "È necessario un riferimento esplicito ai sorgenti."
        )

    bases = base.stdout.splitlines()

    if len(bases) != 1:
        raise IntegrationError("Base comune dei sorgenti ambigua.")

    tree, notes = _merge_trees(repo_dir, git, emu_commit, stream_commit)

    verified = run("cat-file", "-t", tree)

    if verified.returncode or verified.stdout.strip() != "tree":
        raise IntegrationError("Verifica dell'albero Git integrato non riuscita.")

    return {
        "tree": tree,
        "base": bases[0],
        "mode": "three-way-merge",
        "notes": notes
    }


def integrate_with_reference(
    repo_dir,
    stream_commit,
    emu_commit,
    reference_emu_commit,
    verified_emu_commit,
    git="git"
):
    """Integra utilizzando un riferimento ai sorgenti esplicitamente approvato."""

    def run(*args):
        result = subprocess.run(
            [git, *args],
            cwd=repo_dir,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=1200
        )
        if result.returncode:
            raise IntegrationError(
                result.stdout + result.stderr
            )
        return result.stdout.strip()

    for commit in (
        stream_commit,
        emu_commit,
        reference_emu_commit,
        verified_emu_commit
    ):
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise IntegrationError("SHA del commit di riferimento non valido.")

        if run("rev-parse", "--verify", commit + "^{commit}") != commit:
            raise IntegrationError("Verifica del riferimento non riuscita.")

    if emu_commit != verified_emu_commit:
        raise IntegrationError(
            "Il commit EMU selezionato non corrisponde al riferimento approvato."
        )

    upstream = integrate_source(
        repo_dir,
        stream_commit,
        reference_emu_commit,
        git=git
    )

    # git merge-tree accetta alberi solo dalla versione 2.45: un commit
    # temporaneo rende il percorso valido anche con git piu' vecchi.
    upstream_commit = run(
        "-c", "user.name=OSCam Patch Manager",
        "-c", "user.email=integration@example.invalid",
        "-c", "commit.gpgsign=false",
        "commit-tree", upstream["tree"],
        "-p", reference_emu_commit,
        "-p", stream_commit,
        "-m", "Sorgenti OSCam integrati con il riferimento approvato"
    )

    if not re.fullmatch(r"[0-9a-f]{40}", upstream_commit):
        raise IntegrationError("Commit di integrazione non valido.")

    tree, notes = _merge_trees(
        repo_dir,
        git,
        emu_commit,
        upstream_commit,
        options=(
            "--allow-unrelated-histories",
            "--merge-base=" + reference_emu_commit
        )
    )

    if run("cat-file", "-t", tree) != "tree":
        raise IntegrationError("Verifica dell'albero Git integrato non riuscita.")

    return {
        "tree": tree,
        "base": upstream["base"],
        "reference": reference_emu_commit,
        "mode": "verified-reference-merge",
        "notes": upstream.get("notes", []) + notes
    }
