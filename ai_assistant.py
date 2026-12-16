# -*- coding: utf-8 -*-
"""OSCam Patch Manager - AI Assistant."""

import json
from pathlib import Path
import urllib.request
import urllib.error
import urllib.parse


CONFIG_FILE = Path(__file__).resolve().parent / "config.json"


API_KEY_CONFIG = {
    "Google Gemini": "gemini_api_key",
    "OpenRouter (Free)": "openrouter_api_key",
    "Groq": "groq_api_key",
}


API_KEY_SERVICE = "OSCamPatchManager-AI"


def _secure_keyring():
    import sys

    if sys.platform.startswith("linux"):
        from keyring.backends.SecretService import Keyring
        return Keyring()

    if sys.platform == "win32":
        from keyring.backends.Windows import WinVaultKeyring
        return WinVaultKeyring()

    if sys.platform == "darwin":
        from keyring.backends.macOS import Keyring
        return Keyring()

    raise ValueError("Unsupported secure keyring")


def _read_api_config():
    if not CONFIG_FILE.exists():
        return {}

    config = json.loads(CONFIG_FILE.read_text(encoding="utf-8-sig"))

    if not isinstance(config, dict):
        raise ValueError("Invalid config.json")

    return config


def _remove_legacy_api_key(config_key):
    import os
    import tempfile

    config = _read_api_config()

    if config_key not in config:
        return

    config.pop(config_key)

    fd, filename = tempfile.mkstemp(
        prefix=".config-",
        suffix=".tmp",
        dir=CONFIG_FILE.parent
    )

    temporary = Path(filename)

    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(config, handle, ensure_ascii=False, indent=4)
            handle.write("\n")

        temporary.replace(CONFIG_FILE)

    finally:
        if temporary.exists():
            temporary.unlink()


def _load_saved_api_key(provider="Google Gemini"):
    config_key = API_KEY_CONFIG.get(provider)

    if not config_key:
        return ""

    try:
        backend = _secure_keyring()
        saved = backend.get_password(API_KEY_SERVICE, config_key)

        if saved is not None:
            return saved

        return str(_read_api_config().get(config_key, "") or "")

    except Exception:
        raise ValueError("Secure credential storage unavailable") from None


def _save_api_key(api_key, provider="Google Gemini"):
    config_key = API_KEY_CONFIG.get(provider)

    if not config_key:
        raise ValueError("Unknown AI provider")

    key = api_key.strip()

    try:
        backend = _secure_keyring()

        if key:
            backend.set_password(API_KEY_SERVICE, config_key, key)

            if backend.get_password(API_KEY_SERVICE, config_key) != key:
                raise ValueError("Keyring verification failed")

        else:
            if backend.get_password(API_KEY_SERVICE, config_key) is not None:
                backend.delete_password(API_KEY_SERVICE, config_key)

            if backend.get_password(API_KEY_SERVICE, config_key) is not None:
                raise ValueError("Keyring deletion failed")

        _remove_legacy_api_key(config_key)

    except Exception:
        raise ValueError("Secure credential storage failed") from None


from PyQt6.QtCore import QThread, pyqtSignal, QSettings
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QComboBox, QLineEdit, QTextEdit, QMessageBox, QGroupBox
)


PROVIDERS = {
    "OpenRouter (Free)": {
        "endpoint": "https://openrouter.ai/api/v1/chat/completions",
        "model": "openrouter/free",
    },
    "Groq": {
        "endpoint": "https://api.groq.com/openai/v1/chat/completions",
        "model": "llama-3.3-70b-versatile",
    },
    "Google Gemini": {
        "endpoint": "https://generativelanguage.googleapis.com/v1beta/models/",
        "model": "gemini-3.8-flash",
    },
}


