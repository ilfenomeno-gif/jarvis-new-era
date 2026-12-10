# Screen Vision e Computer Use (`screen_control`)

Jarvis può **guardare lo schermo** dell'utente e, con conferma, **agire** su desktop e browser.

## Plugin `screen_control`

| Azione | Cosa fa | Conferma |
|---|---|---|
| `capture` (`region=[left,top,width,height]` opzionale) | Screenshot di tutto il desktop (`mss`, fallback `PIL.ImageGrab`) salvato in `workspace/.screen/latest.png` | no (sola lettura) |
| `click` (`x`, `y`, `button`) | Click del mouse (`pyautogui`) | **sì** |
| `type` (`text`, max 1000 caratteri) | Digita testo | **sì** |
| `press` (`key`, es. `enter`, `ctrl+l`) | Tasto o scorciatoia (solo tasti in allowlist) | **sì** |
| `scroll` (`amount`, -10..10, positivo = su) | Scroll | **sì** |
| `approve_task` (`goal`, `minutes` 1-60) | Chiede alla HUD di approvare un intero task | HUD |
| `revoke_task` | Revoca l'approvazione | no |

### "Jarvis, guarda lo schermo"
Il modello chiama `screen_control` con `action=capture`; il dispatcher (`runtime/tool_dispatcher.py`)
inoltra l'immagine (JPEG ridotto a max 1600 px) a Gemini Live tramite `JarvisLive.share_screen_capture`,
che la invia nel contesto della conversazione al termine del turno (stesso canale di `screen_process`).
La regola per il modello è `SCREEN_POLICY` in `main.py`.

### Sicurezza (human-in-the-loop)
- `click`/`type`/`press`/`scroll` sono **fail-closed**: senza un task approvato passano da
  `core.confirm.request(..., require_keyed=True)`; se la HUD non è disponibile **non succede nulla**.
- `approve_task` mostra una conferma sulla HUD; dopo l'approvazione i comandi del task girano senza altre
  richieste per `minutes` minuti (grant `screen_control/task` di `core/agent_os.py`). Il modello non può
  autoapprovarsi (nessun parametro `confirmed`).
- Valgono anche: policy `AgentOS` (rate limit 30/min per `screen_control`, pattern negati), stop di emergenza
  `Ctrl+Alt+Esc` (`core.computer_use`), `pyautogui.FAILSAFE` (mouse nell'angolo in alto a sinistra),
  coordinate dentro lo schermo, allowlist dei tasti.
- Nota: `JARVIS_AUTO_APPROVE` non influisce su queste azioni (`require_keyed=True`).
- `workspace/.screen/` è bloccata per `fs_sandbox`: gli agenti non possono leggere le schermate dell'utente.

## Chrome già aperto (`chrome-devtools` MCP)
`config/mcp_servers.json` (git-ignored, template: `config/mcp_servers.example.json`) ora abilita `chrome-devtools` collegandolo a un Chrome **esistente**
(`--browser-url=http://127.0.0.1:9222`). `navigate_page`, `click`, `fill`, `press_key` richiedono conferma
(`confirm_tools`); `list_pages`, `select_page`, `take_snapshot`, `take_screenshot` e le trace sono in sola lettura.

Avvia Chrome in modalità debug (chiudi prima tutte le finestre di Chrome; Chrome recente richiede una
`--user-data-dir` dedicata):

```powershell
& "C:\Program Files\Google\Chrome\Application\chrome.exe" `
  --remote-debugging-port=9222 `
  --user-data-dir="$env:LOCALAPPDATA\Google\Chrome\JarvisDebug"
```

Verifica: `curl http://127.0.0.1:9222/json/version` deve rispondere con JSON. La porta è esposta solo su
`127.0.0.1`: non aprirla sulla rete. Se Chrome non è avviato così, le chiamate del gateway falliscono con un
errore esplicito (nessun effetto). Per disattivare: `"enabled": false` nella voce `chrome-devtools`.

Prova da Python:

Per Gemini Live esiste il wrapper `chrome_reader` (`action=read_active_page`): fa `list_pages` + `take_snapshot` in una sola chiamata (sola lettura, scheda selezionata o prima della lista; `page_index` opzionale).

```powershell
.venv\Scripts\python.exe -c "from plugins import chrome_reader as c; print(c.run({'action':'read_active_page'})[:500])"
```

Prova diretta del gateway:

```powershell
.venv\Scripts\python.exe -c "import json; from plugins import mcp_gateway as g; print(g.run({'action':'call','server':'chrome-devtools','tool':'list_pages','arguments_json':'{}'}))"
```

## Ruolo `browser` dei sub-agenti
Il ruolo `browser` (`prompts/agents/browser.md`) può usare:
- `screen_control.capture`: screenshot dell'intero desktop (utile per app non-browser); il supervisore lo salva
  nel percorso richiesto come per gli screenshot Playwright. **Click/digitazione desktop non sono esposti ai
  sub-agenti.**
- `mcp.chrome-devtools.*`: le schede già aperte dell'utente (le azioni richiedono l'approvatore del supervisore).

## Test
```powershell
.venv\Scripts\python.exe -m pytest tests\test_screen_control.py tests\test_subagents.py -q
```
I test mockano `mss` e `pyautogui` e la conferma HUD: nessuno schermo reale viene toccato.
