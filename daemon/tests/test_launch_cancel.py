"""P0-2: a Quit while a game is still "starting" (saves syncing, prefix or
sign-in running) cancels the start cleanly instead of leaving the launcher
wedged in "stopping", and the next Play works."""

from __future__ import annotations

import asyncio
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd import launcher as launcher_mod
from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import JobQueue
from mudosd.launcher import LaunchCancelled, Launcher
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers.base import LaunchSpec, Provider
from mudosd.rpc import RpcServer


class SlowProvider(Provider):
    id = "fake"
    name = "Fake"

    def __init__(self, ctx):
        super().__init__(ctx)
        self.gate: asyncio.Event | None = None
        self.entered: asyncio.Event | None = None

    async def catalogue(self) -> list[dict]:
        return [{"key": "g", "title": "Game", "platform": "linux", "installed": True,
                 "install_path": "/tmp/g", "install_size": 1}]

    async def launch(self, game: dict) -> LaunchSpec:
        if self.entered:
            self.entered.set()
        if self.gate:
            await self.gate.wait()      # a long prefix prep or sign-in
        return LaunchSpec(argv=["true"])


class FakeSaves:
    async def before(self, game_id):
        return None

    def in_conflict(self, game_id):
        return False


class FakeProc:
    returncode = None
    pid = 4242


