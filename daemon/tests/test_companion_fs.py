"""Tests for the full Companion File Manager (/api/fs/*)."""

from __future__ import annotations

import io
import json
import os
import shutil
import stat
import sys
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from mudosd.companion import Companion
from test_companion import request
from test_remote import context


class FakeStorage:
    def __init__(self, usb_mount: Path) -> None:
        self._usb = usb_mount

    def drives(self) -> list[dict]:
        return [
            {"id": "internal", "name": "Internal Storage", "kind": "internal", "mounted": True, "mountPoint": "/"},
            {
                "id": "uuid:usb-1234",
                "name": "USB Games",
                "kind": "usb",
                "fstype": "ext4",
                "removable": True,
                "mounted": True,
                "mountPoint": str(self._usb),
            },
        ]


class CompanionFileManagerTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="mudos-fm-"))
        self.usb = self.tmp / "usb"
        self.usb.mkdir()
        self.ctx, _ = context(self.tmp / "home")
        self.ctx.storage = FakeStorage(self.usb)
        self.ctx.paths.database.write_bytes(b"sqlite-db")
        self.c = Companion(self.ctx, port=0)
        await self.c.start()
        self.port = self.c._server.sockets[0].getsockname()[1]
        self.c.rpc_start_pairing()
        _, hdrs, _ = await request(self.port, "GET", f"/pair?code={self.c._pair_code}")
        self.cookie = {"Cookie": hdrs["Set-Cookie"].split(";")[0]}
        self.jhdr = {"Content-Type": "application/json", **self.cookie}

    async def asyncTearDown(self):
        await self.c.close()
        shutil.rmtree(self.tmp, ignore_errors=True)

    async def test_roots_bookmarks_and_hidden_toggle(self):
        (self.ctx.paths.home / ".secret").write_text("hidden", encoding="utf-8")
        (self.ctx.paths.home / "notes.txt").write_text("hello", encoding="utf-8")

        st, _, body = await request(self.port, "GET", "/api/fs/roots", headers=self.cookie)
        self.assertEqual(st, 200)
        data = json.loads(body)
        root_ids = {r["id"] for r in data["roots"]}
        self.assertIn("home", root_ids)
        self.assertIn("drive:uuid:usb-1234", root_ids)
        bm_ids = {b["id"] for b in data["bookmarks"]}
        for expected in ("home", "roms", "bios", "saves", "screenshots", "logs", "inbox"):
            self.assertIn(expected, bm_ids)

        st, _, body = await request(self.port, "GET", "/api/fs/list?root=home&path=&hidden=0", headers=self.cookie)
        self.assertEqual(st, 200)
        names = {e["name"] for e in json.loads(body)["entries"]}
        self.assertIn("notes.txt", names)
        self.assertNotIn(".secret", names)

        st, _, body = await request(self.port, "GET", "/api/fs/list?root=home&path=&hidden=1", headers=self.cookie)
        self.assertEqual(st, 200)
        names = {e["name"] for e in json.loads(body)["entries"]}
        self.assertIn(".secret", names)

    async def test_symlink_containment_and_protected_db(self):
        outside = self.tmp / "outside"
        outside.mkdir()
        (outside / "pw.txt").write_text("nope", encoding="utf-8")
        (self.ctx.paths.home / "out-link").symlink_to(outside)
        st, _, _ = await request(self.port, "GET", "/api/fs/list?root=home&path=out-link", headers=self.cookie)
        self.assertEqual(st, 403)

        # Legacy roms -> home blocked, roms -> romm allowed
        romm = self.ctx.paths.games / "romm"
        romm.mkdir(parents=True, exist_ok=True)
        (romm / "game.sfc").write_bytes(b"rom")
        self.ctx.paths.roms.mkdir(parents=True, exist_ok=True)
        (self.ctx.paths.roms / "escape").symlink_to(self.ctx.paths.home)
        (self.ctx.paths.roms / "linked.sfc").symlink_to(romm / "game.sfc")

        st, _, _ = await request(self.port, "GET", "/api/fs/list?root=roms&path=escape", headers=self.cookie)
        self.assertEqual(st, 403)
        st, _, body = await request(self.port, "GET", "/api/fs/download?root=roms&path=linked.sfc", headers=self.cookie)
        self.assertEqual((st, body), (200, b"rom"))

        # Cannot delete root or database file
        st, _, _ = await request(self.port, "POST", "/api/fs/delete",
                                 json.dumps({"items": [{"root": "home", "path": ""}]}).encode(), self.jhdr)
        self.assertEqual(st, 403)
        db_rel = self.ctx.paths.database.relative_to(self.ctx.paths.home).as_posix()
        st, _, _ = await request(self.port, "POST", "/api/fs/delete",
                                 json.dumps({"items": [{"root": "home", "path": db_rel}]}).encode(), self.jhdr)
        self.assertEqual(st, 403)

    async def test_upload_nested_and_editor_roundtrip(self):
        st, _, body = await request(
            self.port, "PUT", "/api/fs/upload?root=home&path=&rel=sub%2Fhello.txt",
            body=b"world", headers=self.cookie,
        )
        self.assertEqual(st, 201)
        self.assertEqual((self.ctx.paths.home / "sub" / "hello.txt").read_bytes(), b"world")
        target = self.ctx.paths.home / "sub" / "hello.txt"
        os.chmod(target, 0o600)

        st, _, body = await request(self.port, "GET", "/api/fs/read?root=home&path=sub/hello.txt", headers=self.cookie)
        self.assertEqual(st, 200)
        self.assertEqual(json.loads(body)["content"], "world")

        st, _, _ = await request(
            self.port, "POST", "/api/fs/write",
            json.dumps({"root": "home", "path": "sub/hello.txt", "content": "updated\n"}).encode(), self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertEqual(target.read_text(encoding="utf-8"), "updated\n")
        self.assertEqual(stat.S_IMODE(target.stat().st_mode), 0o600)

        # Binary NUL file refused with 415
        (self.ctx.paths.home / "bin.dat").write_bytes(b"\x00\x01\x02")
        st, _, _ = await request(self.port, "GET", "/api/fs/read?root=home&path=bin.dat", headers=self.cookie)
        self.assertEqual(st, 415)

        # >2 MiB file refused with 413
        (self.ctx.paths.home / "big.txt").write_bytes(b"a" * (2 * 1024 * 1024 + 10))
        st, _, _ = await request(self.port, "GET", "/api/fs/read?root=home&path=big.txt", headers=self.cookie)
        self.assertEqual(st, 413)

    async def test_inline_download_only_raster_images(self):
        (self.ctx.paths.home / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        (self.ctx.paths.home / "evil.html").write_bytes(b"<script>alert(1)</script>")
        (self.ctx.paths.home / "evil.svg").write_bytes(b"<svg></svg>")

        st, hdrs, _ = await request(self.port, "GET", "/api/fs/download?root=home&path=pic.png&inline=1", headers=self.cookie)
        self.assertEqual(st, 200)
        self.assertEqual(hdrs["Content-Type"], "image/png")
        self.assertIn("inline", hdrs["Content-Disposition"])

        for fname in ("evil.html", "evil.svg"):
            st, hdrs, _ = await request(self.port, "GET", f"/api/fs/download?root=home&path={fname}&inline=1", headers=self.cookie)
            self.assertEqual(st, 200)
            self.assertIn("attachment", hdrs["Content-Disposition"])
            self.assertEqual(hdrs["Content-Type"], "application/octet-stream")

    async def test_mkdir_rename_copy_move_zip_and_delete(self):
        st, _, _ = await request(
            self.port, "POST", "/api/fs/mkdir",
            json.dumps({"root": "home", "path": "", "name": "folderA"}).encode(), self.jhdr,
        )
        self.assertEqual(st, 200)
        (self.ctx.paths.home / "folderA" / "a.txt").write_text("alpha", encoding="utf-8")

        # Self copy refused
        st, _, _ = await request(
            self.port, "POST", "/api/fs/copy",
            json.dumps({"items": [{"root": "home", "path": "folderA"}], "destRoot": "home", "destPath": "folderA"}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 400)

        # Cross-root copy to USB drive
        st, _, _ = await request(
            self.port, "POST", "/api/fs/copy",
            json.dumps({"items": [{"root": "home", "path": "folderA"}], "destRoot": "drive:uuid:usb-1234", "destPath": ""}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertEqual((self.usb / "folderA" / "a.txt").read_text(encoding="utf-8"), "alpha")

        # Rename on USB
        st, _, _ = await request(
            self.port, "POST", "/api/fs/rename",
            json.dumps({"root": "drive:uuid:usb-1234", "path": "folderA/a.txt", "to": "b.txt"}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertTrue((self.usb / "folderA" / "b.txt").is_file())

        # Move back to home
        st, _, _ = await request(
            self.port, "POST", "/api/fs/move",
            json.dumps({"items": [{"root": "drive:uuid:usb-1234", "path": "folderA/b.txt"}], "destRoot": "home", "destPath": ""}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertTrue((self.ctx.paths.home / "b.txt").is_file())
        self.assertFalse((self.usb / "folderA" / "b.txt").exists())

        # Download ZIP (streamed chunked ZIP64, no /tmp staging)
        st, hdrs, zbytes = await request(
            self.port, "POST", "/api/fs/zip",
            json.dumps({"items": [{"root": "home", "path": "folderA"}, {"root": "home", "path": "b.txt"}], "name": "pack"}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertEqual(hdrs["Content-Type"], "application/zip")
        self.assertEqual(hdrs.get("Transfer-Encoding"), "chunked")
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            names = set(zf.namelist())
            self.assertIn("folderA/a.txt", names)
            self.assertIn("b.txt", names)

        # Two-step native browser download via single-use token
        st, _, prep_body = await request(
            self.port, "POST", "/api/fs/zip-prepare",
            json.dumps({"items": [{"root": "home", "path": "folderA"}], "name": "streamed"}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 200)
        prep = json.loads(prep_body)
        self.assertEqual(prep["name"], "streamed.zip")
        token = prep["token"]
        st, hdrs, zbytes = await request(self.port, "GET", f"/api/fs/zip?token={token}", headers=self.cookie)
        self.assertEqual(st, 200)
        self.assertEqual(hdrs["Content-Type"], "application/zip")
        self.assertEqual(hdrs.get("Transfer-Encoding"), "chunked")
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            self.assertIn("folderA/a.txt", set(zf.namelist()))
            self.assertEqual(zf.read("folderA/a.txt"), b"alpha")
        # Single-use token is rejected on replay
        st, _, _ = await request(self.port, "GET", f"/api/fs/zip?token={token}", headers=self.cookie)
        self.assertEqual(st, 404)
        self.assertEqual(list(Path(tempfile.gettempdir()).glob("mudos-zip-*.zip")), [])

        # Batch delete
        st, _, _ = await request(
            self.port, "POST", "/api/fs/delete",
            json.dumps({"items": [{"root": "home", "path": "folderA"}, {"root": "home", "path": "b.txt"}]}).encode(),
            self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertFalse((self.ctx.paths.home / "folderA").exists())
        self.assertFalse((self.ctx.paths.home / "b.txt").exists())

    async def test_extract_valid_and_rejects_zip_slip_and_symlinks(self):
        # Valid zip
        good_zip = self.ctx.paths.home / "good.zip"
        with zipfile.ZipFile(good_zip, "w") as zf:
            zf.writestr("sub/hello.txt", "ok")
        st, _, _body = await request(
            self.port, "POST", "/api/fs/extract",
            json.dumps({"root": "home", "path": "good.zip"}).encode(), self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertEqual((self.ctx.paths.home / "good" / "sub" / "hello.txt").read_text(encoding="utf-8"), "ok")

        # Zip-slip rejected
        bad_zip = self.ctx.paths.home / "evil.zip"
        with zipfile.ZipFile(bad_zip, "w") as zf:
            zf.writestr("../escape.txt", "boom")
        st, _, _ = await request(
            self.port, "POST", "/api/fs/extract",
            json.dumps({"root": "home", "path": "evil.zip"}).encode(), self.jhdr,
        )
        self.assertEqual(st, 403)
        self.assertFalse((self.ctx.paths.home.parent / "escape.txt").exists())

        # Valid tar.gz
        good_tar = self.ctx.paths.home / "bundle.tar.gz"
        with tarfile.open(good_tar, "w:gz") as tf:
            data = b"tar-content"
            info = tarfile.TarInfo("dir/item.txt")
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
        st, _, _ = await request(
            self.port, "POST", "/api/fs/extract",
            json.dumps({"root": "home", "path": "bundle.tar.gz"}).encode(), self.jhdr,
        )
        self.assertEqual(st, 200)
        self.assertEqual((self.ctx.paths.home / "bundle" / "dir" / "item.txt").read_bytes(), b"tar-content")

        # Tar with symlink rejected
        sym_tar = self.ctx.paths.home / "sym.tar.gz"
        with tarfile.open(sym_tar, "w:gz") as tf:
            info = tarfile.TarInfo("link")
            info.type = tarfile.SYMTYPE
            info.linkname = "/etc/passwd"
            tf.addfile(info)
        st, _, _ = await request(
            self.port, "POST", "/api/fs/extract",
            json.dumps({"root": "home", "path": "sym.tar.gz"}).encode(), self.jhdr,
        )
        self.assertEqual(st, 403)
        self.assertFalse((self.ctx.paths.home / "sym").exists())


if __name__ == "__main__":
    unittest.main()
