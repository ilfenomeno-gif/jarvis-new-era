# Sistema di Logging Diagnostico

Il runtime abilita il logging diagnostico per default (`JARVIS_LOG_DIAGNOSTIC=1`).
Il formato leggibile è `[HH:MM:SS.mmm] [SEVERITY] [component] message`;
`context`, `impact` e `action`, quando presenti, seguono su righe separate.
I livelli sono DEBUG, INFO, NOTICE, WARNING, ERROR e CRITICAL; NOTICE vale 25.
Il JSONL usa timestamp UTC, identificativo di sessione, PID e thread.

| File in `logs` | Contenuto | Rotazione |
|---|---|---|
| `jarvis.log` | applicazione, INFO+ | 10 MiB, 5 backup |
| `jarvis.diagnostics.log` | ERROR e CRITICAL | append; rotazione manuale |
| `jarvis.session.jsonl` | eventi strutturati INFO+ | 50 MiB, 3 backup |
| `jarvis.external.log` | logger esterni, INFO+ | 5 MiB, 2 backup |

La console mostra NOTICE+; `JARVIS_LOG_VERBOSE=1` abilita INFO+ e mostra
anche i logger esterni con prefisso `[EXTERNAL]`. I logger esterni sono
PyQt5, PyQt6, Qt, uvicorn, asyncio, urllib3, httpx e sounddevice. I messaggi Qt sono instradati tramite il message handler
quando il binding è già caricato. Il filtro non intercetta le stampe dirette
di processi nativi, ad esempio Chromium.
In modalità diagnostica Chromium riceve `--log-level=3` prima
dell'inizializzazione di WebEngine, salvo se è già impostato un livello
esplicito. Questo sopprime anche i suoi errori nativi: per diagnosticarli,
avviare con `JARVIS_LOG_VERBOSE=1` oppure specificare un altro livello in
`QTWEBENGINE_CHROMIUM_FLAGS`. Non viene disabilitata la GPU.
L'azione vocale «leggi gli errori di Chromium» legge le ultime 20 righe
di `logs/chromium_stderr.log`, se acquisito esternamente. Per acquisirlo
in PowerShell, ad esempio:

```powershell
$env:JARVIS_LOG_VERBOSE='1'
.\.venv\Scripts\python.exe main.py 2>> logs\chromium_stderr.log
```

Il file contiene tutto lo stderr del processo, non solo Chromium, e non è
filtrato alla scrittura: può contenere dati sensibili. La lettura vocale
oscura i pattern di credenziali noti, ma non garantisce l'anonimizzazione.
Le credenziali e i campi sensibili nei metadati vengono oscurati prima della
scrittura. Non inserire comunque segreti o dati privati nei messaggi.

I WARNING ripetuti sono limitati a uno ogni 30 secondi, gli ERROR a uno
ogni 5 e i NOTICE a uno ogni 60, per messaggio e componente; INFO e CRITICAL
non sono limitati. `flush_summary()` emette un riepilogo quando almeno 10
eventi sono stati soppressi in cinque minuti. Per effettuare il flush
periodicamente, impostare `JARVIS_LOG_REPORT=1`; l'intervallo in secondi
è configurabile con `JARVIS_LOG_REPORT_INTERVAL` (default 300).

Per ottenere un report, chiedere «Jarvis, dammi il report del sistema»,
«Jarvis, che errori ci sono?» o «Jarvis, fai un check-up». Il tool
`diagnostic_report` accetta `period_minutes` (default 15) e salva il testo
in `logs/diagnostic_report_<timestamp>.txt`. Il report consulta i JSONL
conservati e lo stato del SymbiosisHub già attivo, senza avviarlo. I
conteggi soppressi ancora in memoria riguardano la finestra corrente, non
sono una ricostruzione storica esatta per periodi arbitrari.

Per ridurre warning specifici correggere la causa indicata nel report; il
throttling limita automaticamente le ripetizioni, senza disattivare errori
critici. Per escludere un singolo messaggio anche dai file, si può aggiungere
un filtro al suo logger dopo la configurazione:

