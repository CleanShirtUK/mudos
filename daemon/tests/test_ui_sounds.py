"""The console's own sounds (docs/ui-sounds.md): the WAV files that ship, whoever made them."""
import importlib.util
import math
import re
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("make_ui_sounds", REPO / "tools" / "make_ui_sounds.py")
make = importlib.util.module_from_spec(spec)
spec.loader.exec_module(make)

RATE = 48000
# Ids left without a sound on purpose.
SILENT = set()
STEREO = {"boot", "space-left", "space-right", "sheet-open", "sheet-close"}
VARIED = {"move", "move-shelf", "slider", "key"}
SHORT = {"boot", "regroup", "launch"}
# The brief's longest, ms ("about" lengths have a little room).
LIMIT = {
    "boot": 1800, "boot-wait": 4000, "move": 60, "move-shelf": 80, "edge": 100, "wrap": 150, "space-left": 300,
    "space-right": 300, "regroup": 550, "chip": 80, "letter-jump": 80, "confirm": 120, "back": 120, "denied": 150,
    "toggle-on": 100, "toggle-off": 100, "slider": 40, "favourite": 200, "page-open": 330, "page-close": 280,
    "dialog-open": 280, "dialog-close": 280, "sheet-open": 280, "sheet-close": 280, "quick-open": 220,
    "quick-close": 220, "guide-open": 220, "guide-close": 220, "launch": 1300, "launch-stage": 150, "return": 660,
    "install-start": 200, "install-done": 550, "install-failed": 440, "update-ready": 440, "toast": 280,
    "toast-friend": 330, "achievement": 880, "achievement-rare": 1300, "error": 330, "screenshot": 200,
    "controller-on": 330, "controller-off": 330, "controller-low": 440, "sleep": 600, "wake": 550,
    "power-off": 700, "key": 40, "key-delete": 60, "key-submit": 120, "pin-digit": 50, "pin-wrong": 280, "paired": 550,
}


def db(v):
    return 20 * math.log10(max(v, 1e-9))


def high_share(x, f=2000):
    """How much of the power is above f (two second-order high-passes)."""
    w = 2 * math.pi * f / RATE
    alpha, c = math.sin(w) / math.sqrt(2), math.cos(w)
    b, a1, a2 = (1 + c) / 2 / (1 + alpha), -2 * c / (1 + alpha), (1 - alpha) / (1 + alpha)
    total = sum(v * v for v in x)
    for _ in range(2):
        out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
        for v in x:
            y = b * (v - 2 * x1 + x2) - a1 * y1 - a2 * y2
            x2, x1, y2, y1 = x1, v, y1, y
            out.append(y)
        x = out
    return sum(v * v for v in x) / total


