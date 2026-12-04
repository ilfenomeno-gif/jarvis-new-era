"""Plugins & Connections dialog, OAuth setup, and GitHub PAT dialog components."""

from __future__ import annotations

import html
import webbrowser
from dataclasses import dataclass

from PyQt6.QtCore import Qt, QThread, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from core.oauth_flow import GOOGLE_CLIENT_ID_ERROR, is_google_client_id_valid
from ui_components.theme import C


class _PublicApisQueryThread(QThread):
    def __init__(self, query: str, callback, parent=None) -> None:
        super().__init__(parent)
        self._query = query
        self._callback = callback
        self.result = ""
        self.error = ""

    def run(self) -> None:
        try:
            self.result = str(self._callback(self._query))
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"


class _OAuthCredentialTestThread(QThread):
    completed = pyqtSignal(bool, str)

    def __init__(self, callback, connector_id: str, client_id: str, client_secret: str, parent=None):
        super().__init__(parent)
        self._callback = callback
        self._connector_id = connector_id
        self._client_id = client_id
        self._client_secret = client_secret

    def run(self) -> None:
        try:
            message = str(
                self._callback(
                    self._connector_id,
                    self._client_id,
                    self._client_secret,
                )
            )
        except Exception as exc:
            self.completed.emit(False, f"{type(exc).__name__}: {exc}")
        else:
            self.completed.emit(True, message)


def _connections_stylesheet() -> str:
    return """
        QDialog, QWidget {
            background: #000000;
            color: #d8f2ff;
            font-family: 'Segoe UI', sans-serif;
        }
        QFrame {
            background: #050c15;
            border: 1px solid #2b6b96;
            border-radius: 8px;
        }
        QLabel { color: #b8e6ff; background: transparent; border: 0; }
        QLineEdit, QPlainTextEdit {
            background: #030811;
            color: #e6f6ff;
            border: 1px solid #2b6b96;
            border-radius: 6px;
            padding: 5px 8px;
        }
        QLineEdit:focus, QPlainTextEdit:focus {
            border-color: #00d4ff;
        }
        QCheckBox { color: #d8f2ff; background: transparent; spacing: 6px; }
        QCheckBox::indicator {
            width: 15px; height: 15px;
            border: 1px solid #2b6b96;
            border-radius: 3px;
            background: #040a12;
        }
        QCheckBox::indicator:checked {
            background: #00d4ff;
            border-color: #f5b041;
        }
        QPushButton {
            color: #00d4ff;
            background: #071422;
            border: 1px solid #2b6b96;
            border-radius: 6px;
            padding: 6px 14px;
            font-family: 'Consolas', monospace;
            font-weight: bold;
        }
        QPushButton:hover {
            color: #ffffff;
            border-color: #f5b041;
            background: #0c243b;
        }
        QPushButton:disabled {
            color: #4d6a80;
            border-color: #142c40;
            background: #03070c;
        }
        QScrollArea { background: #000000; border: 0; }
        QScrollBar:vertical { background: transparent; width: 7px; }
        QScrollBar::handle:vertical { background: #2b6b96; border-radius: 3px; min-height: 22px; }
        QScrollBar::handle:vertical:hover { background: #00d4ff; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    """


def _deps_get(ui_deps, name: str, default):
    return getattr(ui_deps, name, default) if ui_deps is not None else default


@dataclass
class _PublicApisWidgets:
    status_label: QLabel
    activate_button: QPushButton
    search_input: QLineEdit
    search_button: QPushButton
    results: QPlainTextEdit
    worker: _PublicApisQueryThread | None = None


@dataclass
class _ConnectionsState:
    parent: object
    dialog: QDialog
    ui_deps: object
    public_apis: _PublicApisWidgets
    status_labels: dict[str, QLabel]
    connector_statuses: dict[str, str]
    scope_checks: dict[str, list[QCheckBox]]
    connect_buttons: dict[str, QPushButton]
    configure_buttons: dict[str, QPushButton]
    connector_items: dict[str, dict]
    revoke_buttons: dict[str, QPushButton]
    notified_oauth_errors: set[tuple[str, str]]