```python
import logging

logging.getLogger("core.context_awareness").addFilter(
    lambda record: not (
        record.levelno == logging.WARNING
        and record.getMessage() == "Lettura finestra attiva fallita"
    )
)
```

Il filtro elimina anche la prima occorrenza: usarlo solo dopo aver verificato
la causa. Per tornare alla configurazione precedente avviare con
`JARVIS_LOG_LEGACY=1` (oppure `JARVIS_LOG_DIAGNOSTIC=0`); il flag legacy
ha priorità. Esempio PowerShell: `$env:JARVIS_LOG_LEGACY='1'; python main.py`.

## Connessione Live e monitor rete

Per Gemini Live, un task dedicato trasmette un breve frame PCM silenzioso
dopo 60 secondi senza audio; la pipeline locale non riceve questo keep-alive. Se
la connessione si chiude, l'invio viene interrotto e il meccanismo di
riconnessione ripristina la sessione, usando il resumption handle quando
disponibile. Il flag di chiusura viene azzerato all'apertura della nuova
sessione; gli errori raggruppati sono registrati, mentre le cancellazioni non
vengono nascoste. Il keep-alive non garantisce che il server mantenga la
sessione aperta. La FIFO libera un comando ordinario rimasto bloccato dopo
20 secondi; il watchdog viene riarmato dopo l'attesa del comando precedente
e interviene solo mentre il comando è in elaborazione. Le analisi visive
mantengono il proprio timeout più lungo.

Le conferme HUD sono gestite dai segnali Qt indipendentemente dal parlato.
Una risposta valida arrivata durante l'apertura del banner viene conservata
per quella sola richiesta; la conferma scade dopo 60 secondi. I log usano un
identificativo derivato dal token, senza esporre il token di autorizzazione.

Un comando `netsh` che restituisce codice 1 viene sospeso per
cinque minuti, separatamente dagli altri comandi; il warning usa il contatore
`network_cmd_fail`. Per la query delle interfacce Wi-Fi lo stato è
`unavailable` con `reason: no_interface`: si tratta di una classificazione
presuntiva, perché il solo codice 1 non distingue un'interfaccia assente
da altri problemi del servizio WLAN. I `PermissionError` continuano a usare
il blocco separato fino al riavvio.

## Sistema multi-agente (sperimentale)

Impostare `$env:JARVIS_MULTI_AGENT='1'` prima di avviare Jarvis; senza il
flag le nuove azioni non sono registrate. L'`AgentBus` riusa l'EventBus del
kernel, mantiene lo stato degli agenti e serializza i task di uno stesso
agente. `OrchestratorAgent` usa un planner locale (o un planner asincrono
iniettato) e assegna fino a quattro sotto-task ai ruoli registrati; il comando di delega al ricercatore usa
direttamente il bus. Il bus è destinato a un singolo event loop.

Comandi: «fai una ricerca approfondita su …», «delega al ricercatore …» e
«scrivi ed esegui uno script per …» e «coordina gli agenti per …». L'ultimo
può avviare ricerche web e script isolati in base al piano del modello.
I passaggi dichiarati dipendenti ricevono i risultati dei prerequisiti; se un
prerequisito fallisce, i dipendenti vengono saltati e l'errore è visibile.
Analista, debugger e critico usano il modello locale per esaminare il contesto
disponibile, senza eseguire nuovi test: il critico segnala anche le informazioni
mancanti. Il codice del coder resta nella UI e non è automaticamente disponibile
alla revisione. Per questi tre ruoli senza azioni sul dispositivo è consentito
un nuovo tentativo in caso di errore di connessione; il limite generale è due
recuperi. Non si ritenta dopo timeout, perché il lavoro sottostante potrebbe
ancora essere in corso, né si ritentano automaticamente ricerca o coder.
I progressi appaiono nel log della UI.
La ricerca invia l'argomento al motore di ricerca e scarica fino a cinque
fonti pubbliche: non includere informazioni riservate nella richiesta. I
testi sono riepilogati da Ollama locale e il report Markdown è salvato in
`data/research`. Le fonti raccolte sono sempre elencate; citazioni mancanti
o non valide sono segnalate nel report e vanno verificate sulle fonti originali.

