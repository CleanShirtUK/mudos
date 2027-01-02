"""A port on a PC game the player owns but has not installed installs as one
job: the store's game first (as part of the port's download), then the port.
It used to queue the two side by side, so the port's job started at once and
failed with "Install <game> from Steam first."."""
import asyncio
import signal
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd.jobs import Job, JobQueue
from mudosd.providers import ports
from mudosd.providers.base import ProviderError
from mudosd.providers.ports import PortsProvider, Within

SPEC = {"id": "ae", "title": "Oddworld: Abe's Exoddus", "files": ["st.lvl", "mi.lvl"], "args": [], "ids": ["steam:15710"]}
ENTRY = {"slug": "relive", "name": "R.E.L.I.V.E.", "projectName": "R.E.L.I.V.E."}


class FakeDb:
    def __init__(self, games):
        self.rows = games

    def games(self, provider):
        return [g for g in self.rows if g["provider"] == provider]

    def game(self, game_id):
        return next((g for g in self.rows if g["id"] == game_id), None)


class FakeLibrary:
    def __init__(self, db, fail=False):
        self.db, self.fail = db, fail
        self.installed: list[str] = []
        self.providers = {"steam": SimpleNamespace(name="Steam")}
        self.play_with: dict[str, str] = {}
        self.submitted: list[str] = []

    async def install_now(self, game_id, job, storage_id=""):
        job.update(stage="Downloading", progress=0.5, force=True)
        if self.fail:
            raise ProviderError("disk full")
        self.installed.append(game_id)
        self.db.game(game_id).update(installed=True, install_path="/nonexistent/abe")

    async def refresh_now(self, provider_id):
        pass

    def set_play_with(self, game_id, via):
        self.play_with[game_id] = via

    def rpc_install(self, game_id, storage_id=""):
        self.submitted.append(game_id)
        return {"gameId": game_id}


def provider(fail=False, jobs=None):
    db = FakeDb([{"id": "steam:15710", "provider": "steam", "title": SPEC["title"], "installed": False,
                  "install_path": "", "art": {}, "user": {}}])
    library = FakeLibrary(db, fail)
    ctx = SimpleNamespace(db=db, library=library, jobs=jobs or JobQueue(SimpleNamespace()), rpc=None,
                          paths=SimpleNamespace(data=Path(tempfile.mkdtemp())))
    p = PortsProvider.__new__(PortsProvider)
    p.ctx = ctx
    p.adapters = {"relive": {"games": [SPEC], "exe": ["relive"]}}
    p._chosen = lambda: {"relive": ENTRY}
    p._builds = {}
    folder = Path(tempfile.mkdtemp())
    p._folder = lambda e: folder
    p._release = lambda e: {"version": "1"}
    p.fetched_port = []

    async def fetch(entry, job, release=None):
        p.fetched_port.append(entry["slug"])
        job.update(stage="Downloading the native version", force=True)
        (folder / "relive").write_text("")
        return release or {"version": "1"}, {}, folder / "relive"
    p._fetch = fetch
    return p


def crashes(sig):
    async def fake(argv, cwd, seconds=6):
        return sig
    return mock.patch.object(ports, "_crashes_at_start", fake)


def stages():
    seen: list[str] = []
    job = Job(game_id="ports:relive~ae", title=SPEC["title"], kind="install", _notify=lambda j: seen.append(j.stage))
    return job, seen


