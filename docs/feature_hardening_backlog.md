# Feature hardening backlog

Items from [feature_hardening_analysis.md](feature_hardening_analysis.md) that are not Critical/High or too large for the sprint.

| Prio | Area | Item | Note |
|---|---|---|---|
| P1 | Plugin | Distinguish transient errors (URLError, timeout) from bugs in the crash counter | Today 3 transient network exceptions auto-deprecate a healthy plugin |
| P1 | Plugin | Explicit user consent on `allowed_hosts` at activation and on every upgrade that changes them (diff) | Same as P2 item in `plugin_factory_backlog.md` |
| P1 | Vision | Reduce false positives: require two independent clues, or skip frames dominated by a browser/video window | Needs a foreground-window check |
| P2 | Vision | Manual test of the physical Ctrl+Alt+Esc hotkey | Synthetic input does not reach the hook in an automated session |
| P2 | Vision | Adaptive scan interval and stop on battery for long watches | 4 h cap today |
| P2 | Voice | Whisper `small` option or pinned `language="it"` for single-language users | base ≈ 19% WER on clean Italian TTS |
| P2 | Voice | On-demand English Piper voice; hint in `offline_voice check` about language/model quality | |
| P2 | Voice | Real-microphone validation with a human voice | The sprint used closed-loop TTS → STT |
| P2 | Voice | Carry conversation context across a Gemini ↔ offline provider switch | |
| P2 | RAG | Tag chunks with `source_plugin`; purge them when the plugin is deprecated | |
| P3 | Plugin | Discourage/limit wildcard hosts (`*.x.com` allows DNS exfiltration) | |
| P3 | Plugin | Cache `manifest.json` by mtime; do not regenerate Markdown on every failure count | O(n) parse per call; measure at 50+ plugins |
| P3 | Voice | Streaming LLM → TTS to cut the 3 s LLM wait | |