def _format_connector_details(item: dict) -> tuple[str, bool, str]:
    connector_id = item["id"]
    oauth_pending = bool(item.get("oauth_pending", False))
    displayed_status = "In attesa di autorizzazione…" if oauth_pending else item["status"]
    details = (
        f"Stato: {displayed_status}  ·  "
        f"Permessi: {', '.join(item['scopes_granted']) or 'nessuno'}"
    )
    oauth_error = item.get("oauth_error", "")
    if oauth_error:
        details += f"  ·  Errore OAuth: {oauth_error}"
    if item["oauth_setup"] and item["status"] != "connected":
        details += "  ·  Credenziali OAuth mancanti: usa Configura ora"
    if (
        connector_id == "google-workspace"
        and item["status"] != "connected"
        and not is_google_client_id_valid(item.get("oauth_client_id"))
    ):
        details += f"  ·  {GOOGLE_CLIENT_ID_ERROR}"
    if not item["transport_configured"]:
        details += (
            "  ·  Endpoint MCP non configurato: l'autorizzazione OAuth "
            "non abilita gli strumenti Google Workspace."
            if connector_id == "google-workspace"
            else "  ·  Endpoint MCP non configurato"
        )
    if item.get("oauth_dynamic_registration"):
        details += "  ·  Client OAuth registrato automaticamente all'avvio PKCE"
    return details, oauth_pending, oauth_error


def _update_public_apis_panel(state: _ConnectionsState) -> None:
    widgets = state.public_apis
    get_catalog_status = getattr(state.parent, "get_public_apis_status", None)
    if callable(get_catalog_status):
        try:
            catalog = get_catalog_status()
            widgets.status_label.setText(catalog["message"])
            active = catalog["status"] == "active"
            starting = catalog["status"] == "starting"
            widgets.activate_button.setEnabled(not active and not starting)
            widgets.activate_button.setText(
                "Catalogo attivo"
                if active
                else "Avvio in corso…"
                if starting
                else "Attiva Catalogo"
            )
            widgets.search_input.setVisible(active)
            widgets.search_button.setVisible(active)
            widgets.results.setVisible(active)
        except Exception as exc:
            widgets.status_label.setText(
                f"Stato catalogo non disponibile: {type(exc).__name__}."
            )
    if widgets.worker is not None and not widgets.worker.isRunning():
        widgets.results.setPlainText(widgets.worker.error or widgets.worker.result)
        widgets.search_button.setEnabled(True)
        widgets.worker = None


def _update_connector_row(state: _ConnectionsState, connector_id: str, item: dict) -> None:
    if connector_id in state.connector_items:
        state.connector_items[connector_id].update(item)
    state.connector_statuses[connector_id] = item["status"]
    granted_scopes = set(item["scopes_granted"])
    for check in state.scope_checks.get(connector_id, []):
        check.blockSignals(True)
        check.setChecked(check.text() in granted_scopes)
        check.blockSignals(False)

    label = state.status_labels.get(connector_id)
    if label is not None:
        details, oauth_pending, oauth_error = _format_connector_details(item)
        if oauth_error:
            label.setStyleSheet("color: #ff5c68;")
            error_key = (connector_id, oauth_error)
            if error_key not in state.notified_oauth_errors:
                state.notified_oauth_errors.add(error_key)
                msg_box = _deps_get(state.ui_deps, "QMessageBox", QMessageBox)
                msg_box.warning(state.dialog, "Connessione OAuth", f"{item['name']}: {oauth_error}")
        elif item["status"] == "connected":
            label.setStyleSheet("color: #35d07f;")
        elif oauth_pending:
            label.setStyleSheet("color: #f0b84b;")
        else:
            label.setStyleSheet("")
        label.setText(details)

    connect_button = state.connect_buttons.get(connector_id)
    if connect_button is not None:
        if item.get("oauth_pending") and item["status"] != "connected":
            connect_button.setText("In attesa…")
            connect_button.setEnabled(False)
        elif item["status"] == "connected":
            connect_button.setText("Autorizza permessi")
            connect_button.setEnabled(True)
        else:
            connect_button.setText("Connetti")
            connect_button.setEnabled(connector_id != "google-workspace" or item["oauth_configured"])

    configure_button = state.configure_buttons.get(connector_id)
    if configure_button is not None:
        configure_button.setVisible(
            bool(item.get("oauth_setup") or item.get("oauth_setup_url"))
            or connector_id == "google-workspace"
        )
    revoke = state.revoke_buttons.get(connector_id)
    if revoke is not None:
        revoke.setEnabled(item["status"] == "connected")