class OneJobTest(unittest.TestCase):
    def test_install_notice_includes_project_version_stage_and_first_error(self):
        p = provider()
        job, _ = stages()
        async def fail(entry, job, release=None):
            job.update(stage="Downloading the native version")
            raise OSError("connection lost")
        p._fetch = fail
        with self.assertLogs("mudosd.ports", level="ERROR") as logs, self.assertRaises(ProviderError) as err:
            asyncio.run(p.install({"key": "relive~ae", "title": SPEC["title"]}, job))
        for message in (str(err.exception), " ".join(logs.output)):
            self.assertIn("R.E.L.I.V.E. 1", message)
            self.assertIn("Downloading the native version", message)
            self.assertIn("connection lost", message)

    def test_store_game_is_fetched_inside_the_port_job(self):
        p = provider()
        job, seen = stages()
        with crashes(0), self.assertRaises(ProviderError) as err:   # (no game files at the fake path: stops after the fetch)
            asyncio.run(p._install_pc(ENTRY, "ae", job))
        self.assertEqual(p.ctx.library.installed, ["steam:15710"])
        self.assertEqual(p.fetched_port, ["relive"])
        # the port (small) and its check come before the game (large)
        self.assertLess(seen.index("Downloading the native version"),
                        seen.index("Fetching game data from Steam, downloading"))
        self.assertIn("Fetching game data from Steam, downloading", seen)
        self.assertNotIn("from Steam first", str(err.exception))
        self.assertIn("does not have the files", str(err.exception))

    def test_a_failed_fetch_fails_the_port_job_with_its_reason(self):
        p = provider(fail=True)
        job, _ = stages()
        with crashes(0), self.assertRaises(ProviderError) as err:
            asyncio.run(p._install_pc(ENTRY, "ae", job))
        self.assertEqual(str(err.exception), "disk full")

    def test_a_port_this_processor_cannot_run_fetches_no_game(self):
        p = provider()
        job, _ = stages()
        with crashes(signal.SIGILL), mock.patch.object(ports.shutil, "which", lambda name: "/usr/bin/" + name), \
                self.assertRaises(ProviderError) as err:
            asyncio.run(p._install_pc(ENTRY, "ae", job))
        self.assertIn("AVX-512", str(err.exception))
        self.assertEqual(p.ctx.library.installed, [])            # the game was not downloaded for nothing
        self.assertIn("AVX-512", p._builds[("relive", None)])     # and the port is no longer offered
        p._builds.clear()                                          # a restart of the daemon:
        self.assertIn("AVX-512", p.cannot_run(ENTRY))              # still known, from disk
        self.assertEqual(p.cannot_run({**ENTRY, "verified": {"version": "2"}}), "")   # a new release may

    def test_queues_one_job_not_two(self):
        p = provider()
        store = p._owned(SPEC)
        p._install_pc_game("relive", SPEC, store)
        self.assertEqual(p.ctx.library.submitted, ["ports:relive~ae"])
        self.assertEqual(p.ctx.library.play_with, {"steam:15710": "ports:relive~ae"})

    def test_waits_for_a_download_already_running(self):
        async def run2():
            jobs = JobQueue(SimpleNamespace())
            orig = jobs.wait_for
            jobs.wait_for = lambda gid: orig(gid, poll=0.01)
            p = provider(jobs=jobs)
            store_job = Job(game_id="steam:15710", title="Abe", kind="install", state="running")
            jobs.jobs.append(store_job)
            job, seen = stages()

            async def finish():
                await asyncio.sleep(0.05)
                p.ctx.db.game("steam:15710").update(installed=True, install_path="/nonexistent/abe")
                store_job.state = "done"
            asyncio.ensure_future(finish())
            got = await p._fetch_base(ENTRY, SPEC, p._owned(SPEC), job)
            return p, got, seen
        p, got, seen = asyncio.run(run2())
        self.assertTrue(got["installed"])
        self.assertEqual(p.ctx.library.installed, [])            # not downloaded twice
        self.assertIn("Waiting for Oddworld: Abe's Exoddus to finish downloading", seen)


