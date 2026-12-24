#!/usr/bin/env python3
"""Make the console's own sounds (docs/ui-sounds.md) from nothing but this file.

  tools/make_ui_sounds.py                 write every sound of every theme
  tools/make_ui_sounds.py move confirm    only these ids (all their variants)
  tools/make_ui_sounds.py --out DIR       somewhere else (DIR/<theme>/sounds/...)
  tools/make_ui_sounds.py --list          length, level and peak of each

Standard library only, and the same file every time: the noise is seeded by
the sound's own name. Nothing here runs on the console, which only plays the
WAV files.

Everything is in D (D E F# A B, no semitones, so any two sounds that overlap
still agree) and made of five materials:
  glass   a struck glass: partials that are not a harmonic series, each with
          its own decay, each a slightly detuned pair so that it shimmers
  metal   the same for a small steel plate (Blades)
  drop    a droplet: a bubble's pitch rises as it dies away
  breath  noise through a moving band-pass: water and air, or a brushed blade
  body    a low, dull thump under a contact
`glass` and `metal` turn down partials above 2 kHz, where a television's
speakers are at their most tiring.

Each sound() line gives the length and how loud it is: the K-weighted level of
its loudest 100 ms (loudness as BS.1770 hears it, but over a time that suits a
click).
"""
import argparse
import math
import random
import re
import struct
import sys
import wave
from array import array
from pathlib import Path

RATE = 48000
THEMES = Path(__file__).resolve().parents[1] / "shell" / "themes"
# Sounds someone made by hand instead, as "<theme>/<id>" (every variant and the
# short version with it): never written over here, nor compared with the recipe.
REPLACED = set()
PEAK = 10 ** (-6.5 / 20)     # the brief: at or under -6 dBFS

# D major, no fourth or seventh.
D3, A3, D4, E4, FS4, A4, B4 = 146.83, 220.0, 293.66, 329.63, 369.99, 440.0, 493.88
D5, E5, FS5, A5, B5, D6, E6, FS6, A6 = 587.33, 659.26, 739.99, 880.0, 987.77, 1174.66, 1318.51, 1479.98, 1760.0

GLASS = [(1, 1, 1), (2.32, .30, .50), (4.25, .11, .28), (6.63, .04, .16)]          # ratio, level, decay
BOWL = [(1, 1, 1), (2.01, .22, .7), (2.83, .16, .5), (5.18, .05, .25)]            # softer, for swells
PLATE = [(1, 1, 1), (1.52, .55, .7), (2.44, .38, .5), (3.31, .22, .36), (4.73, .12, .25)]