Ricerca e coder richiedono Ollama attivo su un indirizzo IP loopback HTTP
(`JARVIS_OLLAMA_URL`, default `http://127.0.0.1:11434`) e un modello locale
(`JARVIS_OLLAMA_MODEL`, default `qwen2.5:7b`). Il coder richiede inoltre
Docker con motore Linux e immagine `python:3.11-slim` già presente: non
scarica immagini automaticamente. Se Docker non è disponibile, un processo
locale interpreta soltanto un sottoinsieme numerico limitato (assegnazioni,
`print`, aritmetica, condizioni, cicli `range` limitati e alcune funzioni
`math` e `random`); non esegue il codice Python generato. Accesso a file o rete, import diversi
e altre funzionalità sono rifiutati esplicitamente. Il container non ha rete o mount host, ma non costituisce
una barriera assoluta contro vulnerabilità del kernel o del runtime Docker.
I guardrail consentono Docker solo ai comandi interni con le opzioni fisse
della sandbox; i comandi Docker generici rimangono bloccati.
Codice e output sono mostrati nella UI locale, non restituiti al modello
conversazionale. Le risorse del container e il tempo sono limitati; gli script
che necessitano di rete, file host o librerie aggiuntive non sono supportati.
In caso di errore 429/503 il coder usa al massimo due recuperi: senza fallback
ritenta due volte, con fallback ritenta una volta il modello primario e usa
il secondo recupero per il fallback configurato. Il coder multi-agente locale non invia automaticamente il
prompt al cloud: un fallback diverso deve essere configurato esplicitamente.
Il coder Gemini già esistente prova invece `gemma-4-26b-a4b-it` dopo i
retry previsti dal limite; entrambi i modelli sono servizi cloud.

### Memoria contestuale, alias e regole

Per i messaggi testuali, JARVIS richiama fino a tre fatti persistenti associati
alle parole significative delle chiavi. Il richiamo è lessicale, non una
comprensione semantica completa; si disattiva con `JARVIS_CONTEXTUAL_MEMORY=0`.
I fatti sono presentati come dati, non istruzioni, e possono essere inviati al
modello configurato, anche cloud. Nella voce Live resta disponibile
`recall_memory` per consultare i fatti su richiesta.

La memoria oscura i pattern di credenziali riconoscibili e i valori associati
a chiavi sensibili. Anche i dati precedenti sono filtrati in lettura; il file
esistente viene riscritto solo al successivo salvataggio. I filtri non
identificano ogni possibile segreto: non inserire credenziali nella memoria.

Una associazione esplicita, per esempio «associa appunti progetto al file
`C:\...`», può essere salvata tramite `remember_target_alias` senza aprire la
risorsa. Servono entrambi i nomi nel messaggio corrente: app già trovata,
gioco Steam/Epic installato, file esistente o URL HTTP(S) senza query né frammento. Al riutilizzo si
riverificano destinazioni e guardrail; gli avvii di app mantengono le
conferme previste. I giochi sono verificati tramite i manifest di installazione;
non si memorizzano protocolli arbitrari.

Il percorso `JARVIS_POLICY_PATH`, se impostato, seleziona il file delle
regole; altrimenti viene usato il file canonico in
`Downloads\Mark-LII-main\Mark-LII-main\regole e vincoli` quando presente,
oppure quello del progetto. La scelta avviene all'avvio, il file viene letto
prima di ogni strumento e la copia non selezionata non viene modificata.
Se la cartella dell'installazione canonica esiste ma manca il suo file delle
regole, l'avvio e gli strumenti sono bloccati invece di ripiegare sull'altra copia.
`propose_rule_update` permette solo di aggiungere una riga riportata
integralmente dall'utente, mostrando testo e percorso nel pannello di
conferma. Anche con auto-approvazione attiva serve la conferma HUD; se il
file cambia nel frattempo, l'aggiunta viene annullata. Dopo l'approvazione
serve riavviare la sessione per aggiornare il prompt.

