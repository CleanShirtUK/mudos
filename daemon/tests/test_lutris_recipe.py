"""The safe Lutris subset (lutris_recipe.py): what parses, what is refused
(execute, paths out of $GAMEDIR, loader variables, odd registry keys), and
a script carried out by the local provider."""

from __future__ import annotations

import asyncio
import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

from mudosd import lutris_recipe
from mudosd.lutris_recipe import RecipeError
from mudosd.providers import local as local_mod
from mudosd.rpc import RpcError

try:
    from .test_local_games import PE, ProviderTestCase
except ImportError:                       # run as a top-level module (the whole suite)
    from test_local_games import PE, ProviderTestCase

GOOD = """
name: Star Pilot
game_slug: star-pilot
script:
  files:
    - setup: "N/A:Select the game's setup file"
    - patch: https://example.invalid/patch.zip
  game:
    exe: $GAMEDIR/drive_c/Games/Star Pilot/StarPilot.exe
    args: -windowed -nointro
    prefix: $GAMEDIR
    arch: win64
  installer:
    - task:
        name: create_prefix
        prefix: $GAMEDIR
    - task:
        name: winetricks
        app: vcrun2019 d3dcompiler_47
    - task:
        name: wineexec
        executable: setup
        args: /SILENT /DIR="C:\\\\Games\\\\Star Pilot"
    - extract:
        file: patch
        dst: $GAMEDIR/drive_c/Games/Star Pilot
    - write_config:
        file: $GAMEDIR/drive_c/Games/Star Pilot/settings.ini
        section: Video
        key: Fullscreen
        value: 1
    - task:
        name: set_regedit
        path: HKEY_CURRENT_USER\\Software\\StarPilot
        key: Intro
        value: "0"
        type: REG_DWORD
  wine:
    overrides:
      dinput8: n,b
      xinput1_3: native
  system:
    env:
      DXVK_ASYNC: "1"
"""


def _script(installer: str = "", game: str = "  game:\n    exe: $GAMEDIR/drive_c/g.exe\n", extra: str = "") -> str:
    return f"name: T\nscript:\n  files:\n    - setup: N/A:pick\n{game}{extra}  installer:\n{installer}"