class Sound:
    """Samples being mixed: `at` and `length` in seconds, `pan` -1 left .. 1 right."""

    def __init__(self, name, seconds, stereo=False):
        self.name, self.n, self.stereo = name, round(seconds * RATE), stereo
        self.ch = [[0.0] * self.n for _ in range(2 if stereo else 1)]
        # Variants, and the two directions of a sweep, share their noise: they
        # differ only in what the recipe changes.
        self.rng = random.Random("mudos " + re.sub("-([123]|left|right)$", "", name))

    def add(self, samples, at, pan=0.0):
        """`pan`: a number, or (from, to) to travel while it sounds."""
        start = round(at * RATE)
        count = min(len(samples), self.n - start)
        if not self.stereo:
            ch = self.ch[0]
            for i in range(count):
                ch[start + i] += samples[i]
            return
        a, b = pan if isinstance(pan, tuple) else (pan, pan)
        left, right = self.ch
        for i in range(count):
            p = (a + (b - a) * i / max(1, count - 1) + 1) * math.pi / 4
            left[start + i] += samples[i] * math.cos(p) * 1.414
            right[start + i] += samples[i] * math.sin(p) * 1.414

    # ---- materials ---------------------------------------------------------------
    def struck(self, partials, freq, decay, level=1.0, at=0.0, pan=0.0, attack=.0015, shimmer=.0012, bright=1.0):
        """`decay`: seconds for the lowest partial to fall by 60 dB."""
        out = [0.0] * max(1, min(self.n - round(at * RATE), round(decay * 1.1 * RATE)))
        for k, (ratio, amount, life) in enumerate(partials):
            f = freq * ratio
            if f > 12000:
                continue
            amount *= level * (bright if k else 1)
            if f > 2000:
                amount *= (2000 / f) ** 1.5
            for side in (-1, 1):
                w = 2 * math.pi * f * (1 + side * shimmer * (1 + .3 * k)) / RATE
                z, turn = complex(amount / 2, 0), math.e ** complex(-6.91 / (decay * life * RATE), w)
                for i in range(len(out)):
                    out[i] += z.imag
                    z *= turn
        ramp(out, attack)
        self.add(out, at, pan)

    def glass(self, freq, decay, level=1.0, at=0.0, pan=0.0, **more):
        self.struck(GLASS, freq, decay, level, at, pan, **more)

    def metal(self, freq, decay, level=1.0, at=0.0, pan=0.0, **more):
        self.struck(PLATE, freq, decay, level, at, pan, **{"shimmer": .003, "attack": .001, **more})

    def drop(self, freq, decay, level=1.0, at=0.0, pan=0.0, rise=.35, attack=.002):
        """The pitch goes from `freq` to freq * (1 + rise) over the decay."""
        n = max(1, min(self.n - round(at * RATE), round(decay * RATE)))
        out, phase = [0.0] * n, 0.0
        for i in range(n):
            t = i / (decay * RATE)
            env = math.exp(-6.91 * t)
            out[i] = level * env * (math.sin(phase) + .12 * env * math.sin(2.76 * phase))
            phase += 2 * math.pi * freq * (1 + rise * (1 - (1 - t) ** 2)) / RATE
        ramp(out, attack)
        self.add(out, at, pan)

    def breath(self, start, end, seconds, level=1.0, at=0.0, pan=0.0, width=.8, peak=.3, curve=2.0):
        """Noise in a band moving from `start` to `end` Hz; loudest `peak` of the way through."""
        n = max(1, min(self.n - round(at * RATE), round(seconds * RATE)))
        out, low, band, low2, band2 = [0.0] * n, 0.0, 0.0, 0.0, 0.0
        for i in range(n):
            t = i / n
            f = 2 * math.sin(math.pi * start * (end / start) ** t / RATE)
            low += f * band                                  # two state-variable filters in a row
            band += f * (self.rng.uniform(-1, 1) - low - width * band)
            low2 += f * band2
            band2 += f * (band - low2 - width * band2)
            env = (math.sin(math.pi / 2 * t / peak) if t < peak else math.cos(math.pi / 2 * (t - peak) / (1 - peak)))
            out[i] = 3 * level * band2 * width * width * max(0.0, env) ** curve
        self.add(out, at, pan)

    def body(self, freq, decay, level=1.0, at=0.0, pan=0.0):
        self.drop(freq * 1.5, decay, level, at, pan, rise=-.34, attack=.0015)

    def swell(self, freq, seconds, level=1.0, at=0.0, pan=0.0, peak=.6):
        """A bowed glass: comes up and goes, no strike."""
        n = max(1, min(self.n - round(at * RATE), round(seconds * RATE)))
        out = [0.0] * n
        for ratio, amount, _ in BOWL[:3]:
            for side in (-1, 1):
                w = 2 * math.pi * freq * ratio * (1 + side * .0014) / RATE
                for i in range(n):
                    out[i] += level * amount / 2 * math.sin(w * i)
        for i in range(n):
            t = i / n
            out[i] *= math.sin(math.pi / 2 * (t / peak if t < peak else (1 - t) / (1 - peak))) ** 2
        self.add(out, at, pan)

    def space(self, amount=.22):
        """A small room of glass: a few early reflections, darker than the sound, and no tail."""
        taps = [(.0113, 1), (.0191, -.8), (.0297, .6), (.0433, -.42)]
        dry = [list(c) for c in self.ch]
        for c, out in enumerate(self.ch):
            source = dry[c]
            if self.stereo:                                  # the far wall answers from the other side
                source = [.35 * a + .65 * b for a, b in zip(dry[c], dry[1 - c])]
            soft, smooth = [0.0] * self.n, 0.0
            for i, v in enumerate(source):
                smooth += .25 * (v - smooth)
                soft[i] = smooth
            for seconds, gain in taps:
                d = round(seconds * (1 + .07 * c) * RATE)
                g = gain * amount
                for i in range(d, self.n):
                    out[i] += g * soft[i - d]

    # ---- finishing ---------------------------------------------------------------
    def finish(self, level, fade=.25, loop=False):
        """No DC, an end at silence, the wanted level; returns 16-bit samples, interleaved."""
        for c, x in enumerate(self.ch):
            if not loop:
                last_in = last_out = 0.0
                for i, v in enumerate(x):                    # 40 Hz high-pass
                    last_out = .99478 * (last_out + v - last_in)
                    last_in = v
                    x[i] = last_out
                n = round(self.n * fade)
                for i in range(n):
                    x[self.n - 1 - i] *= math.sin(math.pi / 2 * i / n) ** 2
                # What is left of a mean, taken out where the sound is, so both ends stay at zero.
                size = sum(map(abs, x)) or 1
                mean = sum(x) / size
                self.ch[c] = [v - mean * abs(v) for v in x]
        gain = 10 ** ((level - level_of(self.ch)) / 20)
        top = max(max(map(abs, x)) for x in self.ch) * gain
        if top > PEAK:
            raise SystemExit(f"{self.name}: would peak {20 * math.log10(top / PEAK):.1f} dB too high at {level}")
        return array("h", (round(v * gain * 32767) for frame in zip(*self.ch) for v in frame))