class AIWorker(QThread):
    result_ready = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, provider, model, api_key, messages):
        super().__init__()
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.messages = messages

    def run(self):
        try:
            if self.provider == "Google Gemini":
                url = (
                    PROVIDERS[self.provider]["endpoint"]
                    + self.model
                    + ":generateContent?key="
                    + self.api_key
                )
                contents = []
                for item in self.messages:
                    role = "model" if item["role"] == "assistant" else "user"
                    contents.append({
                        "role": role,
                        "parts": [{"text": item["content"]}],
                    })
                payload = {"contents": contents}
                headers = {"Content-Type": "application/json"}
            else:
                url = PROVIDERS[self.provider]["endpoint"]
                payload = {
                    "model": self.model,
                    "messages": self.messages,
                    "temperature": 0.3,
                }
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.api_key,
                }
                if self.provider == "OpenRouter (Free)":
                    headers["HTTP-Referer"] = "https://localhost"
                    headers["X-Title"] = "OSCam Patch Manager"

            request = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=90) as response:
                data = json.loads(response.read().decode("utf-8"))

            if self.provider == "Google Gemini":
                answer = data["candidates"][0]["content"]["parts"][0]["text"]
            else:
                answer = data["choices"][0]["message"]["content"]

            self.result_ready.emit(str(answer).strip())

        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = str(exc)
            self.failed.emit(f"Errore API HTTP {exc.code}:\n{detail[:1800]}")
        except Exception as exc:
            self.failed.emit(f"Errore di connessione o di risposta:\n{exc}")



class APITestWorker(QThread):
    result_ready = pyqtSignal(str)
    failed = pyqtSignal(str)

    def __init__(self, provider, model, api_key, language="de"):
        super().__init__()
        self.provider = provider
        self.model = model
        self.api_key = api_key
        self.language = str(language).lower()[:2]

    def t(self, de, en, it):
        return it if self.language == "it" else de if self.language == "de" else en

    def run(self):
        try:
            if self.provider == "Google Gemini":
                url = (
                    PROVIDERS[self.provider]["endpoint"]
                    + self.model
                    + ":generateContent?"
                    + urllib.parse.urlencode({"key": self.api_key})
                )
                payload = {
                    "contents": [{
                        "parts": [{"text": self.t("Hallo! Antworte kurz auf Deutsch.", "Hello! Reply briefly in English.", "Ciao! Rispondi brevemente in italiano.")}]
                    }],
                    "generationConfig": {"maxOutputTokens": 128},
                }
                headers = {"Content-Type": "application/json"}
            else:
                url = PROVIDERS[self.provider]["endpoint"]
                payload = {
                    "model": self.model,
                    "messages": [{
                        "role": "user",
                        "content": self.t("Hallo! Antworte kurz auf Deutsch.", "Hello! Reply briefly in English.", "Ciao! Rispondi brevemente in italiano.")
                    }],
                    "temperature": 0.2,
                    "max_tokens": 128,
                }
                headers = {
                    "Content-Type": "application/json",
                    "Authorization": "Bearer " + self.api_key,
                }
                if self.provider == "OpenRouter (Free)":
                    headers["HTTP-Referer"] = "https://localhost"
                    headers["X-Title"] = "OSCam Patch Manager"

            request = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers=headers,
                method="POST",
            )
            with urllib.request.urlopen(request, timeout=45) as response:
                data = json.loads(response.read().decode("utf-8"))

            if self.provider == "Google Gemini":
                answer = data["candidates"][0]["content"]["parts"][0]["text"]
            else:
                answer = data["choices"][0]["message"]["content"]

            self.result_ready.emit(
                self.t("HTTP 200 – Verbindung erfolgreich!", "HTTP 200 – Connection successful!", "HTTP 200 – Connessione riuscita!") + "\n\n" + str(answer).strip()
            )
        except urllib.error.HTTPError as exc:
            try:
                detail = exc.read().decode("utf-8", errors="replace")
            except Exception:
                detail = self.t("Keine Fehlerdetails verfügbar.", "No error details available.", "Nessun dettaglio dell’errore disponibile.")
            self.failed.emit(f"HTTP {exc.code}\\n\\n{detail[:2000]}")
        except Exception as exc:
            self.failed.emit(self.t("Verbindungsfehler:", "Connection error:", "Errore di connessione:") + "\n" + str(exc).replace(self.api_key, "[REDACTED]"))


