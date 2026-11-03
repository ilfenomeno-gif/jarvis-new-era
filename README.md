# JARVIS VII

Assistente desktop AI personale (Windows-first), fusione di:

- **B** — [`ilfenomeno-gif/jarvis-new-gen`](https://github.com/ilfenomeno-gif/jarvis-new-gen) (`Mark-LIV-main`, baseline `origin/main` @ `41e405e`): app desktop PyQt6 + Gemini Live, sicurezza (guardrail, DPAPI, audit, conferme UI), plugin, multi-agente, GEV, 3D, ~55 file di test.
- **C** — [`FatihMakes/Mark-LVI`](https://github.com/FatihMakes/Mark-LVI) (@ `4d4035c`): layer `providers/` (motore STT+LLM+TTS intercambiabile con fallback a Gemini Live), protocollo `outcome` (done/unverified/failed), dashboard HTTPS+AES-GCM, avatar olografico.
- **A** — n8n Cloud come **motore di workflow** via webhook (canale solo outbound; eventi n8n→desktop via polling "outbox").

**Architettura**: Opzione 2 — *Python come cervello, n8n come motore di workflow*. Il realtime vocale resta sul desktop; n8n orchestra flussi/integrazioni/schedulazioni come tool remoto.

## Funzionalità

JARVIS VII è un assistente desktop Windows-first con interfaccia PyQt6, HUD web
integrata e strumenti selezionati in base alla richiesta. Le funzionalità
disponibili dipendono dalla configurazione, dai provider installati e dalle
autorizzazioni concesse.

| Area | Funzionalità |
|---|---|
| Conversazione | Chat e sessioni vocali Gemini Live; motore configurabile; dettatura offline Whisper opzionale con testo inserito per revisione. |
| Motori AI | Gemini Live oppure pipeline STT/LLM/TTS configurabile; provider locali o compatibili OpenAI sono opzionali e richiedono le rispettive dipendenze/servizi. |
| HUD | Mappa 3D interattiva, selezione di elementi e sistemi, scenari guidati, indicatori di runtime, pannelli chat/dati/sistema e avatar Iris remoto. |
| HUD Studio | Modalità di modifica della HUD HTML: spostamento e ridimensionamento dei pannelli, nascondi/ripristina, etichette, lavagna SVG (testo, linee, frecce, rettangoli e disegno libero), zoom/panoramica della mappa e scene salvate localmente. |
| Finestra nativa | Preset/workspace, visibilità dei pannelli nativi, modalità focus e ripristino; il comando di riordino riposiziona intestazione, area principale e piè di pagina. |
| Browser e giochi | Interazione browser e controller Subway Surfers basato su lettura visiva/DOM e comandi di tastiera; usa controlli reattivi e verifica le mosse disponibili. |
| Desktop e file | Avvio applicazioni, controllo computer/schermo, lettura workspace e file, gestione di file e comandi di sistema secondo i tool abilitati. |
| Automazione | Task runner, agent loop, strumenti VS Code, skill/plugin e connessioni a servizi configurati. |
| Dati e visualizzazione | Meteo, voli, God's Eye View, ricerca/generazione di modelli 3D e viewer 3D, quando configurati. |
| Integrazioni | Connettori e bridge n8n HTTPS in uscita; polling outbox per notifiche senza porte in ingresso. |
| Sicurezza | Segreti cifrati con DPAPI su Windows, guardrail/redaction, audit, conferme per operazioni sensibili, pairing del bridge HUD e sandbox opt-in per plugin compatibili. |

### Controllo visuale della HUD

`interface_studio` opera sulla HUD HTML di JARVIS, non su codice arbitrario o
siti di terzi. Può attivare/disattivare l'editor, posizionare e dimensionare i
pannelli HTML `header`, `left`, `info` e `bar`, mostrare/nascondere i pannelli,
aggiungere o rimuovere etichette, disegnare sulla lavagna SVG e controllare la
camera della mappa 3D. Le scene nominate salvano localmente pannelli, camera e
scala della HUD e possono essere elencate, ripristinate o eliminate.

`ui_layout` controlla invece i pannelli della finestra nativa: può applicare
workspace, mostrare/nascondere header, contenuto e footer, riordinarli e
ripristinare il layout. `interface_studio` e `ui_layout` sono strumenti distinti
perché la HUD web e la finestra Qt hanno superfici diverse.

Queste funzioni sono un editor di composizione dell'interfaccia, non un editor
video: non modificano i file sorgente, non montano video e non alterano pagine o
contenuti esterni. Le annotazioni e i disegni sono sovrapposizioni visive della
sessione e non vengono inclusi nelle scene salvate.

### Subway Surfers: limiti della verifica

Il controller è un agente di gioco basato sul ciclo percezione–pianificazione–
azione: raccoglie indizi visivi e DOM disponibili, sceglie input di tastiera
(frecce/WASD) e limita le azioni in base allo stato osservato. La prova manuale
del salto è riuscita; il controllo autonomo completo non è certificato
end-to-end dentro l'app Jarvis, perché il processo Qt/WebEngine ha mostrato un
crash nativo in un precedente tentativo. La suite automatizzata verifica la
logica e il bridge, non sostituisce la prova manuale del gioco.

### Presentazioni multi-agente

Una normale richiesta che menziona una presentazione, slide, PowerPoint o deck
attiva automaticamente `deck_pipeline`: non serve scrivere `/deck`. Il flusso
guidato comprende Brief Analyst → Research Agent in parallelo → Outline
Architect → agenti slide in parallelo → Visual QA e Consistency Critic in parallelo
→ export.
La ricerca richiede almeno tre fonti HTTP(S) verificabili per ogni sotto-tema;
le slide sono HTML/JSON e il PPTX è composto da caselle di testo native
modificabili. I fan-out sono limitati a 20 worker per ondata.

Il brief viene mostrato per approvazione umana prima di avviare gli agenti.
Dopo QA e critica, serve un'approvazione umana distinta prima di esportare.
Le approvazioni sono associate al testo e al turno utente effettivi: il modello
non può approvare una fase da solo nello stesso turno in cui la propone.
Le scene del progetto sono salvate in `~/.jarvis/deck_history/` (su Windows
nella cartella home dell'utente); `JARVIS_DECK_HISTORY` può cambiare la radice.
La fase manuale `status`/`cancel` e le azioni `approve_brief`/`approve_export`
continuano la pipeline senza comandi speciali. I file includono `brief.md`,
`research/`, `outline.md`, `slides/slide-N.html`, `slides/slide-N.json`,
`qa/slide-N.png`, `critique.md` e `presentation.pptx`. Il PDF è aggiunto se
LibreOffice/soffice è installato.

Ogni ruolo ha un prompt e un modello configurabile esplicitamente tramite
`JARVIS_DECK_MODEL_BRIEF`, `..._RESEARCH`, `..._OUTLINE`, `..._SLIDE`,
`..._VISUAL_QA` e `..._CRITIC` (default `gemini-flash-latest`). La pipeline
non usa il fallback automatico del router Gemini; credenziali Gemini valide,
ricerca web funzionante, `python-pptx` e Chromium di Playwright sono necessari.
Installazione del browser se non presente: `python -m playwright install chromium`.
Il limite di 20 riguarda worker logici nel processo: **non** crea cursori
Windows indipendenti e DeskCrew non è integrato. La QA salva screenshot e usa
controlli di layout più un agente visivo; una mancata analisi o un gate fallito
ferma l'export invece di dichiarare la presentazione verificata.

## Cosa c'è di nuovo rispetto a B

| Area | Aggiunta | File |
|---|---|---|
| Motore intercambiabile | `providers/` (Ollama, Whisper, Piper, OpenAI-compat…) con fallback automatico a Gemini Live | `providers/`, `main.py` (`_engine_mode`/`_resolve_engine_caps`/`_open_session`) |
| Esiti onesti | protocollo `done/unverified/failed/ask/started` + wrapper anti prompt-injection | `core/outcome.py` |
| Config provider | modalità `gemini`/`pipeline`, pipeline STT/LLM/TTS, sidecar, plugin_config | `memory/config_manager.py` |
| Dashboard indurita | HTTPS self-signed obbligatorio + AES-256-GCM (PBKDF2 200k) | `dashboard/server.py` |
| n8n Bridge | azione `n8n_bridge` (HTTPS, header auth, timeout, outcome, audit, payload solo testo) | `actions/n8n_bridge.py`, `docs/n8n/` |
| n8n → desktop | polling "outbox" (nessuna porta aperta), notifica HUD/log | `core/n8n_outbox.py` |
| Sandbox plugin | sottoprocesso + IPC JSON dichiarativa, opt-in `PLUGIN["sandboxed"]` | `core/plugin_sandbox.py`, `core/_plugin_sandbox_worker.py` |
| Redaction estesa | JWT, AWS, Bearer, GitHub PAT | `core/guardrails.py` |
| UI Iris + HUD | Mappa 3D iniziale; Iris si mostra su richiesta, chat, metriche, tab SISTEMA, tour e comandi restano nell'overlay | `core/jarvis_hud.html`, `actions/hud_control.py` |
| Avatar desktop nativo | opt-in via `hud_style="face"` (default `core` invariato), indipendente dall'iframe Iris | `ui.py`, `core/avatar.py` |

La HUD originale con mappa 3D è la schermata iniziale. L'avatar è presentato come
**Iris** nell'interfaccia, ma viene ancora fornito dal sito esterno
`https://mira-humanoid.vercel.app/`; viene caricato solo quando si pronuncia o si invia
il comando esatto **“Iris rivelati”**; **“Iris nasconditi”** lo richiude.
Questi due comandi testuali vengono gestiti direttamente dalla HUD anche se il
bridge è scollegato; le altre richieste in chat richiedono il runtime JARVIS.
Quando viene rivelata, Iris sostituisce la mappa a schermo intero e lascia visibile
solo la chat flottante. Il rendering Three.js della mappa viene sospeso mentre Iris
è aperta; sulla mappa la scena è limitata a 30 FPS e pixel ratio 1,25. I pannelli
non applicano blur GPU sopra la scena animata; entrando nella HUD WebEngine vengono
sospesi anche gli effetti Qt nascosti. In modalità Iris il pannello chat mantiene
il tema rosa senza filtri full-screen sull'iframe remoto. Quando Iris viene
nascosta, l'iframe viene scaricato per fermare animazioni/audio del sito e
rilasciare le risorse; al prossimo accesso viene ricaricato. Gli effetti animati
interni del sito Iris non sono controllabili dalla HUD locale. Gli aggiornamenti e i comandi automatici della mappa non chiudono
Iris né riattivano colonne e schede mentre è in primo piano; il ritorno alla mappa
richiede un comando esplicito. I controlli ALTO/IRIS/MAPPA/HUD OFF sono compattati in una griglia
con slider Layout a tutta larghezza. Il microfono nella chat avvia la dettatura
offline Whisper già integrata (richiede faster-whisper e il modello base già
scaricato): premi ancora per fermarla; la trascrizione viene inserita per revisione
e non viene inviata automaticamente. L'indicatore «VOCE JARVIS» in modalità Iris
segue gli eventi reali di riproduzione audio del bridge. Nell'app JARVIS il bridge
HTTP su loopback serve `core/jarvis_hud.html` sulla stessa origine e trasporta
eventi e comandi runtime; un token temporaneo protegge pagina e API per questa
sessione. Se il file viene aperto separatamente, il pulsante
**Collega a JARVIS** richiede l'autorizzazione nella finestra desktop prima di
abilitare chat e sincronizzazione; senza il runtime attivo resta una anteprima.
La voce Live standard di JARVIS è Charon per impostazione predefinita e resta
configurabile dalle impostazioni. Click su IRIS, comando «Iris rivelati» (anche
«Iris rivela/rileva») e chiusura dell'umanoide sincronizzano la modalità con il
runtime: solo mentre Iris è visibile, la sessione Live usa Kore. Entrando o
uscendo da Iris la sessione viene ricreata senza riprendere il contesto
precedente, perché la voce Gemini è fissata alla connessione. La preferenza
standard salvata non viene sovrascritta dall'override Iris; la HUD mostra il
cambio voce in corso e poi la modalità applicata.

Il sito Iris è cross-origin. La pagina pubblica MIRA mostra il pulsante ENTER
per avviare l'audio; il sito Apex descrive MIRA come interfaccia visiva con
animazioni e demo di reazione a microfono/camera, senza cervello AI, voce AI o
connessione vocale inclusi. JARVIS fornisce già il backend reale per chat, voce
e strumenti, ma la HUD non può rinominare i contenuti dell'iframe, premere ENTER
o sincronizzare bocca/stati senza un'API supportata dal provider. Non si simula
un bypass del gesto richiesto dal browser: l'avvio audio di MIRA resta un click
esplicito. Un'integrazione più profonda richiede un'interfaccia/API documentata
o il sorgente MIRA ottenuto con la licenza applicabile.
L'host Qt consente la pagina principale solo dal root autenticato del bridge locale
(o dal file HUD locale) e il frame HTTPS solo per l'origine Mira; nasconde il chrome Qt
duplicato quando la HUD web è attiva.

## Stato dei test

Ultima suite verificata: `python -m pytest -q -m 'not live' --ignore=tests/test_viewer3d.py` —
**830 passed, 6 skipped, 1 deselected**. Il file `tests/test_viewer3d.py` è escluso:
esecuzioni precedenti hanno segnalato tre fallimenti in quell'area e un crash nativo
Qt/WebEngine; la causa resta da diagnosticare. Lo script inline della HUD è stato
controllato con Node.js; la prova manuale nel browser della HUD locale ha verificato
spostamento/dimensionamento e ripristino dei pannelli, annotazioni testuali, lavagna,
controlli camera e salvataggio/ripristino scene. La prova in browser standalone non
certifica la connessione end-to-end fra tool runtime e app desktop.
La pipeline deck è stata provata manualmente con agenti simulati e fonti placeholder:
approvazioni a due gate, rendering QA Chromium su desktop/mobile e creazione di un
PPTX editabile sono riusciti. Non è stato chiamato Gemini né eseguita ricerca live;
la prova non certifica la qualità delle fonti o dei contenuti generati. Nel test
LibreOffice non era disponibile, quindi non è stato creato un PDF.

## Documenti

- `docs/n8n/README.md` — configurazione del bridge n8n e workflow "echo" di prova.
- `NOTICE` — attribuzioni e licenze.
- `INSTALL_WINDOWS.md` — guida di installazione.
- `SECURITY.md` — checklist di sicurezza.
- `LIMITI.md` — limiti noti e parti DA VERIFICARE.

## Licenza

Uso **personale / non commerciale**. Componenti sotto CC BY-NC 4.0 (© FatihMakes), GEV MIT, ASTRALIS Apache-2.0. Vedi `NOTICE` e `LICENSE`.