Se un'app è stata avviata almeno tre volte nel contesto di sviluppo, dopo
cinque minuti in un editor di codice può essere proposta una sola volta al
giorno per processo. Il suggerimento non avvia nulla e rispetta pausa, focus,
stato occupato e cooldown. Impostare `JARVIS_PROACTIVE_HABITS=0` per
disabilitarlo.

### [FASE 1 COMPLETATA] Conferma HUD per azioni write/destructive

`JARVIS_TASK_HUD_APPROVAL` è **ON per default**; quando vale `1`, le azioni
`write` e `destructive` passano da conferma HUD keyed sia nel TaskRunner sia
nei dispatch diretti di ActionRegistry. Il tool `computer_control`, dichiarato
nel dispatcher principale, usa lo stesso gate. `kill_process` e
`restart_process` conservano il loro gate keyed specifico, con audit e
verifica della finestra attiva. `task_runner_confirm` mostra la richiesta ma
non autorizza da sola il passo.

Ogni richiesta lega la chiave all'azione e ai parametri; un'impronta
temporanea, non reversibile e senza titolo finestra nei log, rileva il cambio
di contesto. In assenza di HUD keyed, contesto verificabile o scrittura audit,
l'azione fallisce chiusa. Il dettaglio HUD oltre 300 caratteri e gli argomenti
con campi/valori sensibili vengono rifiutati. La conferma scade dopo 60
secondi. Audit JSONL registra richiesta, decisione ed esecuzione con
`{task_id, step_id, action, decision, timestamp, context_hash}`, senza
argomenti o contenuti delle note. Nei checkpoint TaskRunner restano solo
identità, stato e nomi dei passi, non obiettivi, argomenti o risultati; non è
implementato il recupero del piano dopo un riavvio.

Per sequenze esplicite di `arrange_windows`, `move_window_to_monitor` e
`restore_layout`, `task_runner_start` può usare `batch_confirmation=true`:
un'unica conferma HUD keyed mostra azioni e argomenti consecutivi entro il
limite del banner. Il piano e il contesto vengono ricontrollati; cambiamenti
o errori interrompono l'esecuzione. Gli altri strumenti, inclusi comandi di
sistema e operazioni distruttive, restano soggetti alle rispettive conferme.
Le richieste HUD keyed non vengono approvate automaticamente, anche se
`JARVIS_AUTO_APPROVE` è attivo.

Verifica mockata:

```powershell
.\.venv\Scripts\python.exe -m pytest -q -p no:cacheprovider tests\test_task_runner.py tests\test_confirm_keyed.py tests\test_action_loader.py tests\test_command_fifo.py
```

Esito: **85 passed**. Include negazione/scadenza senza side-effect, cambio
finestra, rifiuto per dettaglio lungo, audit e prova HUD durante TTS simulato.
Nessun servizio esterno è stato avviato. L'HUD reale non è stata validata;
un'azione già avviata non può essere annullata da questo gate.

### [FASE 1.5 COMPLETATA] Watchdog FIFO Coder

Il FIFO aggiorna il timeout quando viene identificato il tool attivo:
`coder_agent` e `multi_agent_coder` 60 s, `devops_agent`/`fix_github_issue`
90 s, `code_helper` 45 s, `gui_workflow` 300 s (replay limitato a 25 passi)
e default 20 s. Il watchdog segue la stessa durata specifica del tool;
l'analisi schermo mantiene il proprio timeout. I log
riportano tool, timeout ed elapsed. Se il limite scade, la coda viene rilasciata
e il `CancelSignal` viene inviato ai coder; non si forza la terminazione dei
thread. Coder, DevOps e code helper controllano cooperativamente la
cancellazione prima di ulteriori tentativi o side effect.

