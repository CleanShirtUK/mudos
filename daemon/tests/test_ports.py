"""Ports: release unpacking, binary globs and recipe sanity."""

import io
import re
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mudosd import recipes  # noqa: E402
from mudosd.paths import Paths  # noqa: E402
from mudosd.providers.ports import PortsProvider, _unpack, n64_hashes, n64_to_z64  # noqa: E402


class Unpack(unittest.TestCase):
    def test_zip_wrapping_tarball_keeps_permissions(self):
        d = Path(tempfile.mkdtemp())
        tar_bytes = io.BytesIO()
        with tarfile.open(fileobj=tar_bytes, mode="w:gz") as tf:
            info = tarfile.TarInfo("Game")
            info.mode, data = 0o755, b"#!/bin/sh\n"
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        with zipfile.ZipFile(d / "Game-Linux.zip", "w") as zf:
            zf.writestr("Game.tar.gz", tar_bytes.getvalue())
        _unpack(d / "Game-Linux.zip", d)
        self.assertEqual([p.name for p in d.iterdir()], ["Game"])
        self.assertTrue((d / "Game").stat().st_mode & 0o111)

    def test_single_folder_is_flattened(self):
        d = Path(tempfile.mkdtemp())
        with zipfile.ZipFile(d / "x.zip", "w") as zf:
            zf.writestr("x-1.0/bin/x", b"x")
        _unpack(d / "x.zip", d)
        self.assertTrue((d / "bin" / "x").exists())


class N64ByteOrder(unittest.TestCase):
    Z64 = bytes.fromhex("80371240") + bytes(range(4, 64))

    def test_v64_and_n64_become_z64(self):
        z = self.Z64
        v64 = b"".join(z[i:i + 2][::-1] for i in range(0, len(z), 2))
        n64 = b"".join(z[i:i + 4][::-1] for i in range(0, len(z), 4))
        self.assertEqual(n64_to_z64(v64), z)
        self.assertEqual(n64_to_z64(n64), z)
        self.assertEqual(n64_to_z64(z), z)

    def test_swapped_rom_hashes_as_z64(self):
        import hashlib
        d = Path(tempfile.mkdtemp())
        z = self.Z64
        (d / "game.v64").write_bytes(b"".join(z[i:i + 2][::-1] for i in range(0, len(z), 2)))
        (d / "game.z64").write_bytes(z)
        found = n64_hashes({d / "game.v64": ("", ""), d / "game.z64": ("", "")})
        self.assertEqual(list(found), [d / "game.v64"])
        self.assertEqual(found[d / "game.v64"][0], hashlib.sha1(z).hexdigest())


class Recipes(unittest.TestCase):
    def test_all_recipes_are_well_formed(self):
        for recipe in recipes.load("ports").values():
            with self.subTest(recipe.id):
                self.assertTrue(recipe.flatpak or recipe.github)
                if recipe.github:
                    re.compile(recipe.source["asset"])
                    self.assertIn("binary", recipe.launch)
                for req in recipe.requires:
                    self.assertTrue(req.sha1 or req.md5)
                    self.assertTrue(all(re.fullmatch(r"[0-9a-f]{40}", h) for h in req.sha1))

    def test_binary_glob(self):
        home = Path(tempfile.mkdtemp())
        paths = Paths(home=home, runtime=home)
        provider = PortsProvider(SimpleNamespace(paths=paths))
        recipe = recipes.load("ports")["shipofharkinian"]
        folder = paths.ports / recipe.id
        folder.mkdir(parents=True)
        (folder / "SoH-Some-Name.appimage").write_bytes(b"")
        self.assertEqual(provider._binary(recipe).name, "SoH-Some-Name.appimage")


if __name__ == "__main__":
    unittest.main()