class AIAssistantDialog(QDialog):
    def __init__(self, parent=None, language="de"):
        super().__init__(parent)
        self.is_de = str(language).lower().startswith("de")
        self.is_it = str(language).lower().startswith("it")
        self.settings = QSettings("speedy005", "OSCamPatchManager")
        self.messages = []
        self.worker = None

        self.setWindowTitle("Assistente IA OSCam" if self.is_it else "OSCam AI Assistant")
        self.resize(1100, 850)
        self.setMinimumSize(750, 580)
        from dialog_utils import resize_dialog
        resize_dialog(self)

        layout = QVBoxLayout(self)

        heading = QLabel("🤖 Assistente IA OSCam" if self.is_it else "🤖 OSCam AI Assistant")
        heading.setStyleSheet("font-size: 20px; font-weight: bold;")
        layout.addWidget(heading)

        privacy = QLabel(
            "Hinweis: Eingaben werden an den gewählten KI-Anbieter übertragen. "
            "Keine Passwörter oder vertraulichen Zugangsdaten senden."
            if self.is_de else
            "Notice: Your prompts are sent to the selected AI provider. "
            "Do not send passwords or confidential credentials."
        )
        if self.is_it:
            privacy.setText(
                "Attenzione: le richieste vengono inviate al provider IA selezionato. "
                "Non inviare password o credenziali riservate."
            )
        privacy.setWordWrap(True)
        privacy.setStyleSheet(
            "padding: 9px; background: #59451d; color: white; border-radius: 5px;"
        )
        layout.addWidget(privacy)

        settings_box = QGroupBox(
            "Provider IA e API" if self.is_it else "KI-Anbieter und API" if self.is_de else "AI provider and API"
        )
        settings_layout = QVBoxLayout(settings_box)

        provider_row = QHBoxLayout()
        provider_row.addWidget(QLabel("Provider:"))
        self.provider = QComboBox()
        self.provider.addItems(list(PROVIDERS.keys()))
        saved_provider = self.settings.value("ai/provider", "OpenRouter (Free)")
        index = self.provider.findText(saved_provider)
        self.provider.setCurrentIndex(max(0, index))
        provider_row.addWidget(self.provider, 2)

        self.model = QComboBox()
        self.model.setEditable(True)
        self.model.addItems([
            "openrouter/free",
            "llama-3.3-70b-versatile",
            "gemini-3.8-flash",
        ])
        settings_layout.addLayout(provider_row)

        model_row = QHBoxLayout()
        model_row.addWidget(QLabel("Modello:" if self.is_it else "Model:"))
        model_row.addWidget(self.model, 1)
        settings_layout.addLayout(model_row)

        key_row = QHBoxLayout()
        key_row.addWidget(QLabel("Chiave API:" if self.is_it else "API Key:"))
        self.api_key = QLineEdit()
        self.api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.api_key.setPlaceholderText(
            "Chiave API del provider selezionato" if self.is_it else "API-Key für den ausgewählten Anbieter"
        )
        self.api_key.editingFinished.connect(self._persist_edited_key)
        key_row.addWidget(self.api_key, 1)
        settings_layout.addLayout(key_row)

        layout.addWidget(settings_box)

        self.provider.currentTextChanged.connect(self._provider_changed)
        self._provider_changed(self.provider.currentText(), initial=True)

        self.output = QTextEdit()
        self.output.setReadOnly(True)
        self.output.setPlaceholderText(
            "Dein KI-Chat erscheint hier ..." if self.is_de
            else "Your AI conversation appears here ..."
        )
        if self.is_it:
            self.output.setPlaceholderText("La conversazione con l'IA apparirà qui...")
        self.output.setStyleSheet("font-size: 18px;")
        layout.addWidget(self.output, 1)

        self.prompt = QTextEdit()
        self.prompt.setMinimumHeight(100)
        self.prompt.setMaximumHeight(160)
        self.prompt.setStyleSheet("font-size: 18px;")
        self.prompt.setPlaceholderText(
            "Frage zur Patch-Analyse oder Fehlersuche ..."
            if self.is_de else
            "Ask about patch analysis or troubleshooting ..."
        )
        if self.is_it:
            self.prompt.setPlaceholderText(
                "Scrivi una domanda sull'analisi delle patch o sulla risoluzione dei problemi..."
            )
        layout.addWidget(self.prompt)

        buttons = QHBoxLayout()
        self.send_button = QPushButton(
            "Invia" if self.is_it else "Senden" if self.is_de else "Send"
        )
        self.test_api_button = QPushButton(
            "Test API" if self.is_it else "API testen" if self.is_de else "Test API"
        )
        self.clear_button = QPushButton(
            "Svuota chat" if self.is_it else "Chat leeren" if self.is_de else "Clear chat"
        )
        close_button = QPushButton(
            "Chiudi" if self.is_it else "Schließen" if self.is_de else "Close"
        )
        for button in (self.send_button, self.test_api_button,
                       self.clear_button, close_button):
            button.setMinimumSize(150, 46)
            button.setStyleSheet("font-size: 18px; font-weight: bold;")

        from icons import set_lucide_icon
        set_lucide_icon(self.send_button, "send")
        set_lucide_icon(self.test_api_button, "circle-help")
        set_lucide_icon(self.clear_button, "trash-2")
        set_lucide_icon(close_button, "x")
        buttons.addWidget(self.send_button)
        buttons.addWidget(self.test_api_button)
        buttons.addWidget(self.clear_button)
        buttons.addStretch(1)
        buttons.addWidget(close_button)
        layout.addLayout(buttons)

        self.send_button.clicked.connect(self.send_message)
        self.test_api_button.clicked.connect(self.test_current_api)
        self.clear_button.clicked.connect(self.clear_chat)
        close_button.clicked.connect(self.close)

    def _credential_warning(self):
        if self.is_it:
            title = "Portachiavi"
            message = (
                "Portachiavi non disponibile o errore di salvataggio. "
                "Verifica che sia sbloccato."
            )
        elif self.is_de:
            title = "Schlüsselbund"
            message = "Schlüsselbund nicht verfügbar oder Speicherfehler."
        else:
            title = "Keyring"
            message = "Keyring unavailable or credential storage failed."

        QMessageBox.warning(self, title, message)

    def _persist_edited_key(self):
        if not self.api_key.isModified():
            return True

        provider = getattr(self, "_active_provider", None)

        if provider not in PROVIDERS:
            return False

        try:
            _save_api_key(self.api_key.text(), provider)
            self.api_key.setModified(False)
            return True
        except (OSError, ValueError):
            self._credential_warning()
            return False

    def _provider_changed(self, provider, initial=False):
        if provider not in PROVIDERS:
            return

        previous = getattr(self, "_active_provider", None)

        if not initial and previous in PROVIDERS:
            if not self._persist_edited_key():
                blocked = self.provider.blockSignals(True)
                self.provider.setCurrentText(previous)
                self.provider.blockSignals(blocked)
                return

        self._active_provider = provider

        try:
            self.api_key.setText(_load_saved_api_key(provider))
        except (OSError, ValueError):
            self.api_key.clear()
            self._credential_warning()

        self.api_key.setModified(False)

        default_model = PROVIDERS[provider]["model"]
        if initial:
            saved_model = self.settings.value("ai/model", "")
            if saved_model and self.settings.value("ai/provider") == provider:
                default_model = saved_model
            if provider == "Google Gemini" and default_model == "gemini-3.8-flash":
                default_model = "gemini-3.8-flash"
                self.settings.setValue("ai/model", default_model)

        self.model.setCurrentText(default_model)
        self.settings.setValue("ai/provider", provider)

    def test_current_api(self):
        provider = self.provider.currentText()
        key = self.api_key.text().strip()
        model = self.model.currentText().strip()

        if not key or not model:
            QMessageBox.warning(
                self, "API",
                "Inserisci la chiave API e il modello." if self.is_it else
                "Bitte API-Key und Modell eingeben."
                if self.is_de else
                "Please enter an API key and model."
            )
            return

        try:
            _save_api_key(key, provider)
        except (OSError, ValueError) as exc:
            self._credential_warning()
            return

        self.test_api_button.setEnabled(False)
        self.test_api_button.setText(
            "Verifica in corso..." if self.is_it else "Teste ..." if self.is_de else "Testing ..."
        )
        self.output.append(
            f"<b>Test API: {provider} – {model}</b><br>Verifica della connessione..." if self.is_it else
            f"<b>API-Test: {provider} – {model}</b><br>Verbindung wird geprüft ..."
        )

        self.test_worker = APITestWorker(provider, model, key, "it" if self.is_it else "de" if self.is_de else "en")
        self.test_worker.result_ready.connect(self._on_test_result)
        self.test_worker.failed.connect(self._on_test_error)
        self.test_worker.finished.connect(self._on_test_finished)
        self.test_worker.start()

    def _on_test_result(self, result):
        self.output.append(result.replace("\\n", "<br>"))
        self.output.append("")

    def _on_test_error(self, error):
        self.output.append(error.replace("\\n", "<br>"))
        self.output.append("")

    def _on_test_finished(self):
        self.test_api_button.setEnabled(True)
        self.test_api_button.setText(
            "🔑 Test API" if self.is_it else "🔑 API testen" if self.is_de else "🔑 Test API"
        )
        self.test_worker = None

    def send_message(self):
        prompt = self.prompt.toPlainText().strip()
        key = self.api_key.text().strip()
        provider = self.provider.currentText()
        model = self.model.currentText().strip()

        if not prompt:
            return
        if not key or not model:
            QMessageBox.warning(
                self,
                "API",
                "Inserisci la chiave API e il modello." if self.is_it else
                "Bitte API-Key und Modell eingeben."
                if self.is_de else
                "Please enter an API key and model."
            )
            return
        if provider not in PROVIDERS:
            return

        self.settings.setValue("ai/provider", provider)
        self.settings.setValue("ai/model", model)
        try:
            _save_api_key(key, provider)
        except (OSError, ValueError) as exc:
            self._credential_warning()
            return

        self.messages.append({"role": "user", "content": prompt})
        label = "Tu" if self.is_it else "You"
        self.output.append(f"<b>{label}:</b> {prompt}")
        self.prompt.clear()
        self.send_button.setEnabled(False)
        self.send_button.setText(
            "IA sta rispondendo..." if self.is_it else "KI antwortet ..." if self.is_de else "AI is responding ..."
        )

        self.worker = AIWorker(provider, model, key, list(self.messages))
        self.worker.result_ready.connect(self._on_result)
        self.worker.failed.connect(self._on_error)
        self.worker.finished.connect(self._on_finished)
        self.worker.start()

    def _on_result(self, answer):
        self.messages.append({"role": "assistant", "content": answer})
        label = "IA" if self.is_it else "AI"
        self.output.append(f"<b>🤖 {label}:</b><br>{answer}")
        self.output.append("")

    def _on_error(self, error):
        label = "Errore API" if self.is_it else "API error"
        self.output.append(f"<b>{label}:</b><br>{error}")
        self.output.append("")

    def _on_finished(self):
        self.send_button.setEnabled(True)
        self.send_button.setText(
            "➤ Invia" if self.is_it else "➤ Senden" if self.is_de else "➤ Send"
        )
        self.worker = None

    def clear_chat(self):
        self.messages.clear()
        self.output.clear()