Verifica mockata:

```powershell
python -m pytest -q tests\test_fifo_timeouts.py tests\test_command_fifo.py tests\test_fifo_deadlock.py tests\test_coder_agent.py tests\test_code_helper.py tests\test_action_loader.py tests\test_live_action_wiring.py
```

Esito: **111 passed**. I test DevOps aggiuntivi hanno ottenuto **17 passed**
con client GitHub stub in memoria; nessun servizio, rete o Docker reale è stato
usato. Le durate lunghe sono simulate con timeout accelerati nei test.
F2-F4 sono completate per il perimetro descritto sotto; F5-F6 sono parziali.

Durante un comando o tool attivo la valutazione dei trigger proattivi è sospesa,
anche per il canale UI; riprende quando Jarvis torna inattivo. Gli eventi già
inviati prima del task e gli avvisi del monitor di sistema vengono differiti
fino al ritorno allo stato inattivo, nel rispetto delle impostazioni di presenza.
Per i trigger proattivi restano attivi anche il
cooldown globale e l'eventuale pausa proattiva.
In caso di timeout durante la creazione, controllare e rimuovere manualmente
l'eventuale container `jarvis-sandbox-…` indicato nell'errore.

### [FASE 0C COMPLETATA] Correlazione dei task FIFO

Ogni comando in coda riceve un `task_id` univoco, propagato dal worker al
dispatch locale/Live e agli strumenti. Una callback può aggiornare timeout,
cancellazione o stato inattivo solo se il suo ID corrisponde ancora al task
attivo; quelle tardive vengono rifiutate prima di invocare l'azione. Poiché
Live non espone un ID locale nella FunctionCall, i turni inviati sono associati
in FIFO alla sessione e restano associati attraverso i turni di continuazione
delle FunctionCall; vengono ritirati al completamento finale o alla chiusura
della sessione. La correlazione assume che le risposte Live seguano l'ordine
degli invii; se un turno non termina, le chiamate successive possono essere
rifiutate per errore di correlazione (fail-closed), anziché essere attribuite a
un task diverso.

### [FASE 2 COMPLETATA] Osservazione GUI e click verificato

`GUIObserver` limita osservazione e click alla allowlist in
`config/gui_allowlist.json`, che associa il titolo della finestra ai processi
consentiti: Notepad (`notepad.exe`) e Calculator (`calculatorapp.exe`/`calc.exe`).
La allowlist dei processi è specifica alle operazioni UIA F2 e non amplia
`JARVIS_INPUT_ALLOWLIST` né gli altri strumenti di input. Finestra o processo
non autorizzato, controllo assente o risultato ambiguo bloccano il click.
L'identità HWND/processo viene ricontrollata prima e dopo la cattura; i controlli
devono essere visibili, abilitati e univoci. `dry_run` verifica il target senza
inviare input.

`JARVIS_GUI_AUTOMATION` è **OFF per default**. Va impostato a `1` prima
dell'avvio perché l'azione venga registrata; l'handler ricontrolla il flag a
ogni invocazione. `gui_click` è classificata `write` e usa il gate HUD esistente
quando `JARVIS_TASK_HUD_APPROVAL=1`. L'audit registra richiesta, esito e
verifica; se la scrittura audit iniziale fallisce il click non parte. Un errore
nella verifica successiva viene segnalato come click inviato ma non verificato:
non annulla l'input già eseguito.

La verifica post-click cattura la finestra autorizzata e usa il modello Gemini
configurato; contenuti visibili sullo schermo possono quindi essere inviati al
servizio Gemini. I test sostituiscono Computer Use, input UIA, cattura e
analizzatore con mock; non eseguono click reali né chiamate a servizi esterni.

Verifica:

```powershell
python -m pytest -q -p no:cacheprovider tests\test_gui_observer.py tests\test_gui_click.py tests\test_computer_use.py
```

Esito: **47 passed**. Le regressioni dei chiamanti Computer Use e del loader
hanno inoltre ottenuto **45 passed**.

### [FASE 3 COMPLETATA] Recorder/replayer GUI limitato

`gui_workflow` registra solo click UIA semantici già eseguiti tramite
`gui_click`, mentre una sessione in memoria è attiva. L'avvio richiede
`consent=true` e una finestra/processo già validati; la revisione esplicita
precede il salvataggio atomico in `memory/gui_workflows.json`. I workflow sono
limitati a 25 click, non eseguono testo digitato o coordinate e non usano la
clipboard. Etichette sensibili riconosciute vengono omesse dai workflow e
redatte anche nell'audit GUI.

Il replay riusa `GUIObserver` per verificare lo stesso titolo e processo,
l'univocità del controllo e lo stato post-click. Elementi assenti/ambigui,
cambio finestra, cancellazione cooperativa o Ctrl+Alt+Esc fermano i passi
successivi. `JARVIS_GUI_WORKFLOWS` è **OFF per default** e va attivato prima
dell'avvio; è necessario anche `JARVIS_GUI_AUTOMATION=1`. Il timeout FIFO è
300 s per il limite di 25 passi. La verifica post-click Gemini e il relativo
trasferimento dell'immagine sono quelli descritti in F2.

Il trasferimento tabellare cross-app A1.2 non è incluso in questa tranche: non
viene simulato con clipboard o valori UIA non verificati e resta backlog.

Verifica mockata:

```powershell
python -m pytest -q -p no:cacheprovider tests\test_gui_observer.py tests\test_gui_click.py tests\test_gui_workflows.py tests\test_gui_workflow_action.py tests\test_computer_use.py tests\test_fifo_timeouts.py
```

Esito: **66 passed**. Computer Use, input UIA, cattura, analisi visiva e
replay sono mockati; non sono stati eseguiti click reali o chiamate esterne.

### [FASE 4 COMPLETATA] Watchdog schermo e accessibilità GUI limitati

`gui_screen_watchdog` monitora solo la finestra attiva identificata da titolo e
processo nella allowlist GUI. Cattura in memoria i soli bounds UIA della
finestra, ricontrolla HWND/processo prima e dopo ogni cattura e applica OCR
locale con `pytesseract` e l'eseguibile Tesseract installato. Non salva né
trasmette immagini o testo OCR, non invia input e non usa Gemini. Il watchdog
si arresta al primo indicatore OCR potenzialmente relativo a pagamenti,
cancellazione cooperativa o Ctrl+Alt+Esc; durata e intervallo sono limitati
rispettivamente a 1–300 s e 0.5–10 s. L'audit registra l'esito e il nome
generico della finestra autorizzata, non il testo OCR. Un errore di UIA, cattura
o OCR viene segnalato e non viene trattato come scansione riuscita.

`gui_accessibility_read` restituisce solo nomi di controlli UIA interattivi e
visibili della finestra autorizzata; etichette sensibili riconosciute vengono
redatte. Entrambe le azioni sono **OFF per default**:
`JARVIS_SCREEN_WATCHDOG=1` abilita il watchdog e
`JARVIS_ACCESSIBILITY_ASSISTANT=1` abilita la lettura accessibile. È richiesto
anche `consent=true` a ogni invocazione. Il watchdog ha timeout FIFO di 330 s,
poco oltre il limite massimo di monitoraggio, e supporta la cancellazione
cooperativa.

Verifica mockata:

```powershell
python -m pytest -q -p no:cacheprovider tests\test_screen_watchdog.py tests\test_gui_accessibility_read.py tests\test_gui_screen_watchdog_action.py tests\test_gui_observer.py tests\test_gui_click.py tests\test_gui_workflows.py tests\test_gui_workflow_action.py tests\test_computer_use.py tests\test_fifo_timeouts.py
```

