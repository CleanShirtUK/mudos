"""Aurelia is configured (and its daemon restarted) once, however many Steam
requests arrive together at start-up."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import steam as steam_mod
from mudosd.providers.steam import SteamProvider


class ReadyOnceTest(unittest.TestCase):
    def test_parallel_requests_configure_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "aurelia").mkdir()
            (root / "aurelia/config.json").write_text(json.dumps({"steam_library_path": "/old"}))
            p = SteamProvider.__new__(SteamProvider)
            p.exe = "/usr/bin/aurelia"
            p._configured = False
            p.ctx = SimpleNamespace(paths=SimpleNamespace(home=root, games=root / "Games",
                                                          install_root=lambda pid: root / "Games" / pid))
            runs = []

            async def run(argv, **kw):
                runs.append(argv)
                await asyncio.sleep(0.01)
                return ""

            async def proton(home, games):
                await asyncio.sleep(0.01)       # where the old race happened
                return None

            async def go():
                await asyncio.gather(*(p._ensure_ready() for _ in range(5)))

            with mock.patch.object(steam_mod, "_aurelia_config_dir", lambda: root / "aurelia"), \
                    mock.patch.object(steam_mod.windows, "ensure_proton", proton), \
                    mock.patch.object(steam_mod.procutil, "run", run):
                asyncio.run(go())
            self.assertEqual([a[2] for a in runs if a[0] == "systemctl"], ["restart"])
            self.assertTrue(p._configured)


if __name__ == "__main__":
    unittest.main()
