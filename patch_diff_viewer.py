"""OSCam Patch Diff Viewer - Deutsch / English."""

import os
import html
import difflib
import subprocess

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
    QTabWidget, QWidget, QLabel, QLineEdit, QPushButton,
    QFileDialog, QTextBrowser, QMessageBox
)


class PatchDiffViewer(QDialog):

    def __init__(self, parent=None, language="de"):
        super().__init__(parent)
        self.lang = "it" if str(language).lower().startswith("it") else "en" if str(language).lower().startswith("en") else "de"
        self.report = ""
        self.setMinimumSize(1000, 700)
        from dialog_utils import resize_dialog
        resize_dialog(self)
        self.build_ui()
        self.translate_ui()

    def t(self, de, en, it=None):
        if self.lang == "it":
            return it if it is not None else en
        return en if self.lang == "en" else de

    def build_ui(self):
        layout = QVBoxLayout(self)

        self.tabs = QTabWidget()
        layout.addWidget(self.tabs)

        # PATCH DATEIEN
        patch_tab = QWidget()
        patch_layout = QVBoxLayout(patch_tab)
        patch_form = QFormLayout()

        self.patch_a = QLineEdit()
        self.patch_b = QLineEdit()

        patch_form.addRow("Patch A:", self.file_row(self.patch_a))
        patch_form.addRow("Patch B:", self.file_row(self.patch_b))
        patch_layout.addLayout(patch_form)

        self.patch_button = QPushButton()
        from icons import set_lucide_icon
        set_lucide_icon(self.patch_button, "file-diff")
        self.patch_button.clicked.connect(self.compare_patches)
        patch_layout.addWidget(self.patch_button)

        self.tabs.addTab(patch_tab, "")

        # GIT COMMITS
        git_tab = QWidget()
        git_layout = QVBoxLayout(git_tab)
        git_form = QFormLayout()

        self.repo = QLineEdit()
        self.commit_a = QLineEdit()
        self.commit_b = QLineEdit()

        git_form.addRow("Repository:", self.repo_row())
        git_form.addRow(self.t("Commit / Branch A:", "Commit / Branch A:", "Commit / Ramo A:"), self.commit_a)
        git_form.addRow(self.t("Commit / Branch B:", "Commit / Branch B:", "Commit / Ramo B:"), self.commit_b)

        git_layout.addLayout(git_form)

        self.git_button = QPushButton()
        from icons import set_lucide_icon
        set_lucide_icon(self.git_button, "git-commit-horizontal")
        self.git_button.clicked.connect(self.compare_commits)
        git_layout.addWidget(self.git_button)

        self.tabs.addTab(git_tab, "")

        self.status = QLabel()
        layout.addWidget(self.status)

        self.output = QTextBrowser()
        self.output.setStyleSheet(
            "QTextBrowser {background:#111820;color:#e6edf3;"
            "border:1px solid #39434d;font-family:Consolas;}"
        )
        layout.addWidget(self.output, 1)

        buttons = QHBoxLayout()
        buttons.addStretch()

        self.export_button = QPushButton()
        from icons import set_lucide_icon
        set_lucide_icon(self.export_button, "save")
        self.export_button.clicked.connect(self.export_html)

        self.close_button = QPushButton()
        from icons import set_lucide_icon
        set_lucide_icon(self.close_button, "x")
        self.close_button.clicked.connect(self.close)

        buttons.addWidget(self.export_button)
        buttons.addWidget(self.close_button)
        layout.addLayout(buttons)

    def file_row(self, edit):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(edit)

        button = QPushButton("")
        from icons import set_lucide_icon
        set_lucide_icon(button, "file-text")
        button.setAccessibleName("Seleziona file")
        button.setToolTip("Seleziona file")
        button.setFixedWidth(40)
        button.clicked.connect(lambda: self.choose_file(edit))
        row.addWidget(button)
        return widget

    def repo_row(self):
        widget = QWidget()
        row = QHBoxLayout(widget)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.repo)

        button = QPushButton("")
        from icons import set_lucide_icon
        set_lucide_icon(button, "folder-open")
        button.setAccessibleName("Seleziona repository")
        button.setToolTip("Seleziona repository")
        button.setFixedWidth(40)
        button.clicked.connect(self.choose_repo)
        row.addWidget(button)
        return widget

    def choose_file(self, edit):
        path, _ = QFileDialog.getOpenFileName(
            self,
            self.t("Patch-Datei auswählen", "Select patch file", "Seleziona file patch"),
            edit.text(),
            self.t("Patch (*.patch *.diff);;Alle Dateien (*)", "Patch (*.patch *.diff);;All files (*)", "Patch (*.patch *.diff);;Tutti i file (*)")
        )
        if path:
            edit.setText(path)

    def choose_repo(self):
        path = QFileDialog.getExistingDirectory(
            self, self.t("Git-Repository auswählen", "Select Git repository", "Seleziona repository Git"),
            self.repo.text() or os.getcwd()
        )
        if path:
            self.repo.setText(path)

    def compare_patches(self):
        a = self.patch_a.text().strip()
        b = self.patch_b.text().strip()

        if not os.path.isfile(a) or not os.path.isfile(b):
            self.error(self.t(
                "Bitte zwei vorhandene Patch-Dateien auswählen.",
                "Please select two existing patch files.", "Seleziona due file patch esistenti."
            ))
            return

        try:
            with open(a, encoding="utf-8", errors="replace") as f:
                old = f.readlines()
            with open(b, encoding="utf-8", errors="replace") as f:
                new = f.readlines()

            diff = list(difflib.unified_diff(
                old, new,
                fromfile=os.path.basename(a),
                tofile=os.path.basename(b),
                lineterm=""
            ))

            added = sum(x.startswith("+") and not x.startswith("+++")
                        for x in diff)
            removed = sum(x.startswith("-") and not x.startswith("---")
                          for x in diff)

            self.show_diff(diff, 1, added, removed)

        except Exception as exc:
            self.error(str(exc))

    def git(self, args):
        result = subprocess.run(
            ["git", "-C", self.repo.text().strip(), *args],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace"
        )
        if result.returncode:
            raise RuntimeError(result.stderr.strip() or result.stdout.strip())
        return result.stdout

    def compare_commits(self):
        repo = self.repo.text().strip()
        a = self.commit_a.text().strip()
        b = self.commit_b.text().strip()

        if not os.path.isdir(repo) or not a or not b:
            self.error(self.t(
                "Repository und beide Commits/Branches angeben.",
                "Enter the repository and both commits/branches.", "Indica il repository e entrambi i commit o rami."
            ))
            return

        try:
            self.git(["rev-parse", "--verify", a + "^{commit}"])
            self.git(["rev-parse", "--verify", b + "^{commit}"])

            diff = self.git([
                "diff", "--no-ext-diff", "--no-color",
                "--find-renames", a, b, "--"
            ])

            files = self.git([
                "diff", "--name-only", a, b, "--"
            ]).splitlines()

            stats = self.git(["diff", "--numstat", a, b, "--"])

            added = removed = 0
            for line in stats.splitlines():
                parts = line.split("\t")
                if len(parts) >= 2:
                    try:
                        added += int(parts[0])
                        removed += int(parts[1])
                    except ValueError:
                        pass

            self.show_diff(diff.splitlines(), len(files), added, removed)

        except Exception as exc:
            self.error(
                self.t("Git-Vergleich fehlgeschlagen:\n",
                       "Git comparison failed:\n", "Confronto Git non riuscito:\n") + str(exc)
            )

    def show_diff(self, lines, files, added, removed):
        output = []

        for line in lines:
            safe = html.escape(line or " ")

            if line.startswith(("+++", "---", "@@", "diff ", "index ")):
                css = "header"
            elif line.startswith("+"):
                css = "added"
            elif line.startswith("-"):
                css = "removed"
            else:
                css = "normal"

            output.append(f'<div class="{css}">{safe}</div>')

        if not output:
            output.append(self.t(
                "Keine Unterschiede gefunden.",
                "No differences found.", "Nessuna differenza rilevata."
            ))

        self.report = """
        <!DOCTYPE html>
        <html><head><meta charset="utf-8">
        <style>
        body {background:#111820;color:#e6edf3;font-family:Consolas,monospace}
        div {white-space:pre-wrap}
        .added {color:#7ee787;background:#14251b}
        .removed {color:#ff7b72;background:#2b1719}
        .header {color:#79c0ff;font-weight:bold}
        </style></head><body>
        """ + "\n".join(output) + "</body></html>"

        self.output.setHtml(self.report)

        self.status.setText(self.t(
            f"Dateien: {files} | Hinzugefügt: {added} | Entfernt: {removed}",
            f"Files: {files} | Added: {added} | Removed: {removed}", f"File: {files} | Aggiunte: {added} | Rimosse: {removed}"
        ))

    def export_html(self):
        if not self.report:
            self.error(self.t(
                "Bitte zuerst einen Vergleich ausführen.",
                "Please run a comparison first.", "Esegui prima un confronto."
            ))
            return

        path, _ = QFileDialog.getSaveFileName(
            self, self.t("HTML-Bericht speichern", "Save HTML report", "Salva report HTML"),
            "patch_diff_report.html", "HTML (*.html)"
        )

        if path:
            try:
                with open(path, "w", encoding="utf-8") as f:
                    f.write(self.report)
                self.status.setText(
                    self.t("Gespeichert: ", "Saved: ", "Salvato: ") + path
                )
            except Exception as exc:
                self.error(str(exc))

    def error(self, message):
        QMessageBox.warning(
            self, self.t("Patch vergleichen", "Compare patches", "Confronta patch"), message
        )

    def translate_ui(self):
        self.setWindowTitle(self.t(
            "OSCam Patch-Diff-Viewer",
            "OSCam Patch Diff Viewer",
            "Confronto patch OSCam"
        ))
        self.tabs.setTabText(0, self.t(
            "Patch-Dateien vergleichen",
            "Compare patch files",
            "Confronta file patch"
        ))
        self.tabs.setTabText(1, self.t(
            "Git-Commits vergleichen",
            "Compare Git commits",
            "Confronta commit Git"
        ))
        self.patch_button.setText(self.t(
            "PATCHES VERGLEICHEN",
            "COMPARE PATCHES",
            "CONFRONTA PATCH"
        ))
        self.git_button.setText(self.t(
            "COMMITS VERGLEICHEN",
            "COMPARE COMMITS",
            "CONFRONTA COMMIT"
        ))
        self.export_button.setText(self.t(
            "HTML-BERICHT EXPORTIEREN",
            "EXPORT HTML REPORT",
            "ESPORTA REPORT HTML"
        ))
        self.close_button.setText(self.t(
            "SCHLIESSEN", "CLOSE", "CHIUDI"
        ))
        self.status.setText(self.t(
            "Zwei Patch-Dateien oder Git-Commits vergleichen.",
            "Compare two patch files or Git commits.",
            "Confronta due file patch o commit Git."
        ))
