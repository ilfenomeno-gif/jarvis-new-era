# Feature hardening — adversarial analysis (Vision, Offline Voice, Plugin Factory P1)

Evidence comes from the real runs in [feature_validation_report.md](feature_validation_report.md) plus code reading.
Severity: Critica / Alta / Media / Bassa. `FIX` = implemented in the hardening commit; `BACKLOG` = in
[feature_hardening_backlog.md](feature_hardening_backlog.md).

## A) Proactive Vision

| Problema | Severità | Impatto | Fix Proposto |
|---|---|---|---|
| `_ocr_text` leggeva `top`/`left` ma `ocr_screen` restituisce `x`/`y`: tutte le parole finivano in una riga ordinate alfabeticamente. I test unitari passavano solo perché i dati finti usavano `top`/`left` | **Critica** | Rilevamento reale inaffidabile: estratti illeggibili, pattern a più parole ("fatal error") mai riconosciuti, 0 avvisi su 10 errori reali | FIX: schema reale, righe per centro verticale, test con lo schema vero |
| Chiave di dedupe sensibile al rumore OCR (simboli, cifre, coda mangiata): lo stesso errore sembra "nuovo" a ogni scan e il cooldown non regge | **Alta** | Spam di avvisi identici, cap orario consumato da un solo errore | FIX: chiave su sole lettere, primi 24 caratteri |
| Nessun limite di risoluzione: 4K = 24.9 MB per frame, 2.4 s di OCR a scan | **Alta** | CPU/RAM alte su monitoraggio lungo, scan più lento dell'intervallo | FIX: downscale a 2560 px di larghezza (1.65 s misurati) |
| `MAX_OCR_WORDS=300` tronca lo schermo: errori in basso mai visti | **Alta** | Falsi negativi su schermi pieni (263-300 parole già al limite) | FIX: budget 1500 parole per la visione (parametro `max_words`) |
| Nessun timeout su Tesseract | **Alta** | Un frame patologico blocca il thread di scansione e ritarda l'arresto di emergenza | FIX: `timeout=20` (l'eccezione è già assorbita dal loop) |
| Il proprio avviso («Sullo schermo vedo …») resta a schermo (HUD/chat) e viene riletto come nuovo errore | **Alta** | Loop di auto-innesco | FIX: le righe con il prefisso dell'avviso sono ignorate |
| Falsi positivi: pagine, articoli, sottotitoli YouTube con "404 Not Found", "ValueError: x", terminali con log passati | Media | Avvisi inutili; mitigati da cooldown + cap 6/ora | BACKLOG: richiedere ≥2 indizi o escludere finestre browser/video |
| OCR ingannabile con testo stilizzato/offuscato (falsi negativi) o immagini che *contengono* testo d'errore (falsi positivi) | Media | Rilevamento aggirabile; nessun danno (solo un avviso vocale) | Accettato: la funzione è informativa, non decisionale |
| Filtro sensibile globale: una sola parola "login/payment" sopprime tutto lo schermo | Media | Falsi negativi (sicuro per scelta) | Accettato; documentato |
| Privacy: frame solo in RAM, nessun file (verificato: `capture_screen` non scrive); digest SHA-1 e estratto redatto sono gli unici residui | Bassa | OK. Il frame resta in memoria fino al GC dello scan | Nessuno |
| Tesseract non nel PATH: `ScreenVision` costruito a mano non configura il percorso; con `start_vision` sì | Bassa | Fallimento pulito con messaggio (verificato) | Nessuno |
| Arresto di emergenza controllato solo tra scan: reazione ≤ un passaggio OCR (misurato 0.15 s con latch). Hotkey fisico non verificabile in sessione automatica | Media | Ritardo ≤ ~2 s sul peggiore dei casi | BACKLOG: prova manuale del tasto fisico |

## B) Voce Offline

| Problema | Severità | Impatto | Fix Proposto |
|---|---|---|---|
| Il warm-up su silenzio imposta `detected_language="en"` (il primo rilevamento è sempre accettato) | **Alta** | La voce parte "inglese" prima che l'utente parli; il primo cambio richiede prova forte | FIX: il warm-up non tocca la lingua rilevata |
| Whisper `base` su italiano: ~19% WER su audio pulito sintetico (4 errori su 21 parole); microfono reale peggiorerà | Media | Comandi vocali fraintesi | BACKLOG: modello `small` (~460 MB) o `language="it"` fissato per utenti monolingua |
| Rilevamento lingua inaffidabile: frase inglese riconosciuta come `pl` | Media | Con conf ≥ 0.65 e ≥ 12 caratteri la voce Piper potrebbe cambiare lingua per errore | Mitigato dalla soglia esistente; BACKLOG (pin lingua) |
| Unica voce Piper installata è italiana: risposta in inglese pronunciata con voce italiana | Media | Qualità percepita | BACKLOG: scaricare una voce inglese on demand |
| Latenza E2E: 3.45 s a caldo (0.51 STT + 2.92 LLM + 0.03 TTS). A freddo molto di più (Whisper 1° passaggio ~8 s, Piper load ~2.4 s) | Media | Accettabile (<5 s) solo con warm-up fatto | Warm-up già presente; nessun fix |
| Spazio: Whisper 147.9 MB + voce 63.2 MB ≈ 211 MB | Bassa | Nei limiti attesi | Nessuno |
| `check` non segnala qualità/lingua del modello; testo `fix` in inglese mentre `message` è italiano | Bassa | UX | BACKLOG |
| Test con microfono reale non possibile: validazione a ciclo chiuso (audio Piper) | Media | Accuratezza reale ignota | BACKLOG: prova manuale con voce umana |

