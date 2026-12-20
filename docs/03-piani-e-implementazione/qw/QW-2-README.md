# QW-2 – Wrapper `[UNTRUSTED]` per contenuti esterni

- **Stato:** `unverified` (scaffolding pronto, in attesa di verifica locale in `.venv`)
- **Feature flag:** `verify.v1` (`JARVIS_FLAG_VERIFY_V1`, **default `0` / off**)
- **Moduli:**
  - [core/untrusted_wrapper.py](../../../core/untrusted_wrapper.py)
  - Hook flag-gated in [runtime/tool_dispatcher.py](../../../runtime/tool_dispatcher.py) (se `verify.v1` è off, resta invariato il comportamento esistente `outcome.untrusted()`)
  - Test: [tests/test_qw2_untrusted_wrapper.py](../../../tests/test_qw2_untrusted_wrapper.py)

## Nota di sicurezza
Il wrapper `[UNTRUSTED]...[/UNTRUSTED]` è un livello di **difesa in profondità** affiancato ai capability bounds deterministici (`resolve_safe_path`, allowlist di domini/destinatari, HITL sincrono). Non costituisce da solo una garanzia assoluta contro ogni tecnica di prompt injection.

## Acceptance Criteria (rif. WS-4.3 e Tabella §0 della Root Map v2)
- Contenuti esterni (`web`, `document`, `ocr`, `email`, `mcp`, `n8n`, `tool_output`) marcati e loggati quando `verify.v1=1`.
- Suite red-team iterativa con payload nuovi e mutati eseguita localmente; ogni bypass convertito in test di regressione bloccante.

## Verifica locale richiesta
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_qw2_untrusted_wrapper.py -v
```