def _refresh_connections_state(state: _ConnectionsState) -> None:
    msg_box = _deps_get(state.ui_deps, "QMessageBox", QMessageBox)
    try:
        connectors = state.parent.get_connectors()
    except Exception as exc:
        msg_box.warning(
            state.dialog,
            "Integrazioni",
            f"Impossibile leggere le connessioni: {type(exc).__name__}: {exc}",
        )
        return
    by_id = {item["id"]: item for item in connectors}
    _update_public_apis_panel(state)
    for connector_id, item in by_id.items():
        _update_connector_row(state, connector_id, item)


def _build_public_apis_card(parent, content: QWidget) -> tuple[QFrame, _PublicApisWidgets]:
    card = QFrame(content)
    card.setFrameShape(QFrame.Shape.StyledPanel)
    layout = QVBoxLayout(card)
    title = QLabel("Public APIs")
    title.setStyleSheet(f"color: {C.PRI}; font-weight: bold;")
    layout.addWidget(title)
    status_label = QLabel("Catalogo di API pubbliche e gratuite, indicizzato dal server MCP.")
    status_label.setWordWrap(True)
    layout.addWidget(status_label)
    activate_button = QPushButton("Attiva Catalogo")
    layout.addWidget(activate_button, 0, Qt.AlignmentFlag.AlignLeft)
    search_row = QHBoxLayout()
    search_input = QLineEdit()
    search_input.setPlaceholderText("Cerca per parola chiave o categoria (es. meteo, finanza)")
    search_button = QPushButton("Cerca")
    search_row.addWidget(search_input, stretch=1)
    search_row.addWidget(search_button)
    layout.addLayout(search_row)
    results = QPlainTextEdit()
    results.setReadOnly(True)
    results.setPlaceholderText("I risultati del catalogo appariranno qui.")
    results.setMaximumHeight(150)
    layout.addWidget(results)
    search_input.setVisible(False)
    search_button.setVisible(False)
    results.setVisible(False)

    get_catalog_status = getattr(parent, "get_public_apis_status", None)
    if callable(get_catalog_status):
        try:
            catalog = get_catalog_status()
            status_label.setText(catalog["message"])
            is_active = catalog["status"] == "active"
            search_input.setVisible(is_active)
            search_button.setVisible(is_active)
            results.setVisible(is_active)
        except Exception as exc:
            status_label.setText(f"Stato catalogo non disponibile: {type(exc).__name__}.")

    widgets = _PublicApisWidgets(
        status_label=status_label,
        activate_button=activate_button,
        search_input=search_input,
        search_button=search_button,
        results=results,
    )
    return card, widgets


