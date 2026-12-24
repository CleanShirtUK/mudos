"""Downloads the player can steer: pause (keeping what arrived), resume, move
to the front or back, and prioritise (it goes next; the one running in its
store's lane pauses and carries on after it)."""
import asyncio
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.jobs import JobQueue, file_lock
from mudosd.rpc import RpcError


class Harness:
    def __init__(self, tmp):
        self.sent = []
        self.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, p: self.sent.append((m, p))),
                                   paths=SimpleNamespace(data=Path(tmp)))
        self.q = JobQueue(self.ctx)
        self.runs = []                       # (game, event) as each run starts
        self.gates = {}                      # game -> asyncio.Event that lets its run finish

    def work(self, game):
        async def run(job):
            self.runs.append(game)
            gate = self.gates.setdefault(game, asyncio.Event())
            await gate.wait()
        return run

    def submit(self, game):
        return self.q.submit(game, game, "install", self.work(game))

    def state(self, job):
        return job.state


async def settle():
    for _ in range(10):
        await asyncio.sleep(0)


class ControlTest(unittest.TestCase):
    def run_async(self, coro):
        return asyncio.run(coro)

    def test_move_front_and_back(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a, b, c = h.submit("romm:1"), h.submit("romm:2"), h.submit("romm:3")
                self.assertTrue(h.q.move(c.id, "front"))
                self.assertEqual([j.game_id for j in h.q.jobs], ["romm:3", "romm:1", "romm:2"])
                self.assertTrue(h.q.move(c.id, "back"))
                self.assertEqual([j.game_id for j in h.q.jobs], ["romm:1", "romm:2", "romm:3"])
                self.assertIn(("jobs.order", [a.id, b.id, c.id]), h.sent)
        self.run_async(go())

    def test_presses_while_a_download_is_still_stopping(self):
        """Pause, cancel and resume take a moment to land; the last press wins."""
        async def one(*presses):
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                h.q.start()
                job = h.submit("epic:1")
                await settle()
                for press in presses:
                    self.assertTrue(getattr(h.q, press)(job.id), press)
                await settle()
                h.q._runner.cancel()
                return job.state
        self.assertEqual(self.run_async(one("pause", "cancel")), "cancelled")
        self.assertEqual(self.run_async(one("pause", "resume")), "running")

    def test_cancel_wins_over_being_moved_aside(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                h.q.start()
                a, b = h.submit("epic:1"), h.submit("epic:2")
                await settle()
                h.q.prioritise(b.id)
                h.q.cancel(a.id)
                await settle()
                self.assertEqual((a.state, b.state), ("cancelled", "running"))
                h.q._runner.cancel()
        self.run_async(go())

    def test_install_straight_after_cancel_is_a_new_download(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                h.q.start()
                a = h.submit("epic:1")
                await settle()
                h.q.cancel(a.id)
                b = h.submit("epic:1")
                self.assertIsNot(a, b)
                await settle()
                self.assertEqual((a.state, b.state), ("cancelled", "running"))
                h.q._runner.cancel()
        self.run_async(go())

    def test_uninstall_never_stands_for_a_download(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                job = h.submit("epic:1")
                h.q.pause(job.id)
                with self.assertRaisesRegex(RpcError, "still in Downloads"):
                    h.q.submit("epic:1", "Hades", "uninstall", h.work("epic:1"))
                self.assertEqual(job.state, "paused")
        self.run_async(go())

    def test_running_job_cannot_be_moved(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a = h.submit("romm:1")
                h.q.start(); await settle()
                self.assertEqual(a.state, "running")
                self.assertFalse(h.q.move(a.id, "back"))
                h.q._runner.cancel()
        self.run_async(go())

    def test_pause_queued_then_resume(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a = h.submit("romm:1")
                self.assertTrue(h.q.pause(a.id))
                h.q.start(); await settle()
                self.assertEqual(a.state, "paused")
                self.assertEqual(h.runs, [])
                self.assertTrue(h.q.resume(a.id)); await settle()
                self.assertEqual(a.state, "running")
                h.gates["romm:1"].set(); await settle()
                self.assertEqual(a.state, "done")
                h.q._runner.cancel()
        self.run_async(go())

    def test_pause_running_keeps_it_and_frees_the_lane(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a, b = h.submit("romm:1"), h.submit("romm:2")
                h.q.start(); await settle()
                self.assertEqual((a.state, b.state), ("running", "queued"))
                h.q.pause(a.id); await settle()
                self.assertEqual((a.state, b.state), ("paused", "running"))
                h.gates["romm:2"].set(); await settle()
                self.assertEqual(b.state, "done")
                self.assertEqual(a.state, "paused")           # waits for the player
                h.q.resume(a.id); await settle()
                self.assertEqual(a.state, "running")
                self.assertEqual(h.runs, ["romm:1", "romm:2", "romm:1"])
                h.q._runner.cancel()
        self.run_async(go())

    def test_prioritise_pauses_the_running_one_until_after(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                big, mid, small = h.submit("romm:big"), h.submit("romm:mid"), h.submit("romm:small")
                other = h.submit("gog:1")                     # another store: left alone
                h.q.start(); await settle()
                self.assertEqual((big.state, other.state), ("running", "running"))
                self.assertTrue(h.q.prioritise(small.id)); await settle()
                self.assertEqual(small.state, "running")
                self.assertEqual(big.state, "queued")
                self.assertEqual(other.state, "running")
                self.assertEqual([j.game_id for j in h.q.jobs][:3], ["romm:small", "romm:big", "romm:mid"])
                h.gates["romm:small"].set(); await settle()
                self.assertEqual(big.state, "running")        # carries on next
                self.assertEqual(mid.state, "queued")
                h.q._runner.cancel()
        self.run_async(go())

    def test_prioritise_waits_for_one_that_would_start_over(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                big, small = h.submit("romm:big"), h.submit("romm:small")
                h.q.start(); await settle()
                big.resumable = False
                self.assertTrue(h.q.prioritise(small.id)); await settle()
                self.assertEqual((big.state, small.state), ("running", "queued"))
                self.assertEqual(h.q.jobs[0], small)
                h.gates["romm:big"].set(); await settle()
                self.assertEqual(small.state, "running")
                h.q._runner.cancel()
        self.run_async(go())

    def test_prioritise_a_paused_one_resumes_it(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a = h.submit("romm:1")
                h.q.pause(a.id)
                h.q.start()
                self.assertTrue(h.q.prioritise(a.id)); await settle()
                self.assertEqual(a.state, "running")
                h.q._runner.cancel()
        self.run_async(go())

    def test_installing_a_paused_game_again_resumes_it(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a = h.submit("romm:1")
                h.q.pause(a.id)
                self.assertIs(h.submit("romm:1"), a)
                self.assertEqual(a.state, "queued")
        self.run_async(go())

    def test_a_download_thread_stops_at_its_next_piece(self):
        """Cancelling the task leaves a thread running; check_stop ends it
        before it writes again, and the next run is not stopped."""
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                written, done = [], threading.Event()

                def download(job, token):
                    try:
                        for piece in range(200):
                            time.sleep(0.01)
                            job.check_stop(token)
                            written.append((token, piece))
                    finally:
                        done.set()

                async def work(job):
                    await asyncio.to_thread(download, job, job.run_token())

                a = h.q.submit("romm:1", "x", "install", work)
                h.q.start()
                await asyncio.sleep(0.1)
                h.q.pause(a.id)
                await asyncio.to_thread(done.wait, 5)
                first = len(written)
                await asyncio.sleep(0.1)
                self.assertEqual(len(written), first)        # nothing after the pause
                self.assertEqual(a.state, "paused")
                h.q.resume(a.id)
                await asyncio.sleep(0.1)
                self.assertTrue(any(t == 2 for t, _ in written))   # the second run writes
                h.q.cancel(a.id)
                h.q._runner.cancel()
        self.run_async(go())

    def test_cancel_stops_the_download_thread(self):
        """P1-11: Cancel halts the thread (it used to download the whole file
        into an unlinked .part while the next install sat at 0%)."""
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                written, done = [], threading.Event()

                def download(job, token):
                    try:
                        for piece in range(500):
                            time.sleep(0.01)
                            job.check_stop(token)
                            written.append(piece)
                    finally:
                        done.set()

                async def work(job):
                    await asyncio.to_thread(download, job, job.run_token())

                a = h.q.submit("romm:1", "x", "install", work)
                h.q.start()
                await asyncio.sleep(0.1)
                self.assertTrue(h.q.cancel(a.id))
                self.assertTrue(await asyncio.to_thread(done.wait, 2))
                first = len(written)
                await asyncio.sleep(0.1)
                self.assertEqual(len(written), first)
                self.assertLess(first, 100)
                h.q._runner.cancel()
        self.run_async(go())

    def test_paused_installs_survive_a_restart(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a, b = h.submit("romm:1"), h.submit("romm:2")
                h.q.pause(b.id)
                self.assertEqual(h.q.saved_installs(), [("romm:1", False), ("romm:2", True)])
        self.run_async(go())

    def test_running_saved_first(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                a, b = h.submit("romm:1"), h.submit("romm:2")
                h.q.start(); await settle()
                h.q.prioritise(b.id); await settle()
                self.assertEqual(h.q.saved_installs(), [("romm:2", False), ("romm:1", False)])
                h.q.pause(b.id); await settle()       # romm:1 runs again: first
                self.assertEqual(h.q.saved_installs(), [("romm:1", False), ("romm:2", True)])
                h.q._runner.cancel()
        self.run_async(go())

    def test_old_saved_list_still_reads(self):
        with tempfile.TemporaryDirectory() as tmp:
            h = Harness(tmp)
            (Path(tmp) / "pending-installs.json").write_text('["romm:1", "steam:2"]')
            self.assertEqual(h.q.saved_installs(), [("romm:1", False), ("steam:2", False)])

    def test_one_lock_per_file(self):
        self.assertIs(file_lock("/x/a.part"), file_lock(Path("/x/a.part")))
        self.assertIsNot(file_lock("/x/a.part"), file_lock("/x/b.part"))

class SmallBesideBigTest(unittest.TestCase):
    """A small RomM download starts beside a big one instead of waiting; one
    at a time beside it; never two big ones; not for stores without the slot."""

    def test_small_runs_beside_big(self):
        async def go():
            with tempfile.TemporaryDirectory() as tmp:
                h = Harness(tmp)
                big, small, small2, big2 = (h.submit(g) for g in ("romm:1", "romm:2", "romm:3", "romm:4"))
                big.total, small.total, small2.total, big2.total = 6 << 30, 30 << 20, 40 << 20, 3 << 30
                sbig, ssmall = h.submit("steam:1"), h.submit("steam:2")
                sbig.total, ssmall.total = 6 << 30, 30 << 20
                h.q.start(); await settle()
                self.assertEqual([j.state for j in (big, small, small2, big2)],
                                 ["running", "running", "queued", "queued"])
                self.assertEqual((sbig.state, ssmall.state), ("running", "queued"))
                h.gates["romm:2"].set(); await settle()      # the small one done: the next small one
                self.assertEqual([j.state for j in (big, small, small2, big2)],
                                 ["running", "done", "running", "queued"])
                h.gates["romm:3"].set(); await settle()      # no small left: the big one still waits
                self.assertEqual(big2.state, "queued")
                h.gates["romm:1"].set(); await settle()
                self.assertEqual(big2.state, "running")
                h.q._runner.cancel(); await settle()
        asyncio.run(go())


if __name__ == "__main__":
    unittest.main()
