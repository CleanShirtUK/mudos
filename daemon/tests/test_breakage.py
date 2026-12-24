"""What impatient players, power cuts, bad networks and bad data did to a real
daemon (breakage test, 24 December 2026), each kept from coming back."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.jobs import JobQueue
from mudosd.library import Library
from mudosd.rpc import RpcError


class FilesInUse(unittest.TestCase):
    """A game is not started while its files go, nor removed while it runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.game = {"id": "epic:1", "provider": "epic", "title": "Hades", "installed": True, "extra": {}}
        ctx = SimpleNamespace(paths=SimpleNamespace(data=Path(tmp.name)), rpc=mock.Mock(),
                              launcher=SimpleNamespace(current=None),
                              db=SimpleNamespace(game=lambda _id: self.game))
        ctx.jobs = JobQueue(ctx)
        self.ctx, self.lib = ctx, Library(ctx, [SimpleNamespace(id="epic")])

    def test_no_play_while_being_removed(self):
        self.lib.rpc_uninstall("epic:1")
        with self.assertRaisesRegex(RpcError, "being uninstalled"):
            asyncio.run(self.lib.rpc_launch("epic:1"))

    def test_no_uninstall_while_running(self):
        self.ctx.launcher.current = {"gameId": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")
        self.assertEqual(self.ctx.jobs.jobs, [])

    def test_no_uninstall_of_the_port_playing_it(self):
        self.ctx.launcher.current = {"gameId": "romm:9", "via": "epic:1", "state": "running"}
        with self.assertRaisesRegex(RpcError, "Quit it first"):
            self.lib.rpc_uninstall("epic:1")


if __name__ == "__main__":
    unittest.main()