class Parsing(unittest.TestCase):
    def test_a_good_script(self):
        r = lutris_recipe.parse(GOOD)
        self.assertEqual(r.name, "Star Pilot")
        self.assertEqual(r.files["setup"], "ask:Select the game's setup file")
        self.assertEqual(r.files["patch"], "https://example.invalid/patch.zip")
        self.assertEqual(r.args, ["-windowed", "-nointro"])
        self.assertEqual(r.dll_overrides, "dinput8=n,b;xinput1_3=n")
        self.assertEqual(r.env, {"DXVK_ASYNC": "1"})
        before, inst, after = r.split()
        self.assertEqual([s.op for s in before], ["prefix", "winetricks"])
        self.assertEqual(inst.args["exe"], "$FILE:setup")
        self.assertEqual([s.op for s in after], ["extract", "write", "regedit"])
        reg = lutris_recipe.reg_file(after[2])
        self.assertIn("[HKEY_CURRENT_USER\\Software\\StarPilot]", reg)
        self.assertIn('"Intro"=dword:00000000', reg)

    def test_execute_and_lutris_ui_steps_are_refused(self):
        for step in ("    - execute:\n        command: rm -rf ~\n",
                     "    - execute:\n        file: $GAMEDIR/x.sh\n",
                     "    - input_menu:\n        id: lang\n",
                     "    - insert-disc:\n        requires: x\n"):
            with self.assertRaises(RecipeError, msg=step) as err:
                lutris_recipe.parse(_script(step))
            self.assertIn("not run" if "execute" in step else "Lutris", str(err.exception))

    def test_unknown_steps_and_tasks_are_refused(self):
        for step in ("    - rename:\n        src: $GAMEDIR/a\n        dst: $GAMEDIR/b\n",
                     "    - task:\n        name: dosexec\n",
                     "    - task:\n        name: wineexec\n        executable: /usr/bin/bash\n"):
            with self.assertRaises(RecipeError, msg=step):
                lutris_recipe.parse(_script(step))

    def test_paths_cannot_leave_the_game_folder(self):
        for step in ("    - move:\n        src: setup\n        dst: $GAMEDIR/../../.bashrc\n",
                     "    - write_file:\n        file: /home/mudos/.profile\n        content: x\n",
                     "    - mkdir: $HOME/x\n",
                     "    - chmodx: $GAMEDIR/../x\n",
                     "    - extract:\n        file: setup\n        dst: $XDG_CONFIG_HOME\n"):
            with self.assertRaises(RecipeError, msg=step):
                lutris_recipe.parse(_script(step))
        with self.assertRaises(RecipeError):
            lutris_recipe.parse(_script("", game="  game:\n    exe: $GAMEDIR/../../bin/sh\n"))
        with self.assertRaises(RecipeError):
            lutris_recipe.parse(_script("", game="  game:\n    exe: x.exe\n    prefix: $HOME/.wine\n"))

    def test_files_must_be_given_or_https(self):
        for spec in ("http://example.invalid/x.exe", "file:///etc/passwd", "/etc/passwd", "$GAMEDIR/x"):
            with self.assertRaises(RecipeError, msg=spec):
                lutris_recipe.parse(f"name: T\nscript:\n  files:\n    - f: {spec}\n  installer: []\n")

    def test_variables_registry_and_verbs_are_checked(self):
        bad = ["  system:\n    env:\n      LD_PRELOAD: /tmp/x.so\n",
               "  system:\n    env:\n      PATH: /tmp\n",
               "  wine:\n    overrides:\n      'd3d9;rm': n\n"]
        for extra in bad:
            with self.assertRaises(RecipeError, msg=extra):
                lutris_recipe.parse(_script("", extra=extra))
        for step in (("    - task:\n        name: set_regedit\n        path: HKEY_LOCAL_MACHINE\\\\System\\\\CurrentControlSet\n"
                      "        key: x\n        value: y\n"),
                     "    - task:\n        name: winetricks\n        app: '--unattended; rm'\n"):
            with self.assertRaises(RecipeError, msg=step):
                lutris_recipe.parse(_script(step))

    def test_not_yaml_or_not_a_script(self):
        for text in ("{{{", "just text", "- a\n- b\n"):
            with self.assertRaises(RecipeError):
                lutris_recipe.parse(text)

    def test_one_installer_only(self):
        step = "    - task:\n        name: wineexec\n        executable: setup\n"
        with self.assertRaises(RecipeError):
            lutris_recipe.parse(_script(step + step))

    def test_expand_stays_inside(self):
        root = Path(tempfile.mkdtemp())
        try:
            self.assertEqual(lutris_recipe.expand("$GAMEDIR/drive_c/x", root, root, {}), (root / "drive_c/x").resolve())
            (root / "link").symlink_to("/etc")
            with self.assertRaises(RecipeError):
                lutris_recipe.expand("$GAMEDIR/link/passwd", root, root, {})
            with self.assertRaises(RecipeError):
                lutris_recipe.expand("$FILE:nope", root, root, {})
        finally:
            shutil.rmtree(root)


