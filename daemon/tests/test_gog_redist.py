import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import gog


class DependenciesTest(unittest.TestCase):
    def test_v2_and_v1(self):
        self.assertEqual(gog.game_dependencies({"dependencies": ["MSVC2013", "PHYSXLEGACY"]}),
                         ["MSVC2013", "PHYSXLEGACY"])
        self.assertEqual(gog.game_dependencies({"product": {"depots": [{"redist": "PHYSX"}, {"size": 1}]}}),
                         ["PHYSX"])
        self.assertEqual(gog.game_dependencies({}), [])


class InstallOnceTest(unittest.TestCase):
    def test_installs_each_once(self):
        home = Path(tempfile.mkdtemp())
        prefix, game_dir = home / "pfx", home / "game"
        prefix.mkdir(); game_dir.mkdir()
        stages = []
        p = gog.GogProvider.__new__(gog.GogProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home, data=home / "data"),
                                launcher=SimpleNamespace(set_stage=lambda s, d="": stages.append(s)))
        p._exe = "gogdl"
        p._manifest = lambda gid: {"dependencies": ["PHYSXLEGACY", "DirectX"]}
        ran = []

        async def fake_run(argv, **kw):
            d = p.redist_dir
            for dep in ("PHYSXLEGACY", "DirectX"):
                (d / "__redist" / dep).mkdir(parents=True, exist_ok=True)
                (d / "__redist" / dep / "setup.exe").write_text("")
            (d / ".gogdl-redist-manifest").write_text(json.dumps({"HGLInstalled": ["PHYSXLEGACY", "DirectX"], "depots": [
                {"dependencyId": "PHYSXLEGACY", "readableName": "PhysX Legacy",
                 "executable": {"path": "__redist/PHYSXLEGACY/setup.exe", "arguments": "/quiet"}},
                {"dependencyId": "DirectX", "readableName": "DirectX 9.0c",
                 "executable": {"path": "__redist/DirectX/setup.exe", "arguments": "/silent"}}]}))
            return ""

        async def fake_prefix(exe, args, prefix, env):
            ran.append((exe.parent.name, args))
            return True

        with mock.patch.object(gog.procutil, "run", fake_run), \
             mock.patch.object(gog, "_run_in_prefix", fake_prefix), \
             mock.patch.object(gog.windows, "umu_run", lambda: "umu-run"), \
             mock.patch.object(type(p), "_cli", lambda self, *a: ["gogdl", *a]):
            asyncio.run(p._install_redists("1", "Mirror's Edge", game_dir, prefix, {}))
            asyncio.run(p._install_redists("1", "Mirror's Edge", game_dir, prefix, {}))
        self.assertEqual(ran, [("PHYSXLEGACY", "/quiet"), ("DirectX", "/silent")])
        self.assertIn("Installing PhysX Legacy…", stages)


if __name__ == "__main__":
    unittest.main()