def _wire_public_apis_handlers(state: _ConnectionsState) -> None:
    widgets = state.public_apis
    msg_box = _deps_get(state.ui_deps, "QMessageBox", QMessageBox)

    def activate_public_apis() -> None:
        activate_catalog = getattr(state.parent, "activate_public_apis", None)
        if not callable(activate_catalog):
            widgets.status_label.setText("L'attivazione del catalogo non è collegata al runtime.")
            return
        try:
            result = activate_catalog()
            widgets.status_label.setText(result["message"])
            widgets.activate_button.setEnabled(False)
            _refresh_connections_state(state)
        except Exception as exc:
            widgets.status_label.setText(
                f"Attivazione non riuscita: {type(exc).__name__}: {exc}"
            )

    def search_public_apis() -> None:
        query = widgets.search_input.text().strip()
        if not query:
            msg_box.information(
                state.dialog, "Public APIs", "Inserisci una parola chiave o una categoria."
            )
            return
        query_catalog = getattr(state.parent, "query_public_apis", None)
        if not callable(query_catalog):
            widgets.results.setPlainText("La ricerca del catalogo non è collegata al runtime.")
            return
        widgets.search_button.setEnabled(False)
        widgets.results.setPlainText("Ricerca nel catalogo in corso…")
        worker = _PublicApisQueryThread(query, query_catalog)
        widgets.worker = worker
        state.parent._public_apis_workers.add(worker)
        worker.finished.connect(lambda w=worker: state.parent._public_apis_workers.discard(w))
        worker.start()

    widgets.activate_button.clicked.connect(activate_public_apis)
    widgets.search_button.clicked.connect(search_public_apis)
    widgets.search_input.returnPressed.connect(search_public_apis)


def _connect_tooltip(item: dict) -> str:
    if item["id"] == "google-workspace" and not item["transport_configured"]:
        return (
            "L'autorizzazione OAuth non configura un endpoint MCP per "
            "gli strumenti Google Workspace."
        )
    if not item["transport_configured"]:
        return "Clicca per vedere cosa manca: endpoint MCP non configurato."
    if not item["oauth_configured"]:
        return "Clicca per configurare il provider OAuth."
    return "Seleziona almeno un permesso per Jarvis, poi avvia OAuth nel browser."


def _handle_connect_service(state: _ConnectionsState, connector: dict, status_label: QLabel) -> None:
    msg_box = _deps_get(state.ui_deps, "QMessageBox", QMessageBox)
    wb = _deps_get(state.ui_deps, "webbrowser", webbrowser)
    selected = [check.text() for check in state.scope_checks[connector["id"]] if check.isChecked()]
    if not selected:
        msg_box.information(state.dialog, "Permessi", "Seleziona almeno un permesso.")
        return
    is_connected = state.connector_statuses.get(connector["id"]) == "connected"
    if not is_connected and not connector["transport_configured"] and connector["id"] != "google-workspace":
        msg_box.information(
            state.dialog,
            "Connettore non configurato",
            f"{connector['name']} non può ancora collegarsi: manca l'endpoint MCP del servizio.",
        )
        return
    if not is_connected and not connector["oauth_configured"]:
        if not state.parent._prompt_connector_oauth_setup(connector, state.dialog):
            return
        updated = next(
            (cur for cur in state.parent.get_connectors() if cur["id"] == connector["id"]),
            None,
        )
        if updated is None or not updated["oauth_configured"]:
            msg_box.warning(
                state.dialog,
                "Configurazione OAuth",
                "Le credenziali non risultano complete. Verifica i dati e riprova.",
            )
            return
        connector.update(updated)
        _refresh_connections_state(state)
    try:
        if state.connector_statuses.get(connector["id"]) == "connected":
            save_callback = getattr(state.parent, "set_connector_scopes", None)
            if callable(save_callback):
                save_callback(connector["id"], selected)
            else:
                state.parent.grant_connector_scopes(connector["id"], selected)
            _refresh_connections_state(state)
            return
        auth_url = state.parent.begin_connector_oauth(connector["id"])
        parsed_url = QUrl(auth_url)
        if not parsed_url.isValid() or parsed_url.scheme() != "https":
            raise RuntimeError("Il provider ha restituito un URL OAuth non valido.")
        opened = wb.open_new_tab(auth_url) or QDesktopServices.openUrl(parsed_url)
        if not opened:
            raise RuntimeError("Il browser predefinito non si è aperto.")
        status_label.setText("Stato: autorizzazione OAuth in attesa nel browser…")
        _refresh_connections_state(state)
    except Exception as exc:
        msg_box.warning(
            state.dialog,
            "Connessione OAuth",
            f"Connessione non avviata: {type(exc).__name__}: {exc}",
        )


