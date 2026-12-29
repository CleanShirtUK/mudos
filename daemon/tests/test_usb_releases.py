"""P1-15 / P1-19: the USB creator's ISO is always verified, a cached ISO is
reused only when its hash matches (and is named by its full tag), and the
stable channel finds its release however many dev pre-releases followed."""

from __future__ import annotations

import hashlib
import io
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "desktop"))

from mudos_desktop.usb_creator import releases


def _rel(tag, pre, iso=True, sha=True):
    assets = []
    if iso:
        assets.append({"name": "mudos-pc-2026.12.22.iso", "browser_download_url": f"https://x/{tag}.iso", "size": 4})
    if sha:
        assets.append({"name": "mudos-pc-2026.12.22.iso.sha256", "browser_download_url": f"https://x/{tag}.sha"})
    return {"tag_name": tag, "prerelease": pre, "draft": False, "target_commitish": "dev" if pre else "main",
            "assets": assets}


class Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Discovery(unittest.TestCase):
    def test_stable_found_past_many_dev_prereleases(self):
        pages = {1: [_rel(f"v2027.01.{i:02d}-dev.1", True) for i in range(100)],
                 2: [_rel(f"v2027.02.{i:02d}-dev.1", True) for i in range(30)] + [_rel("v2026.12.30", False)]}
        seen = []

        def urlopen(req, timeout=0):
            url = req.full_url
            seen.append(url)
            page = int(url.rsplit("page=", 1)[1])
            return Resp(json.dumps(pages.get(page, [])).encode())

        with patch.object(releases.urllib.request, "urlopen", urlopen):
            asset = releases.fetch_latest_iso_asset("pc", channel="main")
        self.assertEqual(asset["tag"], "v2026.12.30")
        self.assertEqual(len(seen), 2)
        self.assertTrue(all("per_page=100" in u for u in seen))

    def test_network_and_rate_limit_are_not_none_published(self):
        def offline(req, timeout=0):
            raise urllib.error.URLError("no route")

        def limited(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 403, "rate limited", {}, None)

        for fake, words in ((offline, "Could not reach GitHub"), (limited, "limiting requests")):
            with patch.object(releases.urllib.request, "urlopen", fake), \
                    self.assertRaises(releases.ReleaseLookupError) as err:
                releases.fetch_latest_iso_asset("pc", channel="main")
            self.assertIn(words, str(err.exception))

        def empty(req, timeout=0):
            return Resp(b"[]")
        with patch.object(releases.urllib.request, "urlopen", empty):
            self.assertIsNone(releases.fetch_latest_iso_asset("pc", channel="main"))

    def test_main_falls_back_to_rc_before_stable_but_never_dev(self):
        pages_rc_only = {1: [_rel("v2026.12.30-dev.1", True), _rel("v2026.12.29-rc.1", True)]}
        pages_dev_only = {1: [_rel("v2026.12.30-dev.1", True)]}
        pages_with_stable = {1: [_rel("v2027.01.02-rc.1", True), _rel("v2027.01.01", False)]}

        def serve(pages):
            def urlopen(req, timeout=0):
                page = int(req.full_url.rsplit("page=", 1)[1])
                return Resp(json.dumps(pages.get(page, [])).encode())
            return urlopen

        with patch.object(releases.urllib.request, "urlopen", serve(pages_rc_only)):
            self.assertEqual(releases.fetch_latest_iso_asset("pc", channel="main")["tag"], "v2026.12.29-rc.1")
        with patch.object(releases.urllib.request, "urlopen", serve(pages_dev_only)):
            self.assertIsNone(releases.fetch_latest_iso_asset("pc", channel="main"))
        with patch.object(releases.urllib.request, "urlopen", serve(pages_with_stable)):
            self.assertEqual(releases.fetch_latest_iso_asset("pc", channel="main")["tag"], "v2027.01.01")