class UiSounds(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.files, cls.levels = {}, {}
        for path in sorted((REPO / "shell" / "themes").glob("*/sounds/*")):
            theme, name = path.parts[-3], path.name
            assert name.endswith(".wav"), path
            cls.files[theme, name[:-4]] = make.read(path)       # wave refuses anything but plain PCM
        for key, (x, _) in cls.files.items():
            cls.levels[key] = make.level_of(x)

    def each(self):
        return [(f"{theme}/{name}", make.plain(name), x, params) for (theme, name), (x, params) in self.files.items()]

    def test_every_id_has_a_file(self):
        qml = (REPO / "shell" / "qml" / "Sounds.qml").read_text()
        ids = set(re.findall(r'"([\w-]+)"', re.search(r"property var ids: \[(.*?)\]", qml, re.S)[1]))
        base = {make.plain(name) for theme, name in self.files if theme == "aqua-glass"}
        self.assertEqual(ids - base, SILENT)
        self.assertEqual({make.plain(name) for _, name in self.files} - ids, set(), "no such id: it would never play")
        self.assertEqual(set(LIMIT), ids)

    def test_format_and_length(self):
        for name, sound, _, p in self.each():
            with self.subTest(sound=name):
                self.assertEqual((p.framerate, p.sampwidth, p.nchannels), (RATE, 2, 2 if sound in STEREO else 1))
                ms = 1000 * p.nframes / RATE
                self.assertLessEqual(ms, LIMIT[sound] * (.6 if name.endswith("-short") else 1))
                self.assertGreaterEqual(ms, 20)

    def test_peak_and_dc(self):
        for name, _, x, _ in self.each():
            with self.subTest(sound=name):
                for c in x:
                    peak = max(map(abs, c))
                    self.assertLessEqual(db(peak), -6)
                    self.assertLess(db(abs(sum(c) / len(c)) / peak), -50)

    def test_starts_at_once_and_ends_in_silence(self):
        for name, sound, x, _ in self.each():
            with self.subTest(sound=name):
                if sound == "boot-wait":
                    continue
                loud = [max(map(abs, frame)) for frame in zip(*x)]
                first = next(i for i, v in enumerate(loud) if v >= max(loud) / 10)
                self.assertLessEqual(1000 * first / RATE, 5)
                self.assertLess(db(loud[0]), -40)                   # not a step from nothing
                self.assertLess(db(loud[-1]), -80)
                self.assertLess(db(max(loud[-96:]) / max(loud)), -40)

    def test_nothing_shrill(self):
        for name, _, x, _ in self.each():
            with self.subTest(sound=name):
                self.assertLess(max(map(high_share, x)), .25)

    def test_variants(self):
        for theme in {t for t, _ in self.files}:
            mine = {name for t, name in self.files if t == theme}
            for sound in VARIED & {make.plain(n) for n in mine}:
                with self.subTest(theme=theme, sound=sound):
                    names = sorted(n for n in mine if make.plain(n) == sound)
                    if f"{theme}/{sound}" not in make.REPLACED:
                        self.assertEqual(names, [f"{sound}-{i}" for i in (1, 2, 3)])
                    levels = [self.levels[theme, n] for n in names]
                    self.assertLess(max(levels) - min(levels), 1)
                    self.assertEqual(len({tuple(self.files[theme, n][0][0]) for n in names}), len(names))
            for sound in SHORT & mine:
                self.assertIn(sound + "-short", mine)

    def test_levels(self):
        for theme in {t for t, _ in self.files}:
            level = {make.plain(n): v for (t, n), v in self.levels.items() if t == theme and not n.endswith("-short")}
            with self.subTest(theme=theme):
                for quiet in {"move", "move-shelf", "slider", "key", "letter-jump"} & set(level):
                    self.assertLessEqual(level[quiet], level["confirm"] - 6, quiet)
                self.assertLess(level["move"], level["back"] - 4)
                # Over a game: under what the console's own screens play.
                for soft in ("guide-open", "guide-close"):
                    self.assertLessEqual(level[soft], level["page-open"] - 3)
        base = {n: v for (t, n), v in self.levels.items() if t == "aqua-glass"}
        self.assertEqual(max(base, key=base.get), "boot")
        self.assertEqual(min(base, key=base.get), "boot-wait")

    def test_the_wait_loops_without_a_click(self):
        x = self.files["aqua-glass", "boot-wait"][0][0]
        step = max(abs(b - a) for a, b in zip(x, x[1:]))
        self.assertLess(db(abs(x[0])), -60)
        self.assertLessEqual(abs(x[0] - x[-1]), step)
        self.assertLessEqual(abs((x[1] - x[0]) - (x[0] - x[-1])), 2 / 32768 + step / 10)

    def test_small(self):
        size = sum(p.stat().st_size for p in (REPO / "shell" / "themes").glob("*/sounds/*"))
        self.assertLess(size, 6_000_000)

    def test_files_match_their_recipe(self):
        """The script makes what ships. A sound replaced by hand goes in REPLACED, in tools/make_ui_sounds.py."""
        for theme, book in make.BOOKS.items():
            for name, recipe in book.items():
                if f"{theme}/{make.plain(name)}" in make.REPLACED or make.plain(name) in ("boot-wait", "launch", "boot"):
                    continue                                    # (the longest: too slow for every run)
                with self.subTest(theme=theme, sound=name):
                    samples, channels = recipe()
                    x = self.files[theme, name][0]
                    self.assertEqual((len(x), len(x[0])), (channels, len(samples) // channels))
                    flat = [v * 32768 for frame in zip(*x) for v in frame]
                    self.assertLessEqual(max(abs(a - b) for a, b in zip(flat, samples)), 2)


if __name__ == "__main__":
    unittest.main()
