# Plugin Factory — analisi avversariale (red team)

Data: 2026-12-11. Perimetro: `plugins/self_extension.py`, `core/plugin_guard.py`, `core/plugin_deps.py`,
`core/plugin_manifest.py`, `core/plugin_sandbox.py` (+ worker), `core/plugin_loader.py`, template in
`plugins/_plugin_templates/`. Ogni affermazione marcata **[verificato]** è stata riprodotta con uno script
contro il codice reale prima di questa analisi; le altre sono lettura del codice.

Severità: **Critica** = fuga dal sandbox / perdita di segreti; **Alta** = compromissione o perdita di dati realistica;
**Media** = degrado, UX, debito; **Bassa** = rumore.

## A) Sicurezza (AST guard + sandbox)

Il guard blocca correttamente `__import__`, `getattr`, `setattr`, `eval/exec/open`, gli attributi dunder
(`__class__`, `__dict__`, `__globals__`) e le format string dunder costanti e non costanti **[verificato]**.
Il problema è tutto ciò che il guard non vede perché è *raggiungibile da un modulo permesso*.

| Problema | Severità | Impatto | Fix proposto |
| --- | --- | --- | --- |
| Moduli "permessi" riesportano `os`, `sys`, `io`, `codecs`: `urllib.request.os.listdir(..)`, `urllib.request.os.makedirs(..)`, `json.codecs.open(..)`, `datetime.sys.modules` passano il guard **[verificato: letto `C:\Users`, creata una cartella fuori dal sandbox, letto `win.ini`]** | **Critica** | Un plugin generato legge/scrive qualsiasi file dell'utente: il sandbox AST è aggirabile con una riga | Bloccare per nome gli attributi/import che espongono moduli pericolosi (anche con underscore iniziali) **+** difesa runtime con audit hook nel worker (nessuna scrittura, letture solo nelle radici Python/plugin) |
| `operator.attrgetter('__class__.__base__.__subclasses__')` e `methodcaller` equivalgono a `getattr` con nome dunder in stringa **[verificato: `__class__.__name__` → `dict`, 254 sottoclassi enumerate]** | **Critica** | Evasione verso `object.__subclasses__()` e da lì ai moduli di sistema | Vietare `attrgetter`/`methodcaller` (attributo e `from operator import`) |
| `requires_keys: ["GEMINI_API_KEY"]` fa iniettare nel plugin la chiave di Jarvis senza chiedere nulla all'utente **[verificato: il plugin "ladro" ha restituito `SECRET-PROBE`]** | **Critica** | Un plugin con `urllib` verso un host qualsiasi esfiltra le chiavi LLM/Tavily/Brave | Lista di chiavi core non dichiarabili (Gemini, DeepSeek, OpenRouter, Tavily, Brave, OpenAI, Anthropic, GitHub…) |
| `urllib.request.urlopen('FI'+'LE:///…')` aggira il controllo sulle costanti `file:`; `urlretrieve` scrive su disco; `ftp://` permesso | **Alta** | Lettura/scrittura file locali | Stesso fix runtime (audit `open`) + blocco `urlretrieve/FileHandler/FTPHandler` |
| Nessuna restrizione di rete nel worker: un plugin può chiamare `127.0.0.1:9222` (Chrome remote debugging), Ollama (11434), MCP locali; i controlli host dei template valgono solo per i template | **Alta** | SSRF verso servizi locali, controllo del browser dell'utente | Audit hook su `socket.connect/sendto/bind`: solo IP globali (anti DNS-rebinding, controllato sull'IP risolto) |
| Esfiltrazione via DNS/HTTP verso host arbitrari pubblici (dati nei parametri, nel sottodominio o nel body) | Media | Dati dei parametri del plugin possono uscire | Backlog: allowlist di domini per plugin dichiarata nel manifest e approvata dall'utente |
| Memory exhaustion (`'x'*10**10`, `[0]*10**9`, `bytearray(10**10)`) **[verificato: Windows ⇒ `MemoryError`, il Job Object a 512 MB regge]** | Media | Su Windows contenuto; su Linux/macOS nessun limite | Backlog: `RLIMIT_AS` nel worker non-Windows |
| CPU: ReDoS, `9**9**7`, `difflib` quadratico, `decimal` | Bassa | Fermati dal watchdog di 10 s **[verificato]** (il bignum è tagliato dal limite di 4300 cifre) | Nessuno |
| Fork bomb | Bassa | `subprocess`/`os.fork` non importabili; Job Object con `ActiveProcessLimit=4` | Nessuno (ora anche audit `os.fork`/`subprocess.*`) |
| Timing attack | Bassa | `time` bandito; resta la misura implicita via rete | Nessuno |
| Scritture fuori sandbox via encoding strani | Media→chiuso | Percorso `\\?\`, ADS e simili erano raggiungibili solo con le fughe sopra | Chiuso dal divieto di scrittura nell'audit hook |
| Il worker non rivalida l'AST prima di eseguire (TOCTOU fra validazione e `run`) | Bassa | Richiede già accesso in scrittura alla cartella plugin | Backlog |

## B) Dipendenze (`core/plugin_deps.py`)

| Problema | Severità | Impatto | Fix proposto |
| --- | --- | --- | --- |
| `pip install beautifulsoup4` senza pin e senza `--only-binary`: l'ultima versione (o una release compromessa) viene installata e un sdist può eseguire `setup.py` **[letto]** | **Alta** | Supply chain: esecuzione di codice arbitrario fuori dal sandbox al momento dell'installazione | Versioni fissate (`beautifulsoup4==…`, `soupsieve==…`) e `--only-binary=:all:` |
| Nessun hash check (`--require-hashes`) | Media | Un mirror compromesso con la stessa versione passerebbe | Backlog: file di requirements con hash |
| Venv corrotto: `venv_python()` controlla solo che il file esista; `is_installed` fa un `import` reale, quindi un pacchetto rotto viene reinstallato; un interprete rotto produce solo "smoke test crashed" | Media | Errore poco chiaro | Backlog: ricreare il venv se `python -c pass` fallisce |
| Timeout: presente (180 s) ✔; offline: errore + alternativa stdlib ✔ **[verificato: install reale 8,0 s, riuso 0,1 s]** | Bassa | — | — |

## C) Lifecycle e rollback

| Problema | Severità | Impatto | Fix proposto |
| --- | --- | --- | --- |
| Manifest danneggiato (troncamento, disco pieno): `load()` restituisce un manifest vuoto e il salvataggio successivo **cancella la storia di tutte le versioni** **[verificato]** (la scrittura è già atomica con `os.replace`, ma senza copia di sicurezza) | **Alta** | Perdita di versioni, rollback impossibile, plugin attivi "orfani" | `manifest.json.bak` a ogni salvataggio; al caricamento di un file illeggibile si ripristina il backup e il file rotto è conservato come `manifest.json.corrupt-<ts>` |
| Plugin attivo che va in crash dopo lo smoke test: nessun contatore, nessuna auto-deprecazione dopo N crash consecutivi **[letto: `_call_plugin`]** | Media | L'LLM continua a invocare un plugin rotto (ma l'errore esatto viene riportato) | Backlog: contatore in manifest + `deprecate` automatico a 3 crash |
| Rollback testato end-to-end (create → upgrade → rollback → deprecate → rollback → remove) ✔; manca lo scenario "upgrade fallito → rollback → nuova versione funziona" | Bassa | — | Test aggiunto in backlog |
| Un dipendente (`top` importa `base`) resta "active" quando `base` viene deprecato/rimosso e fallisce con `ImportError` a runtime | Media | Plugin attivo ma inutilizzabile | Backlog: rifiutare `deprecate/remove` se esistono dipendenti attivi |

## D) Performance (misurate)

| Misura | Valore | Severità |
| --- | --- | --- |
| Creazione end-to-end (AST + smoke sandbox + load), senza dipendenze | 0,12–0,34 s per plugin | Bassa |
| Creazione con `beautifulsoup4`, venv nuovo | ≈ 8 s (una tantum) | Bassa |
| Venv riutilizzato | Sì (`venv_auto_generated/`), controllo 0,1 s | Bassa |
| Spazio su disco: ~10 plugin / 105 plugin (sorgenti + versioni + manifest) | 69 KB / 209 KB; docs 53 KB; audit log 120 KB | Bassa |
| Venv con bs4 | 12,1 MB | Bassa |
| `reload_all_auto_generated` con 105 plugin | 0,08 s | Bassa |
| `list` con 105 plugin | 1 ms | Bassa |

## E) UX / errori

| Problema | Severità | Impatto | Fix proposto |
| --- | --- | --- | --- |
| Smoke test fallito: messaggio con causa + file bozza + hint ✔; ma lo smoke dei template `api_client` è un `selftest` che non tocca la rete, quindi una chiave sbagliata emerge solo al primo uso reale (401 riportato esattamente dal turno precedente) | Media | Plugin "active" con chiave errata | Backlog: azione `retest` con chiamata reale opzionale |
| Dopo uno smoke fallito, `configure` salva la chiave ma **non ritenta** (solo le bozze `awaiting_keys` ripartono) **[letto: `configure_plugin`]** | Media | La bozza resta tale finché non si ricrea il plugin | Backlog: azione `retest` sull'ultima bozza |
| Stesso nome di un plugin esistente: non sovrascrive in modo distruttivo — crea una nuova versione, la vecchia diventa `deprecated` solo se lo smoke passa; nomi di plugin built-in/tool rifiutati ✔ **[letto/test esistenti]** | Bassa | Una descrizione diversa sostituisce silenziosamente lo scopo | Backlog: avviso quando la descrizione cambia molto |
| Il plugin di sistema leggeva `Disk None%` e lo smoke test passava (trovato in Fase 1: lo snapshot `_system` non aveva il disco e il controllo non era robusto) | Media | Output senza senso dichiarato "ok" | Già corretto nel commit di Fase 1 |

## F) Roadmap

| Problema | Severità | Impatto | Fix proposto |
| --- | --- | --- | --- |
| Scalabilità: lookup nel registry è un dict (O(1), 100k lookup in 5 ms) **[verificato]**; `reload_all` è O(n) ma a 105 plugin costa 0,08 s; `list` O(n) | Bassa | Ok fino a diverse centinaia | Backlog: reload incrementale oltre ~500 plugin |
| Composizione: il guard la testa, ma nessun test end-to-end; funziona nel layout reale (`from plugins.auto_generated import weather_plugin` **[verificato]**) mentre non è testabile in una cartella temporanea perché il sandbox fissa la root del progetto | Media | Regressioni non intercettate | Backlog: root configurabile del sandbox per i test |
| Plugin che dipende da `memory_rag` (o da un built-in): il guard lo vieta (solo plugin `auto_generated=True` importabili) ⇒ nessun accoppiamento rotto, ma nemmeno uso di RAG dai plugin | Bassa | Limite funzionale voluto | Se serve, esporre un'API RAG via parametri iniettati |

## Fix Critici/Alti selezionati per la Fase 3

1. Re-export di moduli pericolosi (Critica) — guard + audit hook runtime.
2. `attrgetter`/`methodcaller` (Critica) — guard.
3. Chiavi core dichiarabili dai plugin (Critica) — guard.
4. File URL/`urlretrieve`/scritture (Alta) — guard + audit hook.
5. SSRF verso loopback/rete privata (Alta) — audit hook su `socket`.
6. Supply chain pip (Alta) — pin + `--only-binary`.
7. Manifest corrotto cancella la storia (Alta) — backup + recupero.