def ramp(samples, seconds):
    n = min(len(samples), round(seconds * RATE))
    for i in range(n):
        samples[i] *= math.sin(math.pi / 2 * i / n) ** 2


# ---- measuring ---------------------------------------------------------------------
def k_weighted(x):
    """BS.1770's two filters at 48 kHz: the head's lift of the highs, and less bass."""
    for b0, b1, b2, a1, a2 in ((1.53512485958697, -2.69169618940638, 1.19839281085285,
                                -1.69065929318241, .73248077421585), (1, -2, 1, -1.99004745483398, .99007225036621)):
        out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
        for v in x:
            y = b0 * v + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
            x2, x1, y2, y1 = x1, v, y1, y
            out.append(y)
        x = out
    return x


def level_of(channels, window=.1):
    """K-weighted level (dB, as LUFS) of the loudest `window` seconds. Channels are floats, 1 = full scale."""
    n = round(window * RATE)
    # The filters go on ringing after a short sound: give them room.
    weighted = [k_weighted(list(x) + [0.0] * n) for x in channels]
    power, best = 0.0, 1e-12
    squares = [sum(v * v for v in frame) for frame in zip(*weighted)]
    # A mono file comes out of both speakers.
    both = 2 if len(channels) == 1 else 1
    for i, s in enumerate(squares):
        power += s - (squares[i - n] if i >= n else 0.0)
        best = max(best, power)
    return -.691 + 10 * math.log10(best * both / n)


# ---- Liquid: glass and water ----------------------------------------------------------
LIQUID, BLADES = {}, {}


def sound(book, name, seconds, level, variants=0, stereo=False, fade=.25, room=0.0, loop=False):
    """Registers fn(s, v): v is the variant, 0, 1, 2."""
    def register(fn):
        names = [f"{name}-{v + 1}" for v in range(variants)] if variants else [name]
        for v, file in enumerate(names):
            def make(file=file, v=v):
                s = Sound(file if book is LIQUID else "blades " + file, seconds, stereo)
                fn(s, v)
                if room:
                    s.space(room)
                return s.finish(level, fade, loop), 2 if stereo else 1
            book[file] = make
        return fn
    return register


def both(book, name, seconds, level, short_seconds, **more):
    """A sound and its -short version: fn(s, short)."""
    def register(fn):
        sound(book, name, seconds, level, **more)(lambda s, v: fn(s, False))
        sound(book, name + "-short", short_seconds, level - 2, **more)(lambda s, v: fn(s, True))
        return fn
    return register


# Navigation. Low, short and round; the three variants are a little apart in
# pitch and in the water, never enough to sound like a tune.
@sound(LIQUID, "move", .055, -33, variants=3, fade=.45)
def move(s, v):
    f = (A4, 452, 429)[v]
    s.drop(f, .05, 1, rise=(.10, .07, .13)[v])
    s.glass(f * 2.02, .03, .16)
    s.breath(1500, 900, .012, .5, peak=.12)


@sound(LIQUID, "move-shelf", .075, -32, variants=3, fade=.45)
def move_shelf(s, v):
    f = (FS4 * .82, 311, 294)[v]
    s.drop(f, .07, 1, rise=(.10, .13, .08)[v])
    s.glass(f * 2.02, .04, .16)
    s.breath(1100, 700, .016, .5, peak=.12)


@sound(LIQUID, "edge", .095, -31, fade=.4)
def edge(s, v):
    s.body(165, .09, 1)
    s.drop(290, .05, .35, rise=-.2)
    s.breath(500, 260, .035, .9, peak=.1)


@sound(LIQUID, "wrap", .145, -31, fade=.35)
def wrap(s, v):
    s.breath(500, 1500, .11, .40, peak=.5)
    s.drop(D4, .06, .5, rise=.3)
    s.drop(A4, .08, .9, at=.06, rise=.12)


@sound(LIQUID, "space-right", .26, -26, stereo=True, room=.2)
@sound(LIQUID, "space-left", .26, -26, stereo=True, room=.2)
def space(s, v):
    way = 1 if s.name.endswith("right") else -1
    s.breath(480, 1500, .24, .75, pan=(-.8 * way, .8 * way), peak=.4, curve=1.5)
    s.glass(D5, .20, .34, pan=-.55 * way)
    s.glass(A5, .20, .26, at=.055, pan=0)
    s.glass(D6, .17, .16, at=.105, pan=.6 * way)


@both(LIQUID, "regroup", .5, -28, .22, room=.2)
def regroup(s, short):
    step = .022 if short else .055
    s.breath(600, 1700, .2 if short else .42, .40, peak=.35)
    for i, f in enumerate((D5, FS5, A5, B5, D6) if not short else (D5, A5, D6)):
        s.glass(f, .16 if short else .24, .34 - .045 * i, at=i * step + .002 * (i % 2))


