"""P2-31: the SDL pad probe runs in a thread before an emulator launch, and
the launch's config reads what it found."""

import asyncio
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from mudosd.providers import emulation


def _provider():
    p = emulation.EmulationProvider.__new__(emulation.EmulationProvider)
    p.ctx = SimpleNamespace()
    return p


class PadPrefetch(unittest.TestCase):
    def setUp(self):
        emulation._PAD_CACHE.clear()
        self.addCleanup(emulation._PAD_CACHE.clear)

    def test_probe_runs_off_the_loop_and_is_reused(self):
        threads = []

        def probe():
            threads.append(threading.current_thread())
            return [{"name": "Pad"}]
        system = SimpleNamespace(id="3ds", flatpak="org.azahar_emu.Azahar", emulator={})
        with mock.patch.object(emulation, "_probe_gamepads_now", side_effect=probe) as now:
            asyncio.run(_provider().prefetch_pads(system))
            self.assertEqual(emulation._probe_gamepads(), [{"name": "Pad"}])
            self.assertEqual(now.call_count, 1)          # the launch reused it
        self.assertIsNot(threads[0], threading.main_thread())

    def test_rpcs3_prefetches_names(self):
        system = SimpleNamespace(id="ps3", flatpak="net.rpcs3.RPCS3", emulator={})
        with mock.patch.object(emulation, "_pad_names_now", return_value=["Pad"]) as now, \
             mock.patch.object(emulation, "_probe_gamepads_now") as pads:
            asyncio.run(_provider().prefetch_pads(system))
            self.assertEqual(emulation._pad_names(), ["Pad"])
        now.assert_called_once()
        pads.assert_not_called()

    def test_a_system_without_pad_config_probes_nothing(self):
        system = SimpleNamespace(id="megadrive", flatpak="", emulator={})
        with mock.patch.object(emulation, "_probe_gamepads_now") as pads, \
             mock.patch.object(emulation, "_pad_names_now") as names:
            asyncio.run(_provider().prefetch_pads(system))
        pads.assert_not_called()
        names.assert_not_called()

    def test_stale_result_is_probed_again(self):
        emulation._PAD_CACHE["pads"] = (0.0, [{"name": "Old"}])
        with mock.patch.object(emulation, "_probe_gamepads_now", return_value=[]) as now:
            self.assertEqual(emulation._probe_gamepads(), [])
        now.assert_called_once()


if __name__ == "__main__":
    unittest.main()