## C) Plugin Factory P1

| Problema | Severità | Impatto | Fix Proposto |
|---|---|---|---|
| Forzando la deprecazione/rimozione di un genitore, i figli restano `active` nell'elenco ma rotti (ImportError a ogni chiamata, deprecati solo dopo 3 crash) | **Alta** | Stato incoerente; l'utente crede che il plugin funzioni | FIX: `force` deprecizza a cascata i dipendenti (transitivi), risposta con `cascaded` |
| Definizione di "crash": eccezione Python o timeout watchdog. Un errore di rete temporaneo sollevato dentro il plugin conta come crash; un "Error: HTTP 401" restituito dal plugin no | Media | 3 errori di rete consecutivi possono deprecare un plugin sano | BACKLOG: distinguere errori transitori (URLError/timeout) dai bug |
| `allowed_hosts` è dichiarato dal codice scritto dall'LLM: nessun consenso utente prima dell'attivazione | Media | Un plugin può dichiararsi qualunque host pubblico | BACKLOG (già P2: consenso esplicito) |
| Wildcard `*.x.com` consente sottodomini arbitrari (esfiltrazione DNS) | Media | Canale di esfiltrazione verso domini già "fidati" | BACKLOG: sconsigliare/limitare wildcard |
| Allowlist visibile all'utente (`list`, `inspect`) prima/dopo l'attivazione | Bassa | OK (verificato) | Nessuno |
| `upgrade_plugin`: la nuova dichiarazione `allowed_hosts` sostituisce la precedente senza diff né consenso | Media | Escalation silenziosa di rete | BACKLOG (con il consenso P2) |
| `retest` rilegge il draft salvato: corregge solo modifiche manuali al file; per cambiare codice serve `create_plugin` | Bassa | UX | Documentato |
| Runtime guard verificato dal vivo: host elencato ok; altro host, IP letterale, loopback (Ollama) e sottodominio bloccati; `socket` bloccato già dall'AST | Bassa | OK | Nessuno |

## D) Integrazione con il resto di Jarvis

| Problema | Severità | Impatto | Fix Proposto |
|---|---|---|---|
| Vision + Swarm: `_deliver_proactive_event` rinvia (`deferred`) se `_proactive_busy` (tool attivo, comando, parlato). Il task di background ha priorità; l'avviso aspetta | Bassa | Comportamento corretto; l'avviso può arrivare in ritardo | Nessuno |
| Voce Offline + Gemini Live: il passaggio provider non trasferisce lo storico della conversazione (nessun hook di sincronizzazione contesto) | Media | Perdita di contesto al cambio | BACKLOG |
| Plugin Factory + RAG: gli output salvati in `workspace/Projects` restano indicizzati anche dopo la deprecazione del plugin che li ha prodotti (nessuna provenienza nei chunk) | Media | Memoria con informazioni di un plugin non più valido | BACKLOG: metadato `source_plugin` e purge alla deprecazione |

## E) Roadmap a lungo termine

| Problema | Severità | Impatto | Fix Proposto |
|---|---|---|---|
| Vision 8 ore: il limite è 240 min (4 h) per costruzione; OCR ogni 10 s a 1.65 s = ~16% di un core in scansione continua (batteria) | Media | Su laptop a batteria pesa | BACKLOG: intervallo adattivo / stop su batteria |
| Voce offline fluida: 3.45 s a caldo, ritardo percettibile ma sotto 5 s; LLM 7B è il collo di bottiglia | Media | Conversazione poco naturale | BACKLOG: streaming LLM→TTS |
| Registry 50+ plugin: `_ctx()` rilegge e parsa `manifest.json` a ogni chiamata e `commit()` rigenera il Markdown (O(n) per chiamata, non misurato a 50 plugin) | Media | Latenza e I/O crescenti | BACKLOG: cache del manifest con invalidazione su mtime |

## Fix Critici/Alti individuati

1. Critica — `_ocr_text` e schema OCR reale.
2. Alta — chiave di dedupe stabile; downscale 4K; budget parole OCR; timeout OCR; auto-innesco dell'avviso.
3. Alta — warm-up Whisper che imposta la lingua.
4. Alta — figli attivi-ma-rotti dopo `force`.
