"""MAKO bundled shader catalogue, upstream ReShade shader pack, and per-game
public ReShade preset discovery / compilation to ``vkBasalt.conf``.

Sources searched with no API key required:
- GameBanana (primary, reusing :class:`mudosd.gamebanana.GameBanana`)
- GitHub public repositories tagged/named for the game's ReShade presets
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import shutil
import tarfile
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from . import gamebanana
from .providers.base import ProviderError

log = logging.getLogger("mudosd.reshade")

RESHADE_SHADERS_REV = "fd0022170615ce0d8162d219bff07232fa6dd84f"
RESHADE_SHADERS_URL = f"https://github.com/crosire/reshade-shaders/archive/{RESHADE_SHADERS_REV}.tar.gz"
_MAX_SHADER_PACK_BYTES = 32 * 1024 * 1024
_MAX_PRESET_BYTES = 64 * 1024 * 1024
_ALLOWED_PRESET_HOSTS = frozenset({
    "files.gamebanana.com",
    "gamebanana.com",
    "raw.githubusercontent.com",
    "github.com",
    "objects.githubusercontent.com",
})

SHARPENINGS = ("none", "cas", "dls")
ANTIALIASINGS = ("none", "fxaa", "smaa")

# Exact list matching MAKO's engine/mako-common/src/configuration/vkbasalt.cpp.
MAKO_SHADERS: list[dict[str, str]] = [
    {"id": "hdr_look", "effect": "makoHDRLook", "file": "FakeHDR.fx", "label": "HDR Look (SDR)"},
    {"id": "clarity", "effect": "makoClarity", "file": "Clarity.fx", "label": "Clarity"},
    {"id": "levels_plus", "effect": "makoLevelsPlus", "file": "LevelsPlus.fx", "label": "Levels Plus"},
    {"id": "vibrance", "effect": "makoVibrance", "file": "Vibrance.fx", "label": "Vibrance"},
    {"id": "colourfulness", "effect": "makoColourfulness", "file": "Colourfulness.fx", "label": "Colourfulness"},
    {"id": "curves", "effect": "makoCurves", "file": "Curves.fx", "label": "Curves"},
    {"id": "deband", "effect": "makoDeband", "file": "", "label": "Deband"},
    {"id": "technicolor2", "effect": "makoTechnicolor2", "file": "Technicolor2.fx", "label": "Technicolor 2"},
    {"id": "dpx", "effect": "makoDPX", "file": "DPX.fx", "label": "DPX / Cineon"},
    {"id": "bleach_bypass", "effect": "makoBleachBypass", "file": "BleachBypass.fx", "label": "Bleach Bypass"},
    {"id": "noir", "effect": "makoNoir", "file": "Noir.fx", "label": "Noir"},
    {"id": "technicolor", "effect": "makoTechnicolor", "file": "Technicolor.fx", "label": "Technicolor"},
    {"id": "monochrome", "effect": "makoMonochrome", "file": "Monochrome.fx", "label": "Monochrome"},
    {"id": "sepia", "effect": "makoSepia", "file": "Sepia.fx", "label": "Sepia"},
    {"id": "film_grain", "effect": "makoFilmGrain", "file": "FilmGrain.fx", "label": "Film Grain"},
    {"id": "vignette", "effect": "makoVignette", "file": "Vignette.fx", "label": "Vignette"},
    {"id": "cartoon", "effect": "makoCartoon", "file": "Cartoon.fx", "label": "Cartoon"},
    {"id": "nostalgia", "effect": "makoNostalgia", "file": "Nostalgia.fx", "label": "Nostalgia"},
    {"id": "chromatic_aberration", "effect": "makoChromaticAberration", "file": "ChromaticAberration.fx", "label": "Chromatic Aberration"},
    {"id": "crop_stretch", "effect": "makoCropStretch", "file": "CropStretch.fx", "label": "Crop & Stretch"},
]
MAKO_SHADERS_BY_ID = {s["id"]: s for s in MAKO_SHADERS}
MAKO_SHADERS_BY_FILE = {s["file"].lower(): s for s in MAKO_SHADERS if s["file"]}

_PRESET_EXTS = (".ini", ".zip", ".tar.gz", ".tgz", ".tar.xz", ".7z")
_SAFE_KEY_RE = re.compile(r"[^A-Za-z0-9_]+")
_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")


def _slug(value: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("-", str(value or "").lower()).strip("-_")
    return cleaned[:64] or hashlib.sha256(str(value).encode("utf-8", "replace")).hexdigest()[:12]


def _effect_key(name: str) -> str:
    key = _SAFE_KEY_RE.sub("_", name).strip("_")
    if not key or key[0].isdigit():
        key = f"fx_{key}"
    return key


def mako_vkbasalt_dir(home: Path) -> Path | None:
    """Directory holding MAKO's private vkBasalt Vulkan layer manifests, if installed."""
    candidates = (
        Path("/usr/share/mako-render/vulkan/vkbasalt.d"),
        home / ".local/share/mako-render/vulkan/vkbasalt.d",
    )
    for d in candidates:
        if (d / "vkBasalt.json").is_file():
            return d
    return None


