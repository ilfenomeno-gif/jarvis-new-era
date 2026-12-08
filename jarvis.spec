# PyInstaller spec for Jarvis (onedir). Build with build_exe.ps1.
#
# Layout: bundled read-only data (plugins/, prompts/, assets/, tracked config/) is placed
# right next to Jarvis.exe (contents_directory="."), so the code finds it the same way in
# source and frozen runs and writable state (workspace/, config/subagents.json, audit logs)
# lives beside the executable too. Secrets and local runtime files are never bundled.
import ast
import subprocess
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH)

# Local packages whose modules are imported dynamically (action/plugin loaders).
LOCAL_PACKAGES = [
    p.name for p in ROOT.iterdir()
    if p.is_dir() and (p / "__init__.py").exists()
    and p.name not in {"tests", "scripts", "benchmarks", "docs"} and not p.name.startswith(".")
]

datas = []


def add_tree(folder, dest=None):
    base = ROOT / folder
    if not base.is_dir():
        return
    for f in base.rglob("*"):
        if f.is_file() and "__pycache__" not in f.parts and f.suffix not in {".pyc", ".pyo"}:
            datas.append((str(f), str(Path(dest or folder) / f.relative_to(base).parent)))


add_tree("plugins")
add_tree("prompts")
add_tree("assets")
datas.append((str(ROOT / "core" / "prompt.txt"), "core"))
datas.append((str(ROOT / "core" / "_plugin_sandbox_worker.py"), "core"))

# config/: only git-tracked files, so api_keys.json, subagents.json and run logs stay out.
tracked = subprocess.run(
    ["git", "ls-files", "config"], cwd=ROOT, capture_output=True, text=True, check=False
).stdout.split()
for rel in tracked:
    f = ROOT / rel
    if f.is_file() and f.suffix != ".py":
        datas.append((str(f), str(Path(rel).parent)))

# Plugins are loaded from files at runtime, so PyInstaller cannot see their imports.
stdlib = set(sys.stdlib_module_names)
hidden = set()
for plugin in (ROOT / "plugins").glob("*.py"):
    try:
        tree = ast.parse(plugin.read_text(encoding="utf-8"))
    except (SyntaxError, OSError):
        continue
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names = [node.module]
        for name in names:
            top = name.split(".")[0]
            if top not in stdlib and top not in LOCAL_PACKAGES:
                hidden.add(name)
for pkg in LOCAL_PACKAGES:
    hidden.update(collect_submodules(pkg))
hidden.update(collect_submodules("public_apis_mcp"))  # required by startup_checks

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    datas=datas,
    hiddenimports=sorted(hidden),
    excludes=["tests", "pytest"],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Jarvis",
    console=True,  # keeps logs and --check-plugins / --startup-smoke output visible
    icon=str(ROOT / "config" / "jarvis.ico"),
    contents_directory=".",
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    name="Jarvis",
)
