# Agente diagnostico locale

L'agente avvia un eseguibile, osserva il processo e i figli, segue il log JSONL
della sessione e genera un recap Markdown e JSON **solo in locale**.

## Avvio

```powershell
.\.venv\Scripts\python.exe -m core.diagnostic_agent `
  "C:\Apps\JARVIS\JARVIS.exe" `
  --watch-log "C:\Apps\JARVIS\logs\jarvis.session.jsonl" `
  --endpoint generativelanguage.googleapis.com:443
```

In alternativa, dopo aver installato il progetto, usare il comando
`jarvis-diagnostic-agent`. La cartella predefinita è
`%USERPROFILE%\Desktop\jarvis recap`; `--output-dir` consente di cambiarla.
I report hanno nomi univoci `jarvis-recap-<data>-<sessione>.md/.json`.

## Launcher Windows

Per avviare JARVIS e il monitor con doppio clic, usare
`avvia_jarvis_con_recap.bat` dalla root del repository. Per impostazione
predefinita cerca l'eseguibile in `dist\JARVIS.exe` e usa il virtualenv
`.venv`; se l'EXE si trova altrove, modificare il percorso predefinito nel
launcher o impostare `JARVIS_EXE`. Se `dist\JARVIS.exe` non esiste, il launcher
usa `Desktop\J.A.R.V.I.S.lnk` e, in sua assenza, chiede il percorso. Il
collegamento non deve puntare al launcher stesso (l'agente rifiuta target
`.bat`/`.cmd` per evitare cicli). Se inserisci un collegamento
`.lnk`, l'agente ne risolve destinazione, argomenti e directory di lavoro, così
può avviare anche installazioni Python lanciate da un collegamento.

Il launcher scrive i recap in `%USERPROFILE%\Desktop\jarvis recap`, segue
`logs\jarvis.session.jsonl` nella directory di lavoro dell'app e usa l'endpoint
Gemini per le probe. È possibile personalizzare questi valori con `RECAP_DIR`,
`JARVIS_LOG` e `JARVIS_ENDPOINT`. Impostare `JARVIS_NO_PAUSE=1` evita la pausa
finale per gli avvii automatizzati.

Opzioni comuni:

- `--cwd PATH`: directory di lavoro dell'EXE (predefinita: directory dell'EXE).
- `--watch-log PATH`: JSONL da seguire; se omesso prova `logs\jarvis.session.jsonl`
  nella directory di lavoro.
- `--endpoint HOST[:PORT]`: endpoint reali da provare (ripetibile); senza opzioni
  usa `generativelanguage.googleapis.com:443`.
- `--no-network`: disabilita probe DNS/TCP/TLS/ping e lettura del segnale Wi-Fi.
- `--sample-interval SEC`, `--network-interval SEC`: frequenza campioni/probe.
- `--max-duration SEC`: limite facoltativo, dopo il quale l'agente termina l'EXE.
- `--args ARG...`: argomenti da inoltrare all'EXE, collocati in fondo al comando.

L'agente non usa la shell per avviare il programma. Legge stdout in streaming ma
non salva l'output grezzo; registra solo righe classificate come eventi.

## Rilevamento automatico

Le probe di rete contattano l'host configurato con DNS, TCP, handshake TLS e un
ping; non inviano richieste HTTP né credenziali. Il default è l'endpoint Gemini,
modificabile con `--endpoint` o disabilitabile con `--no-network`.

Per campione registra CPU sistema e per core; CPU, thread CPU, working set,
memoria privata, handle, oggetti GDI/USER e processi figli; context switch,
page fault su Windows, I/O processo/sistema, spazio disco e memoria disponibile.
Controlla finestre non responsive Windows, exit code, DNS, connessione TCP,
handshake TLS e ping verso gli endpoint configurati. Rileva euristicamente CPU/RAM
persistenti alte e crescita RSS; tali segnali non costituiscono una diagnosi certa
di memory leak.

GPU/VRAM, versione driver, temperatura e cause di throttling sono disponibili
solo con `nvidia-smi` compatibile. Le altre GPU, ETW, latenza/coda disco dettagliata,
antivirus, packet capture e metriche audio/ASR/TTS non vengono dedotte se
l'applicazione non le emette.

## Eventi applicativi

Usare l'helper `core.diagnostic_events.emit_event` per aggiungere eventi semantici
al log strutturato già prodotto dall'applicazione:

```python
from core.diagnostic_events import emit_event

emit_event(
    "llm_timeout",
    "error",
    "La richiesta al modello è scaduta.",
    source="llm.provider",
    metrics={"timeout_ms": 15000, "retry": 1},
    correlation_id="cmd-123",
    tags=("llm", "timeout"),
)
```

Campi supportati: `kind`, `severity` (`debug`, `info`, `warning`, `error`,
`critical`), `source`, `message`, `metrics`, `correlation_id`, `session_id`,
`tags` e `redacted`. L'helper redige credenziali, email, prompt/transcript
espliciti e percorsi home prima di passare i dati al logger. Non inserire mai
audio, prompt, argomenti tool o variabili d'ambiente nei messaggi/metriche.

Sono già strumentati i timeout/errori e retry del trasporto MCP, gli errori tool
del client GEV e gli esiti dell'installazione di dipendenze approvate. Le righe di
log non strutturate vengono incluse solo quando corrispondono a pattern di bug,
MCP, retry, timeout, fallback, pacchetti o prestazioni.

## Report e privacy

Il JSON include eventi deduplicati per fingerprint, conteggi, timeline, campioni,
top problemi, correlazioni euristiche, snapshot ambiente, health score e limiti
di copertura. Il Markdown contiene un riepilogo leggibile e le stesse sezioni.
Le correlazioni indicano cause **probabili**, non causalità dimostrata.

Il report non salva valori arbitrari delle variabili d'ambiente, stdout grezzo,
transcript audio o prompt espliciti. Include solo impostazioni ambientali
selezionate come locale e timezone. Messaggi/eventi e percorsi vengono redatti localmente.
Il report può comunque contenere nomi processo, metriche macchina e informazioni
tecniche; conservarlo e condividerlo solo se appropriato.