def _handle_disconnect_service(state: _ConnectionsState, connector: dict) -> None:
    msg_box = _deps_get(state.ui_deps, "QMessageBox", QMessageBox)
    if state.connector_statuses.get(connector["id"]) != "connected":
        msg_box.information(
            state.dialog,
            "Disconnessione",
            f"{connector['name']} è già disconnesso.",
        )
        return
    try:
        state.parent.revoke_connector(connector["id"])
        _refresh_connections_state(state)
        msg_box.information(
            state.dialog,
            "Disconnessione",
            f"{connector['name']} è stato disconnesso da Jarvis.",
        )
    except Exception as exc:
        msg_box.warning(
            state.dialog,
            "Disconnessione",
            f"Disconnessione non riuscita: {type(exc).__name__}: {exc}",
        )


def _build_connector_card(state: _ConnectionsState, content: QWidget, item: dict) -> QFrame:
    msg_box = _deps_get(state.ui_deps, "QMessageBox", QMessageBox)
    state.connector_items[item["id"]] = item
    card = QFrame(content)
    card.setFrameShape(QFrame.Shape.StyledPanel)
    card_layout = QVBoxLayout(card)
    title = QLabel(f"{item['name']}  ·  {item['type']}")
    title.setStyleSheet(f"color: {C.PRI}; font-weight: bold;")
    card_layout.addWidget(title)
    if item["id"] == "google-workspace":
        scope_note = QLabel(
            "OAuth richiede solo lettura Gmail e accesso Calendar. "
            "Invio Gmail e accesso Drive non sono autorizzati da questo flusso."
        )
        scope_note.setWordWrap(True)
        card_layout.addWidget(scope_note)

    details, initial_pending, _ = _format_connector_details(item)
    status_label = QLabel(details)
    status_label.setWordWrap(True)
    if initial_pending:
        status_label.setStyleSheet("color: #f0b84b;")
    elif item["status"] == "connected":
        status_label.setStyleSheet("color: #35d07f;")
    state.status_labels[item["id"]] = status_label
    state.connector_statuses[item["id"]] = item["status"]
    card_layout.addWidget(status_label)

    checks: list[QCheckBox] = []
    scope_row = QHBoxLayout()
    scope_row.addWidget(QLabel("Permessi da concedere a Jarvis (scegline almeno uno):"))
    for scope in item["scopes_declared"]:
        check = QCheckBox(scope)
        check.setChecked(scope in item["scopes_granted"])
        checks.append(check)
        scope_row.addWidget(check)
    scope_row.addStretch()
    state.scope_checks[item["id"]] = checks
    card_layout.addLayout(scope_row)

    def save_selected_scopes(_state=None, connector_id=item["id"], connector_checks=checks) -> None:
        callback = getattr(state.parent, "set_connector_scopes", None)
        if not callable(callback):
            return
        selected_scopes = [check.text() for check in connector_checks if check.isChecked()]
        try:
            callback(connector_id, selected_scopes)
        except Exception as exc:
            msg_box.warning(
                state.dialog,
                "Permessi",
                f"Impossibile salvare i permessi: {type(exc).__name__}: {exc}",
            )

    for check in checks:
        check.stateChanged.connect(save_selected_scopes)

    actions = QHBoxLayout()
    connect = QPushButton(
        "In attesa…"
        if initial_pending and item["status"] != "connected"
        else "Autorizza permessi"
        if item["status"] == "connected"
        else "Connetti"
    )
    connect.setEnabled(
        item["status"] == "connected"
        or (
            not initial_pending
            and (item["id"] != "google-workspace" or item["oauth_configured"])
        )
    )
    connect.setToolTip(_connect_tooltip(item))
    state.connect_buttons[item["id"]] = connect
    connect.clicked.connect(
        lambda _checked=False, c=item, lbl=status_label: _handle_connect_service(state, c, lbl)
    )
    actions.addWidget(connect)

    if item["id"] == "github":
        manual_token = QPushButton("Usa Token Manuale")
        manual_token.setToolTip("Salva un Personal Access Token GitHub senza aprire il browser.")
        manual_token.clicked.connect(
            lambda _checked=False, c=item: state.parent._configure_github_pat(c)
            and _refresh_connections_state(state)
        )
        actions.addWidget(manual_token)

    if not item.get("oauth_dynamic_registration", False) and (
        item.get("auth") == "oauth2" or item.get("oauth_setup") or item.get("oauth_setup_url")
    ):
        configure = QPushButton("Configura ora")
        configure.setVisible(
            bool(item.get("oauth_setup") or item.get("oauth_setup_url"))
            or item["id"] == "google-workspace"
        )
        configure.clicked.connect(
            lambda _checked=False, c=item: state.parent._configure_connector_oauth(c)
            and _refresh_connections_state(state)
        )
        state.configure_buttons[item["id"]] = configure
        actions.addWidget(configure)

    revoke = QPushButton("Disconnetti")
    revoke.setEnabled(True)
    if item["status"] != "connected":
        revoke.setToolTip("Il servizio non è attualmente connesso.")
    revoke.clicked.connect(lambda _checked=False, c=item: _handle_disconnect_service(state, c))
    state.revoke_buttons[item["id"]] = revoke
    actions.addWidget(revoke)
    actions.addStretch()
    card_layout.addLayout(actions)
    return card


