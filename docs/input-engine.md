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
| (pointer) | keyboard-and-mouse mode, the Guide's quick pointer and launchers' sign-in windows: the engine is in `shell` mode and the shell drives gamescope's pointer and keys itself | a neutral pad, and the shell's pointer and keys |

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
  toggled) and ratcheting; trackpad regions (as buttons or a touch grid); a
  trackpad as one button (touch and click); touch menus (a grid) and radial
  menus on a trackpad or stick, which the shell draws over the game while
  they are open (`{"t":"menu"}` events, `shell/qml/LayoutMenu.qml`).
* **Activators:** regular press, start press (a tap as it goes down), soft
  press (as the press), long press, double press, release, chords of two
  pad buttons, turbo; outputs are pad buttons and axes (a stick pushed all
  the way), keys, mouse buttons and wheel, layer and action-set switches.
* **Action sets** (a whole controller each, switched by a button) and
  **action layers** over them: held, toggled, or turned on and off; Steam's
  mode shifts are held layers of the one source.
* **Haptics:** trackpad ticks for scroll and region crossings, a click on
  trackpad press, and game rumble passed through to the pad.

A layout is JSON, the `layout` of a game's gamepad-mode controller profile:
the daemon keeps it with the game's other controller choices
(`gamepad_profiles.py`, checked by `input_layouts.py`), the shell sends it to
the engine when the game's profile applies (`{"t":"layout"}`), and the engine
plays it (`inputd/src/layout.rs`, whose header documents the format). Anything
a layout leaves out plays as the pad itself: buttons, sticks and triggers to
the same ones on the game's pad; back paddles, stick touch and trackpads to
nothing; gyro off. Keyboard-and-mouse profiles stay the shell's to play (the
engine holds the game's pad at rest then).

In the Guide's **Controls** sheet, **Remap gamepad** edits per-game button, trigger, stick and rapid-fire **turbo** mappings on the fly (`GameLayoutEditor.qml`, flushing immediately on exit and resetting empty gamepad-mode layouts cleanly to `default` / plain `gamepad` in `gamepad_profiles.py`). **Gyro, trackpads and paddles** edits gyro aim (right stick or mouse, enable condition, speed), trackpads and L4/L5/R4/R5, and is automatically disabled when the active controller does not report those extras (`!hasExtras`). **Steam layouts** lists the
player's own Steam Input layouts for the game and the Steam Community's, best
rated first. The community's are found with `PublishedFile.QueryFiles` on app
241100 for file type 15 and the key-value tag `app=<appid>`, which Mudos's
patched Aurelia asks for (`builds/common/aurelia`; the upstream release
cannot). The daemon translates a Steam layout (`steam_layouts.py`):
everything above comes across, with the names the layout gives its bindings,
sets and layers; an input Steam leaves unbound does nothing. What is not
played is named when the layout is chosen: Steam's chord activators (the
number naming the chord's button is not documented), mouse regions, 2D
scroll, hotbars, a gyro as a D-pad, and the actions of games made for Steam
Input (only Steam can play those). Of 428 community layouts for 15 popular
games (2026-12-23), 380 play whole.

## Virtual pads for games

One virtual pad per physical pad, in player order, with the Xbox 360 layout
(the one every game and Proton handles), plus one virtual mouse and one
virtual keyboard shared by all pads. So that games show the right button
prompts, the engine writes what each player's pad really is to
`/run/mudos-input/pads.json`, and the launcher tells SDL
(`SDL_GAMECONTROLLERTYPE=0x045E/0x028E=PS5` when player 1 holds a DualSense;
PS4 for other Sony pads, SwitchPro for Nintendo's).

## Failure rules

* The engine never leaves a game without a pad: if it stops, InputPlumber's
  composites are set back to their default targets (its own shutdown path and
  the unit's `ExecStopPost`).
* If the unified gamepad delivers nothing (an unpatched InputPlumber after a
  package update, say), the engine gives that composite back its default
  targets and the shell falls back to SDL.
* A pad InputPlumber does not support is left to it untouched (it is then read
  by the shell with SDL, and by games directly, as today).
