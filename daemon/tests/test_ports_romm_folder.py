"""A port's game that RomM keeps as a folder of files (RC2-5: Mario Kart 8
Deluxe with its updates), and what is said when RomM's copy will not do."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mudosd.providers.base import ProviderError
from mudosd.providers.ports import PortsProvider, pick_dump

ENTRY = {"slug": "racing-8-dx", "name": "Mario Kart 8 Deluxe", "projectName": "Racing 8 DX Recomp", "consoles": ["switch"],
         "games": [{"title": "Mario Kart 8 Deluxe"}], "launcher": {}}
SETUP = {"id": "game", "label": "Mario Kart 8 Deluxe", "kind": "file", "extensions": ["nsp"], "destination": "game.nsp"}


def rom(rid=366, name="Mario Kart 8 Deluxe", file="Mario Kart 8", platform="switch", folder=True, **over):
    return {"id": rid, "name": name, "file": file, "folder": folder, "platform": platform, "size": 12067292358,
            "sha1": "", "md5": "", "crc": "", **over}


class Romm:
    def __init__(self, *index, files=None, inside=()):
        self.index, self.files, self.inside, self.fetched = list(index), files, inside, []

    def _auth(self):
        return {"url": "x"}

    def rom_index(self):
        return self.index

    def installed_files(self, _rom_id):
        return []

    def rom_files(self, _rom):
        return None if self.files is None else [{"name": n, "sha1": "", "crc": ""} for n in self.files]

    async def fetch_rom(self, got, folder, _job, unpack=True):
        self.fetched.append(got["id"])
        out = []
        for name, size in self.inside:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(name.encode()[:1] * size)
            out.append(path)
        return out


class RommFolder(unittest.IsolatedAsyncioTestCase):
    def provider(self, romm):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "port"
        self.folder.mkdir()
        providers = {"romm": romm} if romm else {}
        return PortsProvider(SimpleNamespace(
            db=SimpleNamespace(game=lambda _g: None), library=SimpleNamespace(providers=providers),
            paths=SimpleNamespace(bios=Path(tmp.name) / "bios", install_root=lambda _p: Path(tmp.name) / "ports")))

    async def provide(self, romm, setup=SETUP, entry=ENTRY):
        job = SimpleNamespace(update=lambda **_k: None)
        self.p = self.provider(romm)
        return await self.p._provide(entry, setup, self.folder, job)

    async def why(self, romm, setup=SETUP, entry=ENTRY):
        with self.assertRaises(ProviderError) as err:
            await self.provide(romm, setup, entry)
        return str(err.exception)

    def test_a_folder_matches_by_title_on_its_system(self):
        p = self.provider(None)
        self.assertEqual(p.romm_match(ENTRY, SETUP, [rom()])["id"], 366)
        self.assertIsNone(p.romm_match(ENTRY, SETUP, [rom(platform="wiiu")]))
        self.assertIsNone(p.romm_match(ENTRY, SETUP, [rom(name="Splatoon 2")]))
        # A copy that is one file of the right kind comes before a folder.
        self.assertEqual(p.romm_match(ENTRY, SETUP, [rom(), rom(7, file="mk8.nsp", folder=False)])["id"], 7)
        self.assertIsNone(p.romm_match(ENTRY, SETUP, [rom(file="mk8.xci", folder=False)]))

    def test_a_folder_is_not_keys_nor_an_arcade_set_nor_unchecked(self):
        p = self.provider(None)
        index = [rom(), rom(1, name="Other")]
        self.assertIsNone(p.romm_match(ENTRY, {"id": "keys", "label": "prod.keys", "extensions": ["keys"]}, index))
        self.assertIsNone(p.romm_match(ENTRY, {**SETUP, "id": "z", "extensions": ["zip"]}, index))
        self.assertIsNone(p.romm_match(ENTRY, {**SETUP, "id": "h", "accepted": [{"algo": "sha1", "value": "ab"}]}, index))

    async def test_the_game_is_taken_not_its_update(self):
        romm = Romm(rom(), files=["Mario Kart 8/base.nsp", "Mario Kart 8/update/u.nsp"],
                    inside=[("update/a.nsp", 90), ("Mario Kart 8 [0100152000022800][v65536].nsp", 80),
                            ("Mario Kart 8 [0100152000022000].nsp", 50), ("notes.txt", 5)])
        placed = await self.provide(romm)
        self.assertEqual(romm.fetched, [366])
        self.assertEqual(Path(placed["path"]).stat().st_size, 50)

    async def test_fetched_when_romm_does_not_list_its_files(self):
        placed = await self.provide(Romm(rom(), inside=[("mk8.nsp", 9)]))
        self.assertTrue(Path(placed["path"]).is_file())

    async def test_a_folder_without_the_kind_is_not_downloaded(self):
        romm = Romm(rom(), files=["Mario Kart 8/mk8.xci", "Mario Kart 8/readme.txt"])
        said = await self.why(romm)
        self.assertEqual(romm.fetched, [])
        self.assertIn("RomM has Mario Kart 8 Deluxe as a folder with .txt, .xci files, but nothing in it is .nsp.", said)
        # Not offered again, so the player can send a copy; still explained.
        self.assertIsNone(self.p.romm_match(ENTRY, SETUP, romm.index))
        self.assertIn("nothing in it is .nsp", self.p.romm_why_not(ENTRY, SETUP, romm))
        # Until RomM's list is read again.
        self.assertIsNotNone(self.p.romm_match(ENTRY, SETUP, [rom()]))

    async def test_each_reason_is_said(self):
        hashed = {**SETUP, "accepted": [{"algo": "sha1", "value": "ab" * 20, "label": "USA 1.0"}]}
        for romm, setup, words in (
            (None, SETUP, "RomM is not connected."),
            (Romm(), SETUP, "list of games is empty"),
            (Romm(rom(name="Splatoon 2")), SETUP, "RomM has no Mario Kart 8 Deluxe for Switch."),
            (Romm(rom(file="mk8.xci", folder=False)), SETUP, "RomM has Mario Kart 8 Deluxe as .xci, not .nsp."),
            (Romm(rom(file="mk8.nsp", folder=False, sha1="cd" * 20)), hashed,
             "another version than this port takes (its checksum differs). It takes: USA 1.0."),
            (Romm(rom(file="mk8.nsp", folder=False)), hashed, "no checksum for it"),
            (Romm(rom()), hashed, "as a folder of files, which can't be checked"),
            (Romm(rom()), {**SETUP, "extensions": ["zip"]}, "as a folder of files, and this port takes one .zip file."),
        ):
            said = await self.why(romm, setup)
            self.assertIn(words, said)
            self.assertIn("Needs Mario Kart 8 Deluxe.", said)
            self.assertIn("Send it from your phone", said)

    def test_pick_dump_takes_the_largest_of_equals(self):
        with tempfile.TemporaryDirectory() as tmp:
            files = [Path(tmp) / n for n in ("a.nsp", "b.nsp", "c DLC.nsp")]
            for path, size in zip(files, (5, 10, 20), strict=True):
                path.write_bytes(b"x" * size)
            self.assertEqual(pick_dump(files, SETUP)[0].name, "b.nsp")
            self.assertEqual(pick_dump(files[2:], SETUP)[0].name, "c DLC.nsp")


class RommFiles(unittest.TestCase):
    def test_what_a_folder_holds(self):
        from mudosd.providers.romm import RommProvider
        romm = RommProvider.__new__(RommProvider)
        romm._get_json = lambda _p: {"files": [{"file_name": "a.nsp", "file_path": "roms/switch/MK8", "sha1_hash": "AB"},
                                              {"file_name": None}, "bad"]}
        self.assertEqual(romm.rom_files(rom()), [{"name": "roms/switch/MK8/a.nsp", "sha1": "ab", "crc": ""}])
        for answer in ({}, [], {"files": []}, None):
            romm._get_json = lambda _p, a=answer: a
            self.assertIsNone(romm.rom_files(rom()))

        def away(_p):
            raise ProviderError("away")
        romm._get_json = away
        self.assertIsNone(romm.rom_files(rom()))


if __name__ == "__main__":
    unittest.main()