class LaneTest(unittest.TestCase):
    def test_borrowed_lane_holds_that_store_queue(self):
        async def run():
            q = JobQueue(SimpleNamespace(rpc=SimpleNamespace(notify=lambda *a: None)))
            q._save = lambda: None
            order = []
            async with q.lane("steam", poll=0.01):
                self.assertIn("steam", q._held)
                order.append("held")
            self.assertNotIn("steam", q._held)
            q._busy["gog"] = asyncio.ensure_future(asyncio.sleep(0.05))
            t0 = asyncio.get_running_loop().time()

            async def free():
                await asyncio.sleep(0.05)
                del q._busy["gog"]
            asyncio.ensure_future(free())
            async with q.lane("gog", poll=0.01):
                order.append(round(asyncio.get_running_loop().time() - t0, 2) >= 0.04)
            return order
        self.assertEqual(asyncio.run(run()), ["held", True])

    def test_done_install_reads_ready_to_play(self):
        async def run():
            pushed = []
            q = JobQueue(SimpleNamespace(rpc=SimpleNamespace(notify=lambda m, p: pushed.append(p))))
            q._save = lambda: None
            q.start()

            async def work(job):
                pass
            q.submit("ports:x", "X", "install", work)
            for _ in range(50):
                await asyncio.sleep(0.01)
                if pushed and pushed[-1]["state"] == "done":
                    break
            q._runner.cancel()
            return pushed[-1]
        self.assertEqual(asyncio.run(run())["stage"], "Ready to play")


class WithinTest(unittest.TestCase):
    def test_prefixes_stages_and_passes_the_rest(self):
        job, seen = stages()
        w = Within(job, "Fetching game data from GOG")
        w.update(stage="Downloading", progress=0.25, force=True)
        self.assertEqual(seen[-1], "Fetching game data from GOG, downloading")
        self.assertEqual(job.progress, 0.25)
        self.assertEqual(w.kind, "install")


if __name__ == "__main__":
    unittest.main()


class BucketsTest(unittest.TestCase):
    """Available lists native versions one press installs; the Store only
    those that still need the player's game."""

    def card(self, slug, installed=False):
        return {"title": slug, "port": {"slug": slug, "installed": installed}}

    def test_ready_skips_installed_and_cannot_run(self):
        p = provider()
        entries = [{"slug": s} for s in ("a", "b", "c")]
        p.catalogue_entries = mock.AsyncMock(return_value=entries)
        p.sections = mock.AsyncMock(return_value=[
            {"id": "ports-ready", "items": [self.card("a"), self.card("b", installed=True), self.card("c")]},
            {"id": "ports-needed", "items": [self.card("d")]}])
        p._builds[("c", None)] = "cannot"
        self.assertEqual([c["port"]["slug"] for c in asyncio.run(p.rpc_ready())], ["a"])

    def test_store_reports_partial_shelves_before_unavailable_source(self):
        from mudosd.store import Store
        async def run():
            st = Store.__new__(Store)
            sent = []
            st.ctx = SimpleNamespace(rpc=SimpleNamespace(notify=lambda method, params: sent.append(params)),
                                     db=SimpleNamespace(setting=lambda _k, d=None: d))
            st._cache = {}
            st._mark_owned = lambda items: items
            st._ports = mock.AsyncMock(return_value=[{"id": "ports-needed", "items": [self.card("a")]}])
            st._steam_featured = mock.AsyncMock(return_value={})
            st._gog = mock.AsyncMock(return_value=[])
            async def unavailable():
                await asyncio.sleep(0.01)
                raise OSError("offline")
            st._epic_free = unavailable
            with mock.patch.object(Store, "country", new_callable=mock.PropertyMock, return_value="GB"):
                result = await st.rpc_home("test-request")
            self.assertTrue(any(s["sections"] and not s["unavailable"] for s in sent))
            self.assertEqual(result["unavailable"], ["Epic Games"])
            self.assertEqual(sent[-1]["requestId"], "test-request")
            # Each shelf is sent once it changes; kept by id, they add up to the result.
            kept = {}
            for s in sent:
                kept.update({x["id"]: x for x in s["sections"]})
            self.assertEqual([kept[i] for i in sent[-1]["order"]], result["sections"])
            self.assertEqual(sum(x["id"] == "ports-needed" for s in sent for x in s["sections"]), 1)
        asyncio.run(run())

    def test_store_leaves_ready_ports_to_available(self):
        from mudosd.store import Store
        st = Store.__new__(Store)
        st.ctx = SimpleNamespace(db=SimpleNamespace(setting=lambda _k, d=None: d))
        st._ports = mock.AsyncMock(return_value=[{"id": "ports-ready", "items": [{"title": "a"}]}, {"id": "ports-needed", "items": [{"title": "b"}]}])
        st._steam_featured = mock.AsyncMock(return_value={})
        st._gog = mock.AsyncMock(return_value=[])
        st._epic_free = mock.AsyncMock(return_value=([], []))
        st._cache = {}
        st._mark_owned = lambda items: items
        with mock.patch.object(Store, "country", new_callable=mock.PropertyMock, return_value="GB"):
            ids = [s["id"] for s in asyncio.run(st.rpc_home())["sections"]]
        self.assertEqual(ids, ["ports-needed", "apps"])


