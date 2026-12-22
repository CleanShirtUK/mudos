"""B25: a stopping desktop daemon ends its helpers (pending store sign-ins,
the mudos-discord bridge, Steam's live chat) instead of leaving them running."""

from __future__ import annotations

import asyncio
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.discord import DiscordBridge
from mudosd.library import Library
from mudosd.social import Network, Social


class _Provider:
    def __init__(self, pid: str, fail: bool = False, hang: bool = False) -> None:
        self.id = pid
        self.fail = fail
        self.hang = hang
        self.cancelled = False

    async def sign_in_cancel(self) -> None:
        if self.hang:
            await asyncio.sleep(3600)
        if self.fail:
            raise RuntimeError("boom")
        self.cancelled = True


class CancelSignInsTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_provider_is_cancelled_even_if_one_fails(self) -> None:
        good, bad, other = _Provider("ea"), _Provider("ubisoft", fail=True), _Provider("gog")
        lib = SimpleNamespace(providers={p.id: p for p in (good, bad, other)})
        await Library.cancel_sign_ins(lib)
        self.assertTrue(good.cancelled)
        self.assertTrue(other.cancelled)

    async def test_a_hung_cancel_does_not_hold_up_the_stop(self) -> None:
        hung, good = _Provider("ea", hang=True), _Provider("gog")
        lib = SimpleNamespace(providers={p.id: p for p in (hung, good)})
        with patch("mudosd.library.CANCEL_SIGN_IN_TIMEOUT", 0.2):
            await asyncio.wait_for(Library.cancel_sign_ins(lib), 5)
        self.assertTrue(good.cancelled)


class DiscordBridgeCloseTests(unittest.IsolatedAsyncioTestCase):
    def _bridge(self) -> DiscordBridge:
        bridge = DiscordBridge.__new__(DiscordBridge)
        bridge._proc = None
        return bridge

    async def test_helper_that_exits_on_eof_is_ended(self) -> None:
        bridge = self._bridge()
        bridge._proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import sys; sys.stdin.read()", stdin=asyncio.subprocess.PIPE)
        await bridge.close()
        self.assertIsNone(bridge._proc)

    async def test_helper_that_ignores_eof_is_terminated(self) -> None:
        bridge = self._bridge()
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", "import time; time.sleep(60)", stdin=asyncio.subprocess.PIPE)
        bridge._proc = proc
        await bridge.close()
        self.assertIsNotNone(proc.returncode)

    async def test_nothing_running_is_fine(self) -> None:
        await self._bridge().close()


class SocialCloseTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_network_is_closed_even_if_one_fails(self) -> None:
        closed: list[str] = []

        class Net(Network):
            def __init__(self, nid: str, fail: bool = False) -> None:
                self.id, self.fail = nid, fail

            async def close(self) -> None:
                if self.fail:
                    raise RuntimeError("boom")
                closed.append(self.id)

        social = SimpleNamespace(networks={n.id: n for n in (Net("steam"), Net("discord", fail=True), Net("fluxer"))})
        await Social.close(social)
        self.assertEqual(closed, ["steam", "fluxer"])


if __name__ == "__main__":
    unittest.main()
