# QW-3 – Classificazione rischio T0–T3 & policy simbolica

- **Stato:** `unverified` (scaffolding pronto, in attesa di verifica locale in `.venv`)
- **Feature flag:** `verify.v1` (`JARVIS_FLAG_VERIFY_V1`, **default `0` / off**)
- **Moduli:**
  - Estensione in fondo a [core/guardrails.py](../../../core/guardrails.py) (`RiskTier`, `ACTION_RISK_TIERS`, `classify_action_risk`, `SessionApprovalTracker`, `is_allowed_domain`, `is_allowed_recipient`, `is_risk_policy_enabled`)
  - Usa la funzione esistente `resolve_safe_path()` senza modificarne il comportamento
  - Test: [tests/test_qw3_guardrails_tiers.py](../../../tests/test_qw3_guardrails_tiers.py)

## Regole implementate
- Azioni incerte o non classificate → default `T2`.
- `SessionApprovalTracker`: auto-approva solo `T1` ripetute nella sessione con stessa `(action_name, target_key)` e precedente esito `"ok"`. Mai auto-approvazione per `T2` o `T3`.
- Allowlist domini/destinatari: *deny-by-default* se l'allowlist è vuota.

## Acceptance Criteria (rif. WS-4.1, WS-4.2 e Tabella §0 della Root Map v2)
- Tutte le azioni registrate classificate T0–T3 con test di policy dedicati.
- Timeout approvazione HITL sincrono conforme a `T-HITL-TO` (`Tabella §0`).

## Verifica locale richiesta
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_qw3_guardrails_tiers.py -v
```
