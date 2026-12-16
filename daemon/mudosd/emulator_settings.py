"""Per-game guide choices. Only values in the console's catalogue reach an emulator."""
from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path

from .providers.base import ProviderError

# Each setting lists the title, emulator section, exact key and display -> file
# values. The first choice is the console default.
SCALE = {"1×": "1", "2×": "2", "3×": "3", "4×": "4"}
RETROARCH = "RetroArch"
RETROARCH_VIDEO = {
    "integerScale": ("Integer scaling", RETROARCH, "video_scale_integer", {"Off": "false", "On": "true"}),
    "smooth": ("Smooth scaling", RETROARCH, "video_smooth", {"Off": "false", "On": "true"}),
}
DOLPHIN = {"scale": ("Internal resolution", "dolphin-emu", "dolphin_efb_scale", SCALE)}
OPTIONS = {
    "gamecube": DOLPHIN,
    "ps5": {
        "output": ("Output resolution", "Environment", "KYTYPS5_SCREEN",
                   {"Automatic": "", "720p": "1280x720", "1080p": "1920x1080"}),
    },
    "ps4": {
        "fps": ("Emulator FPS counter", "Flags", "--show-fps", {"Off": "", "On": "true"}),
    },
    "wiiu": {
        "renderer": ("Renderer", "Graphic", "api", {"Vulkan": "1", "OpenGL": "0"}),
        "aspect": ("Aspect ratio", "Graphic", "FullscreenScaling", {"Keep original": "0", "Stretch": "1"}),
    },
    "3ds": {
        "scale": ("Internal resolution", "Renderer", "resolution_factor", SCALE),
        "cache": ("Disk shader cache", "Renderer", "use_disk_shader_cache", {"On": "true", "Off": "false"}),
    },
    "xbox": {
        "scale": ("Internal resolution", "display.quality", "surface_scale", SCALE),
    },
    "xbox360": {
        "vsync": ("Vertical sync", "Arguments", "--vsync", {"On": "true", "Off": "false"}),
    },
    "psvita": {
        "renderer": ("Renderer", "Arguments", "--backend-renderer", {"Vulkan": "Vulkan", "OpenGL": "OpenGL"}),
    },
    "wii": DOLPHIN,
    "ps2": {
        "scale": ("Internal resolution", "EmuCore/GS", "upscale_multiplier", SCALE),
        "aspect": ("Aspect ratio", "EmuCore/GS", "AspectRatio",
                   {"Automatic": "Auto 4:3/3:2", "4:3": "4:3", "16:9": "16:9"}),
    },
    "switch": {
        "scale": ("Internal resolution", "Renderer", "resolution_setup",
                  {"1×": "2", "½×": "0", "¾×": "1", "2×": "4"}),
        "cache": ("Disk shader cache", "Renderer", "use_disk_shader_cache", {"On": "true", "Off": "false"}),
    },
    "ps3": {
        "scale": ("Resolution scale", "Video", "Resolution Scale", {"100%": "100", "150%": "150", "200%": "200"}),
        "buffers": ("Write colour buffers", "Video", "Write Color Buffers", {"Off": "false", "On": "true"}),
    },
    "dreamcast": {
        "scale": ("Internal resolution", "Flycast", "reicast_internal_resolution",
                  {"1×": "640x480", "2×": "1280x960", "3×": "1920x1440"}),
    },
    "psp": {
        "scale": ("Internal resolution", "PPSSPP", "ppsspp_internal_resolution",
                  {"1×": "480x272", "2×": "960x544", "3×": "1440x816", "4×": "1920x1088"}),
    },
}


# These installed systems use a RetroArch core. The frontend options are
# shared by every core and do not depend on a core's own version.
OPTIONS["switch2"] = dict(OPTIONS["switch"])

for category in ("arcade", "gamecube", "wii", "gb", "gbc", "gba", "nds", "nes", "snes",
                 "n64", "psx", "psp", "genesis", "gamegear", "mastersystem", "segacd",
                 "saturn", "dreamcast", "pcengine", "pcecd", "supergrafx", "sega32x"):
    OPTIONS[category] = OPTIONS.get(category, {}) | RETROARCH_VIDEO