@sound(LIQUID, "chip", .078, -28, fade=.35)
def chip(s, v):
    s.drop(D5, .06, .8, rise=-.12)
    s.glass(A5, .06, .25)
    s.breath(1300, 700, .014, .7, peak=.1)


@sound(LIQUID, "letter-jump", .075, -32, fade=.4)
def letter_jump(s, v):
    s.drop(E5, .05, .8, rise=.08)
    s.glass(E6, .04, .16)


# Actions. Confirm goes up a fifth and back comes down it.
@sound(LIQUID, "confirm", .118, -25, fade=.35)
def confirm(s, v):
    s.drop(D5 * .97, .07, .7, rise=.05)
    s.glass(D5, .10, .4)
    s.glass(A5, .12, .5, at=.028)
    s.breath(1500, 900, .014, .6, peak=.1)


@sound(LIQUID, "back", .115, -27, fade=.35)
def back(s, v):
    s.glass(A4, .07, .55)
    s.drop(A4, .06, .35, rise=-.1)
    s.glass(D4, .12, .8, at=.03)
    s.breath(1000, 500, .02, .6, peak=.1)


@sound(LIQUID, "denied", .148, -27, fade=.3)
def denied(s, v):
    for at, level in ((0, .8), (.068, 1)):
        s.body(196, .07, level, at=at)
        s.drop(E4, .05, level * .45, at=at, rise=-.15)
        s.breath(700, 380, .022, .7 * level, at=at, peak=.1)


@sound(LIQUID, "toggle-on", .098, -27, fade=.35)
def toggle_on(s, v):
    s.drop(D5, .045, .8, rise=.06)
    s.glass(A5, .08, .55, at=.032)


@sound(LIQUID, "toggle-off", .098, -28, fade=.35)
def toggle_off(s, v):
    s.drop(A4, .045, .8, rise=-.06)
    s.glass(D4 * 1.0, .09, .8, at=.032)


@sound(LIQUID, "slider", .038, -34, variants=3, fade=.5)
def slider(s, v):
    f = (E5, 672, 647)[v]
    s.drop(f, .032, 1, rise=.05)
    s.breath(1700, 1300, .008, .4, peak=.12)


@sound(LIQUID, "favourite", .198, -25, fade=.4, room=.15)
def favourite(s, v):
    s.drop(FS5, .06, .5, rise=.1)
    s.glass(A5, .16, .45, at=.03)
    s.glass(D6, .16, .40, at=.07)


# Pages and panels. Opening rises and widens, closing is the same thing let go.
@sound(LIQUID, "page-open", .3, -26, room=.22)
def page_open(s, v):
    s.breath(380, 1500, .27, .75, peak=.45, curve=1.6)
    s.glass(D4, .22, .4)
    s.glass(A4, .22, .34, at=.05)
    s.glass(D5, .2, .30, at=.10)


@sound(LIQUID, "page-close", .25, -28, room=.22)
def page_close(s, v):
    s.breath(1400, 360, .22, .70, peak=.25, curve=1.6)
    s.glass(A4, .17, .34)
    s.glass(D4, .2, .5, at=.06)


@sound(LIQUID, "dialog-open", .25, -26, room=.22)
def dialog_open(s, v):
    s.drop(A3 * 1.5, .16, .9, rise=.55)
    s.glass(FS5, .17, .26, at=.06)
    s.glass(A5, .15, .20, at=.09)
    s.breath(500, 1200, .2, .35, peak=.4)


@sound(LIQUID, "dialog-close", .24, -28, room=.22)
def dialog_close(s, v):
    s.glass(FS5, .12, .2)
    s.drop(D5, .15, .8, at=.02, rise=-.42)
    s.breath(1100, 420, .18, .30, peak=.2)


@sound(LIQUID, "sheet-open", .25, -27, stereo=True, room=.2)
def sheet_open(s, v):
    s.breath(450, 1300, .23, .80, pan=(.85, .25), peak=.45, curve=1.5)
    s.glass(E5, .17, .28, at=0, pan=.7)
    s.glass(A5, .16, .20, at=.07, pan=.4)


@sound(LIQUID, "sheet-close", .24, -29, stereo=True, room=.2)
def sheet_close(s, v):
    s.breath(1200, 420, .21, .75, pan=(.3, .9), peak=.25, curve=1.5)
    s.glass(A4, .12, .28, pan=.4)
    s.glass(E4, .15, .36, at=.06, pan=.7)


@sound(LIQUID, "quick-open", .2, -28, room=.18)
def quick_open(s, v):
    s.breath(500, 1500, .15, .50, peak=.35)
    s.drop(D5, .07, .5, rise=.15)
    s.glass(B5, .13, .28, at=.045)