def show_connections_dialog(parent, *, ui_deps=None) -> None:
    msg_box = _deps_get(ui_deps, "QMessageBox", QMessageBox)
    dialog_cls = _deps_get(ui_deps, "QDialog", QDialog)
    timer_cls = _deps_get(ui_deps, "QTimer", QTimer)

    if not callable(parent.get_connectors):
        msg_box.warning(parent, "Integrazioni", "Il registro delle connessioni non è disponibile.")
        return

    try:
        initial = parent.get_connectors()
    except Exception as exc:
        msg_box.warning(
            parent,
            "Integrazioni",
            f"Impossibile leggere le connessioni: {type(exc).__name__}: {exc}",
        )
        return

    dialog = dialog_cls(parent)
    dialog.setWindowTitle("Plugins & Connections")
    dialog.resize(680, 560)
    dialog.setStyleSheet(_connections_stylesheet())
    layout = QVBoxLayout(dialog)
    intro = QLabel(
        "I connettori richiedono credenziali OAuth e un endpoint del servizio. "
        "I token vengono salvati cifrati con DPAPI su Windows."
    )
    intro.setWordWrap(True)
    layout.addWidget(intro)

    scroll = QScrollArea(dialog)
    scroll.setWidgetResizable(True)
    content = QWidget(scroll)
    cards = QVBoxLayout(content)
    cards.setContentsMargins(4, 4, 4, 4)
    cards.setSpacing(8)
    scroll.setWidget(content)
    layout.addWidget(scroll, stretch=1)

    public_apis_card, public_apis_widgets = _build_public_apis_card(parent, content)
    cards.addWidget(public_apis_card)

    state = _ConnectionsState(
        parent=parent,
        dialog=dialog,
        ui_deps=ui_deps,
        public_apis=public_apis_widgets,
        status_labels={},
        connector_statuses={},
        scope_checks={},
        connect_buttons={},
        configure_buttons={},
        connector_items={},
        revoke_buttons={},
        notified_oauth_errors=set(),
    )
    _wire_public_apis_handlers(state)

    for item in initial:
        if item["id"] != "public-apis":
            cards.addWidget(_build_connector_card(state, content, item))

    cards.addStretch()
    refresh_timer = timer_cls(dialog)
    refresh_timer.timeout.connect(lambda: _refresh_connections_state(state))
    refresh_timer.start(1000)
    dialog.finished.connect(refresh_timer.stop)
    dialog.exec()


