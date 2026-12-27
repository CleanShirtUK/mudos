"""B14: a port set up by a recipe's manifest (Mario Kart Wii's WiiCompiled),
its --progress-json lines shown on the install."""

import asyncio
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import recipes
from mudosd.providers import ports

REPO_RECIPES = Path(__file__).resolve().parents[2] / "recipes"


class Job:
    def __init__(self):
        self.updates = []

    def update(self, **fields):
        self.updates.append(fields)


class PortSetupTest(unittest.TestCase):
    def test_repo_recipe_loads(self):
        with mock.patch.object(recipes, "recipe_dirs", return_value=[REPO_RECIPES]):
            setups = recipes.load_port_setups()
        mkw = setups["mariokartwii-mariokartwiicompiled"]
        self.assertEqual(mkw["format"], 1)
        self.assertIn("{input:game}", mkw["prepare"]["args"])
        self.assertEqual(mkw["start"]["program"], ["WiiCompiled"])

    def test_burnout_multi_program_archive(self):
        slug = "burnout-3-takedown-burnout-3-native"
        with mock.patch.object(recipes, "recipe_dirs", return_value=[REPO_RECIPES]):
            setup = recipes.load_port_setups()[slug]
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            for name in ("b3launcher", "b3modtool", "native_play"):
                (folder / name).write_bytes(b"\x7fELF")
            self.assertIsNone(ports.find_executable(folder, {}))
            settings = {"preferredExecutables": {"linux": setup["start"]["program"]}}
            self.assertEqual(ports.find_executable(folder, settings), folder / "b3launcher")
        self.assertEqual(setup["start"]["env"]["B3LAUNCHER_FILE_DIALOG"], "system")

    def test_bad_recipe_ignored(self):
        tmp = Path(tempfile.mkdtemp())
        (tmp / "port-setup").mkdir()
        (tmp / "port-setup" / "x.json").write_text(json.dumps({"slug": "x", "format": 2}))
        (tmp / "port-setup" / "y.json").write_text("{not json")
        with mock.patch.object(recipes, "recipe_dirs", return_value=[tmp]):
            self.assertEqual(recipes.load_port_setups(), {})

    def test_json_progress_and_error(self):
        tmp = Path(tempfile.mkdtemp())
        script = tmp / "setup"
        script.write_text("#!/bin/sh\n"
                          "echo '{\"type\":\"progress\",\"stage\":\"validate\",\"message\":\"Checking\",\"percent\":1}'\n"
                          "echo '{\"type\":\"progress\",\"stage\":\"build\",\"message\":\"Compiling\",\"percent\":55}'\n"
                          "echo 'error: something broke'\n"
                          "echo '{\"type\":\"result\",\"success\":false,\"error\":\"nodtool could not read it\\nmore\"}'\n"
                          "exit 3\n")
        script.chmod(0o755)
        job = Job()
        with mock.patch.object(ports.shutil, "which", return_value=None):   # no Xvfb needed
            code, tail = asyncio.run(ports._run_prepare([str(script)], tmp, {}, job))
        self.assertEqual(code, 3)
        self.assertEqual(job.updates, [{"progress": 0.01, "stage": "Checking"},
                                       {"progress": 0.55, "stage": "Compiling"}])
        self.assertEqual(tail[-1], "nodtool could not read it")
        self.assertEqual(ports.first_port_error(tail), "error: something broke")

    def test_headless_prepare_disables_hidapi_and_kills_pgroup(self):
        import signal

        class FakeProc:
            def __init__(self, pid):
                self.pid = pid
                self.returncode = None
                self.terminated = False
                self.killed = False

            def terminate(self):
                self.terminated = True

            def kill(self):
                self.killed = True

            async def wait(self):
                self.returncode = 0
                return 0

        xvfb = FakeProc(101)
        app = FakeProc(202)
        calls = []

        async def fake_exec(*argv, **kw):
            calls.append((argv, kw))
            return xvfb if argv[0] == "Xvfb" else app

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            exe = folder / "2ship.appimage"
            exe.write_bytes(b"\x7fELF")
            rom = folder / "mm.z64"
            rom.write_bytes(b"\x00")
            prov = ports.PortsProvider.__new__(ports.PortsProvider)
            prov._supply_env = lambda _entry: {}
            job = Job()
            with (mock.patch.object(ports.shutil, "which", return_value="/usr/bin/Xvfb"),
                  mock.patch.object(ports, "_free_display", return_value=99),
                  mock.patch.object(ports, "_clear_appimage_extractions"),
                  mock.patch.object(ports, "_archives_since", return_value={str(folder / "mm.o2r"): 1234}),
                  mock.patch.object(ports.asyncio, "sleep", side_effect=lambda *_: asyncio.sleep(0)),
                  mock.patch.object(ports.asyncio, "create_subprocess_exec", side_effect=fake_exec),
                  mock.patch.object(ports.os, "killpg") as killpg):
                asyncio.run(prov._prepare({"slug": "2ship2harkinian"}, folder, exe,
                                          [{"path": str(rom)}], job))

        app_kw = next(kw for argv, kw in calls if argv[0] == str(exe))
        self.assertTrue(app_kw.get("start_new_session"))
        self.assertEqual(app_kw["env"]["SDL_AUDIODRIVER"], "dummy")
        self.assertEqual(app_kw["env"]["SDL_JOYSTICK_HIDAPI"], "0")
        self.assertEqual(app_kw["env"]["SDL_HIDAPI_DISABLED"], "1")
        killpg.assert_called_once_with(202, signal.SIGTERM)
        self.assertTrue(xvfb.terminated)


if __name__ == "__main__":
    unittest.main()
