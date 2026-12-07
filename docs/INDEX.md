# Indice Master della Documentazione (`docs/`)

> **Punto di partenza**: se apri il repository per la prima volta, leggi prima il [Manuale di Ambientazione](../MANUALE_AMBIENTAZIONE.md) nella root del progetto.

---

## Legenda delle Categorie & Etichette

| Cartella | Etichetta | Scopo | Stato |
|---|---|---|---|
| `01-guide-e-setup/` | `[GUIDE]` | Installazione Windows, configurazione workbench e VS Code | **Attivo** |
| `02-architettura/` | `[ARCH]` | Architettura tecnica, mappa moduli, triage, connettori, GEV/MCP | **Attivo** |
| `03-piani-e-implementazione/` | `[IMPL]` | File implementativo master (`F1→F8`), roadmap, schede `IMPL-XXX`, workflow n8n | **Attivo** |
| `04-analisi-e-audit/` | `[AUDIT]` | Analisi a tappeto multi-ruolo, telemetria ground-truth e remediation | **Attivo** |
| `05-stato-e-report-storici/` | `[STORICO]` | Snapshot precedenti di avanzamento, domande aperte, report test/HUD | **Storico** |
| `06-archivio-varie/` | `[ARCHIVIO]` | Bozze, backup `.gitignore` e workspace legacy spostati dalla root | **Archivio** |
| `07-gev-project-archive/` | `[ARCHIVIO-GEV]` | Dossier storico passo-passo dell'integrazione GEV (`Mark-LIV`) | **Archivio** |

---

## 1. `[GUIDE]` — `01-guide-e-setup/`

| Documento | Descrizione | Stato |
|---|---|---|
| [INSTALL_WINDOWS.md](./01-guide-e-setup/INSTALL_WINDOWS.md) | Guida all'installazione e configurazione su Windows 10/11 | Attivo |
| [JARVIS_IMPLEMENTAZIONE_VSCODE.md](./01-guide-e-setup/JARVIS_IMPLEMENTAZIONE_VSCODE.md) | Guida operativa per lo sviluppo e l'integrazione in VS Code | Attivo |
| [JARVIS_DESKTOP_WORKBENCH.md](./01-guide-e-setup/JARVIS_DESKTOP_WORKBENCH.md) | Panoramica del workbench desktop PyQt6 + pannelli integrati | Attivo |
| [VSCODE_INTEGRATION.md](./01-guide-e-setup/VSCODE_INTEGRATION.md) | Specifiche dell'integrazione con VS Code | Attivo |

---

## 2. `[ARCH]` — `02-architettura/`

| Documento | Descrizione | Stato |
|---|---|---|
| [ARCHITETTURA.md](./02-architettura/ARCHITETTURA.md) | Architettura generale di JARVIS VII (runtime, UI, provider, n8n) | Attivo |
| [PIANO_TECNICO_JARVIS.md](./02-architettura/PIANO_TECNICO_JARVIS.md) | Piano tecnico di riferimento per sottosistemi e contratti | Attivo |
| [REPO_MAP.md](./02-architettura/REPO_MAP.md) | Mappa dettagliata di file, entry-point e responsabilità | Attivo *(da riallineare post-Fase 5)* |
| [MODULE_TRIAGE.md](./02-architettura/MODULE_TRIAGE.md) | Classificazione dei moduli tra runtime attivo e nucleo esagonale isolato | Attivo |
| [CONNETTORI.md](./02-architettura/CONNETTORI.md) | Specifiche di `ConnectorRegistry`, OAuth PKCE, DPAPI e MCP | Attivo |
| [GEV_INTEGRATION.md](./02-architettura/GEV_INTEGRATION.md) | Integrazione del globo 3D God's Eye View (`gods-eye-view-main`) | Attivo |
| [GEV_MCP_INTEGRATION.md](./02-architettura/GEV_MCP_INTEGRATION.md) | Esposizione dei 30 tool MCP GEV in Jarvis | Attivo |
| [MECCANICHE_GEV_JARVIS.md](./02-architettura/MECCANICHE_GEV_JARVIS.md) | Dettaglio meccaniche e interazioni GEV ↔ Jarvis | Attivo |

---

## 3. `[IMPL]` — `03-piani-e-implementazione/`

