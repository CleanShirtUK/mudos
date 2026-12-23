#!/usr/bin/env python3
"""A virtual Xbox 360 pad through /dev/uinput, with no dependencies (the
images have no python-evdev; tools/vpad.py needs it). For testing on a
console without hands on a pad. Run as root; it reads lines from
/run/vpad.fifo:

    a b down guide:1.2     taps (name:seconds holds), 0.35 s apart
    +guide rx=30000        hold Guide; push the right stick (x y rx ry)
    rx=0 -guide            centre the stick; let Guide go
    sleep 2                wait (seconds)
    quit                   remove the device

Names: a b x y lb rb select start guide l3 r3 up down left right lt rt.
It shows up as "Microsoft X-Box 360 pad" (045e:028e, no USB parent) and
takes a player slot (player 1 in Kyty games): quit it when done."""
import fcntl, os, struct, sys, time

UI_SET_EVBIT, UI_SET_KEYBIT, UI_SET_ABSBIT = 0x40045564, 0x40045565, 0x40045567
UI_DEV_CREATE, UI_DEV_DESTROY = 0x5501, 0x5502
EV_SYN, EV_KEY, EV_ABS = 0, 1, 3
BTN = {"a": 0x130, "b": 0x131, "x": 0x133, "y": 0x134, "lb": 0x136, "rb": 0x137,
       "select": 0x13a, "start": 0x13b, "guide": 0x13c, "l3": 0x13d, "r3": 0x13e}
ABS_X, ABS_Y, ABS_Z, ABS_RX, ABS_RY, ABS_RZ, ABS_HAT0X, ABS_HAT0Y = 0, 1, 2, 3, 4, 5, 0x10, 0x11
DPAD = {"up": (ABS_HAT0Y, -1), "down": (ABS_HAT0Y, 1), "left": (ABS_HAT0X, -1), "right": (ABS_HAT0X, 1)}
FIFO = os.environ.get("VPAD_FIFO", "/run/vpad.fifo")   # e.g. /run/user/1000/vpad.fifo as mudos

fd = os.open("/dev/uinput", os.O_WRONLY | os.O_NONBLOCK)
fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
fcntl.ioctl(fd, UI_SET_EVBIT, EV_ABS)
for code in BTN.values():
    fcntl.ioctl(fd, UI_SET_KEYBIT, code)
axes = {ABS_X: (-32768, 32767), ABS_Y: (-32768, 32767), ABS_RX: (-32768, 32767), ABS_RY: (-32768, 32767),
        ABS_Z: (0, 255), ABS_RZ: (0, 255), ABS_HAT0X: (-1, 1), ABS_HAT0Y: (-1, 1)}
absmax, absmin = [0] * 64, [0] * 64
for code, (lo, hi) in axes.items():
    fcntl.ioctl(fd, UI_SET_ABSBIT, code)
    absmin[code], absmax[code] = lo, hi
# struct uinput_user_dev: name[80], input_id (4 x u16), ff_effects_max u32, absmax/min/fuzz/flat [64] s32
name = b"Microsoft X-Box 360 pad".ljust(80, b"\0")
dev = name + struct.pack("<HHHHI", 0x03, 0x045e, 0x028e, 0x0110, 0)
dev += struct.pack("<64i", *absmax) + struct.pack("<64i", *absmin) + struct.pack("<64i", *[0] * 64) + struct.pack("<64i", *[0] * 64)
os.write(fd, dev)
fcntl.ioctl(fd, UI_DEV_CREATE)
time.sleep(1.0)


def emit(etype, code, value):
    t = time.time()
    os.write(fd, struct.pack("llHHi", int(t), int((t % 1) * 1e6), etype, code, value))


def syn():
    emit(EV_SYN, 0, 0)


TRIGGERS = {"lt": ABS_Z, "rt": ABS_RZ}


def press(name, hold=0.08):
    if name in TRIGGERS:                        # a full pull and let go
        emit(EV_ABS, TRIGGERS[name], 255); syn(); time.sleep(hold)
        emit(EV_ABS, TRIGGERS[name], 0); syn()
    elif name in DPAD:
        axis, v = DPAD[name]
        emit(EV_ABS, axis, v); syn(); time.sleep(hold)
        emit(EV_ABS, axis, 0); syn()
    else:
        emit(EV_KEY, BTN[name], 1); syn(); time.sleep(hold)
        emit(EV_KEY, BTN[name], 0); syn()


if os.path.exists(FIFO):
    os.unlink(FIFO)
os.mkfifo(FIFO, 0o600)
print("ready", flush=True)
while True:
    with open(FIFO) as fh:
        for line in fh:
            words = line.split()
            if not words:
                continue
            if words[0] == "quit":
                fcntl.ioctl(fd, UI_DEV_DESTROY)
                sys.exit(0)
            if words[0] == "sleep":
                time.sleep(float(words[1]))
                continue
            it = iter(words)
            for w in it:
                if w == "sleep":
                    time.sleep(float(next(it, "0")))
                    continue
                if w[0] in "+-" and w[1:] in BTN:      # +guide holds, -guide lets go
                    emit(EV_KEY, BTN[w[1:]], 1 if w[0] == "+" else 0); syn(); time.sleep(0.05)
                    continue
                if "=" in w:                             # rx=20000 moves a stick axis
                    k, _, v = w.partition("=")
                    emit(EV_ABS, {"x": ABS_X, "y": ABS_Y, "rx": ABS_RX, "ry": ABS_RY}[k], int(v)); syn(); time.sleep(0.05)
                    continue
                b, _, h = w.partition(":")
                if b not in BTN and b not in DPAD and b not in TRIGGERS:
                    print("unknown", b, flush=True)
                    continue
                press(b, float(h) if h else 0.08)
                time.sleep(0.35)