def configure_connector_oauth(parent, connector: dict, *, ui_deps=None) -> bool:
    msg_box = _deps_get(ui_deps, "QMessageBox", QMessageBox)
    dialog_cls = _deps_get(ui_deps, "QDialog", QDialog)

    if not callable(parent.save_connector_oauth_credentials):
        msg_box.warning(
            parent,
            "Configurazione OAuth",
            "Il salvataggio sicuro delle credenziali non è disponibile.",
        )
        return False
    if connector.get("oauth_dynamic_registration"):
        return True

    setup = dialog_cls(parent)
    setup.setWindowTitle(f"Configura OAuth — {connector['name']}")
    setup.setMinimumWidth(440)
    layout = QVBoxLayout(setup)

    explanation = QLabel(
        f"Crea o apri l'app OAuth di {html.escape(connector['name'])}, "
        "poi inserisci il Client ID e i dati richiesti dal provider. Le "
        "credenziali vengono salvate in .env locale e nel vault cifrato."
    )
    explanation.setWordWrap(True)
    layout.addWidget(explanation)

    setup_url = connector.get("oauth_setup_url", "")
    if setup_url:
        link = QLabel(
            f'<a href="{html.escape(setup_url, quote=True)}">'
            "Apri la pagina per creare l'app OAuth</a>"
        )
        link.setOpenExternalLinks(True)
        layout.addWidget(link)

    instructions = {
        "github": "Su GitHub copia il Client ID e genera un nuovo Client Secret.",
        "spotify": "Spotify usa PKCE: è sufficiente il Client ID, non serve un Client Secret.",
    }
    instruction = QLabel(
        instructions.get(connector["id"], "Copia il Client ID e il Client Secret dell'app.")
    )
    instruction.setWordWrap(True)
    layout.addWidget(instruction)

    form = QFormLayout()
    client_id = QLineEdit(str(connector.get("oauth_client_id", "")))
    client_id.setPlaceholderText("Client ID")
    form.addRow("Client ID", client_id)
    client_secret = QLineEdit()
    if connector.get("oauth_requires_client_secret", True):
        client_secret.setPlaceholderText("Client Secret")
        client_secret.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Client Secret", client_secret)
    redirect_uri = connector.get("oauth_redirect_uri", "")
    if redirect_uri:
        redirect_field = QLineEdit(redirect_uri)
        redirect_field.setReadOnly(True)
        redirect_field.setToolTip(
            "Copia questo URI nel campo Authorization callback URL del provider."
        )
        form.addRow("URI di reindirizzamento", redirect_field)
    layout.addLayout(form)

    if connector["id"] == "github":
        _add_github_test_row(parent, setup, layout, connector["id"], client_id, client_secret)

    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QDialogButtonBox.StandardButton.Save).setText("Salva")
    buttons.accepted.connect(setup.accept)
    buttons.rejected.connect(setup.reject)
    layout.addWidget(buttons)
    if setup.exec() != dialog_cls.DialogCode.Accepted:
        return False

    try:
        parent.save_connector_oauth_credentials(
            connector["id"], client_id.text(), client_secret.text()
        )
    except Exception as exc:
        msg_box.warning(
            parent,
            "Configurazione OAuth",
            f"Credenziali non salvate: {type(exc).__name__}: {exc}",
        )
        return False
    finally:
        client_secret.clear()
    return True


def _add_github_test_row(
    parent,
    setup: QDialog,
    layout: QVBoxLayout,
    connector_id: str,
    client_id: QLineEdit,
    client_secret: QLineEdit,
) -> None:
    test_row = QHBoxLayout()
    test_button = QPushButton("Verifica Connessione")
    test_status = QLabel("")
    test_status.setWordWrap(True)
    test_row.addWidget(test_button)
    test_row.addWidget(test_status, stretch=1)
    layout.addLayout(test_row)

    def test_github_connection() -> None:
        callback = getattr(parent, "test_connector_oauth", None)
        if not callable(callback):
            test_status.setStyleSheet("color: #ff5c68;")
            test_status.setText("Verifica connessione non disponibile.")
            return
        workers = getattr(parent, "_oauth_test_workers", None)
        if workers is None:
            workers = set()
            parent._oauth_test_workers = workers
        worker = _OAuthCredentialTestThread(
            callback,
            connector_id,
            client_id.text(),
            client_secret.text(),
            parent,
        )
        workers.add(worker)

        def show_test_result(success: bool, message: str) -> None:
            test_status.setStyleSheet("color: #35d07f;" if success else "color: #ff5c68;")
            test_status.setText(message)
            test_button.setEnabled(True)

        worker.completed.connect(show_test_result)
        worker.finished.connect(
            lambda current=worker, active_workers=workers: active_workers.discard(current)
        )
        test_button.setEnabled(False)
        test_status.setStyleSheet(f"color: {C.TEXT_MED};")
        test_status.setText("Verifica raggiungibilità GitHub…")
        worker.start()

    test_button.clicked.connect(test_github_connection)