Esito: **92 passed**. Cattura, UIA, OCR, clock e azioni sono mockati; non sono
stati usati servizi esterni né interazioni desktop reali.

### [FASE 5 PARZIALE] Ricerca documentale locale autorizzata

`local_rag_index`, `local_rag_search` e `local_rag_remove` usano SQLite FTS5
locale, senza embedding o richieste di rete. `config/rag_allowlist.json` parte
con `roots` vuoto: l'utente deve aggiungere manualmente alias e percorsi
assoluti delle sole cartelle autorizzate. Sono ammessi file TXT, Markdown,
RST, CSV, TSV e LOG; symlink/junction, file/cartelle nascosti e nomi
riconducibili a credenziali sono esclusi. L'indice è limitato a 300 file,
250 KB per file, 20 MB complessivi e 6 livelli.

Esempio di configurazione (con backslash JSON escaped):

```json
{
  "roots": {
    "manuali": "C:\\Users\\utente\\Documents\\Manuali"
  }
}
```

L'indicizzazione ricostruisce la radice autorizzata e rimuove i documenti non
più presenti; la rimozione esplicita cancella un documento o un'intera radice
dall'indice senza cancellare i file originali. La ricerca produce citazioni con
alias, percorso relativo e intervallo di righe. Gli estratti sono mostrati
soltanto nella HUD locale privata; la risposta dell'azione al modello contiene
solo conteggio/esito, non testo o citazioni. Il testo della query segue invece
il normale percorso della richiesta utente al modello orchestratore.
`JARVIS_LOCAL_RAG=1` abilita le azioni, tutte con `consent=true` a ogni
invocazione; senza radici configurate o display privato disponibile, l'azione
fallisce esplicitamente. Questa tranche copre il RAG; Graph Memory resta
backlog F5.

### [FASE 6 PARZIALE] Briefing opt-in e Focus Mode reversibile

`morning_briefing` è **OFF per default** (`JARVIS_DAILY_BRIEFING=1`). Ogni
invocazione richiede `consent=true` e seleziona esplicitamente una o più fonti:
`weather` e `news` usano il provider web esistente; `tasks` legge solo lo
scheduler locale. Ogni fonte riporta timestamp con fuso orario e stato
`available`, `unavailable` o `not_requested`; dati mancanti/timeout sono
dichiarati, non sostituiti con eventi inventati. Un briefing pianificato salva
le fonti e il consenso insieme al task. I vecchi task briefing privi di questi
campi vengono dichiarati non consegnabili; vanno ricreati selezionando le fonti.
Calendari esterni, riassunti di meeting, email e inviti non sono inclusi.

`focus_mode` è **OFF per default** (`JARVIS_FOCUS_MODE=1`) e richiede
`consent=true` per attivarsi. Pausa gli avvisi proattivi Jarvis e la relativa
voce, quindi al disattivarsi ripristina la scadenza di pausa che era attiva
prima del focus. Non cambia microfono, notifiche del sistema operativo o
promemoria espliciti. Nessuna impostazione di focus viene salvata dopo la
chiusura del processo.

Verifica mockata F4–F6:

```powershell
python -m pytest -q -p no:cacheprovider tests\test_screen_watchdog.py tests\test_gui_accessibility_read.py tests\test_gui_screen_watchdog_action.py tests\test_gui_observer.py tests\test_gui_click.py tests\test_gui_workflows.py tests\test_gui_workflow_action.py tests\test_computer_use.py tests\test_fifo_timeouts.py tests\test_local_rag.py tests\test_local_rag_actions.py tests\test_focus_mode.py tests\test_focus_mode_action.py tests\test_scheduler_briefing.py tests\test_action_loader.py
```

Esito combinato: **151 passed**. Accesso file, UIA/OCR, fonti briefing,
scheduler e output locale sono fixture/mock; non sono state fatte query di
rete, interazioni desktop reali, email o inviti.

