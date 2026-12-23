# Input engine (mudos-inputd)

Mudos owns every controller on a console, the way Steam Input does on SteamOS:
one program reads the physical pads, and games only ever see the virtual
devices it makes. That is what lets the on-screen keyboard, the pointer and the
Guide overlay take a pad without the game also acting on it, and what lets a
layout pass gyro, trackpads and back paddles to any game.

## Pieces

```text
physical pads ─► InputPlumber ─► unified gamepad (UHID, one per pad)
                 (patched,        full state: sticks, triggers, every button,
                  owns + hides    paddles, stick touch, trackpads, gyro, accel
                  the devices)          │
                                        ▼
                               mudos-inputd (Rust)
                     layout engine per pad, mode, haptics, players
                    ┌──────────────┬─────────┴────┬──────────────┐
                    ▼              ▼              ▼              ▼
            virtual pad(s)   virtual mouse   virtual keyboard   shell socket
            (uinput, games)  (uinput)        (uinput)           (mudos-shell)
```

* **InputPlumber** (builds/common/inputplumber, patched) owns the hardware on
  every console build. The engine turns on `ManageAllDevices` and sets each
  composite device's targets to `unified-gamepad` only, so no other virtual pad
  exists for a game to find.
* **mudos-inputd** is a system service running as its own user,
  `mudos-input`, in the `inputplumber` group (InputPlumber's polkit rule). Only
  that user can open the unified gamepads (udev: owner `mudos-input`, 0600), so
  a game running as `mudos` cannot read a pad around the engine. It makes the
  game-facing devices with `/dev/uinput`. No part of it runs as root.
* **mudos-shell** stops reading pads with SDL. It connects to the engine's
  socket and gets every pad's input from there; it asks the engine which mode
  to be in. When the socket is absent (no engine, or InputPlumber not running)
  it falls back to reading pads with SDL, as it does today.

## Modes

The engine routes each pad's input to exactly one consumer:

| Mode | Who gets the pad | Games see |
|---|---|---|
| `game` | the game, through the game's layout | the virtual pad / mouse / keyboard |
| `shell` | mudos-shell: its UI, the on-screen keyboard, the Guide overlay | a neutral pad (centred sticks, nothing pressed) |
| `pointer` | the engine drives the virtual mouse and keys (sign-in windows, desktop apps); the shell gets the Guide button and the keyboard button | only the mouse and keyboard |

The shell sets the mode. Opening the on-screen keyboard or the Guide always
switches to `shell`, whatever is running, and closing it restores the previous
mode. On switching, every held output is released first, so nothing is left
pressed in the game. The Guide button and the Quick Access button always go to
the shell, in every mode.

## Layouts

A layout says what each physical input does in a game. The engine plays it on
every frame of input (the unified gamepad reports at the pad's own rate,
125–1000 Hz):

* **Sources:** both sticks, triggers, D-pad, face buttons, bumpers, back
  paddles, stick clicks and touch, both trackpads (touch, click, position),
  gyro (with the accelerometer for gravity), Start, Select.
* **Modes per source** (the Steam Input set we play): buttons; D-pad;
  joystick (move / camera, with deadzones and curves); mouse (joystick mouse,
  trackpad as mouse, relative or absolute); scroll wheel; flick stick; gyro to
  mouse, gyro to joystick (camera or deflection), with an enable condition
  (always, while touching a trackpad or stick, or while a button is held, or
  toggled) and ratcheting; trackpad regions (as buttons or a touch grid).
* **Activators:** regular press, long press, double press, release, chords,
  turbo; outputs are pad buttons and axes, keys, mouse buttons and wheel, and
  layer switches.
* **Action layers** (Steam's action sets and layers): held or toggled.
* **Haptics:** trackpad ticks for scroll and region crossings, a click on
  trackpad press, and game rumble passed through to the pad.

Layouts are stored as TOML (`~/.config/mudos/layouts/`), with a default for
each pad family and one per game. Steam community layouts
(`PublishedFile.QueryFiles`, app 241100, file type 15, kv tag `app=<appid>`,
through Aurelia) are translated into this format by the daemon
(`steam_layouts.py`), with a report of anything we do not play.

## Virtual pads for games

One virtual pad per physical pad, in player order, with the Xbox 360 layout
(the one every game and Proton handles), plus one virtual mouse and one
virtual keyboard shared by all pads. So that games show the right button
prompts, the launcher tells SDL what each virtual pad really is
(`SDL_GAMECONTROLLERTYPE=<vid>/<pid>=PS5,...` for a DualSense, etc.).

## Failure rules

* The engine never leaves a game without a pad: if it stops, InputPlumber's
  composites are set back to their default targets (its own shutdown path and
  the unit's `ExecStopPost`).
* If the unified gamepad delivers nothing (an unpatched InputPlumber after a
  package update, say), the engine gives that composite back its default
  targets and the shell falls back to SDL.
* A pad InputPlumber does not support is left to it untouched (it is then read
  by the shell with SDL, and by games directly, as today).
