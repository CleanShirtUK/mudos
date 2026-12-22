"""Mudos Desktop collects reference cycles on its main thread only: WebKit
aborts when a worker thread frees one of its objects (UAT 2026-12-22, a crash
at "Encrypting your accounts…" while writing a USB stick)."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

SCRIPT = textwrap.dedent("""
    import gc, sys, threading, weakref
    gc.disable()   # nothing frees the cycle but the step under test
    sys.path[:0] = [{desktop!r}, {daemon!r}]
    try:
        import gi
        gi.require_version("Gtk", "4.0"); gi.require_version("WebKit", "6.0")
        from gi.repository import GLib, Gtk, WebKit
        Gtk.init()
    except Exception as err:
        print("SKIP", err); sys.exit(0)
    from mudos_desktop import app
    if sys.argv[1] == "fixed":
        app.GC_INTERVAL_S = 1
        app.collect_cycles_on_main_thread()

    class Holder:
        pass

    def make():
        h = Holder(); v = WebKit.WebView(); h.view = v
        v.connect("load-changed", lambda *a: h)   # a closed sign-in window: a cycle
        v.load_html("<p>x</p>", None)
        return weakref.ref(h)

    alive = make()
    loop = GLib.MainLoop()

    def work():
        # A worker allocating (the stick's account encryption): automatic
        # collection, when on, can run right here. Unfixed, do what it does.
        if sys.argv[1] != "fixed":
            gc.collect()
        GLib.timeout_add(2500, done)   # past a main-loop collection

    def done():
        print("survived", "collected" if alive() is None else "leaked",
              "auto-gc-on" if gc.isenabled() else "auto-gc-off"); loop.quit()

    GLib.timeout_add(300, lambda: threading.Thread(target=work).start() and False)
    loop.run()
""")


def run(mode: str) -> subprocess.CompletedProcess:
    code = SCRIPT.format(desktop=str(ROOT / "desktop"), daemon=str(ROOT / "daemon"))
    return subprocess.run([sys.executable, "-c", code, mode], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "GSK_RENDERER": "cairo"}, check=False)


@unittest.skipUnless(os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY"), "needs a display")
class MainThreadCollection(unittest.TestCase):
    def test_worker_allocation_no_longer_frees_webkit_objects(self) -> None:
        proc = run("fixed")
        if proc.stdout.startswith("SKIP"):
            self.skipTest(proc.stdout.strip())
        self.assertEqual(proc.returncode, 0, proc.stderr[-400:])
        # Freed by the main loop's collection, and the automatic one is off.
        self.assertIn("survived collected auto-gc-off", proc.stdout)

    def test_without_it_the_crash_reproduces(self) -> None:
        """Keeps the test honest: the same script aborts without the fix."""
        proc = run("unfixed")
        if proc.stdout.startswith("SKIP"):
            self.skipTest(proc.stdout.strip())
        self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
