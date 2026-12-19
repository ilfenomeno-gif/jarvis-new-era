# jarvis.spec (estratto)
a = Analysis(
    ['main.py'], # Sostituisci con il tuo file di avvio principale
    pathex=[],
    binaries=[],
    datas=[('plugins', 'plugins'), ('prompts', 'prompts'), ('config', 'config'), ('assets', 'assets')],
    # ...
)