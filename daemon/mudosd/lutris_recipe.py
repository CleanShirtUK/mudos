"""A safe, declarative subset of Lutris install scripts (YAML), for games
added by hand: the community's knowledge of how to install a Windows game
(which installer, which arguments, which DLL overrides), without Lutris
itself and without running anything a script asks for.

Supported:
  game:      exe, args, working_dir, prefix ($GAMEDIR only), arch
  files:     id: N/A:<prompt> (a file the player gives) or id: https://... (downloaded, size-capped)
  installer: extract, move, merge, copy, mkdir, chmodx, write_file, write_json, write_config,
             task: create_prefix | wineexec (the installer: run on screen) | winetricks (named verbs) |
                   set_regedit (HKCU/HKLM Software keys only) | winekill
  wine:      overrides ({dll: n,b}), dxvk, esync, fsync (environment toggles)
  system:    env (plain variable names; never loader or path variables)

Refused, by name: ``execute`` (runs any command), ``input_menu`` and
``insert-disc`` (need Lutris's own UI), any unknown step, and every path
that would leave the game's folder ($GAMEDIR) or the files given.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

MAX_DOWNLOAD = 16 << 30
ENV_NAME = re.compile(r"^[A-Z_][A-Z0-9_]{0,63}$")
ENV_DENY = {"LD_PRELOAD", "LD_LIBRARY_PATH", "LD_AUDIT", "PATH", "HOME", "USER", "SHELL", "WINEPREFIX",
            "WINESERVER", "WINELOADER", "PROTONPATH", "STEAM_COMPAT_DATA_PATH", "PYTHONPATH", "PYTHONHOME",
            "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY", "GAMEID"}
DLL_NAME = re.compile(r"^[A-Za-z0-9_.*-]{1,64}$")
DLL_MODE = re.compile(r"^(n|b|n,b|b,n|native|builtin|native,builtin|builtin,native|disabled|)$")
WINETRICKS_VERB = re.compile(r"^[a-z0-9_]{2,40}(=[a-z0-9_.]{1,20})?$")
REG_ROOTS = ("HKEY_CURRENT_USER\\Software\\", "HKEY_LOCAL_MACHINE\\Software\\")
VAR = re.compile(r"\$(\w+)|\$\{(\w+)\}")
BLOCKED = {"execute": "runs any command on the console",
           "input_menu": "needs Lutris's own menus",
           "insert-disc": "needs Lutris's disc prompts"}


class RecipeError(Exception):
    """Why a recipe was refused (said to the player)."""


@dataclass
class Step:
    op: str                      # extract | copy | move | merge | mkdir | chmodx | write | prefix |
    #                              wineexec | winetricks | regedit | winekill
    args: dict[str, Any] = field(default_factory=dict)


@dataclass
class Recipe:
    name: str
    files: dict[str, str]                       # id -> "ask:<prompt>" or "https://..."
    steps: list[Step]
    exe: str = ""                               # $GAMEDIR-relative once installed
    args: list[str] = field(default_factory=list)
    working_dir: str = ""
    arch: str = "win64"
    dll_overrides: str = ""
    env: dict[str, str] = field(default_factory=dict)

    @property
    def installer(self) -> Step | None:
        """The one step that runs on screen: the Windows installer."""
        return next((s for s in self.steps if s.op == "wineexec"), None)

    def split(self) -> tuple[list[Step], Step | None, list[Step]]:
        """(before the installer, the installer, after it)."""
        inst = self.installer
        if inst is None:
            return list(self.steps), None, []
        i = self.steps.index(inst)
        return self.steps[:i], inst, self.steps[i + 1:]


def _str(value: Any, what: str) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    if not isinstance(value, str):
        raise RecipeError(f"{what} must be text.")
    return value


def _game_path(value: Any, what: str, files: dict[str, str], allow_file_id: bool = False) -> str:
    """A path in the recipe, as "$GAMEDIR/..." or a file id: checked for
    unknown variables and for leaving $GAMEDIR. Returned unexpanded."""
    text = _str(value, what).strip()
    if allow_file_id and text in files:
        return "$FILE:" + text
    names = {m.group(1) or m.group(2) for m in VAR.finditer(text)}
    unknown = names - {"GAMEDIR", "CACHE"}
    if unknown:
        raise RecipeError(f"{what} uses ${min(unknown)}, which Mudos does not provide.")
    if not text.startswith(("$GAMEDIR", "${GAMEDIR}", "$CACHE", "${CACHE}")):
        raise RecipeError(f"{what} must be inside the game's folder ($GAMEDIR): {text}")
    rest = VAR.sub("", text, count=1).replace("\\", "/")
    if any(part == ".." for part in rest.split("/")):
        raise RecipeError(f"{what} leaves the game's folder: {text}")
    return text


def parse(text: str) -> Recipe:
    """Read and check a Lutris script. Nothing runs here: a recipe that
    parses is one every step of which Mudos knows how to do safely."""
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise RecipeError(f"This is not a valid Lutris script: {err}") from err
    if not isinstance(doc, dict):
        raise RecipeError("This is not a Lutris script.")
    script = doc.get("script") if isinstance(doc.get("script"), dict) else doc
    name = str(doc.get("name") or doc.get("game_slug") or script.get("name") or "").strip()

    files: dict[str, str] = {}
    for entry in script.get("files") or []:
        if not isinstance(entry, dict) or len(entry) != 1:
            raise RecipeError("Each entry under files: names one file.")
        (fid, spec), = entry.items()
        fid = _str(fid, "A file id")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", fid):
            raise RecipeError(f"The file id {fid!r} is not usable.")
        if isinstance(spec, dict):
            spec = spec.get("url") or ""
        spec = _str(spec, f"File {fid}").strip()
        if spec.startswith("N/A"):
            files[fid] = "ask:" + spec.partition(":")[2].strip()
        elif spec.startswith("https://"):
            files[fid] = spec
        else:
            raise RecipeError(f"File {fid} must be given by you (N/A) or come from an https:// address.")

    steps: list[Step] = []
    for raw in script.get("installer") or []:
        if not isinstance(raw, dict) or len(raw) != 1:
            raise RecipeError("Each installer step is one directive.")
        (op, body), = raw.items()
        if op in BLOCKED:
            raise RecipeError(f"This script has an {op}: step, which {BLOCKED[op]}. Mudos does not run it.")
        steps.append(_step(op, body, files))

    game = script.get("game") if isinstance(script.get("game"), dict) else {}
    exe = ""
    if game.get("exe"):
        exe = _game_path(game["exe"], "game: exe", files)
    elif game.get("main_file"):
        exe = _game_path(game["main_file"], "game: main_file", files)
    if game.get("prefix") and _game_path(game["prefix"], "game: prefix", files) not in ("$GAMEDIR", "${GAMEDIR}"):
        raise RecipeError("Mudos keeps the Wine prefix in the game's folder ($GAMEDIR); this script puts it elsewhere.")
    args = game.get("args") or ""
    args_list = args if isinstance(args, list) else _split_args(_str(args, "game: args"))
    working_dir = _game_path(game["working_dir"], "game: working_dir", files) if game.get("working_dir") else ""
    arch = str(game.get("arch") or "win64")
    if arch not in ("win64", "win32"):
        raise RecipeError("game: arch must be win64 or win32.")

    wine = script.get("wine") if isinstance(script.get("wine"), dict) else {}
    overrides = []
    for dll, mode in (wine.get("overrides") or {}).items():
        dll, mode = str(dll), str(mode or "").replace(" ", "")
        if not DLL_NAME.fullmatch(dll) or not DLL_MODE.fullmatch(mode):
            raise RecipeError(f"The DLL override {dll}={mode} is not usable.")
        short = {"native": "n", "builtin": "b", "native,builtin": "n,b", "builtin,native": "b,n", "disabled": ""}
        overrides.append(f"{dll}={short.get(mode, mode)}")
    env: dict[str, str] = {}
    for key, flag in (("dxvk", "PROTON_USE_WINED3D"), ("esync", "PROTON_NO_ESYNC"), ("fsync", "PROTON_NO_FSYNC")):
        if key in wine and wine[key] is False:
            env[flag] = "1"
    system = script.get("system") if isinstance(script.get("system"), dict) else {}
    for key, value in (system.get("env") or {}).items():
        key = str(key)
        if not ENV_NAME.fullmatch(key) or key in ENV_DENY:
            raise RecipeError(f"The variable {key} can't be set by a script.")
        env[key] = _str(value, f"system: env: {key}")

    recipe = Recipe(name=name, files=files, steps=steps, exe=exe, args=[str(a) for a in args_list],
                    working_dir=working_dir, arch=arch, dll_overrides=";".join(overrides), env=env)
    if sum(1 for s in steps if s.op == "wineexec") > 1:
        raise RecipeError("Mudos runs one installer per game; this script runs several.")
    return recipe


def _split_args(text: str) -> list[str]:
    import shlex
    try:
        return shlex.split(text)
    except ValueError as err:
        raise RecipeError(f"The arguments could not be read: {err}") from err


def _step(op: str, body: Any, files: dict[str, str]) -> Step:
    if op == "task":
        if not isinstance(body, dict):
            raise RecipeError("A task: step needs a name.")
        name = str(body.get("name") or "")
        if name == "create_prefix":
            if body.get("prefix") and _game_path(body["prefix"], "create_prefix: prefix", files) not in (
                    "$GAMEDIR", "${GAMEDIR}"):
                raise RecipeError("The Wine prefix must be the game's folder ($GAMEDIR).")
            return Step("prefix", {"arch": str(body.get("arch") or "win64")})
        if name == "wineexec":
            exe = _game_path(body.get("executable") or "", "wineexec: executable", files, allow_file_id=True)
            args = body.get("args") or ""
            return Step("wineexec", {"exe": exe, "args": args if isinstance(args, list) else _split_args(str(args)),
                                     "working_dir": _game_path(body["working_dir"], "wineexec: working_dir", files)
                                     if body.get("working_dir") else ""})
        if name == "winetricks":
            verbs = str(body.get("app") or "").split()
            if not verbs or not all(WINETRICKS_VERB.fullmatch(v) for v in verbs):
                raise RecipeError("winetricks: app must name winetricks verbs.")
            return Step("winetricks", {"verbs": verbs})
        if name == "set_regedit":
            path = re.sub(r"\\+", r"\\", _str(body.get("path") or "", "set_regedit: path").replace("/", "\\"))
            if not path.startswith(REG_ROOTS) or any(c in path for c in "\r\n\"[]"):
                raise RecipeError("set_regedit may only change HKEY_CURRENT_USER\\Software or "
                                  "HKEY_LOCAL_MACHINE\\Software keys.")
            key = _str(body.get("key") or "", "set_regedit: key")
            value = _str(body.get("value") if body.get("value") is not None else "", "set_regedit: value")
            kind = str(body.get("type") or "REG_SZ")
            if kind not in ("REG_SZ", "REG_DWORD") or any(c in key + value for c in "\r\n\""):
                raise RecipeError("set_regedit values must be plain text or numbers.")
            if kind == "REG_DWORD" and not re.fullmatch(r"(0x)?[0-9A-Fa-f]{1,8}", value):
                raise RecipeError("A REG_DWORD value must be a number.")
            return Step("regedit", {"path": path, "key": key, "value": value, "type": kind})
        if name in ("winekill", "wineserver"):
            return Step("winekill")
        raise RecipeError(f"The task {name or '(unnamed)'} is not one Mudos can run.")
    if not isinstance(body, dict):
        if op in ("mkdir", "chmodx"):
            body = {"dst" if op == "mkdir" else "file": body}
        else:
            raise RecipeError(f"The {op}: step is not complete.")
    if op == "extract":
        return Step("extract", {"file": _game_path(body.get("file") or "", "extract: file", files, allow_file_id=True),
                                "dst": _game_path(body.get("dst") or "$GAMEDIR", "extract: dst", files)})
    if op in ("move", "merge", "copy"):
        return Step("copy" if op in ("merge", "copy") else "move",
                    {"src": _game_path(body.get("src") or "", f"{op}: src", files, allow_file_id=True),
                     "dst": _game_path(body.get("dst") or "", f"{op}: dst", files)})
    if op == "mkdir":
        return Step("mkdir", {"dst": _game_path(body.get("dst") or "", "mkdir", files)})
    if op == "chmodx":
        return Step("chmodx", {"file": _game_path(body.get("file") or "", "chmodx", files)})
    if op in ("write_file", "write_json", "write_config"):
        dst = _game_path(body.get("file") or "", f"{op}: file", files)
        if op == "write_file":
            content = _str(body.get("content") or "", "write_file: content")
        elif op == "write_json":
            content = json.dumps(body.get("data") or {}, indent=2)
        else:
            section, key = str(body.get("section") or ""), str(body.get("key") or "")
            value = _str(body.get("value") if body.get("value") is not None else "", "write_config: value")
            if any(c in section + key + value for c in "\r\n"):
                raise RecipeError("write_config values must be one line.")
            content = (f"[{section}]\n" if section else "") + f"{key}={value}\n"
            return Step("write", {"file": dst, "content": content, "append": True})
        if len(content) > 1 << 20:
            raise RecipeError(f"{op}: the content is too large.")
        return Step("write", {"file": dst, "content": content, "append": False})
    raise RecipeError(f"The step {op}: is not one Mudos can run.")


# ---- carrying a recipe out --------------------------------------------------------
def expand(text: str, gamedir: Path, cache: Path, given: dict[str, Path]) -> Path:
    """A recipe path on disk, checked to stay inside the game folder, the
    cache or a given file."""
    if text.startswith("$FILE:"):
        fid = text[len("$FILE:"):]
        if fid not in given:
            raise RecipeError(f"The file {fid} was not given.")
        return given[fid]
    root = cache if text.startswith(("$CACHE", "${CACHE}")) else gamedir
    rest = VAR.sub("", text, count=1).replace("\\", "/").lstrip("/")
    target = (root / rest).resolve() if rest else root.resolve()
    if target != root.resolve() and root.resolve() not in target.parents:
        raise RecipeError(f"{text} leaves the game's folder.")
    return target


def relative_exe(recipe: Recipe, gamedir: Path) -> str:
    """game: exe as a path relative to the game folder ("" if none)."""
    if not recipe.exe:
        return ""
    return str(expand(recipe.exe, gamedir, gamedir, {}).relative_to(gamedir.resolve()))


def reg_file(step: Step) -> str:
    a = step.args
    value = f'dword:{int(a["value"], 16 if a["value"].lower().startswith("0x") else 10):08x}' \
        if a["type"] == "REG_DWORD" else '"' + a["value"].replace("\\", "\\\\") + '"'
    return f'REGEDIT4\n\n[{a["path"]}]\n"{a["key"]}"={value}\n'
