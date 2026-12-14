"""Lightweight SDL3 gamepad reader (via ctypes) for the live Mudos OS Installer.

Translates any SDL3-supported controller (Steam Deck via InputPlumber, Xbox,
DualSense/DS4, Switch Pro, 8BitDo, generic XInput/HID) into clean semantic
actions delivered on the GTK main thread via `GLib.idle_add`:
    "up" | "down" | "left" | "right" | "a" | "b" | "x" | "y" | "start"
Supports hotplugging and analog left-stick navigation with deadzone + repeat.
"""

from __future__ import annotations

import ctypes
import ctypes.util
import threading
import time
from typing import Callable

from gi.repository import GLib

# SDL3 constants (verified against SDL3 3.x ABI)
SDL_INIT_GAMEPAD = 0x00002000
SDL_INIT_EVENTS = 0x00004000

SDL_GAMEPAD_BUTTON_SOUTH = 0   # A / Cross
SDL_GAMEPAD_BUTTON_EAST = 1    # B / Circle
SDL_GAMEPAD_BUTTON_WEST = 2    # X / Square
SDL_GAMEPAD_BUTTON_NORTH = 3   # Y / Triangle
SDL_GAMEPAD_BUTTON_START = 6
SDL_GAMEPAD_BUTTON_DPAD_UP = 11
SDL_GAMEPAD_BUTTON_DPAD_DOWN = 12
SDL_GAMEPAD_BUTTON_DPAD_LEFT = 13
SDL_GAMEPAD_BUTTON_DPAD_RIGHT = 14

SDL_GAMEPAD_AXIS_LEFTX = 0
SDL_GAMEPAD_AXIS_LEFTY = 1

STICK_DEADZONE = 14000
REPEAT_INITIAL = 0.36
REPEAT_RATE = 0.13


