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


class WorkshopErrorTest(unittest.TestCase):
    """Aurelia reports a failed Workshop call as {"error": ...} with a clean
    exit: it must reach the caller as an error, not as a result."""

    def _provider(self, value):
        p = SteamProvider.__new__(SteamProvider)
        p._json = mock.AsyncMock(return_value=value)
        return p

    def test_error_payload_raises_with_steams_reason(self):
        p = self._provider({"error": "failed calling PublishedFile.QueryFiles: Remote returned an error code: InvalidParam",
                            "type": "unknown"})
        with self.assertRaisesRegex(steam_mod.ProviderError, "InvalidParam"):
            asyncio.run(p.workshop_browse("241100", "Portal 2", ""))
        with self.assertRaises(steam_mod.ProviderError):
            asyncio.run(p.workshop("install", "--no-recurse", "3001"))

    def test_results_pass_through(self):
        p = self._provider({"app_id": 620, "items": [{"id": 1, "title": "Map"}]})
        items, cursor = asyncio.run(p.workshop_browse("620", "", ""))
        self.assertEqual(items, [{"id": 1, "title": "Map"}])
        self.assertEqual(cursor, "")
