"""Per-game guide choices. Only values in the console's catalogue reach an emulator."""
from __future__ import annotations

import hashlib
import json
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path

from .providers.base import ProviderError

# Each setting lists the title, emulator section, exact key and display -> file
# values. DEFAULTS overrides the first choice when the default is in the middle.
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
        "fps": ("Frame rate counter", "Flags", "--show-fps", {"Off": "", "On": "true"}),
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
        "scale": ("Internal resolution", "EmuCore/GS", "upscale_multiplier",
                  SCALE | {"5×": "5", "6×": "6"}),
        "aspect": ("Aspect ratio", "EmuCore/GS", "AspectRatio",
                   {"Automatic": "Auto 4:3/3:2", "4:3": "4:3", "16:9": "16:9"}),
        "blend": ("Blending accuracy", "EmuCore/GS", "accurate_blending_unit",
                  {"Minimum": "0", "Basic": "1", "Medium": "2", "High": "3", "Full": "4", "Maximum": "5"}),
        "anisotropy": ("Anisotropic filtering", "EmuCore/GS", "MaxAnisotropy",
                       {"Off": "0", "2×": "2", "4×": "4", "8×": "8", "16×": "16"}),
        "renderer": ("Graphics renderer", "EmuCore/GS", "Renderer",
                     {"Automatic": "-1", "Vulkan": "14", "OpenGL": "12", "Software": "13"}),
        "readbacks": ("Graphics readbacks", "EmuCore/GS", "HWDownloadMode",
                      {"Accurate": "0", "Unsynchronised": "3", "Disabled": "4"}),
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
    "psx": {
        "scale": ("Internal resolution", "Beetle PSX HW", "beetle_psx_hw_internal_resolution",
                  {"1×": "1x(native)", "2×": "2x", "4×": "4x", "8×": "8x"}),
        "geometry": ("Reduce polygon wobble", "Beetle PSX HW", "beetle_psx_hw_pgxp_mode",
                     {"Off": "disabled", "On": "memory only"}),
    },
    "nds": {
        "screenLayout": ("Screen layout", "melonDS", "melonds_screen_layout",
                         {"Stacked": "Top/Bottom", "Side by side": "Left/Right",
                          "Larger top screen": "Hybrid Top", "Top screen only": "Top Only"}),
    },
    "dreamcast": {
        "scale": ("Internal resolution", "Flycast", "reicast_internal_resolution",
                  {"1×": "640x480", "2×": "1280x960", "3×": "1920x1440"}),
        "widescreen": ("Widescreen", "Flycast", "reicast_widescreen_hack", {"Off": "disabled", "On": "enabled"}),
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
    "filter": ("TV filter", "Arguments", "-tv.filter", {"Off": "0", "Composite": "3", "S-Video": "2"}),
}

DEFAULTS = {"ps2": {"blend": "Basic"}}

# Fixed render targets are separate from examples for systems with variable
# game video modes. The examples show the scale at the given native size.
FIXED_RENDER_SIZES = {"gamecube": (640, 528), "wii": (640, 528), "3ds": (400, 240)}
EXAMPLE_RENDER_SIZES = {
    "psx": (320, 240),
    "ps2": (640, 448),
    "ps3": (1280, 720),
    "xbox": (640, 480),
    "switch": (1280, 720),
    "switch2": (1280, 720),
}
FRACTIONAL_SCALES = {"½×": Fraction(1, 2), "¾×": Fraction(3, 4)}

HELP = {
    "scale": "Higher resolutions sharpen 3D graphics and put more load on the graphics processor.",
    "aspect": "Changes the shape of the picture. Use the original shape to avoid stretching.",
    "blend": "Increase accuracy if shadows, smoke or transparency look wrong. Higher levels can slow the game.",
    "anisotropy": "Keeps textures sharper at an angle, especially roads and floors.",
    "renderer": "Switch graphics APIs to troubleshoot glitches. Software uses the CPU and renders at native resolution.",
    "readbacks": "Reducing readback accuracy can improve speed. Some games lose effects or show corrupt graphics.",
    "integerScale": "Uses whole-number scaling for even pixels. May leave more space around the picture.",
    "smooth": "Softens pixel edges when the picture is scaled.",
    "output": "Sets the size of the picture sent to the console display.",
    "cache": "Keeps compiled shaders on disk to reduce stutter in later sessions.",
    "buffers": "Restores effects missing in some games. Can reduce performance.",
    "vsync": "Matches frames to the display to reduce tearing.",
    "filter": "Changes the picture to resemble a composite or S-Video signal.",
    "screenLayout": "Arrange both screens for your display. Top screen only hides the touch screen.",
    "geometry": "Steadies 3D edges. Turn it off if you see rendering errors.",
    "widescreen": "Extends the visible scene. Some games show glitches at the edges.",
}