OPTIONS["atari2600"] = {
    "filter": ("TV filter", "Arguments", "-tv.filter", {"Off": "0", "Composite": "2", "S-Video": "3"}),
}


def system_for(game: dict) -> str:
    if game.get("provider") == "kyty_ps5":
        return "ps5"
    if game.get("provider") not in ("romm", "emulation"):
        return ""
    return (game.get("extra") or {}).get("system", "")


def profile_path(paths, game_id: str) -> Path:
    return paths.games / "saves" / "profiles" / (hashlib.sha256(game_id.encode()).hexdigest() + ".json")


def read_profile(path: Path, system: str) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: data[k] for k, (_, _, _, choices) in OPTIONS.get(system, {}).items()
            if isinstance(data.get(k), str) and data[k] in choices}


def settings(paths, system: str, game_id: str, action="", scope="game") -> list[dict]:
    if system not in OPTIONS or scope not in ("game", "system"):
        if action:
            raise ProviderError("No settings for this game.")
        return []
    base = paths.config / "emulators" / (system + ".json")
    game = profile_path(paths, game_id)
    defaults = {k: next(iter(row[3])) for k, row in OPTIONS[system].items()}
    inherited = defaults | read_profile(base, system) if scope == "game" else defaults
    path = game if scope == "game" else base
    own = read_profile(path, system)
    if action == "reset":
        own = {}
    elif action:
        if action not in OPTIONS[system]:
            raise ProviderError("Unknown emulator option.")
        choices = list(OPTIONS[system][action][3])
        value = own.get(action, inherited[action])
        own[action] = choices[(choices.index(value) + 1) % len(choices)]
    if action:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(own))
        tmp.replace(path)
    return [{"key": k, "title": row[0], "value": own.get(k, inherited[k])}
            for k, row in OPTIONS[system].items()]


def sections(paths, system: str, game_id: str) -> dict:
    result = {}
    for item in settings(paths, system, game_id):
        _, section, key, choices = OPTIONS[system][item["key"]]
        fields = result.setdefault(section, {})
        fields[key] = choices[item["value"]]
        if system in ("switch", "3ds", "switch2"):
            fields[key + "\\default"] = "false"
    return result


def rpcs3_config(home: Path, overrides: dict) -> Path:
    """Give RPCS3 a launch copy. Its own configuration stays intact."""
    import yaml

    folder = home / ".var/app/net.rpcs3.RPCS3/config/rpcs3"
    folder.mkdir(parents=True, exist_ok=True)
    source = folder / "config.yml"
    try:
        config = yaml.safe_load(source.read_text()) if source.exists() else {}
        config = config or {}
        for section, fields in overrides.items():
            config.setdefault(section, {}).update({k: yaml.safe_load(v) for k, v in fields.items()})
    except (AttributeError, yaml.YAMLError) as err:
        raise ProviderError("Could not read the PS3 configuration.") from err
    target = folder / "mudos.yml"
    target.write_text(yaml.safe_dump(config, sort_keys=False))
    return target


def cemu_config(path: Path, overrides: dict) -> None:
    """Update the fields exposed in the Guide and retain Cemu's other settings."""
    try:
        doc = ET.parse(path) if path.exists() else ET.ElementTree(ET.Element("content"))
    except ET.ParseError as err:
        raise ProviderError("Could not read the Wii U configuration.") from err
    root = doc.getroot()
    if root.tag != "content":
        raise ProviderError("Unrecognized Wii U configuration.")
    for section, values in overrides.items():
        node = root.find(section)
        if node is None:
            node = ET.SubElement(root, section)
        for key, value in values.items():
            field = node.find(key)
            if field is None:
                field = ET.SubElement(node, key)
            field.text = value
    path.parent.mkdir(parents=True, exist_ok=True)
    staging = path.with_suffix(".tmp")
    doc.write(staging, encoding="utf-8", xml_declaration=True)
    staging.replace(path)
