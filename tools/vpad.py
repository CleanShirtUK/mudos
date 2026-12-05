#!/usr/bin/env python3
"""Virtual Xbox 360 controller for testing the console without hands on a pad.

Run as root (it needs /dev/uinput); then write commands to the FIFO:

    sudo systemd-run --unit=mudos-vpad python3 tools/vpad.py
    echo "A" > /run/mudos-vpad              # tap A
    echo "Down Down A" > /run/mudos-vpad    # several taps
    echo "hold:Guide:1.2" > /run/mudos-vpad # hold for 1.2 s
    echo "stick:L:20000:-8000:0.5" > /run/mudos-vpad  # push a stick for 0.5 s (+y is up)

Names: A B X Y LB RB LT RT Start Back Guide L3 R3 Up Down Left Right
The device mimics the kernel xpad driver, so SDL maps it like a real pad.
"""
import os
import stat
import sys
import time

from evdev import AbsInfo, UInput, ecodes as e

FIFO = "/run/mudos-vpad"
BUTTONS = {"A": e.BTN_SOUTH, "B": e.BTN_EAST, "X": e.BTN_NORTH, "Y": e.BTN_WEST,
           "LB": e.BTN_TL, "RB": e.BTN_TR, "Back": e.BTN_SELECT, "Start": e.BTN_START,
           "Guide": e.BTN_MODE, "L3": e.BTN_THUMBL, "R3": e.BTN_THUMBR}
HAT = {"Up": (e.ABS_HAT0Y, -1), "Down": (e.ABS_HAT0Y, 1), "Left": (e.ABS_HAT0X, -1),
       "Right": (e.ABS_HAT0X, 1)}
TRIGGERS = {"LT": e.ABS_Z, "RT": e.ABS_RZ}


def make_device() -> UInput:
    stick = AbsInfo(0, -32768, 32767, 16, 128, 0)
    trigger = AbsInfo(0, 0, 255, 0, 0, 0)
    hat = AbsInfo(0, -1, 1, 0, 0, 0)
    caps = {
        e.EV_KEY: list(BUTTONS.values()),
        e.EV_ABS: [(e.ABS_X, stick), (e.ABS_Y, stick), (e.ABS_RX, stick), (e.ABS_RY, stick),
                   (e.ABS_Z, trigger), (e.ABS_RZ, trigger), (e.ABS_HAT0X, hat), (e.ABS_HAT0Y, hat)],
    }
    return UInput(caps, name="Microsoft X-Box 360 pad", vendor=0x045E, product=0x028E,
                  version=0x110, bustype=e.BUS_USB)


def press(ui: UInput, name: str, held: float = 0.08) -> None:
    if name in BUTTONS:
        ui.write(e.EV_KEY, BUTTONS[name], 1); ui.syn(); time.sleep(held)
        ui.write(e.EV_KEY, BUTTONS[name], 0); ui.syn()
    elif name in HAT:
        axis, value = HAT[name]
        ui.write(e.EV_ABS, axis, value); ui.syn(); time.sleep(held)
        ui.write(e.EV_ABS, axis, 0); ui.syn()
    elif name in TRIGGERS:
        ui.write(e.EV_ABS, TRIGGERS[name], 255); ui.syn(); time.sleep(held)
        ui.write(e.EV_ABS, TRIGGERS[name], 0); ui.syn()
    else:
        print(f"unknown button: {name}", file=sys.stderr, flush=True)


def main() -> None:
    if os.path.exists(FIFO) and not stat.S_ISFIFO(os.stat(FIFO).st_mode):
        os.unlink(FIFO)
    if not os.path.exists(FIFO):
        os.mkfifo(FIFO, 0o620)
    ui = make_device()
    print(f"virtual pad ready: {ui.device.path}; commands on {FIFO}", flush=True)
    while True:
        with open(FIFO) as fifo:
            for line in fifo:
                for token in line.split():
                    if token.startswith("hold:"):
                        _, name, seconds = token.split(":")
                        press(ui, name, float(seconds))
                    elif token.startswith("stick:"):
                        _, side, x, y, seconds = token.split(":")
                        ax, ay = (e.ABS_X, e.ABS_Y) if side == "L" else (e.ABS_RX, e.ABS_RY)
                        # evdev's Y axis points up on xpad; SDL inverts it.
                        ui.write(e.EV_ABS, ax, int(x)); ui.write(e.EV_ABS, ay, -int(y)); ui.syn()
                        time.sleep(float(seconds))
                        ui.write(e.EV_ABS, ax, 0); ui.write(e.EV_ABS, ay, 0); ui.syn()
                    elif token.startswith("wait:"):
                        time.sleep(float(token.split(":")[1]))
                    else:
                        press(ui, token)
                    time.sleep(0.12)
                # Tell the caller the whole line has been played.
                with open(FIFO + ".done", "w") as done:
                    done.write(line)


if __name__ == "__main__":
    main()
