"""Launch installed games (Steam / Epic / explicit .exe inside a game library)."""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from core.guardrails import trusted_internal_subprocess

_log = logging.getLogger("actions.game_launcher")

_BLOCKED_EXE = re.compile(
    r"(unins|setup|install|crash|redist|prereq|dxsetup|launcherhelper)|^(cmd|powershell|pwsh|wscript|cscript|mshta)\.exe$",
    re.I,
)

def _steam_root() -> Path | None:
    candidates = [os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")]
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            candidates.insert(0, winreg.QueryValueEx(key, "SteamPath")[0])
    except (OSError, ImportError):
        pass
    for base in candidates:
        if not base:
            continue
        path = Path(base)
        root = path if (path / "steamapps").is_dir() else path / "Steam"
        if (root / "steamapps").is_dir():
            return root
    return None


def _steam_libraries() -> list[Path]:
    root = _steam_root()
    if root is None:
        return []
    libs = [root / "steamapps"]
    vdf = root / "steamapps" / "libraryfolders.vdf"
    if vdf.is_file():
        for match in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="ignore")):
            lib = Path(match.group(1).replace("\\\\", "\\")) / "steamapps"
            if lib.is_dir() and lib not in libs:
                libs.append(lib)
    return libs


def _epic_games() -> list[dict[str, Any]]:
    manifests = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "Epic/EpicGamesLauncher/Data/Manifests"
    games: list[dict[str, Any]] = []
    for item in manifests.glob("*.item") if manifests.is_dir() else []:
        try:
            data = json.loads(item.read_text(encoding="utf-8"))
            exe = Path(data["InstallLocation"]) / data["LaunchExecutable"]
            games.append({"name": data["DisplayName"], "exe": exe, "store": "epic", "root": Path(data["InstallLocation"])})
        except (OSError, ValueError, KeyError):
            continue
    return games


def _pick_exe(folder: Path, game_name: str) -> Path | None:
    """Best-effort main executable of a game folder (binaries/ first, name match preferred)."""
    exes = [p for p in folder.glob("*.exe")]
    for sub in ("binaries", "bin", "Binaries/Win64", "bin/x64", "x64"):
        exes += list((folder / sub).glob("*.exe")) if (folder / sub).is_dir() else []
    exes = [p for p in exes if not _BLOCKED_EXE.search(p.name)]
    if not exes:
        return None
    tokens = re.sub(r"[^a-z0-9]", "", game_name.casefold())
    exes.sort(key=lambda p: (
        re.sub(r"[^a-z0-9]", "", p.stem.casefold()) not in tokens and tokens[:4] not in p.stem.casefold(),
        -p.stat().st_size,
    ))
    return exes[0]


def _pick_exe_deep(root: Path, game_name: str) -> Path | None:
    """Fallback search (depth <= 4) when the usual folders hold no executable."""
    base = len(root.parts)
    found = [p for p in root.rglob("*.exe") if len(p.parts) - base <= 5 and not _BLOCKED_EXE.search(p.name)]
    return max(found, key=lambda p: p.stat().st_size, default=None)


def list_games() -> list[dict[str, Any]]:
    games: list[dict[str, Any]] = []
    for lib in _steam_libraries():
        for acf in lib.glob("appmanifest_*.acf"):
            text = acf.read_text(encoding="utf-8", errors="ignore")
            appid = re.search(r'"appid"\s+"(\d+)"', text)
            name = re.search(r'"name"\s+"([^"]+)"', text)
            folder = re.search(r'"installdir"\s+"([^"]+)"', text)
            if not (appid and name and folder):
                continue
            root = lib / "common" / folder.group(1)
            if root.is_dir():
                games.append({"name": name.group(1), "appid": appid.group(1), "store": "steam",
                              "root": root, "exe": _pick_exe(root, name.group(1))})
    games.extend(_epic_games())
    return games


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.casefold())


def _find(name: str) -> dict[str, Any] | None:
    wanted = _norm(name)
    if not wanted:
        return None
    games = list_games()
    for game in games:
        if _norm(game["name"]) == wanted:
            return game
    for game in games:
        if wanted in _norm(game["name"]) or (game["exe"] and _norm(game["exe"].stem) == wanted):
            return game
    return None


def _inside_library(path: Path) -> bool:
    roots = [game["root"].resolve() for game in list_games()]
    resolved = path.resolve()
    return any(resolved.is_relative_to(root) for root in roots)


