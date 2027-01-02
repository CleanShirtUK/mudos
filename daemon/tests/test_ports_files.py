"""A port's files: looked for on the console ("Check for files"), and the
link a player sends them through."""
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]

from mudosd.companion import Companion  # noqa: E402
from mudosd.paths import Paths  # noqa: E402
from mudosd.providers.ports import PortsProvider  # noqa: E402
from test_ports import ROM, entry  # noqa: E402


class CheckFilesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.paths = Paths(home=Path(tmp.name), runtime=Path(tmp.name) / "run")
        self.paths.ensure()
        self.refreshed, self.ended, self.games, self.index = [], [], [], []
        test = self

        class Lib:
            providers = {}

            async def refresh_now(self, provider):
                test.refreshed.append(provider)

            def refresh(self, provider):
                pass
        ctx = SimpleNamespace(
            paths=self.paths, library=Lib(), rpc=SimpleNamespace(notify=lambda *a: None),
            db=SimpleNamespace(games=lambda _p=None: self.games,
                               game=lambda gid: next((g for g in self.games if g["id"] == gid), None)),
            companion=SimpleNamespace(end_request=self.ended.append, request_file=lambda **kw: {"url": "u", "sent": kw}))
        self.p = PortsProvider(ctx)
        self.p.adapters = {}
        self.entry = entry()

        async def get(_slug):
            return self.entry
        self.p.entry = get

    def rom(self, name, data=ROM, where="roms/n64"):
        folder = {"roms": self.paths.roms, "inbox": self.paths.inbox}[where.partition("/")[0]] / where.partition("/")[2]
        folder.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)
        return folder / name

    async def test_found_among_the_consoles_roms_and_left_there(self):
        path = self.rom("Banjo-Kazooie (USA).z64")
        self.games.append({"id": "emulation:n64/abc", "install_path": str(path)})
        got = await self.p.rpc_check_files("x")
        self.assertEqual(got, {"found": [{"label": "Banjo ROM", "where": "console"}], "missing": [], "why": ""})
        self.assertEqual(path.read_bytes(), ROM)
        self.assertEqual(self.p._plays(self.entry), "emulation:n64/abc")     # no second copy in the library
        self.assertEqual(self.ended, ["port:x"])
        self.assertEqual(self.refreshed, ["emulation"])
        path.unlink()                                                        # its owner removed it
        self.assertEqual(self.p.rom_state(self.entry, [])[0]["state"], "missing")

    async def test_by_checksum_whatever_its_name_and_zipped(self):
        path = self.rom("dump01.zip", b"")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("whatever.z64", ROM)
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], [])
        folder = self.paths.home / "port"
        folder.mkdir()
        setup = self.entry["launcher"]["setupFiles"][0]
        job = SimpleNamespace(update=lambda **_kw: None)
        await self.p._provide(self.entry, setup, folder, job)
        self.assertEqual((folder / "bk.z64").read_bytes(), ROM)
        self.assertTrue(zipfile.is_zipfile(path))

    async def test_another_version_is_said_to_be(self):
        self.rom("Banjo-Kazooie (Europe).z64", ROM + b"x")
        got = await self.p.rpc_check_files("x")
        self.assertEqual((got["found"], got["missing"]), ([], ["Banjo ROM"]))
        self.assertIn("Banjo-Kazooie (Europe).z64", got["why"])
        self.assertFalse(list(self.paths.roms.rglob("*.converted.z64")))

    async def test_from_the_inbox_it_is_taken(self):
        path = self.rom("Banjo-Kazooie.z64", where="inbox")
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], [])
        self.assertFalse(path.exists())
        self.assertEqual((self.paths.roms / "n64/Banjo-Kazooie.z64").read_bytes(), ROM)

    async def test_without_checksums_only_by_name_and_no_update_for_the_game(self):
        del self.entry["launcher"]["setupFiles"][0]["accepted"]
        self.rom("Super Mario 64.z64")
        self.rom("Banjo-Kazooie (Update).z64")
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], ["Banjo ROM"])
        self.rom("Banjo-Kazooie (USA).z64")
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], [])

    async def test_a_game_folder(self):
        self.entry["launcher"]["setupFiles"][0].update(kind="folder", contains=["default.xex"], extensions=[])
        self.rom("default.xex", b"x", "roms/n64/Banjo-Kazooie")
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], [])
        held = self.p.held_for(self.entry, self.entry["launcher"]["setupFiles"][0])
        self.assertEqual(held.resolve(), (self.paths.roms / "n64/Banjo-Kazooie").resolve())

    async def test_a_zipped_folder_in_the_inbox(self):
        self.entry["launcher"]["setupFiles"][0].update(kind="folder", contains=["default.xex"], extensions=[])
        path = self.rom("Banjo-Kazooie.zip", b"", "inbox")
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr("Banjo/default.xex", b"x")
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], [])
        self.assertEqual(list(self.paths.inbox.iterdir()), [])

    async def test_romm_is_asked_only_when_signed_in_and_still_needed(self):
        self.p._romm = lambda: SimpleNamespace(rom_index=lambda: self.index)
        self.index = [{"id": "1", "name": "Banjo-Kazooie", "file": "b.z64", "sha1": "", "crc": "", "platform": "n64"}]
        self.assertEqual((await self.p.rpc_check_files("x"))["missing"], ["Banjo ROM"])
        self.assertEqual(self.refreshed, ["emulation", "romm"])

    async def test_what_the_link_says(self):
        got = await self.p.rpc_request_rom("x")
        self.assertEqual(got["kind"], "rom")
        self.assertEqual(got["facts"], {"name": "Banjo ROM", "platform": "Nintendo 64", "version": "", "formats": "Z64, ZIP"})
        self.assertEqual([f["label"] for f in got["sent"]["facts"]], ["Game", "Platform", "Formats"])
        self.entry["launcher"]["setupFiles"][0]["label"] = "Banjo update"
        self.assertEqual((await self.p.rpc_request_rom("x"))["kind"], "file")


class CodeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        paths = Paths(home=Path(tmp.name), runtime=Path(tmp.name) / "run")
        paths.ensure()
        self.c = Companion(SimpleNamespace(paths=paths, rpc=SimpleNamespace(notify=lambda *a: None)))

    def ask(self, key="k"):
        return self.c.request_file(key=key, title="", ask="", note="", extensions=[], accept=str)["url"].rpartition("/")[2]

    def test_short_and_kept_until_it_is_done(self):
        code = self.ask()
        self.assertRegex(code, r"^[A-HJ-NP-Z2-9]{6}$")
        self.assertEqual(self.ask(), code)
        self.assertNotEqual(self.ask("other"), code)
        self.assertTrue(self.c._request(code, "a"))
        self.c.end_request("k")
        self.assertIsNone(self.c._request(code, "a"))

    def test_guessing_is_stopped_for_the_one_guessing(self):
        code = self.ask()
        for _ in range(10):
            self.assertIsNone(self.c._request("WRONG2", "a"))
        self.assertIsNone(self.c._request(code, "a"))
        self.assertTrue(self.c._request(code, "b"))


if __name__ == "__main__":
    unittest.main()