### [FASE B2.2 COMPLETATA] Idea Incubator locale

`idea_save`, `idea_list`, `idea_update`, `idea_delete`, `idea_remind` e
`idea_research` sono **OFF per default**; impostare
`JARVIS_IDEA_INCUBATOR=1` prima dell'avvio. Lo storage è un JSON locale in
`data/ideas.json`, scritto con sostituzione atomica. Il testo è limitato a
2000 caratteri e i caratteri di controllo vengono rimossi. Un archivio
corrotto genera `IdeaIncubatorError`: i dati non vengono azzerati
automaticamente.

Tutte le azioni richiedono `consent=true`, inclusa la sola lettura. Comandi
vocali riconosciuti: «salva idea», «ho un'idea», «prendi nota di un'idea»,
«mostra le mie idee», «che idee ho», «ricordami l'idea … tra N giorni»,
«cancella idea …» e «cerca info sull'idea …». Le date accettano `Nd`,
`tomorrow`/`domani` e ISO8601; una data senza orario usa le 09:00 locali.

Il testo dell'idea non viene scritto nei log degli argomenti o dei risultati.
I promemoria mostrano il testo nella HUD locale; in modalità FOCUS sono
esclusivamente UI, mentre in AVAILABLE la voce riceve soltanto un richiamo
generico e il testo resta nella HUD locale. Il cooldown è di 24 ore per idea
ed è registrato dopo la consegna riuscita.

`idea_research` invia testo e categoria al provider web esistente soltanto
dopo `consent=true`; restituisce al massimo cinque titoli/URL e non salva i
risultati nell'idea. Non usa Gemini. I test usano `tmp_path` e provider
mockati: non eseguono richieste di rete né scrivono nello storage reale.

### Code helper

`code_helper` è distinto dal coder multi-agente: usa Gemini. `write` salva il
codice senza eseguirlo; `build` verifica codice Python nella sandbox descritta
sopra, senza eseguirlo sull'host. Il build rifiuta argomenti da riga di comando
non supportati, segnala gli errori di salvataggio e considera riuscita
l'esecuzione solo con codice d'uscita zero. Questo non prova che il programma
soddisfi l'obiettivo richiesto. `run` su un percorso esistente esegue invece
il file sull'host e segnala i codici d'uscita diversi da zero; il codice inline
senza percorso è rifiutato.

### Issue GitHub e pull request

Con `JARVIS_MULTI_AGENT=1`, il comando «Jarvis, fixa la issue 1 del repository
owner/repository» richiede una conferma esplicita prima di iniziare. Serve
`GITHUB_TOKEN` con permessi per leggere le issue, scrivere sul repository e
aprire pull request, oppure un access token del connettore GitHub già collegato.
`JARVIS_GITHUB_CLIENT_SECRET` è il segreto dell'app OAuth, non un access token.
Git usa il token senza inserirlo nell'URL o negli argomenti del comando.

Il flusso clona `main` in una cartella temporanea, individua **un solo file
Python tracciato**, genera una sostituzione con il modello locale e la verifica
in Docker senza rete o mount dell'host. Se trova test Python, esegue `pytest`;
l'immagine configurata con `JARVIS_DEVOPS_TEST_IMAGE` deve essere già presente
e contenere pytest e le dipendenze del progetto (il valore predefinito è
`python:3.11-slim`, che non include pytest). Senza test verifica la sintassi.
Il repository deve contenere al massimo 16 MiB di file tracciati per la
verifica isolata. Se la selezione del file, la sandbox o i test falliscono,
non vengono effettuati commit o push. Il branch `fix/issue-N` viene pubblicato
solo se non esiste già (controllo atomico anche durante il push) e la PR è
diretta a `main`. Git richiede `user.name` e `user.email` globali oppure le
variabili `GIT_AUTHOR_NAME` e `GIT_AUTHOR_EMAIL`. Se l'apertura della PR fallisce
dopo il push, il branch remoto resta disponibile e viene segnalato.