def resolution_labels(system: str, key: str, choices: dict[str, str]) -> tuple[dict[str, str], str]:
    if (system, key) in (("ps5", "output"), ("dreamcast", "scale"), ("psp", "scale")):
        return {label: f"{label} ({pixels.replace('x', '×')})"
                for label, pixels in choices.items() if pixels}, ""
    if key != "scale":
        return {}, ""
    size = FIXED_RENDER_SIZES.get(system) or EXAMPLE_RENDER_SIZES.get(system)
    if not size:
        return {}, ""
    width, height = size
    example = system in EXAMPLE_RENDER_SIZES
    marker = "≈" if example else ""
    labels = {}
    for label in choices:
        if label in FRACTIONAL_SCALES:
            scale = FRACTIONAL_SCALES[label]
        else:
            scale = Fraction(int(label[:-1]), 100 if label.endswith("%") else 1)
        labels[label] = f"{label} ({marker}{int(width * scale)}×{int(height * scale)})"
    if example:
        return labels, f"Examples use {width}×{height} native. Actual dimensions vary by game and video mode."
    if system == "3ds":
        return labels, "Dimensions are for the top screen. Higher resolutions need more graphics power."
    return labels, ""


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


def settings(paths, system: str, game_id: str, action="", scope="game", value=None) -> list[dict]:
    if system not in OPTIONS or scope not in ("game", "system"):
        if action:
            raise ProviderError("No settings for this game.")
        return []
    base = paths.config / "emulators" / (system + ".json")
    game = profile_path(paths, game_id)
    defaults = {k: next(iter(row[3])) for k, row in OPTIONS[system].items()}
    defaults.update(DEFAULTS.get(system, {}))
    inherited = defaults | read_profile(base, system) if scope == "game" else defaults
    path = game if scope == "game" else base
    own = read_profile(path, system)
    if action == "reset":
        own = {}
    elif action:
        if action not in OPTIONS[system]:
            raise ProviderError("Unknown emulator option.")
        choices = list(OPTIONS[system][action][3])
        if value is None:
            current = own.get(action, inherited[action])
            value = choices[(choices.index(current) + 1) % len(choices)]
        if not isinstance(value, str) or value not in choices:
            raise ProviderError("Unknown value for this game setting.")
        own[action] = value
    if action:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(own))
        tmp.replace(path)
    rows = []
    for key, (title, _, _, choices) in OPTIONS[system].items():
        labels, hint = resolution_labels(system, key, choices)
        row = {"key": key, "title": title, "value": own.get(key, inherited[key]),
               "choices": list(choices), "help": hint or HELP.get(key, "")}
        if labels:
            row["choiceLabels"] = labels
        rows.append(row)
    return rows


def sections(paths, system: str, game_id: str) -> dict:
    return sections_for_values(system, choice_values(settings(paths, system, game_id)))


def choice_values(rows: list[dict]) -> dict[str, str]:
    return {row["key"]: row["value"] for row in rows}


def sections_for_values(system: str, values: dict[str, str]) -> dict:
    result = {}
    for option, value in values.items():
        _, section, key, choices = OPTIONS[system][option]
        fields = result.setdefault(section, {})
        fields[key] = choices[value]
        if system in ("switch", "3ds", "switch2"):
            fields[key + "\\default"] = "false"
    return result


# PCSX2 2.8.2 Graphics hotkeys. This order includes modes the Guide omits.
PCSX2_ASPECT_CYCLE = ("Stretch", "Automatic", "4:3", "16:9", "10:7")
STELLA_FILTER_EVENTS = {"Off": "VidmodeStd", "S-Video": "VidmodeSVideo", "Composite": "VidModeComposite"}
STELLA_FILTER_KEYS = {value: str(index) for index, value in enumerate(STELLA_FILTER_EVENTS, 1)}
RETROARCH_LIVE_CORE_OPTIONS = {
    "dreamcast": {"scale", "widescreen"},
    "gamecube": {"scale"},
    "nds": {"screenLayout"},
    "psp": {"scale"},
    "psx": {"scale", "geometry"},
    "wii": {"scale"},
}


def resume_options(system: str, active: dict[str, str], driver: str = "") -> set[str]:
    if driver == "retroarch":
        supported = set(RETROARCH_VIDEO) | RETROARCH_LIVE_CORE_OPTIONS.get(system, set())
    elif driver == "stella":
        supported = {"filter"}
    elif system == "ps2":
        supported = {"aspect"} if active.get("renderer") == "Software" else {"aspect", "scale"}
    else:
        return set()
    return supported.intersection(active)


def pcsx2_live_keys(key: str, active: str, selected: str) -> list[str]:
    if key == "aspect":
        presses = (PCSX2_ASPECT_CYCLE.index(selected) - PCSX2_ASPECT_CYCLE.index(active)) % len(PCSX2_ASPECT_CYCLE)
        return ["F24"] * presses
    if key == "scale":
        delta = int(selected.removesuffix("×")) - int(active.removesuffix("×"))
        return ["F22" if delta > 0 else "F23"] * abs(delta)
    return []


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