@sound(LIQUID, "quick-close", .19, -30, room=.18)
def quick_close(s, v):
    s.breath(1300, 480, .14, .45, peak=.2)
    s.glass(B4, .08, .4)
    s.glass(FS4, .12, .5, at=.04)


# Over a game: lower and quieter than the same thing on the console's screens.
@sound(LIQUID, "guide-open", .2, -30, fade=.35, room=.15)
def guide_open(s, v):
    s.glass(D4, .15, .7)
    s.glass(A4, .16, .6, at=.045)
    s.breath(420, 1000, .13, .35, peak=.35)


@sound(LIQUID, "guide-close", .19, -32, fade=.35, room=.15)
def guide_close(s, v):
    s.glass(A4, .1, .6)
    s.glass(D4, .15, .8, at=.045)
    s.breath(900, 400, .11, .30, peak=.2)


# Games.
@both(LIQUID, "launch", 1.2, -21, .5, room=.2)
def launch(s, short):
    if short:
        s.breath(300, 1500, .4, .70, peak=.55)
        s.drop(D4, .14, .5, rise=.4)
        for f, level, at in ((D4, .5, .14), (A4, .36, .16), (D5, .3, .18), (FS5, .16, .2)):
            s.glass(f, .4, level, at=at, attack=.006)
        return
    s.breath(240, 1700, .8, .90, peak=.75)
    s.drop(D4, .2, .5, rise=.3)
    s.swell(D4, .95, .34, peak=.62)
    s.swell(A4, .85, .2, at=.1, peak=.6)
    for i, f in enumerate((D5, E5, FS5, A5)):                # the ribbons gather, faster and faster
        s.glass(f, .22, .10 + .02 * i, at=.16 + .36 * (1 - (1 - i / 4) ** 1.6))
    for f, level in ((D3, .4), (D4, .5), (A4, .32), (D5, .26), (FS5, .12)):
        s.glass(f, .75, level, at=.6, attack=.012)


@sound(LIQUID, "launch-stage", .145, -34, fade=.45)
def launch_stage(s, v):
    s.drop(D5, .09, .7, rise=.12)
    s.glass(A5, .11, .16, at=.02)


@sound(LIQUID, "return", .6, -25, room=.22)
def back_home(s, v):
    s.breath(1500, 320, .5, .65, peak=.2)
    s.glass(A5, .26, .16)
    s.glass(FS5, .28, .2, at=.07)
    s.glass(D5, .32, .3, at=.15)
    s.glass(A4, .36, .4, at=.24)


@sound(LIQUID, "install-start", .195, -26, fade=.35, room=.15)
def install_start(s, v):
    s.drop(A5 * .7, .07, .6, rise=-.25)
    s.drop(D4, .13, .9, at=.05, rise=.3)
    s.glass(D5, .14, .22, at=.055)


@sound(LIQUID, "install-done", .5, -23, room=.22)
def install_done(s, v):
    s.drop(D5, .07, .5, rise=.15)
    s.glass(D5, .3, .42)
    s.glass(FS5, .32, .34, at=.08)
    s.glass(A5, .36, .40, at=.16)


@sound(LIQUID, "install-failed", .4, -25, room=.18)
def install_failed(s, v):
    s.glass(E4, .2, .6, bright=.6)
    s.drop(E4, .1, .4, rise=-.1)
    s.glass(B4 / 2, .32, .9, at=.13, bright=.6)
    s.body(123, .2, .4, at=.13)


@sound(LIQUID, "update-ready", .4, -26, room=.22)
def update_ready(s, v):
    s.glass(A4, .24, .45)
    s.glass(E5, .3, .38, at=.1)
    s.breath(600, 1300, .3, .23, peak=.4)


# Notifications: two notes, the second always reached from below.
@sound(LIQUID, "toast", .25, -26, room=.2)
def toast(s, v):
    s.drop(A4, .06, .45, rise=.1)
    s.glass(A4, .18, .4)
    s.glass(D5, .2, .46, at=.055)


@sound(LIQUID, "toast-friend", .3, -26, room=.2)
def toast_friend(s, v):
    for f, at, level in ((FS5, 0, .4), (A5, .07, .4), (FS5, .14, .26)):
        s.drop(f * .97, .06, level * .7, at=at, rise=.05)
        s.glass(f, .17, level * .7, at=at)


@sound(LIQUID, "achievement", .8, -22, room=.24)
def achievement(s, v):
    s.breath(700, 1700, .5, .25, peak=.3)
    for f, at, level in ((D5, 0, .4), (A5, .09, .36), (D6, .18, .3), (FS6, .27, .16)):
        s.glass(f, .55, level, at=at)
    s.glass(D4, .6, .34, at=.18)
    s.glass(A4, .6, .24, at=.18)


