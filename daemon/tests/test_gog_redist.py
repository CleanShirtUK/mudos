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


class InterruptedDownloadTest(unittest.TestCase):
    """P1-12: a paused or cancelled GOG download is not promised a resume,
    and its partial folder is removed off the event loop."""

    def test_not_resumable_and_wiped_in_a_thread(self):
        import threading
        home = Path(tempfile.mkdtemp())
        target = home / "gog"
        target.mkdir()
        (target / "Done Game").mkdir()
        (target / "Done Game" / "goggame-7.info").write_text("{}")
        p = gog.GogProvider.__new__(gog.GogProvider)
        p.ctx = SimpleNamespace(paths=SimpleNamespace(home=home, data=home / "data"))
        p._cli = lambda *a: ["gogdl", *a]
        main = threading.get_ident()
        wiped_on = []
        real_rmtree = gog.shutil.rmtree

        def rmtree(path, *a, **k):
            wiped_on.append(threading.get_ident())
            return real_rmtree(path, *a, **k)

        async def stream(argv, on_line):
            (target / "New Game").mkdir()
            (target / "New Game" / "part.bin").write_bytes(b"x" * 10)
            (target / "Moved Here").mkdir()         # another game, meanwhile
            (target / "Moved Here" / "goggame-8.info").write_text("{}")
            raise asyncio.CancelledError()

        job = SimpleNamespace(resumable=True, update=lambda **k: None)
        game = {"extra": {"gogId": "7", "platform": "windows"}}
        with mock.patch.object(gog.procutil, "stream", stream), mock.patch.object(gog.shutil, "rmtree", rmtree), \
                self.assertRaises(asyncio.CancelledError):
            asyncio.run(p.install(game, job, install_root=target))
        self.assertFalse(job.resumable)
        self.assertFalse((target / "New Game").exists())
        self.assertTrue((target / "Done Game").exists())
        self.assertTrue((target / "Moved Here").exists())
        self.assertTrue(wiped_on)
        self.assertNotIn(main, wiped_on)
