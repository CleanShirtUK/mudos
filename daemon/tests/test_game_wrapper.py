"""Tests for SteamLinuxRuntime_sniper switching in system/lib/mudos-game-wrapper."""

from __future__ import annotations

import os
import runpy
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
WRAPPER = REPO / "system/lib/mudos-game-wrapper"


class GameWrapperSniperTests(unittest.TestCase):
    def setUp(self):
        self.mod = runpy.run_path(str(WRAPPER), run_name="wrapper")
        self.td = tempfile.TemporaryDirectory()
        self.addCleanup(self.td.cleanup)
        self.root = Path(self.td.name)
        self.common = self.root / "steamapps" / "common"
        self.soldier = self.common / "SteamLinuxRuntime_soldier" / "_v2-entry-point"
        self.scout = self.common / "SteamLinuxRuntime" / "scout-on-soldier-entry-point-v2"
        self.sniper = self.common / "SteamLinuxRuntime_sniper" / "_v2-entry-point"
        for p in (self.soldier, self.scout, self.sniper):
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("#!/bin/sh\n")
            os.chmod(p, 0o755)
        self.game_dir = self.common / "HL2DM"
        self.game_dir.mkdir(parents=True)

    def _scout_cmd(self, exe: Path, *args: str) -> list[str]:
        return [
            str(self.soldier), "--verb=waitforexitandrun", "--",
            str(self.scout), "--",
            str(exe), *args,
        ]

    def test_rewrites_sniper_requiring_script(self):
        script = self.game_dir / "hl2mp.sh"
        script.write_text('#!/bin/bash\n. /etc/os-release\nif [ "$VERSION_CODENAME" != "sniper" ]; then\n'
                          'echo "FATAL: not in sniper runtime environment"\nexit 1\nfi\n')
        env = {"HOME": str(self.root / "home"), "STEAM_COMPAT_TOOL_PATHS": str(self.scout.parent)}
        cmd = self._scout_cmd(script, "-steam")
        out = self.mod["sniper_runtime"](cmd, env)
        self.assertEqual(out, [str(self.sniper), "--verb=waitforexitandrun", "--", str(script), "-steam"])
        self.assertEqual(env["STEAM_COMPAT_TOOL_PATHS"], str(self.sniper.parent))

    def test_leaves_ordinary_scout_script_and_elf_untouched(self):
        scout_script = self.game_dir / "launch.sh"
        scout_script.write_text('#!/bin/sh\nexec ./game "$@"\n')
        elf = self.game_dir / "game.x86_64"
        elf.write_bytes(b"\x7fELF\x02\x01\x01\x00sniper runtime")
        for target in (scout_script, elf):
            env = {"HOME": str(self.root / "home"), "STEAM_COMPAT_TOOL_PATHS": str(self.scout.parent)}
            cmd = self._scout_cmd(target, "-flag")
            self.assertEqual(self.mod["sniper_runtime"](cmd, env), cmd)
            self.assertEqual(env["STEAM_COMPAT_TOOL_PATHS"], str(self.scout.parent))

    def test_honors_explicit_env_override(self):
        script = self.game_dir / "launch.sh"
        script.write_text("#!/bin/sh\nexec ./game\n")
        env = {"HOME": str(self.root / "home"), "MUDOS_STEAM_RUNTIME": "sniper"}
        cmd = self._scout_cmd(script)
        out = self.mod["sniper_runtime"](cmd, env)
        self.assertEqual(out[0], str(self.sniper))

    def test_noops_when_sniper_entry_missing(self):
        self.sniper.unlink()
        script = self.game_dir / "hl2mp.sh"
        script.write_text('#!/bin/bash\n# requires SteamLinuxRuntime_sniper\n')
        env = {"HOME": str(self.root / "home"), "STEAM_COMPAT_TOOL_PATHS": str(self.scout.parent)}
        cmd = self._scout_cmd(script)
        self.assertEqual(self.mod["sniper_runtime"](cmd, env), cmd)
        self.assertEqual(env["STEAM_COMPAT_TOOL_PATHS"], str(self.scout.parent))


if __name__ == "__main__":
    unittest.main()