@sound(LIQUID, "achievement-rare", 1.2, -21, room=.26)
def achievement_rare(s, v):
    s.breath(400, 1800, .9, .35, peak=.45)
    for i, f in enumerate((D5, FS5, A5, D6, E6, FS6)):
        s.glass(f, .6, .36 - .04 * i, at=.075 * i)
    for f, level in ((D4, .42), (A4, .32), (D5, .26), (FS5, .2), (A5, .16)):
        s.glass(f, .8, level, at=.45, attack=.005)


@sound(LIQUID, "error", .3, -25, room=.16)
def error(s, v):
    s.glass(FS4, .13, .6, bright=.6)
    s.glass(E4, .13, .6, at=.09, bright=.6)
    s.body(E4 / 2, .16, .55, at=.09)


@sound(LIQUID, "screenshot", .19, -30, fade=.3)
def screenshot(s, v):
    s.breath(1500, 1000, .025, 1.6, peak=.08)
    s.body(220, .05, .5)
    s.breath(900, 1500, .05, 1.3, at=.06, peak=.15)
    s.glass(A5, .09, .2, at=.075)


# Controllers and power.
@sound(LIQUID, "controller-on", .3, -25, room=.18)
def controller_on(s, v):
    s.drop(A4, .06, .5, rise=.08)
    s.glass(A4, .16, .5)
    s.glass(D5, .19, .5, at=.085)


@sound(LIQUID, "controller-off", .3, -26, room=.18)
def controller_off(s, v):
    s.drop(D5, .06, .4, rise=-.08)
    s.glass(D5, .14, .45)
    s.glass(A4, .2, .6, at=.085)


@sound(LIQUID, "controller-low", .4, -26, room=.16)
def controller_low(s, v):
    s.glass(B4, .13, .5)
    s.glass(B4, .13, .4, at=.12)
    s.glass(E4, .16, .6, at=.24)


@sound(LIQUID, "sleep", .6, -26, fade=.45, room=.2)
def sleep(s, v):
    s.breath(1100, 260, .5, .45, peak=.15)
    for f, at, level in ((A5, 0, .2), (FS5, .08, .26), (D5, .17, .32), (A4, .27, .36)):
        s.glass(f, .3, level, at=at, attack=.004)


@sound(LIQUID, "wake", .5, -25, room=.22)
def wake(s, v):
    s.breath(350, 1500, .34, .45, peak=.5)
    s.drop(D4, .12, .4, rise=.35)
    s.glass(D5, .3, .36, at=.09)
    s.glass(A5, .3, .3, at=.16)


@sound(LIQUID, "power-off", .7, -25, fade=.45, room=.2)
def power_off(s, v):
    s.breath(1500, 220, .6, .55, peak=.12)
    for f, at, level in ((D6, 0, .16), (A5, .07, .24), (D5, .15, .34), (A4, .24, .4), (D4, .34, .6)):
        s.glass(f, .34, level, at=at)


@both(LIQUID, "boot", 1.75, -19, .6, stereo=True, room=.26)
def boot(s, short):
    if short:
        s.drop(D4, .15, .5, rise=.4)
        s.breath(350, 1500, .35, .45, pan=(-.5, .5), peak=.5)
        for f, level, at, pan in ((D4, .4, .12, 0), (D5, .36, .12, -.3), (A5, .28, .16, .1), (D6, .16, .2, .4)):
            s.glass(f, .5, level, at=at, pan=pan)
        return
    # The logo turns to liquid: a low drop, the ribbons drawing in from the left.
    s.drop(D3, .4, .5, rise=.5, attack=.004)
    s.drop(D4, .22, .4, at=.03, rise=.35)
    s.breath(240, 1500, 1.2, .75, pan=(-.8, .7), peak=.5)
    s.swell(D4, 1.15, .26, at=.02, pan=-.2, peak=.55)
    s.swell(A4, 1.0, .16, at=.15, pan=.2, peak=.5)
    # The capsule forms (0.6 s): D and A, the console's own two notes.
    s.drop(D5 * .97, .09, .3, at=.585, rise=.04)
    s.glass(D4, .9, .34, at=.6)
    s.glass(D5, .85, .42, at=.6, pan=-.25)
    s.glass(A5, .8, .32, at=.68, pan=.2)
    # The cards land (1.2 s), left to right.
    for i, (f, level) in enumerate(((D5, .3), (FS5, .28), (A5, .26), (D6, .2))):
        s.glass(f, .5, level, at=1.17 + .035 * i, pan=-.6 + .4 * i)
    s.glass(D3 * 2, .55, .42, at=1.2)
    s.glass(A3, .55, .3, at=1.2)