def mako_shader_dirs(home: Path) -> list[Path]:
    """Existing directories containing MAKO-bundled ReShade .fx shaders."""
    candidates = (
        Path("/usr/share/mako-render/vkbasalt-shaders"),
        home / ".local/share/mako-render/vkbasalt-shaders",
        Path("/usr/share/mako-render/shaders"),
        Path("/usr/share/mako-render/reshade/Shaders"),
        home / ".local/share/mako-render/shaders",
    )
    return [d for d in candidates if d.is_dir()]


def mako_texture_dirs(home: Path) -> list[Path]:
    """Existing directories containing MAKO-bundled ReShade textures."""
    candidates = (
        Path("/usr/share/mako-render/textures"),
        Path("/usr/share/mako-render/reshade/Textures"),
        home / ".local/share/mako-render/textures",
        Path("/usr/share/mako-render/vkbasalt-shaders"),
        home / ".local/share/mako-render/vkbasalt-shaders",
    )
    return [d for d in candidates if d.is_dir()]


def shader_pack_dir(paths) -> Path:
    return paths.data / "reshade" / "shaders"


def presets_root(paths) -> Path:
    return paths.data / "reshade" / "presets"


def _preset_dir(paths, game_id: str, preset_id: str) -> Path:
    return presets_root(paths) / _slug(game_id) / _slug(preset_id)


def _inside(base: Path, target: str) -> Path:
    if not target or target.startswith(("/", "\\")) or "\x00" in target:
        raise ProviderError("The archive contains an unsafe file path.")
    resolved_base = base.resolve()
    dest = (resolved_base / target).resolve()
    if not dest.is_relative_to(resolved_base):
        raise ProviderError("The archive contains a path outside its folder.")
    return dest


def _safe_extract_zip(archive: Path, dest: Path) -> None:
    with zipfile.ZipFile(archive) as zf:
        for info in zf.infolist():
            mode = info.external_attr >> 16
            if (mode & 0o170000) == 0o120000:
                raise ProviderError("The archive contains a symlink, which is not allowed.")
            target = _inside(dest, info.filename)
            if info.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info) as src, target.open("wb") as out:
                shutil.copyfileobj(src, out)


def _safe_extract_tar(archive: Path, dest: Path) -> None:
    with tarfile.open(archive, "r:*") as tf:
        for member in tf.getmembers():
            if member.issym() or member.islnk() or member.isdev():
                raise ProviderError("The archive contains an unsafe link or device entry.")
            target = _inside(dest, member.name)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                src = tf.extractfile(member)
                if src is None:
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)


