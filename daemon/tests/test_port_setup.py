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


if __name__ == "__main__":
    unittest.main()