class Verification(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        self.iso = b"GOOD"
        self.sha = hashlib.sha256(self.iso).hexdigest()

    def _urlopen(self, sha_body=None, fail_sha=False):
        def urlopen(req, timeout=0):
            if req.full_url.endswith(".sha"):
                if fail_sha:
                    raise urllib.error.URLError("flaky")
                return Resp((sha_body if sha_body is not None else self.sha + "  x.iso\n").encode())
            return Resp(self.iso)
        return urlopen

    def _asset(self, tag="v2026.12.22-dev.3", sha=True):
        a = {"tag": tag, "name": "mudos-pc-2026.12.22.iso", "url": "https://x/a.iso", "size": 4}
        if sha:
            a["sha256Url"] = "https://x/a.sha"
        return a

    def _download(self, asset, **kw):
        with patch.object(releases, "iso_cache_dir", return_value=self.root), \
                patch.object(releases.urllib.request, "urlopen", self._urlopen(**kw)):
            return releases.download_iso(asset, lambda *_: None)

    def test_a_full_disk_is_said_before_downloading(self):
        asset = {"name": "mudos-pc-x.iso", "tag": "v1", "size": 2 * 10 ** 9, "url": "https://x/iso",
                 "sha256Url": "https://x/sha"}
        opened = []

        def urlopen(req, timeout=0):
            opened.append(req.full_url)
            return Resp(b"0" * 64)
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(releases, "iso_cache_dir", return_value=Path(folder)), \
                patch.object(releases.urllib.request, "urlopen", urlopen), \
                patch.object(releases.shutil, "disk_usage", return_value=SimpleNamespace(free=10 ** 9)), \
                self.assertRaisesRegex(ValueError, "needs 2.0 GB and 1.0 GB is free"):
            releases.download_iso(asset, lambda *_: None)
        self.assertEqual(opened, ["https://x/sha"])

    def test_a_dropped_connection_is_told_plainly(self):
        with tempfile.TemporaryDirectory() as folder:
            part = Path(folder) / "a"
            part.touch()
            with self.assertRaisesRegex(RuntimeError, "Check the internet connection"):
                releases._download_cancellable("curl", "http://127.0.0.1:9/iso", part, 1,
                                               lambda *_: None, threading.Event())

    def test_missing_or_failed_checksum_is_an_error(self):
        with self.assertRaises(ValueError):
            self._download(self._asset(sha=False))
        with self.assertRaises(ValueError):
            self._download(self._asset(), fail_sha=True)
        with self.assertRaises(ValueError):
            self._download(self._asset(), sha_body="not-a-hash")
        self.assertEqual(list(self.root.iterdir()), [])

    def test_cache_named_by_tag_and_reused_only_when_it_matches(self):
        out = self._download(self._asset())
        self.assertEqual(out.name, "v2026.12.22-dev.3--mudos-pc-2026.12.22.iso")
        self.assertEqual(out.read_bytes(), self.iso)
        # A stale same-size file under that name is replaced, not flashed.
        out.write_bytes(b"BAD!")
        again = self._download(self._asset())
        self.assertEqual(again.read_bytes(), self.iso)
        # Another dev build of the same day does not share the cache entry.
        other = self._download(self._asset(tag="v2026.12.22-dev.4"))
        self.assertNotEqual(other, out)


class CacheUpkeep(unittest.TestCase):
    """P2-43: one ISO per build stays in the cache, and stale .part files go."""

    def test_older_isos_of_the_same_build_go(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            keep = d / "v2026.12.22-dev.2--mudos-pc-2026.12.22.iso"
            old = d / "v2026.12.22-dev.1--mudos-pc-2026.12.22.iso"
            other = d / "v2026.12.20--mudos-bc250-2026.12.20.iso"
            stray = d / "my-own.iso"
            for f in (keep, old, other, stray):
                f.write_bytes(b"x")
            releases.prune_iso_cache(keep)
            self.assertEqual(sorted(f.name for f in d.iterdir()), sorted([keep.name, other.name, stray.name]))

    def test_only_stale_parts_are_swept(self):
        import os
        import time
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            stale, fresh = d / "a.iso.1.part", d / "b.iso.2.part"
            stale.write_bytes(b"x")
            fresh.write_bytes(b"x")
            old = time.time() - releases.PART_STALE_SECONDS - 60
            os.utime(stale, (old, old))
            releases.sweep_partial_downloads(d)
            self.assertFalse(stale.exists())
            self.assertTrue(fresh.exists())


if __name__ == "__main__":
    unittest.main()