def configure_github_pat(parent, connector: dict, *, ui_deps=None) -> bool:
    msg_box = _deps_get(ui_deps, "QMessageBox", QMessageBox)
    dialog_cls = _deps_get(ui_deps, "QDialog", QDialog)
    timer_cls = _deps_get(ui_deps, "QTimer", QTimer)

    if not callable(parent.save_connector_token):
        msg_box.warning(
            parent,
            "Token GitHub",
            "Il salvataggio sicuro dei token non è disponibile.",
        )
        return False

    setup = dialog_cls(parent)
    setup.setWindowTitle("Usa Token Manuale — GitHub")
    setup.setMinimumWidth(440)
    layout = QVBoxLayout(setup)
    explanation = QLabel(
        "Inserisci un Personal Access Token Classic. Jarvis lo salva nel "
        "vault cifrato locale e non apre il browser."
    )
    explanation.setWordWrap(True)
    layout.addWidget(explanation)
    link = QLabel(
        '<a href="https://github.com/settings/tokens/new?scopes=repo%2Cread%3Aorg">'
        "Genera un token GitHub (Classic)</a>"
    )
    link.setOpenExternalLinks(True)
    layout.addWidget(link)
    scopes = QLabel("Seleziona gli scope repo e read:org durante la creazione.")
    scopes.setWordWrap(True)
    layout.addWidget(scopes)
    token_field = QLineEdit()
    token_field.setPlaceholderText("ghp_…")
    token_field.setEchoMode(QLineEdit.EchoMode.Password)
    layout.addWidget(token_field)
    save_status = QLabel("Il token verrà salvato automaticamente dopo l'incolla.")
    save_status.setWordWrap(True)
    layout.addWidget(save_status)
    save_timer = timer_cls(setup)
    save_timer.setSingleShot(True)
    save_timer.setInterval(400)
    saved_token = ""

    def save_token_automatically() -> None:
        nonlocal saved_token
        token = token_field.text().strip()
        if not token or token == saved_token:
            return
        save_status.setStyleSheet("color: #f0b84b;")
        save_status.setText("Salvataggio sicuro del token…")
        try:
            parent.save_connector_token(connector["id"], token)
        except Exception as exc:
            save_status.setStyleSheet("color: #ff5c68;")
            save_status.setText(f"Token non salvato: {type(exc).__name__}: {exc}")
            return
        saved_token = token
        save_status.setStyleSheet("color: #35d07f;")
        save_status.setText("Token salvato nel vault cifrato. GitHub è connesso in Jarvis.")

    def queue_token_save(_text: str) -> None:
        if token_field.text().strip() != saved_token:
            save_status.setStyleSheet(f"color: {C.TEXT_MED};")
            save_status.setText("Salvataggio automatico in corso…")
            save_timer.start()

    token_field.textChanged.connect(queue_token_save)
    save_timer.timeout.connect(save_token_automatically)
    buttons = QDialogButtonBox(
        QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
    )
    buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Chiudi")

    def close_token_dialog() -> None:
        save_timer.stop()
        save_token_automatically()
        setup.accept()

    buttons.accepted.connect(close_token_dialog)
    buttons.rejected.connect(setup.reject)
    layout.addWidget(buttons)
    setup.exec()
    save_timer.stop()
    token_field.clear()
    return bool(saved_token)
