"""What games leave behind (RC2-3): unfinished installs go when they fail or
are cancelled, prefixes go once their saves are safe elsewhere, and Storage's
clean-up finds the rest without ever touching a game that is installed, being
installed, or written down to be."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from mudosd.context import Context
from mudosd.db import Database
from mudosd.jobs import Job, JobQueue
from mudosd.library import Library
from mudosd.paths import Paths
from mudosd.providers import ports, xodus
from mudosd.providers.base import Provider, ProviderError
from mudosd.providers.ports import PortsProvider
from mudosd.providers.xodus import XodusProvider
from mudosd.rpc import RpcError, RpcServer
from mudosd.saves import CloudSaves
from mudosd.storage import StorageManager

A, B, C, D = "9NAAAAAAAAAA", "9NBBBBBBBBBB", "9NCCCCCCCCCC", "9NDDDDDDDDDD"


class FakeStore(Provider):
    def __init__(self, ctx, pid):
        super().__init__(ctx)
        self.id = self.name = pid

    async def _json(self, *args, **_kw):
        return {"files": self.cloud.get(args[2], [])}
    cloud: dict = {}


def put(path: Path, size: int = 10) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    return path


class Sweep(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = Path(tmp.name)
        self.enterContext(mock.patch("mudosd.storage._lsblk", return_value=[]))
        self.enterContext(mock.patch.dict("os.environ", {"XDG_DATA_HOME": str(home / "home/.local/share"),
                                                         "XDG_CONFIG_HOME": str(home / "home/.config")}))
        paths = Paths(home=home / "home", runtime=home / "run")
        paths.ensure()
        self.ctx = ctx = Context(paths=paths, db=Database(paths.database), rpc=RpcServer(paths.socket))
        self.addCleanup(ctx.db.conn.close)
        ctx.jobs = JobQueue(ctx)
        ctx.storage = StorageManager(ctx)
        self.ports = PortsProvider(ctx)
        self.ports._catalogue = [{"slug": s, "name": s.title(), "launcher": {"folderName": s.title()}}
                                 for s in ("alpha", "beta", "gamma")]
        self.steam = FakeStore(ctx, "steam")
        self.steam.cloud = {}
        ctx.library = Library(ctx, [FakeStore(ctx, "xodus"), self.steam, FakeStore(ctx, "epic"), self.ports])
        ctx.saves = CloudSaves(ctx)
        self.games = paths.games
        self.pending = paths.data / "pending-installs.json"

    def add(self, gid, installed=False, path="", last_played=0.0, **extra):
        provider, _, key = gid.partition(":")
        self.ctx.db.conn.execute(
            "INSERT INTO games (id, provider, key, title, sort_title, added_at, platform, installed, install_path, last_played, extra)"
            " VALUES (?, ?, ?, ?, '', 1, 'windows', ?, ?, ?, ?)",
            (gid, provider, key, key.title(), int(installed), str(path), last_played, json.dumps(extra)))

    def job(self, gid, state="running"):
        self.ctx.jobs.jobs.append(Job(game_id=gid, title=gid, kind="install", state=state))

    async def found(self):
        return {str(Path(i["id"]).relative_to(self.games)) for i in (await self.ctx.storage.rpc_leftovers())["items"]}

    async def clean(self):
        items = (await self.ctx.storage.rpc_leftovers())["items"]
        return await self.ctx.storage.rpc_clean_leftovers([i["id"] for i in items])

    # ---- Xbox -------------------------------------------------------------
    async def test_xbox_folders(self):
        root = self.games / "xodus"
        put(root / A / xodus.MARKER)                    # whole: installed
        put(root / B / "part", 1000)                    # an unfinished one
        put(root / C / "game.exe")                      # the library has it, its marker is gone
        self.add(f"xodus:{C}", True, root / C)
        put(root / "my-notes" / "x")                    # not a game's folder
        put(root / ".xodus-mounts-123")
        (root / D).symlink_to(root / A)
        self.assertEqual(await self.found(), {f"xodus/{B}", "xodus/.xodus-mounts-123"})
        done = await self.clean()
        self.assertEqual((done["removed"], done["freed"], done["left"]), (2, 1010, 0))
        self.assertFalse((root / B).exists())
        for left in (A, C, "my-notes", D):
            self.assertTrue((root / left).exists(), left)

    async def test_nothing_of_a_store_with_a_download_to_do(self):
        put(self.games / "xodus" / B / "part")
        for state in ("queued", "running", "paused"):
            self.ctx.jobs.jobs.clear()
            self.job(f"xodus:{B}", state)
            self.assertEqual(await self.found(), set(), state)
        self.ctx.jobs.jobs.clear()
        for entry in (f"xodus:{B}", {"gameId": f"xodus:{B}", "paused": True}):
            self.pending.write_text(json.dumps([entry]))
            self.assertEqual(await self.found(), set(), entry)
        self.pending.write_text("[]")
        self.assertEqual(await self.found(), {f"xodus/{B}"})
        self.job(f"xodus:{B}", "cancelled")             # over
        self.assertEqual(await self.found(), {f"xodus/{B}"})

    async def test_an_unreadable_queue_stops_it(self):
        put(self.games / "xodus" / B / "part")
        for text in ("{broken", '{"a": 1}', "[3]"):
            self.pending.write_text(text)
            with self.assertRaises(RpcError):
                await self.ctx.storage.rpc_leftovers()
            with self.assertRaises(RpcError):
                await self.ctx.storage.rpc_clean_leftovers([str(self.games / "xodus" / B)])
        self.assertTrue((self.games / "xodus" / B).exists())

    async def test_only_what_was_shown_and_is_still_left_over(self):
        root = self.games / "xodus"
        put(root / A / "part")
        put(root / B / "part")
        shown = [str(root / A), "/etc", str(self.games), str(self.ctx.paths.home)]
        done = await self.ctx.storage.rpc_clean_leftovers(shown)
        self.assertEqual((done["removed"], done["left"]), (1, 3))
        self.assertTrue((root / B).exists())
        put(root / A / "part")
        items = [i["id"] for i in (await self.ctx.storage.rpc_leftovers())["items"]]
        self.job(f"xodus:{A}")                          # an install began while the question was open
        self.assertEqual((await self.ctx.storage.rpc_clean_leftovers(items))["removed"], 0)
        self.assertTrue((root / A).exists() and (root / B).exists())

    async def test_a_mount_inside_is_left(self):
        put(self.games / "xodus" / B / "part")
        with mock.patch("mudosd.storage._mounted_below", return_value=True):
            self.assertEqual((await self.clean())["removed"], 0)
        self.assertTrue((self.games / "xodus" / B).exists())

    async def test_never_on_desktop(self):
        put(self.games / "xodus" / B / "part")
        self.ctx.mode = "desktop"
        self.assertEqual(await self.found(), set())
        with self.assertRaises(RpcError):
            await self.ctx.storage.rpc_clean_leftovers([str(self.games / "xodus" / B)])

    # ---- ports ------------------------------------------------------------
    async def test_ports(self):
        root = self.games / "ports"
        listed = {"alpha": self.ports._catalogue[0], "beta": self.ports._catalogue[1]}
        self.ports._save_chosen(listed)
        put(root / "Alpha" / ports.STATE)               # installed
        put(root / "Beta" / "half")                     # chosen, never finished
        put(root / "Gamma" / "old")                     # uninstalled, its folder stayed
        put(root / "Gone" / ports.STATE)                # a port no catalogue has
        put(root / "Gamma.new" / "x")
        put(root / "Mine" / "x")                        # not known to be a port's
        put(root / ".roms" / "rom.z64")
        self.assertEqual(await self.found(), {"ports/Beta", "ports/Gamma", "ports/Gone", "ports/Gamma.new"})
        await self.clean()
        self.assertEqual(sorted(p.name for p in root.iterdir()), [".roms", "Alpha", "Mine"])

    async def test_ports_without_a_readable_list(self):
        put(self.games / "ports" / "Alpha" / ports.STATE)
        self.assertEqual(await self.found(), set())     # no ports.json at all
        self.ports._chosen_file.write_text("{broken")
        self.assertEqual(await self.found(), set())

    # ---- Steam and prefixes -----------------------------------------------
    async def test_steam_folders(self):
        apps = self.games / "steam/steamapps"
        for name in ("Kept", "Crash", "Proton 9.0", "SteamLinuxRuntime_sniper", "Steamworks Shared"):
            put(apps / "common" / name / "x")
        manifest = put(apps / "appmanifest_1.acf")
        manifest.write_text('"AppState" { "installdir" "kept" }')
        self.assertEqual(await self.found(), {"steam/steamapps/common/Crash"})
        self.job("ports:alpha~x")                       # a port's job may be fetching its game from Steam
        self.assertEqual(await self.found(), set())
        self.ctx.jobs.jobs.clear()
        manifest.write_text("cut off")
        self.assertEqual(await self.found(), set())

    async def test_prefixes(self):
        prefixes, compat = self.games / "prefixes", self.games / "steam/steamapps/compatdata"
        self.add("epic:never", appName="never")
        self.add("epic:here", True, "/games/here", appName="here")
        self.add("epic:busy", appName="busy")
        self.job("epic:busy", "paused")
        self.add("epic:owed", last_played=50.0, appName="owed")
        self.ctx.db.set_setting("saves:epic:owed", {"state": "synced", "lastUpload": 40.0})
        self.add("epic:safe", last_played=50.0, appName="safe")
        self.ctx.db.set_setting("saves:epic:safe", {"state": "synced", "lastUpload": 60.0})
        self.add("epic:crashed", appName="crashed")     # started, the power went: no play time
        self.ctx.db.set_setting("saves:epic:crashed", {"launched": True})
        for name in ("never", "here", "busy", "owed", "safe", "crashed", "unknown"):
            put(prefixes / f"epic-{name}" / "drive_c/users/steamuser/AppData/save", 5)
        put(prefixes / "battlenet-client/drive_c/x")
        put(prefixes / "umu-redistributables/drive_c/x")
        self.add("steam:10", last_played=50.0, appId="10")
        self.add("steam:20", last_played=50.0, appId="20")
        self.add("steam:30", True, "/x", appId="30")
        self.steam.cloud = {"10": [{"timestamp": 70}], "20": [{"timestamp": 30}]}
        for app in ("0", "10", "20", "30", "40"):
            put(compat / app / "pfx/drive_c/users/steamuser/save")
        self.assertEqual(await self.found(), {"prefixes/epic-never", "prefixes/epic-safe",
                                              "steam/steamapps/compatdata/10"})
        self.assertEqual((await self.ctx.storage.rpc_leftovers())["kept"], 3)    # owed, crashed, 20
        await self.clean()
        self.assertEqual({p.name for p in prefixes.iterdir()},
                         {"epic-here", "epic-busy", "epic-owed", "epic-crashed", "epic-unknown",
                          "battlenet-client", "umu-redistributables"})
        self.assertEqual({p.name for p in compat.iterdir()}, {"0", "20", "30", "40"})
        # What was in the user folders is kept aside all the same.
        self.assertEqual(len(list((self.games / "saves/snapshots/epic_safe").rglob("save"))), 1)
        self.assertEqual(len(list((self.games / "saves/snapshots/steam_10").rglob("save"))), 1)

    async def test_steam_uninstall_clears_its_prefix(self):
        prefix = self.games / "steam/steamapps/compatdata/10"
        for cloud, played, left in (([], 50.0, True), ([{"timestamp": 30}], 50.0, True), ([{"timestamp": 70}], 50.0, False),
                                    ([], 0, False)):
            self.ctx.db.conn.execute("DELETE FROM games")
            self.ctx.db.conn.execute("DELETE FROM settings")
            self.add("steam:10", last_played=played, appId="10")
            put(prefix / "pfx/drive_c/users/steamuser/save")
            self.steam.cloud = {"10": cloud}
            await self.ctx.saves.after_uninstall(self.ctx.db.game("steam:10"))
            self.assertEqual(prefix.exists(), left, (cloud, played))

    async def test_a_steam_play_owes_its_upload_until_it_ended(self):
        self.add("steam:10", appId="10")
        self.steam.cloud = {"10": [{"timestamp": 70}]}
        prefix = put(self.games / "steam/steamapps/compatdata/10/pfx/drive_c/users/u/save").parents[4]
        await self.ctx.saves.before("steam:10")
        self.assertEqual(await self.ctx.saves.after_uninstall(self.ctx.db.game("steam:10")), "kept")
        self.assertTrue(prefix.exists())
        await self.ctx.saves.after("steam:10")
        self.assertEqual(await self.ctx.saves.after_uninstall(self.ctx.db.game("steam:10")), "removed")

    async def test_on_desktop_steams_prefixes_are_the_players(self):
        self.ctx.mode = "desktop"
        self.add("steam:10", appId="10")
        put(self.games / "steam/steamapps/compatdata/10/pfx/x")
        self.assertEqual(await self.ctx.saves.after_uninstall(self.ctx.db.game("steam:10")), "")


class XodusInstall(unittest.TestCase):
    GAME = {"id": f"xodus:{A}", "key": A, "title": "T", "extra": {"productId": A, "contentId": "c"}}

    def run_install(self, error, *, marker=False, **job):
        with tempfile.TemporaryDirectory() as tmp:
            p = XodusProvider.__new__(XodusProvider)
            p.exe = "xodus-cli"
            p.ctx = mock.Mock()
            p.ctx.paths.install_root.return_value = Path(tmp)
            p.ctx.runners.discover.return_value = [{"source": "proton-xo"}]
            p._auth = dict
            put(Path(tmp) / B / "other")
            if marker:
                put(Path(tmp) / A / xodus.MARKER)

            async def stream(argv, on_line):
                put(Path(argv[3]) / "part")
                if error:
                    raise error
            with mock.patch("mudosd.providers.xodus.procutil.stream", side_effect=stream), \
                    self.assertRaises((ProviderError, asyncio.CancelledError, OSError)):
                asyncio.run(p.install(self.GAME, SimpleNamespace(update=mock.Mock(), **job)))
            self.assertTrue((Path(tmp) / B / "other").exists())
            return (Path(tmp) / A).exists()

    def test_failed_goes(self):
        self.assertFalse(self.run_install(None))            # ended without the game (no licence)
        self.assertFalse(self.run_install(OSError("disk")))

    def test_cancelled_goes_paused_and_stopped_stay(self):
        self.assertFalse(self.run_install(asyncio.CancelledError(), _stop="", cancelled_by_player=True))
        self.assertTrue(self.run_install(asyncio.CancelledError(), _stop="pause"))
        self.assertTrue(self.run_install(asyncio.CancelledError(), _stop="requeue"))
        self.assertTrue(self.run_install(asyncio.CancelledError(), _stop=""))       # the console stopping

    def test_an_installed_game_stays(self):
        self.assertTrue(self.run_install(OSError("disk"), marker=True))


class PortFolders(unittest.TestCase):
    ENTRY = {"slug": "alpha", "name": "Alpha", "launcher": {"folderName": "Alpha"}}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        data = self.tmp / "data"
        data.mkdir()
        self.root = self.tmp / "ports"
        self.p = PortsProvider(SimpleNamespace(paths=SimpleNamespace(data=data, install_root=lambda _p: self.root)))
        self.p._save_chosen({"alpha": self.ENTRY})
        self.p._catalogue = [self.ENTRY]
        self.p._release = lambda e: {"version": "1"}
        self.data = data / "port-data/alpha"

    def install(self, error, **job):
        async def native(entry, job, release, install_root=None):
            put(self.root / "Alpha/half")
            put(self.data / "extracted")
            raise error
        self.p._install_native = native
        with self.assertRaises(type(error)), self.assertLogs("mudosd", "INFO") as _:
            import logging
            logging.getLogger("mudosd").info("x")
            asyncio.run(self.p.install({"key": "alpha", "title": "Alpha"},
                                       SimpleNamespace(stage="", update=lambda **k: None, **job)))

    def test_failed_and_cancelled_go(self):
        for error, job in ((ProviderError("no"), {}), (asyncio.CancelledError(), {"cancelled_by_player": True, "_stop": ""})):
            self.install(error, **job)
            self.assertFalse((self.root / "Alpha").exists() or self.data.exists(), error)

    def test_paused_stays(self):
        self.install(asyncio.CancelledError(), _stop="pause")
        self.assertTrue((self.root / "Alpha/half").exists() and self.data.exists())

    def test_a_failed_update_leaves_the_port_and_its_saves(self):
        put(self.root / "Alpha" / ports.STATE)
        put(self.data / "save")
        self.install(ProviderError("no"))
        self.assertTrue((self.root / "Alpha" / ports.STATE).exists() and (self.data / "save").exists())

    def test_data_of_an_earlier_install_stays(self):
        put(self.data / "save")
        self.install(ProviderError("no"))
        self.assertFalse((self.root / "Alpha").exists())
        self.assertTrue((self.data / "save").exists())

    def test_uninstalling_a_port_that_is_not_listed(self):
        self.p._save_chosen({"beta": {"slug": "beta", "launcher": {"folderName": "Beta"}}})
        put(self.root / "Odd" / ports.STATE).write_text('{"slug": "alpha"}')
        put(self.root / "Alpha/half")
        put(self.root / "Beta" / ports.STATE).write_text('{"slug": "beta"}')
        put(self.root / "Else/x")
        self.data.mkdir(parents=True)
        asyncio.run(self.p.uninstall({"key": "alpha", "install_path": str(self.root / "Beta")}))
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["Beta", "Else"])
        self.assertFalse(self.data.exists())
        self.assertEqual(list(self.p._chosen()), ["beta"])

    def test_uninstall_keeps_a_ports_saves(self):
        put(self.root / "Alpha" / ports.STATE).write_text('{"slug": "alpha"}')
        put(self.data / "save")
        asyncio.run(self.p.uninstall({"key": "alpha"}))
        self.assertFalse((self.root / "Alpha").exists())
        self.assertTrue((self.data / "save").exists())
        self.assertEqual(self.p._chosen(), {})


class CancelledWhilePaused(unittest.IsolatedAsyncioTestCase):
    async def test_its_partial_files_go_before_the_game_is_tried_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = JobQueue(SimpleNamespace(rpc=SimpleNamespace(notify=lambda *a: None), paths=SimpleNamespace(data=Path(tmp))))
            seen, gone = [], asyncio.Event()

            async def work(job):
                seen.append("install")
                await asyncio.sleep(3600)

            async def discard():
                await gone.wait()
                seen.append("removed")
            q.start()
            job = q.submit("xodus:1", "One", "install", work)
            job.discard = discard
            await asyncio.sleep(0.01)
            q.pause(job.id)
            await asyncio.sleep(0.01)
            self.assertEqual((job.state, seen), ("paused", ["install"]))
            q.cancel(job.id)
            q.submit("xodus:1", "One", "install", work)
            await asyncio.sleep(0.01)
            self.assertEqual(seen, ["install"])
            gone.set()
            await asyncio.sleep(0.01)
            self.assertEqual(seen, ["install", "removed", "install"])
            q._runner.cancel()
            await asyncio.gather(q._runner, return_exceptions=True)


if __name__ == "__main__":
    unittest.main()