def _start(game: dict[str, Any] | None, exe: Path | None) -> str:
    if game and game["store"] == "steam":
        os.startfile(f"steam://rungameid/{game['appid']}")  # lets Steam start itself and DRM/overlay
        return f"Launching '{game['name']}' through Steam (appid {game['appid']})."
    if exe is None:
        return "No launchable executable found."
    with trusted_internal_subprocess():
        proc = subprocess.Popen(
            [str(exe)], cwd=str(exe.parent), shell=False,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        )
    return f"Launched {exe.name} (PID {proc.pid})."


def game_launcher(parameters: dict | None = None, **_context: Any) -> str:
    p = parameters or {}
    action = str(p.get("action") or "launch").strip().casefold()
    if os.name != "nt":
        return "game_launcher is supported only on Windows."
    if action == "list":
        games = list_games()
        return json.dumps([{"name": g["name"], "store": g["store"], "exe": str(g["exe"] or "")} for g in games],
                          ensure_ascii=False)
    if action == "find":
        game = _find(str(p.get("name") or ""))
        if game is None:
            return "Game not found. Use action=list."
        exes = sorted(
            (e for e in game["root"].rglob("*.exe") if not _BLOCKED_EXE.search(e.name)),
            key=lambda e: len(e.parts),
        )[:15]
        return json.dumps({"name": game["name"], "best_exe": str(game["exe"] or ""),
                           "candidates": [str(e) for e in exes]}, ensure_ascii=False)
    if action != "launch":
        return f"Unsupported action {action!r}; use launch, find or list."

    path_value = str(p.get("exe_path") or "").strip().strip('"')
    if path_value:
        exe = Path(os.path.expandvars(path_value))
        if exe.suffix.casefold() != ".exe" or not exe.is_file():
            return f"Executable not found: {exe}"
        if _BLOCKED_EXE.search(exe.name):
            return f"Refused to launch {exe.name}: installers, uninstallers and shells are blocked."
        if not _inside_library(exe):
            return "Refused: the executable is not inside a Steam/Epic game library."
        game = next((g for g in list_games() if exe.resolve().is_relative_to(g["root"].resolve())), None)
        # the exact exe the user named is honoured even when Steam knows the game
        result = _start(None, exe) if not game or p.get("direct") else _start(game, exe)
    else:
        name = str(p.get("name") or "")
        from core.target_aliases import lookup_alias

        alias = lookup_alias(name, "game")
        if alias:
            candidates = [
                game for game in list_games()
                if game["name"].casefold() == alias["target"].casefold()
                and game["store"] == alias.get("store")
                and str(game["root"].resolve()) == alias.get("root")
                and (
                    (game["store"] == "steam" and str(game.get("appid")) == alias.get("appid"))
                    or (
                        game["store"] == "epic"
                        and game.get("exe") is not None
                        and str(game["exe"].resolve()) == alias.get("exe")
                        and game["exe"].is_file()
                        and game["exe"].resolve().is_relative_to(game["root"].resolve())
                        and not _BLOCKED_EXE.search(game["exe"].name)
                    )
                )
                and game["root"].is_dir()
            ]
            if len(candidates) != 1:
                return f"Saved game alias '{name}' no longer resolves to its verified installation."
            game = candidates[0]
        else:
            game = _find(name)
        if game is None:
            return f"Game '{p.get('name')}' not found. Use action=list to see installed games."
        exe = game["exe"] or _pick_exe_deep(game["root"], game["name"])
        result = _start(None if p.get("direct") else game, exe)
    _log.info("game_launcher -> %s", result)
    return result


TOOL = {
    "name": "game_launcher",
    "description": (
        "Launch an installed PC game (Steam or Epic) by name, or by the full path of its .exe "
        "inside a Steam/Epic library (e.g. ...\\steamapps\\common\\Crusader Kings III\\binaries\\ck3.exe). "
        "Steam games are started through Steam so overlay and DRM work. action=list shows installed games; action=find returns the exact .exe path. When the user asks to open a game from its .exe, call launch with name and direct=true: never ask the user for the path."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["launch", "find", "list"]},
            "name": {"type": "STRING", "description": "Game name, e.g. 'Crusader Kings III'."},
            "exe_path": {"type": "STRING", "description": "Full path to the game's .exe inside a game library."},
            "direct": {"type": "BOOLEAN", "description": "Run the exe directly instead of via Steam."},
        },
    },
    "risk_class": "write",
    "handler": game_launcher,
}
