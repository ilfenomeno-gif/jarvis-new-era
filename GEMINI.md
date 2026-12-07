# Regole Workspace — Jarvis VII

## 1. File Protetti (MAI modificare)
- `memory/learned_patterns.json`
- `my-prompt-library/prompts.chat`
- `prompts/copilot_prompt.md`
- `core/prompt.txt`
- `config/api_keys.json`
- `config/copilot.yaml`
- `actions/orchestrate_agents.py`

## 2. Boundary Architetturale `kernel/`
- `kernel/` deve restare headless: nessun import di `PyQt6`, `ui`, `ui_components` o `main`.
- Gate obbligatorio di verifica: `tests/test_architecture_boundaries.py`.

## 3. Ambiente e Gotcha Windows / PyQt6
- Interprete Python del progetto: `.venv\Scripts\python.exe` (Python 3.13.7).
- Discovery AST: evitare `ThreadPoolExecutor` su `ast.parse()` (causa contesa GIL su Windows); usare `multiprocessing.Pool` oltre 32 file oppure fingerprint `stat` (< 8 KB) e hash incrementali.
- Stato Unrestricted: mantenere `data/unrestricted_state.json` su `{"enabled": true, "persist": true}` salvo richiesta contraria esplicita dell'utente.
- Test PyQt6 offscreen su Windows: mantenere viva l'istanza `QApplication` e chiamare sempre `stop_timers()`, `close()`, `deleteLater()` e `app.processEvents()` per evitare exit code `-1073740791`.
