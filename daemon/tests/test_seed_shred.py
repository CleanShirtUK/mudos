"""P1-2: a one-time accounts bundle is overwritten on the stick before it
is unlinked (FAT keeps an unlinked file's clusters)."""

from __future__ import annotations

import importlib.machinery
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def _load():
    path = REPO / "builds/common/mudos-live-installer"
    loader = importlib.machinery.SourceFileLoader("mudos_live_installer_shred", str(path))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


class Shred(unittest.TestCase):
    def test_overwrites_then_unlinks(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "mudos-accounts.enc"
            p.write_bytes(b"SECRET" * 20000)
            seen = {}
            real_unlink = Path.unlink

            def spy(self, *a, **k):
                seen["bytes"] = self.read_bytes()
                return real_unlink(self, *a, **k)

            Path.unlink = spy
            try:
                mod._shred(p)
            finally:
                Path.unlink = real_unlink
            self.assertFalse(p.exists())
            self.assertEqual(len(seen["bytes"]), 120000)
            self.assertEqual(seen["bytes"].strip(b"\0"), b"")

    def test_refuses_a_symlink(self):
        mod = _load()
        with tempfile.TemporaryDirectory() as td:
            target = Path(td) / "elsewhere"
            target.write_bytes(b"keep")
            link = Path(td) / "mudos-accounts.enc"
            os.symlink(target, link)
            with self.assertRaises(OSError):
                mod._shred(link)
            self.assertEqual(target.read_bytes(), b"keep")


if __name__ == "__main__":
    unittest.main()
