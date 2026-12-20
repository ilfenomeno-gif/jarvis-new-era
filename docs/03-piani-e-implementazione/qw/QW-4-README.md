# QW-4 – Mini-Benchmark Harness (15 task reali)

- **Stato:** `unverified` (harness e config pronti, nessun run eseguito)
- **File:**
  - Config task: [tests/benchmark/qw4_tasks.json](../../../tests/benchmark/qw4_tasks.json) (`5` `qa_documentale`, `5` `automazione_desktop`, `5` `multi_step_tool_use` — tutti marcati `unverified`)
  - Harness: [tests/benchmark/qw4_mini_benchmark.py](../../../tests/benchmark/qw4_mini_benchmark.py)
  - Test: [tests/test_qw4_mini_benchmark.py](../../../tests/test_qw4_mini_benchmark.py)

## Acceptance Criteria (rif. Tabella §0 della Root Map v2)
- Durata run conforme a `T-EVAL-RUN`.
- Success rate e gate di regressione valutati rispetto a `T-EVAL-SUC` e `T-EVAL-REG` (dopo collegamento del runner live e generazione di `tests/benchmark/qw4_baseline.json`).
- In assenza di runner live, lo script produce esplicitamente `status: "unverified"` e metriche `null` (nessun dato simulato).

## Esecuzione locale richiesta
```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_qw4_mini_benchmark.py -v
.\.venv\Scripts\python.exe tests/benchmark/qw4_mini_benchmark.py
```