class EmulatorsCopyIsUsed(unittest.TestCase):
    """A game played in its emulator already is not fetched again for a port."""

    def test_file_and_folder(self):
        import asyncio
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        for kind in ("file", "any"):
            with self.subTest(kind), tempfile.TemporaryDirectory() as td:
                rom = Path(td) / "romm" / "Game.z64"
                rom.parent.mkdir()
                rom.write_bytes(b"rom" * 100)
                folder = Path(td) / "port"
                folder.mkdir()
                p = PortsProvider.__new__(PortsProvider)
                p.ctx = SimpleNamespace(db=SimpleNamespace(game=lambda gid: None))
                romm = SimpleNamespace(rom_index=list, fetch_rom=mock.AsyncMock(), installed_files=lambda rom_id: [rom])
                with mock.patch.object(p, "supplied", return_value=None), \
                        mock.patch.object(p, "held_for", return_value=None), \
                        mock.patch.object(p, "_romm", return_value=romm), \
                        mock.patch.object(p, "romm_match", return_value={"id": 1, "name": "G", "file": "g"}):
                    got = asyncio.run(p._provide({"name": "Port", "slug": "port"},
                                                 {"id": "rom", "kind": kind, "accepts": [".z64"]}, folder,
                                                 SimpleNamespace(update=lambda **k: None)))
                romm.fetch_rom.assert_not_awaited()
                self.assertTrue(Path(got["path"]).samefile(rom))


class PausedRommFetchKeepsItsPart(unittest.TestCase):
    """P2-20: pausing (or the daemon stopping) mid-download keeps RomM's
    .part to resume; the player's cancel clears it."""

    def _run(self, job):
        import asyncio
        import tempfile
        from types import SimpleNamespace
        from unittest import mock
        with tempfile.TemporaryDirectory() as td:
            folder = Path(td)
            p = PortsProvider.__new__(PortsProvider)
            p.ctx = SimpleNamespace(db=SimpleNamespace(game=lambda gid: None))

            async def fetch_rom(rom, temp, job, unpack=True):
                temp.mkdir(parents=True, exist_ok=True)
                (temp / "game.iso.part").write_bytes(b"half")
                (temp / "scratch").write_bytes(b"x")
                raise asyncio.CancelledError()

            romm = SimpleNamespace(rom_index=list, fetch_rom=fetch_rom, installed_files=lambda rom_id: [])
            with mock.patch.object(p, "supplied", return_value=None), \
                    mock.patch.object(p, "held_for", return_value=None), \
                    mock.patch.object(p, "_romm", return_value=romm), \
                    mock.patch.object(p, "romm_match", return_value={"id": 1, "name": "G", "file": "g"}), \
                    self.assertRaises(asyncio.CancelledError):
                asyncio.run(p._provide({"name": "Port"}, {"id": "iso", "kind": "file"}, folder, job))
            fetch = folder / ".mudos-fetch"
            return sorted(x.name for x in fetch.iterdir()) if fetch.is_dir() else []

    def test_pause_keeps_the_part(self):
        from types import SimpleNamespace
        self.assertEqual(self._run(SimpleNamespace(_stop="pause", update=lambda **k: None)), ["game.iso.part"])

    def test_cancel_clears_it(self):
        from types import SimpleNamespace
        job = SimpleNamespace(_stop="", cancelled_by_player=True, update=lambda **k: None)
        self.assertEqual(self._run(job), [])