| Documento | Descrizione | Stato |
|---|---|---|
| [JARVIS_FILE_IMPLEMENTATIVO_MASTER.md](./03-piani-e-implementazione/JARVIS_FILE_IMPLEMENTATIVO_MASTER.md) | Regole ferree e ciclo obbligatorio `F1→F8` per ogni meccanica | Attivo |
| [IMPLEMENTATION.md](./03-piani-e-implementazione/IMPLEMENTATION.md) | Specifica delle milestone `M0–M4` e criteri di convalida | Attivo |
| [LIMITI.md](./03-piani-e-implementazione/LIMITI.md) | Registro delle parti `DA VALIDARE LIVE` e dei limiti noti | Attivo |
| [impl/ROADMAP.md](./03-piani-e-implementazione/impl/ROADMAP.md) | Roadmap delle schede implementative | Attivo |
| [impl/IMPL-000-validazione-live-base.md](./03-piani-e-implementazione/impl/IMPL-000-validazione-live-base.md) | Checklist di validazione live base (voce, audio, UI, GPU) | Da validare live |
| [impl/IMPL-ARCH-001-piattaforma-modulare.md](./03-piani-e-implementazione/impl/IMPL-ARCH-001-piattaforma-modulare.md) | Disegno della piattaforma modulare (`kernel/`, `orchestrator/`, `server/`) | Attivo |
| [impl/PERF-POLYGLOT-000.md](./03-piani-e-implementazione/impl/PERF-POLYGLOT-000.md) | Piano prestazioni & sidecar poliglotti (`.NET` / `Rust`) | Attivo |
| [n8n/README.md](./03-piani-e-implementazione/n8n/README.md) & [n8n/BRIDGE.md](./03-piani-e-implementazione/n8n/BRIDGE.md) | Documentazione bridge outbound verso n8n Cloud + workflow JSON di esempio | Attivo |

Altri piani in `03-piani-e-implementazione/impl/`: `COMPUTER-USE-001.md`, `HARNESS-H1.md`..`H3.md`, `IMPL-VOCE-001`..`005`, `M00`..`M04`.

---

## 4. `[AUDIT]` — `04-analisi-e-audit/`

### Analisi Corrente (`2026-12-06`, `feat/goal-complete-audit-remediation` @ `6a8b05c`) — `analisi-tappeto-2026-12-06/`

Analisi a tappeto multi-prospettiva + `/reverse-engineer-anything` (REA) + `/plan` + `/goal` + Brainstorming `R3` basata su codice/artefatti live del `2026-12-06` e su `my-prompt-library` (`3,259` record CSV, template `.prompt.yml` e skill):

| Documento | Ruolo / Contenuto |
|---|---|
| [00_MASTER_REPORT_2026-12-06.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/00_MASTER_REPORT_2026-12-06.md) | **Sintesi Master**, verdetto readiness (`CONDITIONAL-GO` / `NO-GO`), scorecard `2026-12-06`, Top 18 criticità deduplicate (`CRIT-2026-01..18`), matrice prompt/prospettive, sintesi 20 sottosistemi, REA, `/plan`, `/goal`, `R3` e `DA VALIDARE LIVE` |
| [00_TELEMETRIA_E_REA_2026-12-06.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/00_TELEMETRIA_E_REA_2026-12-06.md) | Telemetria ground-truth (`689` `.py`, `pytest`, `831` Ruff, `compileall`, `diagnostics.py`, cicli `[3163]`, hotspot `[3194]`, bloat `[3235]`) & Ledger `/reverse-engineer-anything` (`EV-M0-01..07`, `UNK-M0-01..07`) |
| [01_DIAGNOSTICO_FORENSE.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/01_DIAGNOSTICO_FORENSE.md) | Prospettiva **Diagnostic file**: censimento dei 20 sottosistemi, nuovi moduli post-`f8626e1` (`MultifunctionalBrain`, `Mark-LVIII`, `Lab IDE`, `audio_io`, `diagnostic_agent`, `cua_driver`) e drift doc/config |
| [02_DEBUGGER_RCA.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/02_DEBUGGER_RCA.md) | Prospettiva **Debugger**: triage `875` exception smells (`181` `silent_except_pass`), riproduzione bleed `test_gemini_chat_ui.py` e 15 Root Cause Analysis (`BUG-01..BUG-15`) |
| [03_OTTIMIZZATORE_PERFORMANCE.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/03_OTTIMIZZATORE_PERFORMANCE.md) | Prospettiva **Optimizer**: audio callback RT, pressione GUI Qt (`psutil`/WebEngine), `11` azioni eager, decomposizione God Files (`main.py`, `ui.py`), dead code e bonifica bloat (`OPT-01..OPT-13`) |
| [04_ANALIZZATORE_SICUREZZA_QUALITA.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/04_ANALIZZATORE_SICUREZZA_QUALITA.md) | Prospettiva **Analyzer**: vulnerabilità (`SEC-01..SEC-10`), test/CI/5-stack UI/dipendenze (`QUAL-01..QUAL-11`), structured logging, OTel e **Bus Factor = 1** |
| [05_PIANIFICATORE_E_IMPLEMENTATORE.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/05_PIANIFICATORE_E_IMPLEMENTATORE.md) | Prospettive **Planner + Implementer + `/plan`**: valutazione `[524]`, As-Is vs Target, monorepo cleanup `[3206]`, roadmap `H1–H4`, playbook **`IMPL-201..IMPL-215`** e sync `copilot_prompt.md` (`F1→F8`) |
| [06_VISIONARIO_CRITICO_GOAL_BRAINSTORM.md](./04-analisi-e-audit/analisi-tappeto-2026-12-06/06_VISIONARIO_CRITICO_GOAL_BRAINSTORM.md) | Prospettive **Visionary + Constructive Critic + `/goal` + Brainstorming `R3`**: blueprint JARVIS VIII, Steelman + Devil's Advocate (`CRITIC-01..11`), Goal-Tree (`G1..G5`), e 10 lenti inedite `R3` |