class GamepadListener:
    def __init__(
        self,
        on_action: Callable[[str], None],
        on_style: Callable[[str], None] | None = None,
    ) -> None:
        self._on_action = on_action
        self._on_style = on_style
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._sdl = None
        self._last_style = "xbox"

    def start(self) -> bool:
        libname = ctypes.util.find_library("SDL3") or "libSDL3.so.0"
        try:
            sdl = ctypes.CDLL(libname)
        except OSError:
            return False

        sdl.SDL_Init.argtypes = [ctypes.c_uint32]
        sdl.SDL_Init.restype = ctypes.c_bool
        sdl.SDL_Quit.argtypes = []
        sdl.SDL_UpdateGamepads.argtypes = []
        sdl.SDL_PumpEvents.argtypes = []
        sdl.SDL_GetGamepads.argtypes = [ctypes.POINTER(ctypes.c_int)]
        sdl.SDL_GetGamepads.restype = ctypes.POINTER(ctypes.c_uint32)
        sdl.SDL_free.argtypes = [ctypes.c_void_p]
        sdl.SDL_OpenGamepad.argtypes = [ctypes.c_uint32]
        sdl.SDL_OpenGamepad.restype = ctypes.c_void_p
        sdl.SDL_CloseGamepad.argtypes = [ctypes.c_void_p]
        sdl.SDL_GamepadConnected.argtypes = [ctypes.c_void_p]
        sdl.SDL_GamepadConnected.restype = ctypes.c_bool
        sdl.SDL_GetGamepadButton.argtypes = [ctypes.c_void_p, ctypes.c_int]
        sdl.SDL_GetGamepadButton.restype = ctypes.c_bool
        sdl.SDL_GetGamepadAxis.argtypes = [ctypes.c_void_p, ctypes.c_int]
        sdl.SDL_GetGamepadAxis.restype = ctypes.c_int16
        try:
            sdl.SDL_GetGamepadType.argtypes = [ctypes.c_void_p]
            sdl.SDL_GetGamepadType.restype = ctypes.c_int
        except AttributeError:
            pass

        if not sdl.SDL_Init(SDL_INIT_GAMEPAD | SDL_INIT_EVENTS):
            return False

        self._sdl = sdl
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="mudos-installer-pad", daemon=True)
        self._thread.start()
        return True

    def stop(self) -> None:
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.0)

    def _emit(self, action: str) -> None:
        GLib.idle_add(self._on_action, action)

    def _loop(self) -> None:
        sdl = self._sdl
        assert sdl is not None
        opened: dict[int, int] = {}
        prev_btns: dict[str, bool] = {}
        held_since: dict[str, float] = {}
        next_repeat: dict[str, float] = {}
        last_scan = 0.0

        btn_map = {
            "a": SDL_GAMEPAD_BUTTON_SOUTH,
            "b": SDL_GAMEPAD_BUTTON_EAST,
            "x": SDL_GAMEPAD_BUTTON_WEST,
            "y": SDL_GAMEPAD_BUTTON_NORTH,
            "start": SDL_GAMEPAD_BUTTON_START,
            "up": SDL_GAMEPAD_BUTTON_DPAD_UP,
            "down": SDL_GAMEPAD_BUTTON_DPAD_DOWN,
            "left": SDL_GAMEPAD_BUTTON_DPAD_LEFT,
            "right": SDL_GAMEPAD_BUTTON_DPAD_RIGHT,
        }
        repeatable = {"up", "down", "left", "right"}

        try:
            while not self._stop.is_set():
                now = time.monotonic()
                # SDL3 only notices controllers connected after start-up while
                # it processes events (udev/hidraw hotplug): without this, a pad
                # plugged in or paired after boot never appears.
                sdl.SDL_PumpEvents()
                sdl.SDL_UpdateGamepads()

                # Rescan for hotplugged controllers every 1s
                if now - last_scan >= 1.0:
                    last_scan = now
                    count = ctypes.c_int(0)
                    ptr = sdl.SDL_GetGamepads(ctypes.byref(count))
                    current_ids = set()
                    if ptr:
                        for i in range(count.value):
                            jid = int(ptr[i])
                            current_ids.add(jid)
                            if jid not in opened:
                                handle = sdl.SDL_OpenGamepad(jid)
                                if handle:
                                    opened[jid] = handle
                                    self._check_style(handle)
                        sdl.SDL_free(ptr)
                    for dead in [jid for jid, h in opened.items() if jid not in current_ids or not sdl.SDL_GamepadConnected(h)]:
                        sdl.SDL_CloseGamepad(opened.pop(dead))

                # Aggregate active state across all connected controllers
                active: dict[str, bool] = {k: False for k in btn_map}
                for handle in opened.values():
                    for name, code in btn_map.items():
                        if sdl.SDL_GetGamepadButton(handle, code):
                            active[name] = True
                    lx = int(sdl.SDL_GetGamepadAxis(handle, SDL_GAMEPAD_AXIS_LEFTX))
                    ly = int(sdl.SDL_GetGamepadAxis(handle, SDL_GAMEPAD_AXIS_LEFTY))
                    if lx < -STICK_DEADZONE:
                        active["left"] = True
                    elif lx > STICK_DEADZONE:
                        active["right"] = True
                    if ly < -STICK_DEADZONE:
                        active["up"] = True
                    elif ly > STICK_DEADZONE:
                        active["down"] = True

                for name, is_down in active.items():
                    was_down = prev_btns.get(name, False)
                    if is_down and not was_down:
                        self._emit(name)
                        held_since[name] = now
                        next_repeat[name] = now + REPEAT_INITIAL
                    elif is_down and name in repeatable and now >= next_repeat.get(name, 1e18):
                        self._emit(name)
                        next_repeat[name] = now + REPEAT_RATE
                    elif not is_down:
                        held_since.pop(name, None)
                        next_repeat.pop(name, None)
                    prev_btns[name] = is_down

                time.sleep(0.016)
        finally:
            for h in opened.values():
                sdl.SDL_CloseGamepad(h)
            sdl.SDL_Quit()

    def _check_style(self, handle: int) -> None:
        if not self._sdl or not self._on_style or not hasattr(self._sdl, "SDL_GetGamepadType"):
            return
        try:
            gtype = int(self._sdl.SDL_GetGamepadType(handle))
        except Exception:  # noqa: BLE001
            return
        # SDL3 SDL_GamepadType: 0 unknown, 1 standard, 2 Xbox 360, 3 Xbox One/
        # Series, 4..6 PS3/PS4/PS5, 7..10 Switch Pro / Joy-Cons. (This said
        # 3..5 = PlayStation, so an Xbox Series pad got PlayStation glyphs.)
        if gtype in (4, 5, 6):
            style = "playstation"
        elif gtype in (7, 8, 9, 10):
            style = "nintendo"
        else:
            style = "xbox"
        if style != self._last_style:
            self._last_style = style
            GLib.idle_add(self._on_style, style)