class CarriedOut(ProviderTestCase):
    def _fake_wine(self):
        """umu-run, for wineboot: makes the prefix as Proton would (pfx/drive_c)."""
        calls = []

        async def exec_(*argv, **kw):
            calls.append(argv)
            prefix = Path(kw["env"]["WINEPREFIX"])
            (prefix / "pfx/drive_c/windows").mkdir(parents=True, exist_ok=True)
            proc = AsyncMock()
            proc.wait = AsyncMock(return_value=0)
            return proc
        return calls, exec_

    def test_a_script_without_an_installer_installs_into_the_prefix(self):
        payload = self.tmp / "game.zip"
        with zipfile.ZipFile(payload, "w") as zf:
            zf.writestr("Star/StarPilot.exe", PE)
        session = "abcdef12"
        up = self.p.upload_dir(session)
        up.mkdir(parents=True)
        shutil.copy(payload, up / "setup.zip")
        script = ("name: Star Pilot\nscript:\n  files:\n    - setup: N/A:the game's zip\n"
                  "  game:\n    exe: $GAMEDIR/drive_c/Star/StarPilot.exe\n    args: -windowed\n"
                  "  installer:\n    - task:\n        name: create_prefix\n"
                  "    - extract:\n        file: setup\n        dst: $GAMEDIR/drive_c/Star\n"
                  "    - write_file:\n        file: $GAMEDIR/drive_c/Star/steam_appid.txt\n        content: '480'\n"
                  "  wine:\n    overrides:\n      dinput8: n,b\n")
        calls, exec_ = self._fake_wine()
        with patch.object(local_mod.asyncio, "create_subprocess_exec", exec_):
            out = asyncio.run(self.p.rpc_lutris(script, session=session))
            asyncio.run(self.jobs.run())
        self.assertEqual(self.jobs.jobs[-1].state, "done", self.jobs.jobs[-1].error)
        key = out["gameId"].split(":")[1]
        m = self.p.read_manifest(key)
        self.assertEqual((m["exe"], m["exeRoot"], m["source"]), ("drive_c/Star/StarPilot.exe", "prefix", "lutris"))
        self.assertEqual(m["dll_overrides"], "dinput8=n,b")
        root = self.ctx.paths.games / "prefixes" / f"local-{key}" / "pfx"
        self.assertTrue((root / "drive_c/Star/StarPilot.exe").is_file())
        self.assertEqual((root / "drive_c/Star/steam_appid.txt").read_text(), "480")
        self.assertIn("wineboot", calls[0])
        spec = asyncio.run(self.p.launch(self.game(key)))
        self.assertEqual(spec.argv[2:], ["-windowed"])
        self.assertEqual(spec.env["WINEDLLOVERRIDES"], "dinput8=n,b")

    def test_an_installer_script_defers_the_rest_until_it_has_run(self):
        session = "abcdef34"
        up = self.p.upload_dir(session)
        up.mkdir(parents=True)
        (up / "setup.exe").write_bytes(PE)
        script = ("name: Inst\nscript:\n  files:\n    - setup: N/A:setup\n"
                  "  game:\n    exe: $GAMEDIR/drive_c/Inst/Inst.exe\n"
                  "  installer:\n    - task:\n        name: wineexec\n        executable: setup\n        args: /S\n"
                  "    - write_file:\n        file: $GAMEDIR/drive_c/Inst/done.txt\n        content: ok\n")
        _calls, exec_ = self._fake_wine()
        with patch.object(local_mod.asyncio, "create_subprocess_exec", exec_):
            out = asyncio.run(self.p.rpc_lutris(script, session=session))
            asyncio.run(self.jobs.run())
            key = out["gameId"].split(":")[1]
            spec = asyncio.run(self.p.launch(self.game(key)))
            self.assertTrue(spec.pointer)
            self.assertEqual(spec.argv[2:], ["/S"])
            root = self.ctx.paths.games / "prefixes" / f"local-{key}" / "pfx"
            (root / "drive_c/Inst").mkdir(parents=True, exist_ok=True)
            (root / "drive_c/Inst/Inst.exe").write_bytes(PE)       # the installer ran
            asyncio.run(spec.after_exit())
        self.assertEqual((root / "drive_c/Inst/done.txt").read_text(), "ok")
        self.assertEqual(self.p.read_manifest(key)["exe"], "drive_c/Inst/Inst.exe")

    def test_missing_files_and_refused_scripts(self):
        with self.assertRaises(RpcError):
            asyncio.run(self.p.rpc_lutris("name: x\nscript:\n  installer:\n    - execute:\n        command: id\n"))
        calls, exec_ = self._fake_wine()
        with patch.object(local_mod.asyncio, "create_subprocess_exec", exec_):
            asyncio.run(self.p.rpc_lutris(_script("    - task:\n        name: wineexec\n        executable: setup\n")))
            asyncio.run(self.jobs.run())
        self.assertEqual(self.jobs.jobs[-1].state, "failed")
        self.assertIn("needs the file setup", self.jobs.jobs[-1].error)
        self.assertEqual(calls, [], "nothing ran")
        self.assertEqual([p.name for p in self.p.root.iterdir() if not p.name.startswith(".")], [])


if __name__ == "__main__":
    unittest.main()