### Baseline Storica Precedente (`2026-12-02`, `main` @ `1de9761` & Wave A–F @ `f8626e1`) — `analisi-tappeto-2026-12-02/`

Analisi multi-ruolo precedente (`2026-12-02`) conservata come riferimento storico / prior baseline dei 29 prompt specialistici e della remediation Wave A–F:

| Documento | Ruolo / Contenuto |
|---|---|
| [00_MASTER_REPORT_JARVIS_ANALISI_TAPPETO.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/00_MASTER_REPORT_JARVIS_ANALISI_TAPPETO.md) | **Sintesi Master (prior baseline)**, scorecard, Top 15 criticità, piano in 4 orizzonti |
| [00_TELEMETRIA_GROUND_TRUTH.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/00_TELEMETRIA_GROUND_TRUTH.md) | Telemetria AST, LOC, `pytest`, `ruff`, `git log` |
| [01_DIAGNOSTICO_FORENSE.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/01_DIAGNOSTICO_FORENSE.md) | Mappa di 25 sottosistemi, wiring e drift documentale |
| [02_DEBUGGER_RCA.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/02_DEBUGGER_RCA.md) | Root Cause Analysis su 24 bug e `silent_except_pass` |
| [03_OTTIMIZZATORE_PERFORMANCE.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/03_OTTIMIZZATORE_PERFORMANCE.md) | Startup, I/O sincrono, dead code e scomposizione God Files |
| [04_SICUREZZA_GUARDRAIL.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/04_SICUREZZA_GUARDRAIL.md) | Conformità guardrail, OWASP Top 10 e AI Agent Security |
| [05_PIANIFICATORE_ARCHITETTURA.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/05_PIANIFICATORE_ARCHITETTURA.md) | Architettura As-Is vs Target, scorecard e roadmap Phase 6–8 |
| [06_IMPLEMENTATORE_REMEDIATION.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/06_IMPLEMENTATORE_REMEDIATION.md) | Post-audit Phase 3–5 e backlog `IMPL-101..IMPL-112` |
| [07_QUALITA_TEST_UI_DIPENDENZE.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/07_QUALITA_TEST_UI_DIPENDENZE.md) | Copertura test, 5 stack UI, avatar/visemi, dipendenze e CI |
| [08_VISIONARIO_NEXTGEN.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/08_VISIONARIO_NEXTGEN.md) | Blueprint evolutivo JARVIS VIII / Mark-LV+ |
| [09_REMEDIATION_EXECUTION_LEDGER.md](./04-analisi-e-audit/analisi-tappeto-2026-12-02/09_REMEDIATION_EXECUTION_LEDGER.md) | **Registro esecutivo di tracciabilità** (Wave A–F, commit, test, `DA VALIDARE LIVE`) |

---

## 5. `[STORICO]` — `05-stato-e-report-storici/`

| Documento | Descrizione | Stato |
|---|---|---|
| [PROGRESS.md](./05-stato-e-report-storici/PROGRESS.md) | Registro storico avanzamento `M0–M4` | Storico |
| [OPEN_QUESTIONS.md](./05-stato-e-report-storici/OPEN_QUESTIONS.md) | Questioni aperte storiche pre-Fase 5 | Storico |
| [TEST_REPORT.md](./05-stato-e-report-storici/TEST_REPORT.md) | Report di test precedente | Storico |
| [CLAUDE-HUD.md](./05-stato-e-report-storici/CLAUDE-HUD.md) | Note storiche sullo sviluppo HUD | Storico |
| [LOOP_MEMORY.md](./05-stato-e-report-storici/LOOP_MEMORY.md) | Appunti storici su loop e memoria | Storico |

---

## 6. `[ARCHIVIO]` & `[ARCHIVIO-GEV]` — `06-archivio-varie/` e `07-gev-project-archive/`

- **`06-archivio-varie/`**: contiene file non più attivi spostati dalla root per ordine (`ada.txt`, `[NOME RACCONTO].txt`, `JARVIS_Mark-LIV_Mappa_3D_v3 (1).html`, `gitignore.bak-20261103-230306`, `project jarvis ultra.code-workspace`).
- **`07-gev-project-archive/`**: dossier storico completo dell'integrazione GEV ([00-INDICE.md](./07-gev-project-archive/00-INDICE.md)).

---

## Dove salvare un nuovo documento?

- **Nuova guida operativa / setup**: `docs/01-guide-e-setup/`
- **Nuova specifica architetturale o connettore**: `docs/02-architettura/`
- **Nuova scheda implementativa (`IMPL-XXX`) o workflow n8n**: `docs/03-piani-e-implementazione/impl/` (o `n8n/`)
- **Nuovo audit, diagnostica o report post-intervento**: `docs/04-analisi-e-audit/`
- **Documenti superati ma da conservare**: `docs/05-stato-e-report-storici/` o `docs/06-archivio-varie/`