class LaunchCancelTests(unittest.TestCase):
    def _ctx(self, tmp: Path):
        paths = Paths(home=tmp / "home", runtime=tmp / "run")
        paths.ensure()
        ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        ctx.rpc.notify = lambda *a, **k: None
        ctx.jobs = JobQueue(ctx)
        ctx.saves = FakeSaves()
        ctx.framegen = SimpleNamespace(env_for=lambda g: {})
        ctx.launcher = Launcher(ctx)
        ctx.launcher.session_env = {"DISPLAY": ":0"}
        prov = SlowProvider(ctx)
        ctx.library = Library(ctx, [prov])
        ctx.db.sync_provider("fake", [{"key": "g", "title": "Game", "platform": "linux",
                                       "installed": True, "install_path": "/tmp/g",
                                       "install_size": 1}], mounted_storage_ids={"internal"})
        return ctx, prov

    def _stub_process_side(self, lch: Launcher):
        async def noop(*a, **k):
            return None
        lch._end_leftovers = noop
        lch._wait = noop
        lch._discover_units = noop
        lch._pass_setup_dialogs = noop
        lch._watch_launch_progress = noop
        lch._write_game_file = lambda *a, **k: None

    def test_quit_while_starting_then_launch_again(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                ctx, prov = self._ctx(Path(td))
                lch = ctx.launcher
                self._stub_process_side(lch)
                prov.gate = asyncio.Event()
                prov.entered = asyncio.Event()
                spawned = []

                async def fake_exec(*argv, **kw):
                    spawned.append(argv)
                    return FakeProc()

                with mock.patch.object(launcher_mod.asyncio, "create_subprocess_exec", fake_exec):
                    first = asyncio.create_task(ctx.library.rpc_launch("fake:g"))
                    await asyncio.wait_for(prov.entered.wait(), 2)
                    self.assertEqual(lch.current["state"], "starting")

                    await ctx.library.rpc_quit()
                    self.assertIsNone(lch.current)
                    result = await asyncio.wait_for(first, 2)
                    self.assertEqual(result["state"], "cancelled")
                    self.assertIsNone(lch.current)
                    self.assertEqual(spawned, [])
                    self.assertEqual(ctx.library._launching, "")

                    # The next Play starts normally.
                    prov.gate = None
                    state = await asyncio.wait_for(ctx.library.rpc_launch("fake:g"), 2)
                    self.assertEqual(state["state"], "running")
                    self.assertEqual(len(spawned), 1)
                    self.assertEqual(lch.current["gameId"], "fake:g")
        asyncio.run(scenario())

    def test_quit_while_starting_stops_launch_before_systemd_run(self):
        """A quit that lands between begin_starting and launch() (the
        preparation not being cancellable) still stops the start."""
        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                ctx, _ = self._ctx(Path(td))
                lch = ctx.launcher
                self._stub_process_side(lch)
                spawned = []

                async def fake_exec(*argv, **kw):
                    spawned.append(argv)
                    return FakeProc()

                game = ctx.library.game("fake:g")
                with mock.patch.object(launcher_mod.asyncio, "create_subprocess_exec", fake_exec):
                    lch.begin_starting(game)
                    await lch.quit()
                    self.assertIsNone(lch.current)
                    with self.assertRaises(LaunchCancelled):
                        await lch.launch(game, LaunchSpec(argv=["true"]))
                    self.assertEqual(spawned, [])
                    self.assertIsNone(lch.current)
                    # The flag is spent: a fresh start works.
                    lch.begin_starting(game)
                    state = await lch.launch(game, LaunchSpec(argv=["true"]))
                    self.assertEqual(state["state"], "running")
        asyncio.run(scenario())

    def test_quit_during_end_leftovers_wins(self):
        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                ctx, _ = self._ctx(Path(td))
                lch = ctx.launcher
                self._stub_process_side(lch)
                spawned = []

                async def fake_exec(*argv, **kw):
                    spawned.append(argv)
                    return FakeProc()

                async def leftovers(*a, **k):
                    await lch.quit()            # the player quits right here
                lch._end_leftovers = leftovers
                game = ctx.library.game("fake:g")
                with mock.patch.object(launcher_mod.asyncio, "create_subprocess_exec", fake_exec):
                    lch.begin_starting(game)
                    with self.assertRaises(LaunchCancelled):
                        await lch.launch(game, LaunchSpec(argv=["true"]))
                self.assertEqual(spawned, [])
                self.assertIsNone(lch.current)
        asyncio.run(scenario())

    def test_abort_starting_clears_a_prelaunch_record_in_any_state(self):
        with tempfile.TemporaryDirectory() as td:
            ctx, _ = self._ctx(Path(td))
            lch = ctx.launcher
            lch.begin_starting(ctx.library.game("fake:g"))
            lch.current["state"] = "stopping"     # the old wedge
            lch.abort_starting("fake:g")
            self.assertIsNone(lch.current)

    def test_cancel_ensure_proton_kills_and_awaits_child_before_releasing_lock(self):
        from mudosd.providers import windows

        events = []

        class StubProc:
            def __init__(self):
                self.returncode = None
                self.killed = asyncio.Event()
                self.done = asyncio.Event()

            async def wait(self):
                try:
                    await self.done.wait()
                except asyncio.CancelledError:
                    raise
                self.returncode = -9
                events.append("waited")
                return -9

            def kill(self):
                events.append("killed")
                self.killed.set()
                self.done.set()

        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                proc = StubProc()

                async def fake_exec(*argv, **kw):
                    events.append("started")
                    return proc

                with mock.patch.object(windows, "proton_dir", return_value=None), \
                        mock.patch.object(windows, "umu_run", return_value="/usr/bin/umu-run"), \
                        mock.patch.object(windows.asyncio, "create_subprocess_exec", fake_exec):
                    task = asyncio.create_task(windows.ensure_proton(root, root / "Games"))
                    await asyncio.sleep(0.05)
                    self.assertTrue(windows._fetching.locked())
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    self.assertFalse(windows._fetching.locked())
                    self.assertEqual(events, ["started", "killed", "waited"])

        asyncio.run(scenario())

    def test_repeated_cancel_ensure_proton_keeps_lock_until_child_exits(self):
        from mudosd.providers import windows

        events = []

        class StubProc:
            def __init__(self):
                self.returncode = None
                self.killed = asyncio.Event()
                self.allow_exit = asyncio.Event()

            async def wait(self):
                await self.allow_exit.wait()
                self.returncode = -9
                events.append("waited")
                return -9

            def kill(self):
                events.append("killed")
                self.killed.set()

        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                proc = StubProc()

                async def fake_exec(*argv, **kw):
                    events.append("started")
                    return proc

                with mock.patch.object(windows, "proton_dir", return_value=None), \
                        mock.patch.object(windows, "umu_run", return_value="/usr/bin/umu-run"), \
                        mock.patch.object(windows.asyncio, "create_subprocess_exec", fake_exec):
                    task = asyncio.create_task(windows.ensure_proton(root, root / "Games"))
                    await asyncio.sleep(0.02)
                    self.assertTrue(windows._fetching.locked())

                    # First cancel triggers kill; child exit is still pending.
                    task.cancel()
                    await asyncio.wait_for(proc.killed.wait(), 1)
                    await asyncio.sleep(0.02)
                    self.assertTrue(windows._fetching.locked())
                    self.assertFalse(task.done())

                    # Second and third cancels during cleanup must NOT release the lock early.
                    task.cancel()
                    await asyncio.sleep(0.02)
                    self.assertTrue(windows._fetching.locked())
                    self.assertFalse(task.done())

                    task.cancel()
                    await asyncio.sleep(0.02)
                    self.assertTrue(windows._fetching.locked())
                    self.assertFalse(task.done())

                    # Once the child exits, cancellation propagates and the lock releases.
                    proc.allow_exit.set()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    self.assertFalse(windows._fetching.locked())
                    self.assertEqual(events, ["started", "killed", "waited"])

        asyncio.run(scenario())

    def test_cancel_ensure_proton_handles_process_lookup_error(self):
        from mudosd.providers import windows

        events = []

        class ExitedProc:
            def __init__(self):
                self.returncode = None
                self.allow_exit = asyncio.Event()

            async def wait(self):
                await self.allow_exit.wait()
                self.returncode = 0
                events.append("waited")
                return 0

            def kill(self):
                events.append("kill_race")
                self.allow_exit.set()
                raise ProcessLookupError("No such process")

        async def scenario():
            with tempfile.TemporaryDirectory() as td:
                root = Path(td)
                proc = ExitedProc()

                async def fake_exec(*argv, **kw):
                    events.append("started")
                    return proc

                with mock.patch.object(windows, "proton_dir", return_value=None), \
                        mock.patch.object(windows, "umu_run", return_value="/usr/bin/umu-run"), \
                        mock.patch.object(windows.asyncio, "create_subprocess_exec", fake_exec):
                    task = asyncio.create_task(windows.ensure_proton(root, root / "Games"))
                    await asyncio.sleep(0.02)
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                    self.assertFalse(windows._fetching.locked())
                    self.assertEqual(events, ["started", "kill_race", "waited"])

        asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