def _download_checked(url: str, dest: Path, max_bytes: int, *, allowed_hosts: frozenset[str]) -> None:
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() not in allowed_hosts:
        raise ProviderError("This download address is not from an allowed preset source.")
    req = urllib.request.Request(url, headers={"User-Agent": "Mudos/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            final = urllib.parse.urlsplit(resp.geturl())
            if final.scheme != "https" or (final.hostname or "").lower() not in allowed_hosts:
                raise ProviderError("The preset download redirected to an unexpected host.")
            total = 0
            with dest.open("wb") as out:
                while chunk := resp.read(65536):
                    total += len(chunk)
                    if total > max_bytes:
                        raise ProviderError("The download is larger than allowed.")
                    out.write(chunk)
    except ProviderError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as err:
        raise ProviderError(f"Could not download preset: {err}") from err


def ensure_shader_pack(paths) -> Path:
    """Download and extract the pinned open-source ``crosire/reshade-shaders`` pack."""
    target = shader_pack_dir(paths)
    stamp = target / ".rev"
    if stamp.is_file() and stamp.read_text().strip() == RESHADE_SHADERS_REV:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        work_p = Path(work)
        archive = work_p / "reshade-shaders.tar.gz"
        _download_checked(
            RESHADE_SHADERS_URL,
            archive,
            _MAX_SHADER_PACK_BYTES,
            allowed_hosts=frozenset({"github.com", "codeload.github.com", "objects.githubusercontent.com"}),
        )
        extracted = work_p / "extracted"
        extracted.mkdir()
        _safe_extract_tar(archive, extracted)
        stage = work_p / "stage"
        stage.mkdir()
        for child in extracted.rglob("*"):
            if child.is_dir() and child.name in ("Shaders", "Textures"):
                dst = stage / child.name
                if not dst.exists():
                    shutil.copytree(child, dst)
        (stage / "Shaders").mkdir(exist_ok=True)
        (stage / "Textures").mkdir(exist_ok=True)
        (stage / ".rev").write_text(RESHADE_SHADERS_REV + "\n")
        backup = None
        if target.exists():
            backup = target.parent / f".{target.name}.old"
            shutil.rmtree(backup, ignore_errors=True)
            target.rename(backup)
        try:
            stage.rename(target)
        except OSError:
            if backup is not None and backup.exists() and not target.exists():
                backup.rename(target)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
    return target


def _http_json(url: str, *, timeout: int = 10) -> Any:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Mudos/1.0", "Accept": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read(4 << 20)
    return json.loads(data)


def _search_gamebanana(game_title: str, platform: str, query: str) -> list[dict]:
    results: list[dict] = []
    gb = gamebanana.GameBanana()
    # GameBanana compares only the final suffix. Check the full name below.
    extensions = {".ini", ".zip", ".gz", ".tgz", ".xz"}
    try:
        term = f"{query} reshade".strip() if query else "reshade"
        found = gb.search(game_title, platform, query=term, page=1, extensions=extensions)
        if not found:
            return []
        items, _ = found
    except Exception as err:  # noqa: BLE001 - best-effort public catalogue
        log.info("reshade GameBanana search failed for %s: %s", game_title, err)
        return []
    for item in items[:8]:
        pkg = item.get("id") or ""
        if not pkg:
            continue
        files_out: list[dict] = []
        try:
            _, files = gb.files(game_title, platform, pkg, extensions)
            for f in files:
                name = str(f.get("name") or "")
                if not name.lower().endswith(_PRESET_EXTS):
                    continue
                files_out.append({
                    "id": str(f.get("id") or ""),
                    "name": name,
                    "size": int(f.get("size") or 0),
                    "url": f"{gamebanana.BASE}/dl/{f['id']}",
                })
        except Exception as err:  # noqa: BLE001
            log.info("reshade GameBanana files failed for %s: %s", pkg, err)
            continue
        if not files_out:
            continue
        results.append({
            "id": pkg,
            "source": "gamebanana",
            "name": str(item.get("name") or pkg),
            "author": str(item.get("author") or ""),
            "summary": str(item.get("summary") or ""),
            "previewUrl": str(item.get("thumbnail") or ""),
            "likes": int(item.get("likes") or 0),
            "downloads": int(item.get("downloads") or 0),
            "files": files_out,
        })
    return results


def _search_github(game_title: str, query: str) -> list[dict]:
    results: list[dict] = []
    terms = f"{game_title} {query} reshade preset".strip()
    search_url = (
        "https://api.github.com/search/repositories?"
        + urllib.parse.urlencode({"q": terms, "sort": "stars", "per_page": 5})
    )
    try:
        payload = _http_json(search_url, timeout=10)
    except Exception as err:  # noqa: BLE001 - rate-limits / offline return empty cleanly
        log.info("reshade GitHub search failed for %s: %s", game_title, err)
        return []
    repos = payload.get("items") if isinstance(payload, dict) else None
    if not isinstance(repos, list):
        return []
    for repo in repos:
        if not isinstance(repo, dict):
            continue
        full_name = str(repo.get("full_name") or "")
        branch = str(repo.get("default_branch") or "main")
        if not full_name or "/" not in full_name:
            continue
        files_out: list[dict] = []
        for sub in ("", "presets"):
            api = f"https://api.github.com/repos/{full_name}/contents/{sub}" if sub else f"https://api.github.com/repos/{full_name}/contents"
            try:
                entries = _http_json(api, timeout=8)
            except Exception as err:  # noqa: BLE001
                log.debug("reshade GitHub contents failed for %s: %s", api, err)
                continue
            if not isinstance(entries, list):
                continue
            for entry in entries:
                if not isinstance(entry, dict) or entry.get("type") != "file":
                    continue
                name = str(entry.get("name") or "")
                dl = str(entry.get("download_url") or "")
                if not name.lower().endswith(".ini") or not dl:
                    continue
                files_out.append({
                    "id": str(entry.get("sha") or name),
                    "name": name,
                    "size": int(entry.get("size") or 0),
                    "url": dl,
                })
            if files_out:
                break
        if not files_out:
            continue
        owner = repo.get("owner") if isinstance(repo.get("owner"), dict) else {}
        results.append({
            "id": f"github:{full_name}",
            "source": "github",
            "name": str(repo.get("name") or full_name),
            "author": str(owner.get("login") or ""),
            "summary": str(repo.get("description") or ""),
            "previewUrl": "",
            "likes": int(repo.get("stargazers_count") or 0),
            "downloads": 0,
            "branch": branch,
            "files": files_out,
        })
    return results


def search_presets(game_title: str, platform: str = "", query: str = "") -> list[dict]:
    """Search GameBanana and public GitHub repositories for ReShade presets."""
    out: list[dict] = []
    seen: set[str] = set()
    for item in (*_search_gamebanana(game_title, platform, query), *_search_github(game_title, query)):
        pid = item["id"]
        if pid in seen:
            continue
        seen.add(pid)
        out.append(item)
    return out


def parse_reshade_ini(ini_path: Path) -> dict[str, Any]:
    """Parse a ReShade preset ``.ini`` file for techniques, defines, and uniforms."""
    text = ini_path.read_text(encoding="utf-8", errors="replace")
    techniques: list[tuple[str, str]] = []
    defines: dict[str, str] = {}
    uniforms: dict[str, dict[str, str]] = {}
    section = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith((";", "#")):
            continue
        if line.startswith("[") and line.endswith("]"):
            section = line[1:-1].strip()
            continue
        if "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if not section:
            if key.lower() == "techniques":
                for item in value.split(","):
                    tok = item.strip()
                    if not tok:
                        continue
                    if "@" in tok:
                        tech, fx = (p.strip() for p in tok.split("@", 1))
                    else:
                        tech, fx = tok, ""
                    techniques.append((tech, fx))
            elif key.lower() == "preprocessordefinitions":
                for item in value.split(","):
                    if "=" in item:
                        dk, dv = (p.strip() for p in item.split("=", 1))
                        if dk:
                            defines[dk] = dv
        else:
            uniforms.setdefault(section, {})[key] = value
    return {"techniques": techniques, "defines": defines, "uniforms": uniforms}


def _index_fx_files(dirs: list[Path]) -> dict[str, Path]:
    index: dict[str, Path] = {}
    for d in dirs:
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*.fx")):
            if p.is_file():
                index.setdefault(p.name.lower(), p)
    return index


def compile_vkbasalt_conf(
    *,
    sharpening: str = "none",
    sharpness: float = 0.4,
    antialiasing: str = "none",
    builtin_effects: list[str] | None = None,
    preset_dir: Path | None = None,
    home: Path | None = None,
    paths=None,
) -> tuple[str, list[str], list[str]]:
    """Build a ``vkBasalt.conf`` combining built-in controls and an optional ReShade preset.

    Returns ``(conf_text, applied_effects, skipped_effects)``.
    """
    home_p = home or Path.home()
    shader_dirs: list[Path] = []
    texture_dirs: list[Path] = []

    if preset_dir is not None and preset_dir.is_dir():
        shader_dirs.append(preset_dir)
        for sub in (preset_dir / "Shaders", preset_dir / "reshade-shaders/Shaders"):
            if sub.is_dir():
                shader_dirs.append(sub)
        for sub in (preset_dir / "Textures", preset_dir / "reshade-shaders/Textures"):
            if sub.is_dir():
                texture_dirs.append(sub)

    shader_dirs.extend(mako_shader_dirs(home_p))
    texture_dirs.extend(mako_texture_dirs(home_p))

    if paths is not None:
        pack = shader_pack_dir(paths)
        if (pack / "Shaders").is_dir():
            shader_dirs.append(pack / "Shaders")
        if (pack / "Textures").is_dir():
            texture_dirs.append(pack / "Textures")

    fx_index = _index_fx_files(shader_dirs)
    effects: list[str] = []
    assignments: list[str] = []
    applied: list[str] = []
    skipped: list[str] = []
    seen_effects: set[str] = set()

    def _add(effect_name: str, label: str, fx_path: Path | None = None) -> None:
        if effect_name in seen_effects:
            return
        seen_effects.add(effect_name)
        effects.append(effect_name)
        applied.append(label)
        if fx_path is not None:
            assignments.append(f"{effect_name} = {fx_path}")

    if antialiasing in ("fxaa", "smaa"):
        _add(antialiasing, antialiasing.upper())

    for eid in builtin_effects or []:
        meta = MAKO_SHADERS_BY_ID.get(eid)
        if not meta:
            skipped.append(eid)
            continue
        fx_file = meta["file"]
        if fx_file:
            found = fx_index.get(fx_file.lower())
            if found is not None:
                _add(meta["effect"], meta["label"], found)
            else:
                _add(meta["effect"], meta["label"])
        else:
            _add(meta["effect"], meta["label"])

    uniform_lines: list[str] = []
    if preset_dir is not None and preset_dir.is_dir():
        inis = sorted(preset_dir.rglob("*.ini"))
        if inis:
            parsed = parse_reshade_ini(inis[0])
            for tech, fx_name in parsed["techniques"]:
                lookup = fx_name.lower() if fx_name else f"{tech.lower()}.fx"
                found = fx_index.get(lookup)
                if found is not None:
                    key = _effect_key(Path(fx_name).stem if fx_name else tech)
                    _add(key, fx_name or tech, found)
                elif lookup in MAKO_SHADERS_BY_FILE:
                    meta = MAKO_SHADERS_BY_FILE[lookup]
                    _add(meta["effect"], meta["label"])
                else:
                    skipped.append(f"{tech}@{fx_name}" if fx_name else tech)
            for section, values in parsed["uniforms"].items():
                if not isinstance(values, dict):
                    continue
                for k, v in values.items():
                    if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", k) and re.fullmatch(r"-?[0-9]+(?:\.[0-9]+)?", v):
                        uniform_lines.append(f"# {section}: {k} = {v}")

    if sharpening in ("cas", "dls"):
        _add(sharpening, sharpening.upper())

    lines = [
        "# Generated by Mudos (mudosd) for MAKO Shaders / vkBasalt.",
        "enableOnLaunch = True",
        "toggleKey = Home",
        f"effects = {':'.join(effects)}",
    ]
    if shader_dirs:
        lines.append(f"reshadeIncludePath = {':'.join(str(d) for d in shader_dirs)}")
    if texture_dirs:
        lines.append(f"reshadeTexturePath = {':'.join(str(d) for d in texture_dirs)}")
    if sharpening == "cas":
        lines.append(f"casSharpness = {float(sharpness):.2f}")
    elif sharpening == "dls":
        lines.append(f"dlsSharpness = {float(sharpness):.2f}")
    lines.extend(assignments)
    lines.extend(uniform_lines)
    lines.append("")
    return "\n".join(lines), applied, skipped


def list_presets(paths, game_id: str) -> list[dict]:
    root = presets_root(paths) / _slug(game_id)
    if not root.is_dir():
        return []
    out: list[dict] = []
    for meta_file in sorted(root.glob("*/preset.json")):
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(meta, dict):
            meta["dir"] = str(meta_file.parent)
            out.append(meta)
    return out


def remove_preset(paths, game_id: str, preset_id: str) -> bool:
    target = _preset_dir(paths, game_id, preset_id)
    if not target.is_dir():
        return False
    shutil.rmtree(target)
    return True


def install_preset(
    paths,
    game_id: str,
    preset_id: str,
    file_url: str,
    file_name: str,
    *,
    name: str = "",
    source: str = "gamebanana",
    home: Path | None = None,
) -> dict:
    """Download, safely unpack, validate, and store a ReShade preset for a game."""
    safe_name = Path(file_name or "preset.ini").name
    if not safe_name.lower().endswith(_PRESET_EXTS):
        raise ProviderError("Only ReShade .ini presets or archives (.zip, .tar.gz) are supported.")
    dest = _preset_dir(paths, game_id, preset_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as work:
        work_p = Path(work)
        downloaded = work_p / safe_name
        _download_checked(file_url, downloaded, _MAX_PRESET_BYTES, allowed_hosts=_ALLOWED_PRESET_HOSTS)
        stage = work_p / "stage"
        stage.mkdir()
        low = safe_name.lower()
        if low.endswith(".ini"):
            shutil.copy2(downloaded, stage / safe_name)
        elif low.endswith(".zip"):
            _safe_extract_zip(downloaded, stage)
        elif low.endswith((".tar.gz", ".tgz", ".tar.xz")):
            _safe_extract_tar(downloaded, stage)
        else:
            raise ProviderError("This archive format is not supported yet; pick a .ini, .zip, or .tar.gz file.")
        inis = sorted(stage.rglob("*.ini"))
        fxs = sorted(stage.rglob("*.fx"))
        if not inis and not fxs:
            raise ProviderError("No ReShade .ini preset or .fx shader files were found in this download.")
        _, applied, skipped = compile_vkbasalt_conf(preset_dir=stage, home=home, paths=paths)
        meta = {
            "id": preset_id,
            "name": name or preset_id,
            "source": source,
            "ini": inis[0].relative_to(stage).as_posix() if inis else "",
            "applied": applied,
            "skipped": skipped,
            "installedAt": int(time.time()),
        }
        (stage / "preset.json").write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
        backup = None
        if dest.exists():
            backup = dest.parent / f".{dest.name}.old"
            shutil.rmtree(backup, ignore_errors=True)
            dest.rename(backup)
        try:
            stage.rename(dest)
        except OSError:
            if backup is not None and backup.exists() and not dest.exists():
                backup.rename(dest)
            raise
        if backup is not None:
            shutil.rmtree(backup, ignore_errors=True)
    meta["dir"] = str(dest)
    return meta
