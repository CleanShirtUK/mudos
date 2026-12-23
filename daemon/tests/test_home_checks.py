"""Before a game, Ludusavi's two previews run together; whatever may write its
manifest runs alone, before them or after."""

import asyncio
import json
import os
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from mudosd.homesaves import HomeSaves

# Logs its start and end; "fail" makes `manifest update` fail (offline).
FAKE = """#!/usr/bin/env python3
import json, os, sys, time
here = os.path.dirname(os.path.abspath(sys.argv[0]))
args = [a for a in sys.argv[3:]]
def log(what):
    with open(here + "/log", "a") as f:
        f.write(json.dumps([what, args]) + "\\n")
log("start")
time.sleep(0.3)
log("end")
if "manifest" in args and os.path.exists(here + "/fail"):
    sys.exit(1)
print(json.dumps({"games": {args[1]: {}}}))
"""
A, B = ("backup", "--preview", "G"), ("cloud", "upload", "--preview", "G")


class HomeChecksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.bin = self.dir / "ludusavi"
        self.bin.write_text(FAKE)
        self.bin.chmod(0o755)
        os.utime(self.bin, (1000, 1000))
        self.home = HomeSaves(SimpleNamespace(paths=SimpleNamespace(config=self.dir / "c", games=self.dir / "g")))
        self.home._ludusavi_bin = lambda: str(self.bin)
        self.home.config.mkdir(parents=True)

    def checked(self, ago: timedelta):
        (self.home.config / "manifest.yaml").write_text("{}")
        when = (datetime.now(UTC) - ago).strftime("%Y-%m-%dT%H:%M:%S.123456789Z")
        (self.home.config / "cache.yaml").write_text(
            '---\nrelease:\n  checked: "1970-01-01T00:00:00Z"\nmanifests:\n  "https://x/manifest.yaml":\n'
            f'    etag: "W/x"\n    checked: "{when}"\n    updated: "{when}"\nroots: []\n')

    def events(self) -> list:
        return [json.loads(line) for line in (self.dir / "log").read_text().splitlines()]

    def test_both_run_at_once_and_neither_may_update(self):
        self.checked(timedelta(hours=1))
        answers = asyncio.run(self.home.checks(A, B))
        self.assertEqual(answers, [{"games": {"backup": {}}}, {"games": {"cloud": {}}}])     # in order
        events = self.events()
        self.assertEqual([e[0] for e in events], ["start", "start", "end", "end"])
        self.assertTrue(all(e[1][0] == "--no-manifest-update" for e in events))

    def test_a_due_update_runs_alone_first(self):
        for name, ready in {"day old": lambda: self.checked(timedelta(hours=25)),
                            "clock went back": lambda: self.checked(timedelta(hours=-5)),
                            "none yet": lambda: (self.home.config / "manifest.yaml").unlink(),
                            "new version": lambda: (self.checked(timedelta(hours=1)), os.utime(self.bin)),
                            "offline": lambda: (self.checked(timedelta(hours=25)), (self.dir / "fail").touch())}.items():
            with self.subTest(name):
                (self.dir / "log").unlink(missing_ok=True)
                ready()
                if name == "new version":
                    os.utime(self.home.config / "cache.yaml", (2000, 2000))
                self.assertEqual(len(asyncio.run(self.home.checks(A, B))), 2)
                events = self.events()
                self.assertEqual([e[0] for e in events], ["start", "end", "start", "start", "end", "end"])
                self.assertEqual(events[1][1], ["--try-manifest-update", "manifest", "update"])

    def test_nothing_that_may_update_overlaps_them(self):
        self.checked(timedelta(hours=1))

        async def both():
            await asyncio.gather(self.home.checks(A, B), self.home._refresh_manifest(), self.home.api("find", "G"))
        asyncio.run(both())
        running: list = []
        for what, args in self.events():
            if what == "start":
                running.append(args)
                if any(a[0] == "--try-manifest-update" for a in running):
                    self.assertEqual(len(running), 1, running)
            else:
                running.remove(args)


if __name__ == "__main__":
    unittest.main()
