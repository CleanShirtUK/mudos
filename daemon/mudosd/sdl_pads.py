"""The connected pads' SDL mappings without their Guide button.

Run as a program (`python3 sdl_pads.py`): prints one SDL mapping per line,
for SDL_GAMECONTROLLERCONFIG. The daemon runs it in a process of its own,
so SDL is never loaded into mudosd.

Why: on the BC-250, KytyPS5-Native opens its in-game menu on Guide (the
PS/Home button), and the console's own Guide menu opened over it, both at
once. A mapping without "guide:" hides that button from Kyty only; the
console reads the pad itself and keeps it. Kyty's menu still opens with
Share+Options (Back+Start).

With --names it prints each connected pad's SDL name instead, one per line
and in SDL's order (a second pad of the same kind is listed again): RPCS3
binds a player to "<name> <n>", so its pad config needs them.

Pads are not opened (no rumble, no lights): SDL gives the mapping by id.
"""
from __future__ import annotations

import ctypes
import ctypes.util
import os
import sys

SDL_INIT_GAMEPAD = 0x00002000


def strip_guide(mapping: str) -> str:
    """'guid,name,a:b0,guide:b8,...' without its guide entry."""
    parts = mapping.split(",")
    return ",".join(p for i, p in enumerate(parts) if i < 2 or not p.startswith("guide:"))


def _sdl():
    name = ctypes.util.find_library("SDL3") or "libSDL3.so.0"
    sdl = ctypes.CDLL(name)
    sdl.SDL_SetHint.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
    sdl.SDL_Init.argtypes = [ctypes.c_uint32]
    sdl.SDL_Init.restype = ctypes.c_bool
    sdl.SDL_GetGamepads.argtypes = [ctypes.POINTER(ctypes.c_int)]
    sdl.SDL_GetGamepads.restype = ctypes.POINTER(ctypes.c_uint32)
    sdl.SDL_GetGamepadMappingForID.argtypes = [ctypes.c_uint32]
    sdl.SDL_GetGamepadMappingForID.restype = ctypes.c_void_p
    sdl.SDL_GetGamepadNameForID.argtypes = [ctypes.c_uint32]
    sdl.SDL_GetGamepadNameForID.restype = ctypes.c_char_p
    sdl.SDL_free.argtypes = [ctypes.c_void_p]
    # No window or video: only the joystick and gamepad subsystems.
    sdl.SDL_SetHint(b"SDL_JOYSTICK_ALLOW_BACKGROUND_EVENTS", b"1")
    return sdl if sdl.SDL_Init(SDL_INIT_GAMEPAD) else None


def names() -> list[str]:
    sdl = _sdl()
    if sdl is None:
        return []
    count = ctypes.c_int(0)
    ids = sdl.SDL_GetGamepads(ctypes.byref(count))
    try:
        found = [sdl.SDL_GetGamepadNameForID(ids[i]) for i in range(count.value)]
    finally:
        if ids:
            sdl.SDL_free(ids)
        sdl.SDL_Quit()
    return [n.decode("utf-8", "replace") for n in found if n]


def mappings() -> list[str]:
    sdl = _sdl()
    if sdl is None:
        return []
    count = ctypes.c_int(0)
    ids = sdl.SDL_GetGamepads(ctypes.byref(count))
    found: list[str] = []
    try:
        for i in range(count.value):
            raw = sdl.SDL_GetGamepadMappingForID(ids[i])
            if not raw:
                continue
            text = ctypes.string_at(raw).decode("utf-8", "replace")
            sdl.SDL_free(raw)
            line = strip_guide(text)
            if line not in found:
                found.append(line)
    finally:
        if ids:
            sdl.SDL_free(ids)
        sdl.SDL_Quit()
    return found


if __name__ == "__main__":
    try:
        for line in (names() if "--names" in sys.argv[1:] else mappings()):
            print(line)
    except OSError:
        pass        # no SDL3: Kyty keeps its own mappings
    sys.stdout.flush()
    os._exit(0)