@sound(LIQUID, "boot-wait", 4, -40, loop=True)
def boot_wait(s, v):
    # Every wave fits the four seconds a whole number of times and starts at
    # zero, so the end runs into the start; the breathing is once per loop.
    x = s.ch[0]
    waves = [(round(f * 4), level) for f, level in ((D3, .5), (A3, .4), (D4, .32), (A4, .12), (D5, .05))]
    waves += [(n + 1, level * .7) for n, level in waves]
    waves += [(s.rng.randrange(4 * 260, 4 * 720), .016) for _ in range(40)]
    for turns, level in waves:
        w = 2 * math.pi * turns / s.n
        for i in range(s.n):
            x[i] += level * math.sin(w * i)
    for i in range(s.n):
        x[i] *= .575 - .425 * math.cos(2 * math.pi * i / s.n)


# Typing and codes.
@sound(LIQUID, "key", .038, -32, variants=3, fade=.5)
def key(s, v):
    f = (D5, 571, 604)[v]
    s.drop(f, .03, 1, rise=-.08)
    s.breath((1500, 1650, 1400)[v], 900, .01, .9, peak=.1)


@sound(LIQUID, "key-delete", .058, -31, fade=.45)
def key_delete(s, v):
    s.drop(A4, .045, 1, rise=-.25)
    s.breath(1100, 600, .016, .8, peak=.1)


@sound(LIQUID, "key-submit", .118, -27, fade=.35)
def key_submit(s, v):
    s.drop(D5, .04, .7, rise=-.05)
    s.glass(FS5, .1, .5, at=.03)


@sound(LIQUID, "pin-digit", .048, -30, fade=.45)
def pin_digit(s, v):
    s.drop(A4 * 1.02, .042, 1, rise=.06)
    s.glass(A5, .035, .2)


@sound(LIQUID, "pin-wrong", .25, -26, fade=.35)
def pin_wrong(s, v):
    for i, at in enumerate((0, .065, .13)):
        s.drop(E4, .06, .7, at=at, rise=-.14)
        s.body(165, .07, .7, at=at)


@sound(LIQUID, "paired", .5, -24, room=.22)
def paired(s, v):
    s.drop(D5, .06, .4, rise=.08)
    s.glass(D5, .24, .4)
    s.drop(A5, .06, .25, at=.09, rise=.05)
    s.glass(A5, .26, .34, at=.09)
    s.glass(D5, .3, .28, at=.2)
    s.glass(D6, .28, .2, at=.2)


# ---- Blades: brushed metal and coloured panels ------------------------------------------
# The same key and levels; plates instead of glass, a blade's hiss instead of water.
@sound(BLADES, "move", .055, -33, variants=3, fade=.45)
def blades_move(s, v):
    s.metal((A4 * .9, 405, 385)[v], .045, .7)
    s.breath((1500, 1650, 1400)[v], 1100, .012, 1.0, peak=.1)


@sound(BLADES, "move-shelf", .075, -32, variants=3, fade=.45)
def blades_move_shelf(s, v):
    s.metal((D4, 303, 285)[v], .06, .8)
    s.breath((1200, 1300, 1100)[v], 800, .016, 1.0, peak=.1)


@sound(BLADES, "edge", .095, -31, fade=.4)
def blades_edge(s, v):
    s.body(150, .08, 1)
    s.metal(233, .06, .4, bright=.6)
    s.breath(700, 350, .03, 1, peak=.08)


@sound(BLADES, "confirm", .118, -25, fade=.35)
def blades_confirm(s, v):
    s.breath(1500, 900, .018, .7, peak=.12)
    s.body(196, .05, .5)
    s.metal(D5, .1, .5, at=.004)
    s.metal(A5 / 2 * 1.0, .11, .45, at=.03)


@sound(BLADES, "back", .115, -27, fade=.35)
def blades_back(s, v):
    s.breath(1000, 600, .02, 1.2, peak=.1)
    s.metal(A4, .06, .5)
    s.metal(D4, .1, .8, at=.032)


@sound(BLADES, "denied", .148, -27, fade=.3)
def blades_denied(s, v):
    for at in (0, .068):
        s.body(175, .06, .9, at=at)
        s.metal(247, .06, .5, at=at, bright=.7)


@sound(BLADES, "space-right", .28, -25, stereo=True, room=.14)
@sound(BLADES, "space-left", .28, -25, stereo=True, room=.14)
def blades_space(s, v):
    # A blade flips over: the hiss of its edge, then it seats against the stack.
    way = 1 if s.name.endswith("right") else -1
    s.breath(700, 1900, .16, 1.68, pan=(-.8 * way, .5 * way), peak=.55, curve=1.4)
    s.metal(D4, .08, .25, pan=-.6 * way)
    s.body(147, .1, .8, at=.125, pan=.4 * way)
    s.metal(A4, .13, .5, at=.125, pan=.55 * way)


