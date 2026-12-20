"""OBS-04: Quick Settings volume never goes past 100 %."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import system


class Volume(unittest.IsolatedAsyncioTestCase):
    def make(self):
        ctx = SimpleNamespace(db=SimpleNamespace(setting=lambda k, d=None: d, set_setting=lambda *a: None),
                              rpc=SimpleNamespace(notify=mock.Mock()))
        return system.System(ctx)

    async def set(self, volume):
        sysm = self.make()
        status = {"available": True, "volume": 0, "muted": False, "sinks": [], "defaultSink": ""}
        with mock.patch.object(system.shutil, "which", return_value="/usr/bin/wpctl"), \
             mock.patch.object(system.procutil, "run", mock.AsyncMock(return_value="")) as run, \
             mock.patch.object(system.System, "rpc_audio_status", mock.AsyncMock(return_value=status)):
            await sysm.rpc_set_volume(volume)
        return run.await_args.args[0]

    async def test_caps_at_100(self):
        argv = await self.set(120)
        self.assertEqual(argv[-1], "100%")
        self.assertIn("-l", argv)
        self.assertEqual(argv[argv.index("-l") + 1], "1.0")

    async def test_floor_and_passthrough(self):
        self.assertEqual((await self.set(-5))[-1], "0%")
        self.assertEqual((await self.set(55))[-1], "55%")


if __name__ == "__main__":
    unittest.main()