@sound(BLADES, "page-open", .3, -26, room=.14)
def blades_page_open(s, v):
    s.breath(450, 1700, .2, 1.40, peak=.6, curve=1.5)
    s.metal(A3, .1, .4)
    s.body(147, .1, .7, at=.15)
    s.metal(D4, .14, .5, at=.15)
    s.metal(A4, .13, .35, at=.155)


@sound(BLADES, "page-close", .25, -28, room=.14)
def blades_page_close(s, v):
    s.metal(A4, .08, .4)
    s.breath(1600, 500, .16, 1.26, peak=.25, curve=1.5)
    s.body(131, .09, .8, at=.12)
    s.metal(D4, .11, .4, at=.12)


@sound(BLADES, "dialog-open", .22, -26, room=.12)
def blades_dialog_open(s, v):
    s.breath(600, 1600, .11, 1.12, peak=.5)
    s.body(196, .06, .5)
    s.metal(D4, .1, .5, at=.07)
    s.metal(FS4, .13, .45, at=.085)


@sound(BLADES, "dialog-close", .2, -28, room=.12)
def blades_dialog_close(s, v):
    s.metal(FS4, .07, .5)
    s.breath(1400, 500, .11, .98, peak=.25)
    s.body(147, .08, .8, at=.07)


@sound(BLADES, "guide-open", .2, -30, fade=.35, room=.1)
def blades_guide_open(s, v):
    s.breath(500, 1300, .1, 1.05, peak=.5)
    s.metal(D4, .1, .5)
    s.metal(A4, .12, .45, at=.06)


@sound(BLADES, "guide-close", .19, -32, fade=.35, room=.1)
def blades_guide_close(s, v):
    s.breath(1200, 450, .1, .91, peak=.25)
    s.metal(A4, .07, .45)
    s.metal(D4, .11, .6, at=.05)


@sound(BLADES, "toast", .25, -26, room=.14)
def blades_toast(s, v):
    s.metal(A4, .12, .45)
    s.metal(D5, .17, .45, at=.06)


@both(BLADES, "launch", 1.2, -21, .5, room=.16)
def blades_launch(s, short):
    if short:
        s.breath(350, 1800, .26, 1.54, peak=.7)
        s.metal(D4, .1, .3)
        s.body(110, .2, 1, at=.2)
        for f, level in ((D4, .5), (A4, .3), (D5, .2)):
            s.metal(f, .28, level, at=.2)
        return
    # The blades part one after another, then the last one locks and rings away.
    s.breath(260, 1900, .66, 1.68, peak=.85)
    for i, f in enumerate((D4, E4, FS4, A4)):
        s.body(120 + 15 * i, .07, .25 + .08 * i, at=.15 * i)
        s.metal(f, .11, .2 + .04 * i, at=.15 * i)
    s.body(98, .3, 1.1, at=.62)
    for f, level in ((D3, .4), (D4, .5), (A4, .32), (D5, .2)):
        s.metal(f, .55, level, at=.62)


BOOKS = {"aqua-glass": LIQUID, "blades": BLADES}


def read(path):
    """(channels as floats, wave parameters)"""
    with wave.open(str(path)) as w:
        params = w.getparams()
        data = struct.unpack(f"<{params.nframes * params.nchannels}h", w.readframes(params.nframes))
    return [[v / 32768 for v in data[c::params.nchannels]] for c in range(params.nchannels)], params


def plain(name):
    """The id a file belongs to: move for move-2, boot for boot-short."""
    return re.sub("-([123]|short)$", "", name)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ids", nargs="*")
    p.add_argument("--out", type=Path, default=THEMES)
    p.add_argument("--theme", choices=BOOKS)
    p.add_argument("--list", action="store_true", help="measure the files that are there, write nothing")
    a = p.parse_args()
    total = 0
    for theme, book in BOOKS.items():
        if a.theme not in (None, theme):
            continue
        folder = a.out / theme / "sounds"
        for name, make in book.items():
            if a.ids and name not in a.ids and plain(name) not in a.ids or f"{theme}/{plain(name)}" in REPLACED:
                continue
            path = folder / (name + ".wav")
            if not a.list:
                samples, channels = make()
                if sys.byteorder == "big":
                    samples.byteswap()
                folder.mkdir(parents=True, exist_ok=True)
                with wave.open(str(path), "wb") as w:
                    w.setnchannels(channels)
                    w.setsampwidth(2)
                    w.setframerate(RATE)
                    w.writeframes(samples.tobytes())
            x, params = read(path)
            peak = max(max(map(abs, c)) for c in x)
            total += path.stat().st_size
            print(f"{theme:11}{name:20}{1000 * params.nframes / RATE:6.0f} ms  {level_of(x):6.1f} LK  "
                  f"peak {20 * math.log10(peak):6.1f} dBFS  {'stereo' if params.nchannels == 2 else 'mono'}")
    print(f"{total / 1e6:.2f} MB")


if __name__ == "__main__":
    main()
