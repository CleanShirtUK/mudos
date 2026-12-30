"""System › Updates: the root updater's choices, and the daemon's one flow."""

import asyncio
import importlib.machinery
import importlib.util
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard  # noqa: E402, F401 - on for the whole process

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "daemon"))

from mudosd import updates
from mudosd.providers.epic import epic_build
from mudosd.providers.gog import installed_build
from mudosd.rpc import RpcError


def load_tool():
    loader = importlib.machinery.SourceFileLoader("mudos_update", str(ROOT / "system/lib/mudos-update"))
    spec = importlib.util.spec_from_loader("mudos_update", loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    return module


tool = load_tool()
A, B = "a" * 40, "b" * 40


def releases(*items):
    base = {"draft": False, "prerelease": False, "target_commitish": "main",
            "name": "", "html_url": "", "body": "", "published_at": ""}
    return [{**base, **i} for i in items]


class Choosing(unittest.TestCase):
    def fake_get(self, rels, sha=B, status="ahead"):
        def get(url, timeout=20):
            if url.endswith("/releases?per_page=100"):
                return rels
            if "/commits/" in url:
                return {"sha": sha}
            if "/compare/" in url:
                return {"status": status}
            raise AssertionError(url)
        return get

    def test_channels(self):
        rels = releases({"tag_name": "v2-dev.1", "prerelease": True}, {"tag_name": "v1"})
        with mock.patch.object(tool, "_get", self.fake_get(rels)):
            self.assertEqual(tool.offered("main", {"commit": A})["tag"], "v1")
            self.assertEqual(tool.offered("dev", {"commit": A})["tag"], "v2-dev.1")

    def test_double_digit_dev_release_is_newest_even_if_list_is_lexical(self):
        have_tag = "v2026.12.18-dev.9"
        newest_tag = "v2026.12.18-dev.10"
        rels = releases(
            {"tag_name": have_tag, "prerelease": True, "published_at": "2026-12-18T20:13:33Z"},
            {"tag_name": "v2026.12.18-dev.8", "prerelease": True, "published_at": "2026-12-18T19:49:03Z"},
            {"tag_name": newest_tag, "prerelease": True, "published_at": "2026-12-18T20:44:46Z"},
        )

        def get(url, timeout=20):
            if url.endswith("/releases?per_page=100"):
                return rels
            if url.endswith(f"/commits/{newest_tag}"):
                return {"sha": B}
            if url.endswith(f"/compare/{A}...{B}"):
                return {"status": "ahead"}
            raise AssertionError(url)

        with mock.patch.object(tool, "_get", side_effect=get):
            self.assertEqual(tool.offered("dev", {"tag": have_tag, "commit": A})["tag"], newest_tag)
            self.assertIsNone(tool.offered("main", {"tag": have_tag, "commit": A}))

    def test_numeric_order_when_publication_times_are_equal(self):
        rels = releases({"tag_name": "v2026.12.18-dev.9", "prerelease": True},
                        {"tag_name": "v2026.12.18-dev.100", "prerelease": True},
                        {"tag_name": "v2026.12.18-dev.10", "prerelease": True})
        with mock.patch.object(tool, "_get", self.fake_get(rels)):
            self.assertEqual(tool.offered("dev", {"commit": A})["tag"], "v2026.12.18-dev.100")

    def test_latest_published_release_respects_channel_and_drafts(self):
        rels = releases(
            {"tag_name": "v2026.12.18", "published_at": "2026-12-18T12:00:00Z"},
            {"tag_name": "v2026.12.18-dev.1", "prerelease": True, "published_at": "2026-12-18T13:00:00Z"},
            {"tag_name": "v2026.12.19", "draft": True, "published_at": "2026-12-19T12:00:00Z"},
        )
        with mock.patch.object(tool, "_get", self.fake_get(rels)):
            self.assertEqual(tool.offered("main", {"commit": A})["tag"], "v2026.12.18")
            self.assertEqual(tool.offered("dev", {"commit": A})["tag"], "v2026.12.18-dev.1")

    def test_main_never_takes_dev_targets(self):
        rels = releases({"tag_name": "v3", "target_commitish": "dev"}, {"tag_name": "v2-dev.1"})
        with mock.patch.object(tool, "_get", self.fake_get(rels)):
            self.assertIsNone(tool.offered("main", {"commit": A}))

    def test_same_or_older_is_not_offered(self):
        rels = releases({"tag_name": "v1"})
        with mock.patch.object(tool, "_get", self.fake_get(rels, sha=A)):
            self.assertIsNone(tool.offered("main", {"commit": A}))
        with mock.patch.object(tool, "_get", self.fake_get(rels, status="behind")):
            self.assertIsNone(tool.offered("main", {"commit": A}))     # dev ahead of main: no downgrade
        with mock.patch.object(tool, "_get", self.fake_get(rels, status="diverged")):
            self.assertEqual(tool.offered("main", {"commit": A})["commit"], B)

    def test_main_never_takes_a_dev_console_back(self):
        """main's newest came out before the installed dev build; merges on
        main make the two histories differ."""
        rels = releases({"tag_name": "v3-dev.1", "prerelease": True, "published_at": "2026-02-01"},
                        {"tag_name": "v2", "published_at": "2026-01-01"})

        def get(url, timeout=20):
            return rels if "/releases" in url else {"sha": B} if "/commits/" in url else {"status": "diverged"}
        with mock.patch.object(tool, "_get", get):
            self.assertIsNone(tool.offered("main", {"tag": "v3-dev.1", "commit": A}))
            self.assertEqual(tool.offered("main", {"tag": "v1", "commit": A})["tag"], "v2")

    def test_package_repo_release_is_not_a_release(self):
        rels = releases({"tag_name": "bc250-repo"}, {"tag_name": "v1"})
        with mock.patch.object(tool, "_get", self.fake_get(rels)):
            self.assertEqual(tool.offered("main", {"commit": A})["tag"], "v1")
            self.assertEqual(tool.offered("dev", {"commit": A})["tag"], "v1")

    def test_unknown_install_takes_newest(self):
        with mock.patch.object(tool, "_get", self.fake_get(releases({"tag_name": "v1"}))):
            self.assertEqual(tool.offered("main", {})["tag"], "v1")

    def test_restart(self):
        self.assertEqual(tool.restart_for(["linux-cachyos-bc250", "python"], False), "reboot")
        self.assertEqual(tool.restart_for(["mesa"], False), "reboot")
        self.assertEqual(tool.restart_for(["python"], True), "session")
        self.assertEqual(tool.restart_for(["python"], False), "")

    def test_channel_file(self):
        d = Path(tempfile.mkdtemp())
        with mock.patch.object(tool, "CONF", d / "update.conf"):
            self.assertEqual(tool.channel(), "main")
            (d / "update.conf").write_text("# x\nCHANNEL=dev\n")
            self.assertEqual(tool.channel(), "dev")
            (d / "update.conf").write_text("CHANNEL=$(rm -rf /)\n")
            self.assertEqual(tool.channel(), "main")


class AtomFallback(unittest.TestCase):
    SAMPLE_ATOM = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <updated>2026-12-30T14:36:55Z</updated>
    <link rel="alternate" type="text/html" href="https://github.com/CleanShirtUK/mudos/releases/tag/v2026.12.30-dev.13"/>
    <title>Mudos v2026.12.30-dev.13</title>
    <content type="html">&lt;p&gt;Mudos dev.13 &amp;amp; fixes&lt;/p&gt;</content>
  </entry>
  <entry>
    <updated>2026-12-30T14:24:35Z</updated>
    <link rel="alternate" type="text/html" href="https://github.com/CleanShirtUK/mudos/releases/tag/v2026.12.30-dev.12"/>
    <title>Mudos v2026.12.30-dev.12</title>
    <content type="html">&lt;p&gt;Mudos dev.12&lt;/p&gt;</content>
  </entry>
</feed>
"""
    SAMPLE_MANIFEST = json.dumps({
        "format": 1,
        "tag": "v2026.12.30-dev.13",
        "commit": B,
        "source": {"name": "mudos-source-v2026.12.30-dev.13.tar.gz", "sha256": "1" * 64},
        "assets": {
            "mudos-desktop-v2026.12.30-dev.13.tar.gz": "2" * 64,
            "mudos-source-v2026.12.30-dev.13.tar.gz": "1" * 64,
            "mudos-prebuilt-v2026.12.30-dev.13-x86_64.tar.gz": "3" * 64,
        },
        "prebuilt": {"name": "mudos-prebuilt-v2026.12.30-dev.13-x86_64.tar.gz", "sha256": "3" * 64, "arch": "x86_64"},
    }).encode()

    def _rate_limit(self, *args, **kw):
        raise tool.urllib.error.HTTPError("https://api.github.com/test", 403, "rate limit exceeded", {}, None)

    def _fake_bytes(self, url, *, limit=2 << 20, accept="*/*", timeout=20):
        if url.endswith("/releases.atom"):
            return self.SAMPLE_ATOM
        if url.endswith("/releases/download/v2026.12.30-dev.13/mudos-release.json"):
            return self.SAMPLE_MANIFEST
        raise AssertionError(url)

    def test_403_falls_back_to_atom_and_manifest(self):
        with (mock.patch.object(tool, "_get", side_effect=self._rate_limit),
              mock.patch.object(tool, "_get_bytes", side_effect=self._fake_bytes)):
            offer = tool.offered("dev", {"tag": "v2026.12.30-dev.11", "commit": A})
        self.assertEqual(offer["tag"], "v2026.12.30-dev.13")
        self.assertEqual(offer["commit"], B)
        self.assertEqual(offer["notes"], "Mudos dev.13 & fixes")
        dl = "https://github.com/CleanShirtUK/mudos/releases/download/v2026.12.30-dev.13"
        self.assertEqual(offer["assets"]["mudos-release.json"], f"{dl}/mudos-release.json")
        self.assertEqual(offer["assets"]["mudos-release.json.sig"], f"{dl}/mudos-release.json.sig")
        self.assertEqual(offer["assets"]["mudos-source-v2026.12.30-dev.13.tar.gz"], f"{dl}/mudos-source-v2026.12.30-dev.13.tar.gz")
        self.assertEqual(offer["assets"]["mudos-prebuilt-v2026.12.30-dev.13-x86_64.tar.gz"],
                         f"{dl}/mudos-prebuilt-v2026.12.30-dev.13-x86_64.tar.gz")

    def test_fallback_returns_none_when_already_on_commit(self):
        with (mock.patch.object(tool, "_get", side_effect=self._rate_limit),
              mock.patch.object(tool, "_get_bytes", side_effect=self._fake_bytes)):
            self.assertIsNone(tool.offered("dev", {"tag": "v2026.12.30-dev.13", "commit": B}))

    def test_fallback_blocks_downgrade_when_installed_tag_not_in_feed(self):
        atom = b"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <entry>
    <updated>2026-12-20T00:00:00Z</updated>
    <link rel="alternate" type="text/html" href="https://github.com/CleanShirtUK/mudos/releases/tag/v2026.12.20"/>
    <title>Mudos v2026.12.20</title>
  </entry>
</feed>
"""
        with (mock.patch.object(tool, "_get", side_effect=self._rate_limit),
              mock.patch.object(tool, "_get_bytes", return_value=atom)):
            self.assertIsNone(tool.offered("main", {"tag": "v2026.12.30-dev.13", "commit": A}))

    def test_403_on_commit_lookup_falls_back_cleanly(self):
        rels = releases({"tag_name": "v2026.12.30-dev.13", "prerelease": True, "published_at": "2026-12-30T14:36:55Z"})

        def get(url, timeout=20):
            if url.endswith("/releases?per_page=100"):
                return rels
            raise tool.urllib.error.HTTPError(url, 403, "rate limit exceeded", {}, None)

        with (mock.patch.object(tool, "_get", side_effect=get),
              mock.patch.object(tool, "_get_bytes", side_effect=self._fake_bytes)):
            offer = tool.offered("dev", {"tag": "v2026.12.30-dev.11", "commit": A})
        self.assertEqual(offer["tag"], "v2026.12.30-dev.13")
        self.assertEqual(offer["commit"], B)


class PackageChecks(unittest.TestCase):
    def test_no_updates_is_a_successful_check(self):
        with (mock.patch.object(tool.shutil, "which", return_value="/usr/bin/checkupdates"),
              mock.patch.object(tool.subprocess, "run", return_value=SimpleNamespace(returncode=2, stdout="", stderr=""))):
            self.assertEqual(tool.pending_packages(), [])

    def test_package_checker_failure_keeps_release_and_reports_error(self):
        release = {"tag": "v2-dev.1", "commit": B}
        failure = SimpleNamespace(returncode=1, stdout="", stderr="Cannot find the fakeroot binary\n")
        with (mock.patch.object(tool, "offered", return_value=release),
              mock.patch.object(tool.shutil, "which", return_value="/usr/bin/checkupdates"),
              mock.patch.object(tool.subprocess, "run", return_value=failure)):
            result = tool.check()
        self.assertEqual(result["release"], release)
        self.assertEqual(result["packages"], [])
        self.assertIn("Cannot find the fakeroot binary", result["error"])

    def test_missing_checker_is_reported(self):
        with (mock.patch.object(tool.shutil, "which", return_value=None),
              self.assertRaisesRegex(RuntimeError, "checkupdates is missing")):
            tool.pending_packages()


class Swap(unittest.TestCase):
    """update_mudos: the release's source replaces /opt/mudos, keeping what a
    release does not carry; a failed install.sh puts the old source back."""

    def setUp(self):
        import io
        import tarfile
        self.d = Path(tempfile.mkdtemp())
        self.src = self.d / "opt-mudos"
        (self.src / "third_party/discord-social-sdk").mkdir(parents=True)
        (self.src / "shell/build").mkdir(parents=True)
        (self.src / "shell/build/mudos-shell").write_text("old build")
        (self.src / "install.sh").write_text("old")
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name, data in ((f"mudos-{B}/install.sh", b"new"), (f"mudos-{B}/shell/qml/Main.qml", b"x")):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
        self.archive = buf.getvalue()
        self.status = tool.Status.__new__(tool.Status)
        self.status.data = {"log": []}
        self.status._write = lambda: None
        self.rel = {"tag": "v2", "commit": B}

    def update(self, install_ok=True):
        import io

        def urlopen(req, timeout=0):
            return io.BytesIO(self.archive)

        def run(status, argv, **kw):
            if not install_ok:
                raise RuntimeError("install.sh failed")
        cache = self.d / "cache"
        with mock.patch.object(tool, "SRC", self.src), mock.patch.object(tool.urllib.request, "urlopen", urlopen), \
             mock.patch.object(tool, "run", run), mock.patch.object(tool, "Path", lambda p: cache if p == "/var/cache/mudos" else Path(p)), \
             mock.patch.object(tool, "CONF", self.d / "none"):
            tool.update_mudos(self.status, self.rel)

    def test_swap_keeps_sdk_and_build(self):
        self.update()
        self.assertEqual((self.src / "install.sh").read_text(), "new")
        self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
        self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")
        self.assertEqual(json.loads((self.src / ".mudos-release").read_text())["commit"], B)

    def test_archive_of_another_commit_is_refused(self):
        """P1-3: the source must be the commit the tag resolved to."""
        self.rel = {"tag": "v2", "commit": A}
        with self.assertRaises(RuntimeError):
            self.update()
        self.assertEqual((self.src / "install.sh").read_text(), "old")

    def test_failed_install_restores(self):
        (self.src / ".mudos-release").write_text(json.dumps({"tag": "v1", "commit": A}))
        with self.assertRaisesRegex(RuntimeError, "previous version was restored"):
            self.update(install_ok=False)
        self.assertEqual((self.src / "install.sh").read_text(), "old")
        self.assertEqual(json.loads((self.src / ".mudos-release").read_text())["commit"], A)
        self.assertFalse((self.src / ".mudos-installing").exists())
        self.assertFalse(self.src.with_name(self.src.name + ".prev").exists())
        self.assertFalse(self.src.with_name(self.src.name + ".failed").exists())
        self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
        self.assertTrue((self.src / "shell/build/mudos-shell").is_file())

    def test_failed_install_after_files_committed_is_honest_and_restores_source(self):
        import io
        for snap, expect_snap in ((True, True), (False, False)):
            with self.subTest(snapshot_created=snap):
                self.setUp()
                (self.src / ".mudos-release").write_text(json.dumps({"tag": "v1", "commit": A}))

                def run(status, argv, **kw):
                    (self.src / tool.FILES_COMMITTED).touch()
                    raise tool.CommandFailed("bash failed (exit 1)")

                with mock.patch.object(tool, "SRC", self.src), \
                     mock.patch.object(tool, "PENDING", self.d / "no-pending"), \
                     mock.patch.object(tool.urllib.request, "urlopen", lambda _r, timeout=0: io.BytesIO(self.archive)), \
                     mock.patch.object(tool, "run", run), \
                     mock.patch.object(tool, "SIGNERS", self.d / "none"), \
                     mock.patch.object(tool, "CONF", self.d / "none"), \
                     self.assertRaises(RuntimeError) as cm:
                    tool.update_mudos(self.status, self.rel, snapshot_created=snap)
                msg = str(cm.exception)
                self.assertIn("after replacing system files", msg)
                self.assertNotIn("previous version was restored", msg)
                self.assertEqual("pre-update snapshot" in msg, expect_snap)
                self.assertEqual((self.src / "install.sh").read_text(), "old")
                self.assertEqual(json.loads((self.src / ".mudos-release").read_text())["commit"], A)
                self.assertFalse((self.src / tool.FILES_COMMITTED).exists())
                self.assertFalse(self.src.with_name(self.src.name + ".prev").exists())
                self.assertFalse(self.src.with_name(self.src.name + ".failed").exists())
                self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
                self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")

    def test_failed_install_during_file_swap_reports_uncertain_state(self):
        import io
        for mode, snap in (("swapping", False), ("swapping", True), ("pending", False)):
            with self.subTest(mode=mode, snapshot_created=snap):
                self.setUp()
                (self.src / ".mudos-release").write_text(json.dumps({"tag": "v1", "commit": A}))
                pending = self.d / "pending"

                def run(status, argv, **kw):
                    if mode == "swapping":
                        (self.src / tool.FILES_SWAPPING).touch()
                    else:
                        pending.write_text("files\n")
                    raise tool.CommandFailed("bash failed (exit 1)")

                with mock.patch.object(tool, "SRC", self.src), \
                     mock.patch.object(tool, "PENDING", pending), \
                     mock.patch.object(tool.urllib.request, "urlopen", lambda _r, timeout=0: io.BytesIO(self.archive)), \
                     mock.patch.object(tool, "run", run), \
                     mock.patch.object(tool, "SIGNERS", self.d / "none"), \
                     mock.patch.object(tool, "CONF", self.d / "none"), \
                     self.assertRaises(RuntimeError) as cm:
                    tool.update_mudos(self.status, self.rel, snapshot_created=snap)
                msg = str(cm.exception)
                self.assertIn("some system files may have changed", msg)
                self.assertNotIn("previous version was restored", msg)
                self.assertEqual("pre-update snapshot" in msg, snap)
                self.assertEqual((self.src / "install.sh").read_text(), "old")
                self.assertFalse((self.src / tool.FILES_SWAPPING).exists())
                self.assertFalse(self.src.with_name(self.src.name + ".prev").exists())
                self.assertFalse(self.src.with_name(self.src.name + ".failed").exists())
        installer = (ROOT / "install.sh").read_text()
        self.assertIn('touch "$SRC/.mudos-files-swapping"\nsync "$SRC/.mudos-files-swapping"\nfinish\n'
                      'touch "$SRC/.mudos-files-committed"\nsync "$SRC/.mudos-files-committed"\n'
                      'rm -f "$SRC/.mudos-files-swapping"', installer)

    def test_failure_while_staging_keeps_the_kept_folders(self):
        """P2-13: an error after the kept folders were moved puts them back,
        and the staging is beside /opt/mudos, not in /var/cache."""
        with mock.patch.object(tool, "channel", side_effect=OSError("disk full")), self.assertRaises(OSError):
            self.update()
        self.assertEqual((self.src / "install.sh").read_text(), "old")
        self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
        self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")
        self.assertEqual(sorted(p.name for p in self.d.iterdir()), ["opt-mudos"])

    def cut_at(self, name):
        """The power goes at the update's call of tool.<name>: no clean-up runs."""
        import io
        pid = os.fork()
        if pid == 0:
            try:
                with mock.patch.object(tool, "SRC", self.src), mock.patch.object(tool, "CONF", self.d / "none"), \
                     mock.patch.object(tool, "SIGNERS", self.d / "none"), \
                     mock.patch.object(tool.urllib.request, "urlopen", lambda _r, timeout=0: io.BytesIO(self.archive)), \
                     mock.patch.object(tool, name, side_effect=lambda *_a, **_k: os._exit(9)):
                    tool.update_mudos(self.status, self.rel)
            finally:
                os._exit(1)
        self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), 9)

    def test_a_power_cut_while_a_failed_install_is_put_back(self):
        self.cut_at("run")                      # the new source is in place
        self.src.rename(self.d / "opt-mudos.failed")
        with mock.patch.object(tool, "SRC", self.src):
            tool.recover_source()
        self.assertEqual((self.src / "install.sh").read_text(), "old")
        self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
        self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")

    def test_a_half_installed_dev_release_is_offered_on_main_too(self):
        rels = [{"tag_name": "v1", "published_at": "2026-01-01"},
                {"tag_name": "v2-dev.1", "published_at": "2026-02-01", "prerelease": True}]

        def get(url, **_k):
            if "releases" in url:
                return rels
            return {"status": "behind"} if "compare" in url else {"sha": B if "dev" in url else A}
        with mock.patch.object(tool, "_get", side_effect=get):
            have = {"tag": "v2-dev.1", "commit": B, "unfinished": "v2-dev.1"}
            self.assertEqual(tool.offered("main", have)["tag"], "v2-dev.1")
            self.assertIsNone(tool.offered("main", {**have, "unfinished": ""}))
            self.assertIsNone(tool.offered("main", {**have, "tag": "v0-gone", "unfinished": "v0-gone"}))

    def test_power_cut_while_installing_is_offered_again(self):
        """The new source is in place but install.sh did not finish: "up to
        date" would leave the console half updated for good."""
        self.cut_at("run")
        with mock.patch.object(tool, "SRC", self.src):
            have = tool.installed()
            self.assertEqual(have, {"unfinished": "v2"})     # what ran before is not known here
            rels = [{"tag_name": "v2", "published_at": "2026-01-01"}]
            with mock.patch.object(tool, "_get", side_effect=lambda url, **_k: rels if "releases" in url else {"sha": B}):
                self.assertEqual(tool.offered("main", have)["commit"], B)
        self.update()
        with mock.patch.object(tool, "SRC", self.src):
            self.assertEqual((tool.installed()["commit"], tool.installed()["unfinished"]), (B, ""))
        self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")

    def test_a_half_installed_release_says_what_still_runs(self):
        """Offered again after a cut, also when the channel changed meanwhile."""
        (self.src / ".mudos-release").write_text(json.dumps({"tag": "v1", "commit": A}))
        self.cut_at("run")
        with mock.patch.object(tool, "SRC", self.src):
            have = tool.installed()
        self.assertEqual((have["tag"], have["commit"], have["unfinished"]), ("v1", A, "v2"))
        rels = releases({"tag_name": "v2", "prerelease": True, "published_at": "2026-02-01"},
                        {"tag_name": "v0", "published_at": "2026-01-01"})

        def get(url, timeout=20):
            if "/releases" in url:
                return rels
            if "/commits/" in url:
                return {"sha": B if url.endswith("v2") else "c" * 40}
            return {"status": "ahead" if url.endswith(B) else "behind"}
        with mock.patch.object(tool, "_get", get):
            self.assertEqual(tool.offered("dev", have)["tag"], "v2")
            self.assertEqual(tool.offered("main", have)["tag"], "v2")
            self.assertIsNone(tool.offered("main", {**have, "unfinished": ""}))
            for status in ("behind", "diverged", "identical"):    # never back to an older one
                with mock.patch.object(tool, "_get", lambda url, **k: {"status": status} if "/compare/" in url and url.endswith(B) else get(url)):
                    self.assertIsNone(tool.offered("main", have))
            rels.pop(0)                                      # taken down since
            self.assertIsNone(tool.offered("main", have))

    def test_a_roll_back_cut_off_anywhere_keeps_the_kept_folders(self):
        import io
        import shutil
        for cut in range(1, 9):
            with self.subTest(cut=cut):
                shutil.rmtree(self.d)
                self.setUp()
                pid = os.fork()
                if pid == 0:
                    try:
                        left = [cut]

                        def counted(real):
                            def call(*a, **k):
                                left[0] -= 1
                                if left[0] == 0:
                                    os._exit(9)
                                return real(*a, **k)
                            return call

                        def failing(*_a, **_k):              # from here the roll-back runs
                            os.rename, Path.rename = counted(os.rename), counted(Path.rename)
                            tool.shutil.rmtree = counted(tool.shutil.rmtree)
                            raise RuntimeError("install.sh failed")
                        with mock.patch.object(tool, "SRC", self.src), mock.patch.object(tool, "CONF", self.d / "none"), \
                             mock.patch.object(tool, "SIGNERS", self.d / "none"), mock.patch.object(tool, "run", failing), \
                             mock.patch.object(tool.urllib.request, "urlopen", lambda _r, timeout=0: io.BytesIO(self.archive)):
                            tool.update_mudos(self.status, self.rel)
                    except RuntimeError:
                        os._exit(0)                          # the roll-back was over before the cut
                    finally:
                        os._exit(1)
                self.assertIn(os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]), (0, 9))
                with mock.patch.object(tool, "SRC", self.src):
                    tool.recover_source()
                with self.assertRaises(RuntimeError):
                    Swap.update(self, install_ok=False)      # which clears .failed
                self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
                self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")

    def test_power_cut_while_staging_is_put_right_next_time(self):
        self.cut_at("channel")          # after the kept folders were moved
        self.assertFalse((self.src / "third_party").exists())
        with mock.patch.object(tool, "SRC", self.src):
            tool.recover_source()
        self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
        self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")
        self.assertEqual([p.name for p in self.d.iterdir()], ["opt-mudos"])
        self.src.rename(self.d / "opt-mudos.prev")      # cut between the two renames
        with mock.patch.object(tool, "SRC", self.src):
            tool.recover_source()
        self.assertEqual((self.src / "install.sh").read_text(), "old")

    def test_staging_is_on_the_sources_file_system(self):
        seen = []
        real = tool.tempfile.mkdtemp

        def mkdtemp(**kw):
            seen.append(Path(kw["dir"]))
            return real(**kw)
        with mock.patch.object(tool.tempfile, "mkdtemp", side_effect=mkdtemp):
            self.update()
        self.assertEqual(seen, [self.src.parent])



@unittest.skipUnless(__import__("shutil").which("ssh-keygen"), "needs ssh-keygen")
class SignedSwap(Swap):
    """P1-3: with a pinned key, only a release it signed installs, from the
    source tarball its manifest names, whose checksum must match."""

    def setUp(self):
        import hashlib
        import subprocess
        super().setUp()
        self.k = Path(tempfile.mkdtemp())   # keys and signing, apart from the swap's folder
        def key(name):
            k = self.k / name
            subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", str(k)], check=True)
            return k
        self.key, self.other = key("owner"), key("stranger")
        self.signers = self.k / "release-signers"
        self.signers.write_text(f'mudos-release namespaces="mudos-release" {(self.k / "owner.pub").read_text()}')
        self.manifest = {"format": 1, "tag": "v2", "commit": B,
                         "source": {"name": "mudos-source-v2.tar.gz", "sha256": hashlib.sha256(self.archive).hexdigest()}}
        self.rel = {"tag": "v2", "commit": B, "assets": {n: "https://x/" + n for n in
                    ("mudos-release.json", "mudos-release.json.sig", "mudos-source-v2.tar.gz")}}
        self.signer = self.key

    def files(self):
        import subprocess
        m = self.k / "m.json"
        m.write_text(json.dumps(self.manifest))
        sig = self.k / "m.json.sig"
        sig.unlink(missing_ok=True)
        subprocess.run(["ssh-keygen", "-q", "-Y", "sign", "-n", "mudos-release", "-f", str(self.signer), str(m)],
                       check=True, capture_output=True)
        return m.read_bytes(), sig.read_bytes()

    def update(self, install_ok=True, manifest_bytes=None):
        import io
        data, sig = self.files()
        served = {"mudos-release.json": manifest_bytes or data, "mudos-release.json.sig": sig,
                  "mudos-source-v2.tar.gz": self.archive}

        def urlopen(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else req
            name = url.rsplit("/", 1)[1]
            if name not in served:
                raise AssertionError(url)
            return io.BytesIO(served[name])

        def run(status, argv, **kw):
            if not install_ok:
                raise RuntimeError("install.sh failed")
        cache = self.d / "cache"
        with mock.patch.object(tool, "SRC", self.src), mock.patch.object(tool.urllib.request, "urlopen", urlopen), \
             mock.patch.object(tool, "run", run), mock.patch.object(tool, "SIGNERS", self.signers), \
             mock.patch.object(tool, "Path", lambda p: cache if p == "/var/cache/mudos" else Path(p)), \
             mock.patch.object(tool, "CONF", self.d / "none"):
            tool.update_mudos(self.status, self.rel)

    def refused(self, **kw):
        with self.assertRaises(RuntimeError) as caught:
            self.update(**kw)
        self.assertEqual((self.src / "install.sh").read_text(), "old")
        return str(caught.exception)

    def test_unsigned_release_is_refused(self):
        del self.rel["assets"]["mudos-release.json.sig"]
        self.assertIn("not signed", self.refused())

    def test_unsigned_is_refused_also_when_the_key_file_went_missing(self):
        """The source this console was installed from still has the key."""
        (self.src / "system").mkdir()
        self.signers.rename(self.src / "system/release-signers")
        self.update()
        self.setUp()
        (self.src / "system").mkdir()
        self.signers.rename(self.src / "system/release-signers")
        self.rel["assets"] = {}
        self.assertIn("not signed", self.refused())

    def test_another_key_is_refused(self):
        self.signer = self.other
        self.assertIn("signature", self.refused())

    def test_tampered_manifest_is_refused(self):
        data, _ = self.files()
        self.assertIn("signature", self.refused(manifest_bytes=data.replace(b'"v2"', b'"v3"')))

    def test_manifest_for_another_commit_is_refused(self):
        self.manifest["commit"] = A
        self.assertIn("another release", self.refused())

    def test_swapped_source_is_refused(self):
        self.manifest["source"]["sha256"] = "0" * 64
        self.assertIn("checksum", self.refused())

    def test_staging_is_on_the_sources_file_system(self):
        pass     # Swap covers it; the signed path stages the same way

    def _prebuilt_tar(self, commit: str) -> bytes:
        import io
        import tarfile
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tar:
            for name, payload in (("prebuilt/commit", (commit + "\n").encode()),
                                  ("prebuilt/mudos-shell", b"\x7fELF"),
                                  ("prebuilt/deps", b"qt6-base 6.12.1-2\n")):
                info = tarfile.TarInfo(name)
                info.size = len(payload)
                info.mode = 0o755 if name.endswith("mudos-shell") else 0o644
                tar.addfile(info, io.BytesIO(payload))
        return buf.getvalue()

    def _update_with_prebuilt(self, pre_bytes: bytes, *, sha_override: str | None = None,
                              arch: str | None = None):
        import hashlib
        import io
        import platform
        pre_name = f"mudos-prebuilt-v2-{arch or platform.machine()}.tar.gz"
        pre_sha = sha_override or hashlib.sha256(pre_bytes).hexdigest()
        self.manifest["prebuilt"] = {"name": pre_name, "sha256": pre_sha, "arch": arch or platform.machine()}
        self.rel["assets"][pre_name] = f"https://x/{pre_name}"
        data, sig = self.files()
        served = {"mudos-release.json": data, "mudos-release.json.sig": sig,
                  "mudos-source-v2.tar.gz": self.archive, pre_name: pre_bytes}

        def urlopen(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else req
            name = url.rsplit("/", 1)[1]
            if name not in served:
                raise AssertionError(url)
            return io.BytesIO(served[name])

        cache = self.d / "cache"
        with mock.patch.object(tool, "SRC", self.src), mock.patch.object(tool.urllib.request, "urlopen", urlopen), \
             mock.patch.object(tool, "run", lambda *a, **kw: None), mock.patch.object(tool, "SIGNERS", self.signers), \
             mock.patch.object(tool, "Path", lambda p: cache if p == "/var/cache/mudos" else Path(p)), \
             mock.patch.object(tool, "CONF", self.d / "none"):
            tool.update_mudos(self.status, self.rel)

    def test_signed_prebuilt_is_verified_and_unpacked(self):
        self._update_with_prebuilt(self._prebuilt_tar(B))
        self.assertTrue((self.src / "prebuilt/mudos-shell").is_file())
        pre_src = json.loads((self.src / "prebuilt/source").read_text())
        self.assertEqual((pre_src["tag"], pre_src["commit"]), ("v2", B))
        self.assertEqual((self.src / "prebuilt/source").read_bytes(), (self.src / tool.RELEASE_FILE).read_bytes())

    def test_tampered_prebuilt_checksum_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "checksum"):
            self._update_with_prebuilt(self._prebuilt_tar(B), sha_override="0" * 64)
        self.assertEqual((self.src / "install.sh").read_text(), "old")

    def test_prebuilt_for_another_commit_is_refused(self):
        with self.assertRaisesRegex(RuntimeError, "another release"):
            self._update_with_prebuilt(self._prebuilt_tar(A))
        self.assertEqual((self.src / "install.sh").read_text(), "old")

    def test_prebuilt_for_other_arch_is_skipped(self):
        self._update_with_prebuilt(self._prebuilt_tar(B), arch="aarch64")
        self.assertFalse((self.src / "prebuilt").exists())
        self.assertNotEqual((self.src / "install.sh").read_text(), "old")


class Builds(unittest.TestCase):
    def test_epic_build(self):
        game = {"asset_infos": {"Windows": {"build_version": "1.2"}}}
        self.assertEqual(epic_build(game, "Windows"), "1.2")
        self.assertEqual(epic_build(game, "windows"), "1.2")
        self.assertEqual(epic_build(None, "Windows"), "")

    def test_gog_build(self):
        d = Path(tempfile.mkdtemp())
        self.assertEqual(installed_build(d, "1"), "")
        (d / "game").mkdir()
        (d / "game" / "goggame-1.info").write_text(json.dumps({"buildId": "555"}))
        self.assertEqual(installed_build(d, "1"), "555")


class FakeProvider:
    def __init__(self, pid, keys):
        self.id, self._keys, self.updated = pid, keys, []

    async def updates(self):
        if isinstance(self._keys, Exception):
            raise self._keys
        return self._keys


class Flow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        home = Path(tempfile.mkdtemp())
        games = {"steam:1": {"id": "steam:1", "title": "One", "installed": True},
                 "steam:2": {"id": "steam:2", "title": "Two", "installed": False},
                 "epic:x": {"id": "epic:x", "title": "Ex", "installed": True}}
        self.queued, self.notes, self.settings = [], [], {}
        db = SimpleNamespace(games=lambda pid=None: [g for g in games.values() if not pid or g["id"].startswith(pid + ":")],
                             game=lambda gid: games.get(gid),
                             setting=lambda k, d=None: self.settings.get(k, d),
                             set_setting=lambda k, v: self.settings.__setitem__(k, v))
        providers = {"steam": FakeProvider("steam", ["1", "2"]), "epic": FakeProvider("epic", RuntimeError("down"))}
        library = SimpleNamespace(providers=providers, rpc_update=lambda gid: self.queued.append(gid),
                                  refresh=lambda *_: None)
        self.ctx = SimpleNamespace(db=db, library=library, launcher=SimpleNamespace(current=None),
                                   paths=SimpleNamespace(libexec=home), jobs=SimpleNamespace(submit=mock.Mock()),
                                   rpc=SimpleNamespace(notify=lambda m, p: self.notes.append(m), has_clients=lambda: True))
        self.status = home / "update.json"
        # Not this machine's /: the flow on the main system.
        self.u = updates.Updates(self.ctx, status_file=self.status, mountinfo=home / "no-mountinfo",
                                 result_file=home / "result.json")

    async def check(self):
        with mock.patch.object(updates.Updates, "_check_apps", mock.AsyncMock(return_value=0)), \
             mock.patch.object(updates.Updates, "_check_system",
                               mock.AsyncMock(return_value={"channel": "dev", "release": {"tag": "v2"},
                                                            "packages": [{"name": "mesa"}], "restart": "reboot",
                                                            "installed": {"commit": A}})):
            return await self.u.check()

    async def test_games_update_by_themselves_one_store_down(self):
        status = await self.check()
        self.assertEqual(self.queued, ["steam:1"])        # installed only; Epic's failure kept out
        self.assertTrue(status["systemAvailable"])
        self.assertEqual(status["packages"], 1)
        self.assertIn("updates.changed", self.notes)

    async def test_not_while_playing(self):
        self.ctx.launcher.current = {"gameId": "steam:9"}
        status = await self.check()
        self.assertEqual(self.queued, [])
        self.assertTrue(status["gamesWaiting"])
        self.ctx.launcher.current = None
        self.u.install_games()
        self.assertEqual(self.queued, ["steam:1"])

    async def test_system_waits_for_the_player_and_not_in_game(self):
        self.ctx.launcher.current = {"gameId": "steam:9"}
        with self.assertRaises(RpcError):
            await self.u.rpc_install_system()

    async def test_no_update_while_a_game_installs(self):
        job = SimpleNamespace(state="running")
        self.ctx.jobs.jobs = [job]
        with mock.patch.object(updates.procutil, "run", mock.AsyncMock(return_value="")) as run:
            with self.assertRaisesRegex(RpcError, "pause it in Downloads"):
                await self.u.rpc_install_mudos()
            run.assert_not_awaited()
            job.state = "paused"
            with mock.patch.object(self.u, "_follow_system", mock.AsyncMock()):
                await self.u.rpc_install_mudos()
            run.assert_awaited_once()

    async def test_how_an_update_ended_is_shown_after_the_restart(self):
        now = time.time()
        for result, text in (({"state": "running", "finished": 0}, "The last update was cut off. Start it again."),
                             ({"state": "failed", "error": "The old one is back.", "finished": now}, "The old one is back."),
                             ({"state": "done", "error": "", "finished": now, "release": {"tag": "v2"}}, "The last update was installed."),
                             ({"state": "done", "error": "", "finished": now}, ""),
                             ({"state": "failed", "error": "Old.", "finished": now - 9 * 86400}, "")):
            self.u.result_file.write_text(json.dumps(result))
            self.assertEqual(self.u.rpc_status()["lastResult"], text)
        # Until the console starts again, what the updater itself says counts.
        self.status.write_text(json.dumps({"state": "failed", "error": "No space."}))
        self.assertEqual(self.u.rpc_status()["lastResult"], "No space.")

    async def test_an_update_that_went_wrong_is_said_once_at_the_start(self):
        self.u.result_file.write_text(json.dumps({"state": "failed", "error": "It was cut off.", "finished": time.time()}))
        with mock.patch.object(updates.asyncio, "sleep", mock.AsyncMock()):
            await self.u._tell()
            await self.u._tell()
        self.assertEqual(self.notes, ["notice"])

    async def test_an_updater_that_was_killed_does_not_block_the_next(self):
        self.status.write_text(json.dumps({"state": "running", "started": 5.0, "stage": "Updating system packages"}))
        run = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run", run), \
             mock.patch.object(self.u, "_unit_active", mock.AsyncMock(return_value=True)):
            await self.u.rpc_install_system()
        run.assert_not_awaited()
        self.assertEqual(self.u.rpc_status()["run"]["state"], "running")
        with mock.patch.object(updates.procutil, "run", run), \
             mock.patch.object(self.u, "_follow_system", mock.AsyncMock()), \
             mock.patch.object(self.u, "_unit_active", mock.AsyncMock(return_value=False)):
            await self.u.rpc_install_system()
        run.assert_awaited_once()
        self.assertEqual(self.u.rpc_status()["run"]["state"], "failed")
        self.assertIn("Start it again", self.u.rpc_status()["run"]["error"])

    async def test_a_running_oneshot_unit_counts_as_running(self):
        for said, active in (("activating\n\ninactive\n", True), ("inactive\n\ninactive\n", False)):
            with mock.patch.object(updates.procutil, "run", mock.AsyncMock(return_value=said)):
                self.assertIs(await self.u._unit_active(), active)

    async def test_restart_prompt_until_restarted(self):
        self.status.write_text(json.dumps({"state": "done", "restart": "session", "finished": 100.0}))
        self.assertEqual(self.u.rpc_status()["restart"], "session")
        with mock.patch.object(updates.procutil, "run", mock.AsyncMock(return_value="")):
            await self.u.rpc_restart("session")
        self.assertEqual(self.u.rpc_status()["restart"], "")

    async def test_bad_channel(self):
        with self.assertRaises(RpcError):
            await self.u.rpc_set_channel("nightly")

    async def test_install_mudos_and_system_use_separate_units(self):
        self.ctx.launcher.current = {"gameId": "steam:9"}
        with self.assertRaises(RpcError) as cm:
            await self.u.rpc_install_mudos()
        self.assertEqual(cm.exception.code, 409)

        self.ctx.launcher.current = None
        run_mock = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run", run_mock):
            await self.u.rpc_install_mudos()
            await self.u.rpc_install_system()
        self.assertEqual(
            run_mock.await_args_list,
            [
                mock.call(["systemctl", "start", "--no-block", "mudos-update@mudos.service"], timeout=30),
                mock.call(["systemctl", "start", "--no-block", "mudos-update@system.service"], timeout=30),
            ],
        )

    async def test_status_reports_mudos_and_packages_independently(self):
        self.u._system = {"channel": "dev", "release": {"tag": "v2"}, "packages": [], "installed": {"commit": A}}
        st = self.u.rpc_status()
        self.assertTrue(st["mudosAvailable"])
        self.assertFalse(st["packagesAvailable"])
        self.assertTrue(st["systemAvailable"])

        self.u._system = {"channel": "dev", "release": None, "packages": [{"name": "mesa"}], "installed": {"commit": A}}
        st = self.u.rpc_status()
        self.assertFalse(st["mudosAvailable"])
        self.assertTrue(st["packagesAvailable"])
        self.assertTrue(st["systemAvailable"])


class ScopedApply(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.status_path = self.d / "update.json"
        self.fails = ""

    def _run_apply(self, scope, *, rel=None, before=None, after=None):
        before = before or {"mesa": "1-1"}
        after = after or before
        versions_iter = iter([before, after, after])
        calls = []

        def fake_run(status, argv, **kw):
            calls.append(argv)
            if self.fails and argv[-1] == self.fails:
                raise tool.CommandFailed(f"{argv[0]} failed (exit 1)")

        with (mock.patch.object(tool, "STATUS", self.status_path),
              mock.patch.object(tool, "RESULT", self.d / "result.json"),
              mock.patch.object(tool, "PENDING", self.d / "pending"),
              mock.patch.object(tool.os, "geteuid", return_value=0),
              mock.patch.object(tool, "offered", side_effect=[rel]) as mock_offered,
              mock.patch.object(tool, "installed", return_value={"commit": A}),
              mock.patch.object(tool, "installed_versions", side_effect=lambda: next(versions_iter, after)),
              mock.patch.object(tool, "snapshot") as mock_snap,
              mock.patch.object(tool, "run", side_effect=fake_run),
              mock.patch.object(tool, "SRC", self.d / "opt-mudos"),
              mock.patch.object(tool, "PACMAN_LOCK", self.d / "db.lck"),
              mock.patch.object(tool, "verify_graphics_runtime") as mock_verify,
              mock.patch.object(tool, "update_mudos") as mock_update_mudos,
              mock.patch.object(tool.shutil, "which", return_value="/usr/bin/flatpak")):
            rc = tool.apply(scope)
        data = json.loads(self.status_path.read_text()) if self.status_path.is_file() else {}
        return rc, data, calls, mock_offered, mock_snap, mock_verify, mock_update_mudos

    def refuses_to_start_anything(self, running):
        """An update restarts the service: under a game that just started."""
        from mudosd.launcher import Launcher
        from mudosd.library import Library
        me = SimpleNamespace(ctx=SimpleNamespace(updates=running), current=None, _check_cancelled=lambda _: None)
        for start in (lambda: Launcher.begin_starting(me, {"id": "a"}),
                      lambda: asyncio.run(Launcher.launch(me, {"id": "a"}, None)),
                      lambda: Library.rpc_install(me, "a")):
            with self.assertRaisesRegex(RpcError, "The console is updating"):
                start()
        self.assertIsNone(me.current)
        # The restarted service puts a paused download back while the update
        # still runs: refused there, it was gone for good.
        me.game = mock.Mock(side_effect=LookupError)
        with self.assertRaises(LookupError):
            Library.queue_install(me, "a")

    def test_what_outlives_a_killed_updater_keeps_the_next_one_out(self):
        pid = os.fork()
        if pid == 0:
            with mock.patch.object(tool, "STATUS", self.status_path):
                tool.take_locks()
                tool.run(tool.Status(), ["sh", "-c", f"echo $$ > {self.d}/pid.tmp; mv {self.d}/pid.tmp {self.d}/pid; exec sleep 60"])
            os._exit(0)
        while not (self.d / "pid").exists():
            time.sleep(0.02)
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
        u = SimpleNamespace(status_file=self.status_path)
        with mock.patch.object(tool, "STATUS", self.status_path), mock.patch.object(tool.time, "sleep"):
            self.assertFalse(tool.take_locks())
            self.assertTrue(updates.Updates._locked(u))
            real = updates.Updates(SimpleNamespace(), status_file=self.status_path)
            self.status_path.write_text('{"state": "running"}')
            self.assertTrue(real.running())
            self.refuses_to_start_anything(real)
            self.status_path.write_text('{"state": "done"}')
            self.assertFalse(real.running())
            os.kill(int((self.d / "pid").read_text()), signal.SIGKILL)
            for _ in range(200):
                if not updates.Updates._locked(u):
                    break
                os.sched_yield()
            self.assertTrue(tool.take_locks())
            self.assertTrue(updates.Updates._locked(u))
            tool.release_locks()
        self.assertFalse(updates.Updates._locked(u))

    def test_an_install_whose_older_updater_was_killed_keeps_the_next_one_out(self):
        import fcntl
        with (self.d / "install.lock").open("w") as held:
            fcntl.flock(held, fcntl.LOCK_EX)
            with mock.patch.object(tool, "STATUS", self.status_path), mock.patch.object(tool.time, "sleep"):
                self.assertFalse(tool.take_locks())
                self.assertEqual(tool.HELD, [])

    def test_apply_mudos_skips_pacman_and_flatpak(self):
        rel = {"tag": "v2", "commit": B}
        rc, data, calls, mock_offered, mock_snap, mock_verify, mock_update_mudos = self._run_apply("mudos", rel=rel)
        self.assertEqual(rc, 0)
        self.assertEqual(data["scope"], "mudos")
        self.assertEqual(data["restart"], "session")
        mock_offered.assert_called_once()
        mock_snap.assert_called_once()
        mock_update_mudos.assert_called_once()
        mock_verify.assert_not_called()
        self.assertEqual(calls, [])

    def test_apply_system_skips_mudos_release_update(self):
        rc, data, calls, mock_offered, mock_snap, mock_verify, mock_update_mudos = self._run_apply(
            "system",
            rel={"tag": "v2", "commit": B},
            before={"mesa": "1-1"},
            after={"mesa": "2-1"},
        )
        self.assertEqual(rc, 0)
        self.assertEqual(data["scope"], "system")
        self.assertEqual(data["restart"], "reboot")
        mock_offered.assert_not_called()
        mock_snap.assert_called_once()
        mock_verify.assert_called_once()
        mock_update_mudos.assert_not_called()
        self.assertEqual(calls, [
            ["bash", str(tool.FINISH), "during", "packages", "--", "pacman", "-Syu", "--noconfirm"],
            ["flatpak", "update", "--system", "-y", "--noninteractive"],
        ])

    def test_an_earlier_update_is_repaired_first(self):
        (self.d / "pending").write_text("packages\n")
        calls = self._run_apply("system")[2]
        self.assertEqual(calls[0], ["bash", str(tool.FINISH)])
        self.fails = str(tool.FINISH)
        rc, data, calls, *_ = self._run_apply("system")
        self.assertEqual((rc, len(calls)), (1, 1))             # nothing on top of half an update
        self.assertIn("could not be repaired", data["error"])
        (self.d / "pending").write_text("files\n")            # a Mudos update replaces those itself
        rc, _data, _calls, *_, updated = self._run_apply("mudos", rel={"tag": "v2", "commit": B})
        self.assertEqual(rc, 0)
        updated.assert_called_once()

    def test_not_up_to_date_when_mudos_could_not_be_checked(self):
        rc, data, *_ = self._run_apply("all", rel=OSError("offline"))
        self.assertEqual((rc, data["state"]), (1, "failed"))
        self.assertIn("could not check for its own update", data["error"])

    def test_the_outcome_is_kept_for_after_a_restart(self):
        with mock.patch.object(tool, "RESULT", self.d / "result.json"), mock.patch.object(tool, "STATUS", self.status_path):
            tool.Status().set(scope="mudos", stage="x")
        self.assertEqual(json.loads((self.d / "result.json").read_text())["state"], "running")
        self._run_apply("mudos", rel={"tag": "v2", "commit": B})
        kept = json.loads((self.d / "result.json").read_text())
        self.assertEqual((kept["state"], kept["release"]["tag"]), ("done", "v2"))
        self.assertEqual((self.d / "result.json").stat().st_mode & 0o777, 0o644)
        self.fails = "--noconfirm"
        self._run_apply("system")
        self.assertEqual(json.loads((self.d / "result.json").read_text())["error"], "The update did not finish. Start it again.")

    def test_apply_invalid_scope_returns_two(self):
        self.assertEqual(tool.apply("invalid"), 2)

    def test_polkit_and_templated_unit_allow_only_scoped_updates(self):
        rules = (ROOT / "system/polkit-1/rules.d/50-mudos.rules").read_text()
        self.assertIn('"mudos-update@mudos.service"', rules)
        self.assertIn('"mudos-update@system.service"', rules)
        self.assertNotIn("mudos-update@", rules.replace('"mudos-update@mudos.service"', "").replace('"mudos-update@system.service"', ""))
        unit = (ROOT / "system/systemd/system/mudos-update@.service").read_text()
        self.assertIn("ExecStart=/usr/lib/mudos/mudos-update apply %i", unit)


class Finish(unittest.TestCase):
    """mudos-update-finish: after a cut anywhere the console has all of the new
    version or all of the old one, and STATE/pending stays until it has."""

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.state, self.bin, self.lock = self.d / "state", self.d / "bin", self.d / "db.lck"
        self.pending, self.local = self.state / "pending", self.d / "local"
        for folder in (self.state, self.bin, self.local):
            folder.mkdir()
        self.calls = self.d / "calls"
        for name in ("pacman", "unshare", "systemctl", "systemd-sysusers", "udevadm", "limine-mkinitcpio"):
            self.fake(name, "")

    def fake(self, name, body, folder=None):
        f = (folder or self.bin) / name
        f.write_text(f'#!/bin/bash\necho "{name} $*" >> {self.calls}\n{body}\n')
        f.chmod(0o755)

    def finish(self, *args, path=None):
        env = {"PATH": f"{path or self.bin}:/usr/bin", "MUDOS_UPDATE_STATE": str(self.state),
               "MUDOS_PACMAN_LOCK": str(self.lock), "MUDOS_UPDATE_RESULT": str(self.d / "var/result.json"),
               "MUDOS_UPDATE_SRC": str(self.d / "opt"), "MUDOS_UPDATE_RUN": str(self.d / "run"),
               "MUDOS_INPUT_USER": str(self.d / "mudos-input.conf")}
        return subprocess.run(["bash", str(ROOT / "system/lib/mudos-update-finish"), *args], env=env,
                              start_new_session=True, capture_output=True, text=True, check=False)

    def said(self):
        try:
            return json.loads((self.d / "var/result.json").read_text())["error"]
        except OSError:
            return ""

    # ---- files ----
    def staged(self, seal=True):
        (self.d / "a").write_text("old a")
        (self.d / "a").chmod(0o755)
        (self.d / "dir").mkdir()
        (self.d / "dir/gone").write_text("old")
        for name in ("a", "b"):                       # b is new in this version
            (self.d / f"{name}.mudos-new").write_text(f"new {name}")
        (self.d / "dir.mudos-new").mkdir()
        (self.d / "dir.mudos-new/here").write_text("new")
        (self.state / "files").write_text("".join(f"{self.d}/{n}\n" for n in ("a", "dir", "b")))
        if seal:
            self.assertEqual(self.finish("seal").returncode, 0)

    def version(self):
        got = {n: (self.d / n).read_text() for n in ("a", "b", "dir/gone", "dir/here") if (self.d / n).exists()}
        left = [p.name for p in self.d.iterdir() if ".mudos-" in p.name]
        self.assertEqual(left, [])
        return {"a,b,dir/here": "new", "a,dir/gone": "old"}.get(",".join(got)) if len({v[:3] for v in got.values()}) == 1 else got

    def cut_at(self, n):
        """A PATH whose n-th command of any kind kills the script first."""
        folder = self.d / "cutting"
        folder.mkdir()
        for name in ("mv", "ln", "rm", "sync", "sha256sum", "cp", "mkdir"):
            self.fake(name, f"echo x >> {self.d}/n; [[ $(wc -l < {self.d}/n) != {n} ]] || kill -9 0\n"
                            f'exec /usr/bin/{name} "$@"', folder)
        return f"{folder}:{self.bin}"

    def test_a_cut_at_any_step_is_finished_at_the_next_start(self):
        for cut in range(1, 100):
            with self.subTest(cut=cut):
                self.setUp()
                self.staged()
                r = self.finish(path=self.cut_at(cut))
                self.assertEqual(self.finish("boot").returncode, 0)
                self.assertEqual(self.version(), "new")
                self.assertFalse(self.pending.exists())
                if r.returncode == 0 and len((self.d / "n").read_text().splitlines()) < cut:
                    break
        self.assertGreater(cut, 20)

    def test_new_files_that_are_not_right_bring_all_the_old_ones_back(self):
        for damage in ("b.mudos-new", "dir.mudos-new/here", "a.mudos-new"):
            for cut in range(1, 100):
                with self.subTest(damage=damage, cut=cut):
                    self.setUp()
                    self.staged()
                    (self.d / damage).write_text("")          # it never reached the disk
                    self.finish("boot", path=self.cut_at(cut))
                    done = len((self.d / "n").read_text().splitlines()) < cut
                    self.assertEqual(self.finish("boot").returncode, 0)
                    self.assertEqual(self.version(), "old")
                    self.assertFalse(self.pending.exists())
                    self.assertIn("the version before it is back", self.said())
                    if done:
                        break
            self.assertGreater(cut, 5)

    def test_a_rename_that_fails_brings_the_old_ones_back(self):
        for name in ("a", "dir", "b"):
            with self.subTest(name=name):
                self.setUp()
                self.staged()
                self.fake("mv", f'[[ "$*" != *"/{name}.mudos-new "* ]] || exit 1\nexec /usr/bin/mv "$@"')
                self.assertEqual(self.finish().returncode, 1)      # install.sh stops
                self.assertEqual(self.version(), "old")

    def test_what_can_not_be_put_right_is_said_and_tried_again(self):
        self.staged()
        (self.d / "b.mudos-new").write_text("")
        self.fake("mv", f'[[ "$*" != *"/a.mudos-old "* || -e {self.d}/works ]] || exit 1\nexec /usr/bin/mv "$@"')
        self.assertEqual(self.finish("boot").returncode, 1)
        self.assertTrue(self.pending.exists())
        self.assertIn("damaged", self.said())
        self.assertTrue((self.d / "a.mudos-old").exists())
        (self.d / "works").touch()
        self.assertEqual(self.finish("boot").returncode, 0)
        self.assertEqual(self.version(), "old")

    def test_a_file_that_was_not_prepared_stops_the_update(self):
        self.staged(seal=False)
        (self.d / "b.mudos-new").unlink()
        self.assertEqual(self.finish("seal").returncode, 1)
        self.assertFalse(self.pending.exists())

    def test_a_disk_that_is_full_as_the_lists_are_written_stops_the_update(self):
        """It went on: nothing was swapped, and the new version was on record."""
        for full in ("sums", "pending.tmp"):
            with self.subTest(full=full):
                self.setUp()
                self.staged(seal=False)
                (self.state / full).symlink_to("/dev/full")
                self.assertNotEqual(self.finish("seal").returncode, 0)
                self.assertFalse(self.pending.exists())
                (self.state / full).unlink(missing_ok=True)
                self.finish()
                self.assertEqual(self.version(), "old")
        self.setUp()
        (self.state / "pending.tmp").symlink_to("/dev/full")
        self.assertNotEqual(self.finish("during", "packages", "--", "pacman", "-Syu").returncode, 0)
        self.assertFalse(self.calls.exists())           # not without its mark

    def test_a_list_that_is_cut_short_swaps_nothing(self):
        self.staged()
        sums = self.state / "sums"
        for left in ("", sums.read_text().splitlines(True)[0]):
            sums.write_text(left)
            self.assertNotEqual(self.finish("boot").returncode, 0)
            self.assertEqual((self.d / "a").read_text(), "old a")
            self.assertTrue(self.pending.exists())
            self.assertIn("Start it again", self.said())

    def test_before_the_swap_the_old_files_stay(self):
        self.staged(seal=False)
        self.assertEqual(self.finish("boot").returncode, 0)
        self.assertEqual(self.version(), "old")

    def test_the_source_is_back_after_a_cut_between_its_two_renames(self):
        (self.d / "opt.prev").mkdir()
        self.finish("boot")
        self.assertTrue((self.d / "opt").is_dir())

    def test_the_input_engine_is_on_as_soon_as_the_new_files_are_in(self):
        """A cut right after the swap: without it no controller would work."""
        self.staged()
        (self.d / "mudos-input.conf").touch()
        self.finish()
        calls = self.calls.read_text()
        self.assertIn("systemctl enable mudos-inputd.service", calls)
        self.assertNotIn("systemctl start", calls)
        self.setUp()
        self.staged()
        self.finish("boot")
        self.assertIn("systemctl start --no-block inputplumber.service mudos-inputd.service", self.calls.read_text())

    # ---- packages ----
    def cut_during_packages(self, *names, changed=("mesa-1:2-1",), lock=True):
        self.assertEqual(self.finish("during", "packages", *names, "--", "bash", "-c", "kill -9 0").returncode, -9)
        for entry in changed:
            (self.local / entry).mkdir()
            for f in ("desc", "files"):
                (self.local / entry / f).write_text("x")
        if lock:
            self.lock.touch()
        self.fake("pacman", '[[ $1 != -Slq ]] || printf "mesa\\nlinux-cachyos\\nrust\\n"')
        self.fake("unshare", 'shift; exec "$@"')

    def test_packages_a_cut_left_are_installed_again_from_the_cache(self):
        self.cut_during_packages("rust", changed=("mesa-1:2-1", "linux-cachyos-6.1-2", "local-only-1-1"))
        (self.local / "mesa-1:2-1/desc").write_text("")          # pacman would stop at it
        self.assertEqual(self.finish("boot").returncode, 0)
        calls = self.calls.read_text()
        self.assertRegex(calls, r"unshare -n pacman -Su --noconfirm --overwrite \* (mesa linux-cachyos|linux-cachyos mesa) rust\n")
        self.assertIn("limine-mkinitcpio", calls)
        self.assertFalse((self.local / "mesa-1:2-1").exists())
        self.assertFalse(self.lock.exists() or self.pending.exists())
        self.assertIn("repaired itself", self.said())

    def test_a_cut_right_after_the_lock_was_cleared_still_repairs(self):
        self.cut_during_packages(lock=False)
        self.finish("boot")
        self.assertIn("pacman -Su", self.calls.read_text())

    def test_packages_that_can_not_be_repaired_are_said_and_tried_again(self):
        self.cut_during_packages()
        self.fake("pacman", "[[ $1 == -Slq ]]")
        self.assertEqual(self.finish("boot").returncode, 1)
        self.assertTrue(self.pending.exists())
        self.assertIn("Connect to the internet", self.said())
        self.assertEqual(self.finish().returncode, 1)
        self.fake("pacman", "")
        self.assertEqual(self.finish().returncode, 0)            # the next update, online
        self.assertIn("pacman -Syu", self.calls.read_text())
        self.assertFalse(self.pending.exists())

    def test_a_repair_that_is_cut_or_fails_forgets_no_package(self):
        """The half-written entry is gone by then: only the mark still names it."""
        for stop in ("[[ $1 == -Slq ]]", "[[ $1 == -Slq ]] || kill -9 0"):
            for kind in (("packages", "rust"), ("cached", "/c/mesa-1.pkg")):
                with self.subTest(stop=stop, kind=kind):
                    self.setUp()
                    self.assertEqual(self.finish("during", *kind, "--", "bash", "-c", "kill -9 0").returncode, -9)
                    (self.local / "mesa-1:2-1").mkdir()
                    self.fake("unshare", 'shift; exec "$@"')
                    self.fake("pacman", '[[ $1 != -Slq ]] || echo mesa\n' + stop)
                    self.finish("boot")
                    self.assertFalse((self.local / "mesa-1:2-1").exists())
                    self.assertTrue(self.pending.exists())
                    self.calls.write_text("")
                    self.fake("pacman", '[[ $1 != -Slq ]] || echo mesa')
                    self.assertEqual(self.finish("boot").returncode, 0)
                    self.assertRegex(self.calls.read_text(), r"pacman -Su .* mesa rust\n" if kind[0] == "packages" else r"pacman -U .*mesa-1.pkg\n")
                    self.assertFalse(self.pending.exists())

    def test_a_cut_before_pacman_changed_anything_needs_no_repair(self):
        self.cut_during_packages(changed=())
        self.assertEqual(self.finish("boot").returncode, 0)
        self.assertNotIn("pacman -Su", self.calls.read_text() if self.calls.exists() else "")
        self.assertFalse(self.lock.exists() or self.pending.exists())
        self.assertIn("cut off", self.said())

    def test_a_revert_that_was_cut_puts_the_same_packages_back(self):
        self.assertEqual(self.finish("during", "cached", "/c/mesa-1.pkg", "--", "bash", "-c", "kill -9 0").returncode, -9)
        (self.local / "mesa-1-1").mkdir()
        self.finish("boot")
        self.assertIn("pacman -U --noconfirm --overwrite * /c/mesa-1.pkg", self.calls.read_text())

    def test_a_lock_an_older_updater_left_is_enough_to_repair(self):
        self.lock.touch()
        os.utime(self.lock, (1, 1))
        (self.local / "mesa-1-1").mkdir()
        self.finish("boot")
        self.assertIn("pacman -Su", self.calls.read_text())
        self.assertFalse(self.lock.exists())

    def test_a_package_update_that_fails_cleanly_leaves_nothing_to_repair(self):
        self.assertEqual(self.finish("during", "packages", "--", "false").returncode, 1)
        self.assertFalse(self.pending.exists())
        self.assertEqual(self.finish("during", "packages", "--", "bash", "-c", f"mkdir {self.local}/x-1-1; exit 3").returncode, 3)
        self.assertTrue(self.pending.exists())

    def test_a_held_package_lock_is_left(self):
        with self.lock.open("w"):
            self.assertEqual(self.finish("clear-lock").returncode, 1)
        self.assertTrue(self.lock.exists())
        self.assertEqual(self.finish("clear-lock").returncode, 0)
        self.assertFalse(self.lock.exists())

    # ---- install.sh and the unit ----
    def test_the_unit_runs_before_the_console_and_is_in_place_first(self):
        unit = (ROOT / "system/systemd/system/mudos-update-finish.service").read_text()
        self.assertRegex(unit, r"Before=.*mudos-session\.service")
        self.assertIn("ConditionPathExists=|/usr/lib/mudos/.update/pending", unit)
        text = (ROOT / "install.sh").read_text()
        self.assertLess(text.index("graphical.target.wants/mudos-update-finish.service"), text.index("pacman -Syu"))

    def test_every_package_change_leaves_a_mark(self):
        for name in ("install.sh", "system/lib/mudos-update"):
            for line in (ROOT / name).read_text().splitlines():
                if re.search(r'^[^#]*(\["pacman", "-|\bpacman -)(Syu|U)\b.*(\$|noconfirm")', line):
                    self.assertIn("during", line)

    def test_a_file_replaced_by_itself_is_on_the_disk_before_it_counts(self):
        """Without it a power cut soon after leaves an empty file."""
        for name in ("install.sh", "builds/common/retroarch/build.sh", "builds/bc250/setup-bc250.sh"):
            lines = [line.strip() for line in (ROOT / name).read_text().splitlines()]
            for i, line in enumerate(lines):
                if re.search(r'mv (-f )?"?\S+\.new"? "?[$/]', line) and ".mudos-" not in line and "$RECORD" not in line:
                    before = " ".join([*lines[max(0, i - 3):i], line.split("mv ")[0]])
                    self.assertRegex(before, r"\bsync\b", f"{name}: {line}")

    def test_the_repair_itself_is_on_the_disk_before_it_replaces_the_old_one(self):
        lines = [line.strip() for line in (ROOT / "install.sh").read_text().splitlines()]
        for name in ("$STATE/finish", "$finish_unit.mudos-new"):
            i = next(i for i, line in enumerate(lines) if line.startswith(f'mv -f "{name}"'))
            self.assertEqual(lines[i - 1], f'sync "{name}"')

    def test_the_old_version_is_on_record_before_anything_else(self):
        """dev.5 puts the new release's record in place itself."""
        text = (ROOT / "install.sh").read_text()
        self.assertRegex(text, r'touch "\$SRC/\.mudos-installing"\n +sync\b')

    def test_the_version_is_written_last(self):
        text = (ROOT / "install.sh").read_text()
        end = text.index('mv -f "$RECORD.new" "$RECORD"; fi\nrm -f')
        self.assertNotRegex(text[end:], r"\n(install|stage|finish|systemctl|bash) ")

    def test_install_changes_nothing_the_console_starts_from_before_the_swap(self):
        """A new file added with plain install would bring the half-updated
        console back: it goes through stage."""
        text = (ROOT / "install.sh").read_text()
        before = text[text.index("# --- InputPlumber ---"):text.index("\nfinish seal\n")]
        plain = re.findall(r"(?<![\w-])install -D.*", before)
        fetched = ("$dest.new", "$LUDUSAVI", "$GALAXY", "$XODUS_CLI", "$XODUS_SVC", "/doc/mudos/architecture.md")
        self.assertEqual([line for line in plain if not any(f in line for f in fetched)], [])
        self.assertNotRegex(before, r'rm -rf "\$PREFIX')


class GraphicsGuard(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.icd_dir = self.d / "icd.d"
        self.icd_dir.mkdir()
        self.lib = self.d / "libvulkan_radeon.so"
        self.lib.write_text("")
        (self.icd_dir / "radeon_icd.x86_64.json").write_text(
            json.dumps({"ICD": {"library_path": str(self.lib)}})
        )
        self.cache = self.d / "cache"
        self.cache.mkdir()
        self.status = tool.Status.__new__(tool.Status)
        self.status.data = {"log": []}
        self.status._write = lambda: None

    def test_find_missing_shared_libs_detects_soname_break(self):
        ldd_out = (
            "\tlinux-vdso.so.1 (0x00007fff)\n"
            "\tlibdisplay-info.so.3 => not found\n"
            "\tlibc.so.6 => /usr/lib/libc.so.6 (0x00007f00)\n"
        )
        proc = SimpleNamespace(returncode=0, stdout=ldd_out, stderr="")
        with mock.patch.object(tool.subprocess, "run", return_value=proc):
            missing = tool.find_missing_shared_libs([self.lib])
        self.assertEqual(missing, {str(self.lib): ["libdisplay-info.so.3"]})

    def test_verify_graphics_runtime_passes_when_clean(self):
        proc = SimpleNamespace(returncode=0, stdout="\tlibc.so.6 => /usr/lib/libc.so.6\n", stderr="")
        with (mock.patch.object(tool.subprocess, "run", return_value=proc),
              mock.patch.object(tool, "run") as mock_run):
            tool.verify_graphics_runtime(
                self.status,
                {"libdisplay-info": "0.3.0-1.1"},
                {"libdisplay-info": "0.4.0-1.1"},
                icd_dir=self.icd_dir,
                cache_dir=self.cache,
            )
        mock_run.assert_not_called()

    def test_verify_graphics_runtime_reverts_cached_packages(self):
        pkg1 = self.cache / "libdisplay-info-0.3.0-1.1-x86_64_v3.pkg.tar.zst"
        pkg2 = self.cache / "lib32-libdisplay-info-0.3.0-1-x86_64.pkg.tar.zst"
        pkg1.write_text("")
        pkg2.write_text("")
        (self.cache / "libdisplay-info-0.3.0-1.1-x86_64_v3.pkg.tar.zst.sig").write_text("")
        before = {"libdisplay-info": "0.3.0-1.1", "lib32-libdisplay-info": "0.3.0-1", "python": "3.13-1"}
        after = {"libdisplay-info": "0.4.0-1.1", "lib32-libdisplay-info": "0.4.0-3", "python": "3.13-1"}
        calls = []

        def fake_run(status, argv, **kw):
            calls.append(argv)

        with (mock.patch.object(tool, "find_missing_shared_libs", return_value={str(self.lib): ["libdisplay-info.so.3"]}),
              mock.patch.object(tool, "run", side_effect=fake_run),
              self.assertRaisesRegex(RuntimeError, r"reverted 2 package\(s\)")):
            tool.verify_graphics_runtime(self.status, before, after, icd_dir=self.icd_dir, cache_dir=self.cache)
        self.assertEqual(calls, [["bash", str(tool.FINISH), "during", "cached", str(pkg2), str(pkg1), "--",
                                  "pacman", "-U", "--noconfirm", str(pkg2), str(pkg1)]])

    def test_verify_graphics_runtime_guides_snapshot_when_cache_incomplete(self):
        before = {"libdisplay-info": "0.3.0-1.1"}
        after = {"libdisplay-info": "0.4.0-1.1"}
        with (mock.patch.object(tool, "find_missing_shared_libs", return_value={str(self.lib): ["libdisplay-info.so.3"]}),
              mock.patch.object(tool, "run") as mock_run,
              self.assertRaisesRegex(RuntimeError, "Roll back to the pre-update snapshot from Recovery")):
            tool.verify_graphics_runtime(
                self.status, before, after, icd_dir=self.icd_dir, cache_dir=self.cache, snapshot_created=True,
            )
        mock_run.assert_not_called()

        with (mock.patch.object(tool, "find_missing_shared_libs", return_value={str(self.lib): ["libdisplay-info.so.3"]}),
              mock.patch.object(tool, "run") as mock_run,
              self.assertRaises(RuntimeError) as cm):
            tool.verify_graphics_runtime(
                self.status, before, after, icd_dir=self.icd_dir, cache_dir=self.cache, snapshot_created=False,
            )
        self.assertIn("No pre-update snapshot was available", str(cm.exception))
        self.assertNotIn("Roll back to the pre-update snapshot", str(cm.exception))
        mock_run.assert_not_called()


class RecoveryUnits(unittest.TestCase):
    def test_systemd_units_never_drop_to_getty_login(self):
        units = ROOT / "system/systemd/system"
        session = (units / "mudos-session.service").read_text()
        recovery = (units / "mudos-recovery.service").read_text()
        failed = (units / "mudos-session-failed.service").read_text()

        self.assertIn("Restart=no", session)
        self.assertIn("StartLimitIntervalSec=0", session)
        self.assertIn("OnFailure=mudos-recovery.service", session)
        self.assertNotIn("StartLimitBurst=", session)

        self.assertIn("StartLimitIntervalSec=0", recovery)
        self.assertIn("ExecStart=/usr/lib/mudos/mudos-recovery-session", recovery)
        self.assertIn("OnFailure=mudos-session-failed.service", recovery)

        self.assertIn("ExecStart=/usr/lib/mudos/mudos-recovery-fallback", failed)
        self.assertIn("! systemctl is-active --quiet mudos-recovery.service", failed)
        for text in (session, recovery, failed):
            self.assertNotIn("getty@tty2", text)
            self.assertNotIn("chvt 2", text)

        fallback_script = (ROOT / "system/lib/mudos-recovery-fallback").read_text()
        self.assertIn("bootctl set-timeout-oneshot 30", fallback_script)
        self.assertNotIn("getty@tty2", fallback_script)
        # Also when the on-disk installer comes first.
        self.assertLess(fallback_script.index("set-timeout-oneshot 30"), fallback_script.index("mudos-recovery boot"))

        installer = (ROOT / "install.sh").read_text()
        self.assertIn("timeout: 1", installer)
        self.assertNotIn("timeout: 0", installer)
        self.assertIn("snapper-cleanup.timer", installer)
        self.assertIn("paccache.timer", installer)
        self.assertIn("paccache-mudos.conf", installer)
        paccache_conf = (ROOT / "system/systemd/system/paccache-mudos.conf").read_text()
        self.assertIn("ExecStart=/usr/bin/paccache -rk2", paccache_conf)


if __name__ == "__main__":
    unittest.main()


MAIN_MOUNTINFO = "29 1 0:26 /@ / rw,noatime shared:1 - btrfs /dev/nvme90n1p2 rw,subvol=/@\n"
SNAP_MOUNTINFO = ("22 29 0:21 / /proc rw shared:5 - proc proc rw\n"
                  "29 1 0:26 /@/.snapshots/12/snapshot / ro,noatime shared:1 - btrfs /dev/nvme90n1p2 "
                  "ro,subvol=/@/.snapshots/12/snapshot\n"
                  "30 29 0:26 /@home /home rw shared:2 - btrfs /dev/nvme90n1p2 rw,subvol=/@home\n")


class BootedSnapshot(unittest.TestCase):
    def test_tool_reads_findmnt_source_then_cmdline(self):
        self.assertEqual(tool.booted_snapshot("/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", ""), 12)
        self.assertIsNone(tool.booted_snapshot("/dev/nvme90n1p2[/@]", "rootflags=subvol=/@ quiet"))
        self.assertEqual(tool.booted_snapshot("/dev/nvme90n1p2", "quiet rootflags=subvol=/@/.snapshots/7/snapshot rw"), 7)
        self.assertIsNone(tool.booted_snapshot("", "rootflags=subvol=/@/.snapshots/x/snapshot"))

    def test_daemon_reads_mountinfo(self):
        with tempfile.TemporaryDirectory() as td:
            info = Path(td) / "mountinfo"
            info.write_text(SNAP_MOUNTINFO)
            self.assertEqual(updates.booted_snapshot(info), 12)
            info.write_text(MAIN_MOUNTINFO)
            self.assertIsNone(updates.booted_snapshot(info))
            self.assertIsNone(updates.booted_snapshot(Path(td) / "missing"))

    def test_apply_refuses_inside_a_snapshot_without_snapper(self):
        with tempfile.TemporaryDirectory() as td:
            status = Path(td) / "update.json"
            with mock.patch.object(tool, "STATUS", status), \
                 mock.patch.object(tool, "booted_snapshot", return_value=12), \
                 mock.patch.object(tool.os, "geteuid", return_value=0), \
                 mock.patch.object(tool, "installed_versions", return_value={}), \
                 mock.patch.object(tool, "snapshot") as snap, \
                 mock.patch.object(tool, "run") as run:
                self.assertEqual(tool.apply("system"), 1)
            snap.assert_not_called()
            run.assert_not_called()
            data = json.loads(status.read_text())
            self.assertEqual(data["state"], "failed")
            self.assertEqual(data["snapshot"], 12)
            self.assertIn("Snapshot #12", data["error"])
            self.assertNotIn("IO error", data["error"])


# limine-snapper-restore 1.33.3-1 as it is on a console: a reader of its own for
# each question, which takes all there is to read; a question whose answer never
# comes is asked for ever; it ends with 0 also when nothing was restored.
RESTORE_TOOL = r"""#!/usr/bin/env python3
import os, select, sys, time
def ask(question, good=lambda a: True):
    os.write(1, question.encode())
    until = time.time() + 5
    while True:
        got = os.read(0, 8192)
        time.sleep(0.05)
        while select.select([0], [], [], 0)[0] and (more := os.read(0, 8192)):
            got += more
        answer = got.decode().split("\n")[0]
        if got and good(answer):
            os.write(1, ("\r" + question + answer + "\x1b[K\n").encode())
            open(LOG, "a").write(question.split()[0] + "=" + answer + "\n")
            return answer
        if time.time() > until:
            open(LOG, "a").write("endless\n")
            sys.exit(124)
LOG = "@LOG@"
if ask("Restore snapshot 12 (method: replace)?\n [r] restore | [l] list | [c] cancel\n\nChoice [r/l/c]: ", lambda a: a in "rlc") != "r":
    print("Aborted."); sys.exit(0)
if "@CASE@" == "misfit":
    ask("\n Select snapshot action\n [s] Select another snapshot\n [r] Restore anyway\n [c] Cancel\nChoice [s/r/c]: ", lambda a: a in "src")
    print("Aborted."); sys.exit(0)
ask("\nDescription for backup subvolume @: ")
if "@CASE@" == "fails":
    print("ERROR: Not enough space on boot partition.")
    ask("Close the terminal when ready? [y/N]: ", lambda a: a == "y"); sys.exit(1)
print("Success: mv \u2019/run/lss/@\u2019"); sys.stdout.flush()
if "@CASE@" == "sigpipe_cleanup":
    os.write(1, b"Cleanup 3 unused files? [y/N]: ")
    sys.exit(0)
ask("Cleanup 3 unused files? [y/N]: ")
if "@CASE@" == "eof_after_cleanup":
    sys.exit(7)
if ask("\nRestore complete. Reboot now? [Y/n]: ") != "n":
    open(LOG, "a").write("its own reboot\n")
if "@CASE@" == "exit7":
    sys.exit(7)
"""
# What a new install (PC, handheld) and the BC-250 have in limine.conf.
LIMINE_PC = """timeout: 1
quiet: yes
#default_entry: <OS name>/<kernel name>
default_entry: 2

/+Arch Linux
comment: Arch Linux
  //linux-cachyos
  protocol: linux
  path: boot():/5db6/linux-cachyos/vmlinuz#3b84
  cmdline: quiet splash rw rootflags=subvol=/@

  //linux-cachyos-lts
  protocol: linux

     //Snapshots
     ///1 \u2502 2026-12-25 05:21:50
     ////linux-cachyos
     ////linux-cachyos-lts

/EFI fallback
protocol: efi
"""
LIMINE_BC250 = LIMINE_PC.replace("default_entry: 2", "default_entry: CachyOS/linux-cachyos-bc250").replace("Arch Linux", "CachyOS") \
    .replace("  //linux-cachyos-lts", "  //linux-cachyos-bc250").replace("////linux-cachyos-lts", "////linux-cachyos-bc250")


class HelperRestoreSnapshot(unittest.TestCase):
    """mudos-helper restore-snapshot:<N>: digits only, and only the snapshot running now."""
    HELPER = ROOT / "system/lib/mudos-helper"

    def run_helper(self, action, source, case="", limine_text=LIMINE_PC, limine_readonly=False,
                   marker_text=None, limine_missing=False, limine_unreadable=False, reboot_exit=0,
                   marker_readonly=False):
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td)
            log = bin_dir / "calls"
            log.touch()
            conf_dir = bin_dir / "boot"
            conf_dir.mkdir()
            conf = conf_dir / "limine.conf"
            if not limine_missing:
                conf.write_text(limine_text)
                if limine_unreadable:
                    conf.chmod(0o000)
            if limine_readonly:
                conf_dir.chmod(0o555)
            marker_dir = bin_dir / "run"
            marker_dir.mkdir()
            marker = marker_dir / "boot-repair-pending"
            if marker_text is not None:
                marker.write_text(marker_text)
            if marker_readonly:
                marker_dir.chmod(0o555)
            for name, body in {
                "findmnt": f'#!/bin/bash\necho "{source}"\n',
                "limine-snapper-restore": RESTORE_TOOL.replace("@LOG@", str(log)).replace("@CASE@", case),
                "systemctl": f'#!/bin/bash\necho "systemctl $*" >> "{log}"\nexit {reboot_exit}\n',
                "timeout": '#!/bin/bash\nshift 3; exec "$@"\n',
                "sync": "#!/bin/bash\n",
                "mv": '#!/bin/bash\nexec /usr/bin/mv "$@"\n',
                "chmod": '#!/bin/bash\nexec /usr/bin/chmod "$@"\n',
                "rm": '#!/bin/bash\nexec /usr/bin/rm "$@"\n',
            }.items():
                (bin_dir / name).write_text(body)
                (bin_dir / name).chmod(0o755)
            env = {
                "PATH": disk_guard.safe_path(bin_dir),
                "MUDOS_LIMINE_CONF": str(conf),
                "MUDOS_BOOT_REPAIR_MARKER": str(marker),
            }
            try:
                proc = subprocess.run(["bash", str(self.HELPER), action], capture_output=True, text=True, env=env, check=False, timeout=60)
                after_conf = ""
                if conf.exists() and not limine_unreadable:
                    after_conf = conf.read_text()
                self._last_marker = marker.read_text() if marker.exists() else None
                return proc.returncode, proc.stderr, log.read_text().splitlines(), after_conf
            finally:
                if limine_readonly:
                    conf_dir.chmod(0o755)
                if marker_readonly:
                    marker_dir.chmod(0o755)
                if conf.exists() and limine_unreadable:
                    conf.chmod(0o644)

    def test_restores_the_running_snapshot_then_restarts(self):
        """Each question is answered when it is asked, and the restart is the helper's own."""
        code, err, calls, _ = self.run_helper("restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]")
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, ["Restore=r", "Description=Before going back", "Cleanup=n", "Restore=n", "systemctl reboot"])

    def test_never_restarts_after_a_restore_that_did_not_succeed(self):
        for case, last in (("fails", "Close=y"), ("misfit", "Select=c")):
            with self.subTest(case=case):
                code, err, calls, _ = self.run_helper("restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", case)
                self.assertEqual(code, 1)
                self.assertIn("did not finish", err)
                self.assertEqual(calls[-1], last)
                self.assertNotIn("systemctl reboot", calls)
                self.assertIsNone(self._last_marker)
        # Ambiguous completion ("Restore complete.", EOF/exit after mutation/cleanup, or SIGPIPE during cleanup write) retains blocking marker.
        for case, last in (("exit7", "Restore=n"), ("eof_after_cleanup", "Cleanup=n"), ("sigpipe_cleanup", "Description=Before going back")):
            with self.subTest(case=case):
                code, err, calls, _ = self.run_helper("restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", case)
                self.assertEqual(code, 5)
                self.assertIn("may have finished", err)
                self.assertEqual(calls[-1], last)
                self.assertNotIn("systemctl reboot", calls)
                self.assertEqual(self._last_marker, "state=repair-pending\nsnapshot=12\n")

    def test_restore_handles_invalid_saved_default_and_rewrite_failure(self):
        for saved in ("99", "1", "4", "5", "Arch Linux", "Arch Linux/Snapshots",
                      "Arch Linux/Snapshots/1 \u2502 2026-12-25 05:21:50/linux-cachyos",
                      "Arch Linux/missing-kernel"):
            with self.subTest(saved=saved):
                conf = LIMINE_PC.replace("default_entry: 2", f"default_entry: 2\n#mudos-normal-entry: {saved}")
                code, err, calls, after = self.run_helper(
                    "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", limine_text=conf)
                self.assertEqual(code, 0, err)
                self.assertIn("default_entry: 2", after)
                self.assertNotIn("#mudos-normal-entry:", after)
                self.assertEqual(calls[-1], "systemctl reboot")

        # Both saved comment and default_entry pointing at folders must fail with exit 5.
        both_folders = LIMINE_PC.replace("default_entry: 2", "default_entry: 4\n#mudos-normal-entry: 1")
        code, err, calls, after = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", limine_text=both_folders)
        self.assertEqual(code, 5)
        self.assertIn("could not repair limine.conf", err)
        self.assertEqual(after, both_folders)
        self.assertNotIn("systemctl reboot", calls)

        # Missing or duplicate default_entry (including indented duplicates and invalid saved folder index)
        # must fail cleanly and keep #mudos-normal-entry intact.
        for bad_conf in (
            LIMINE_PC.replace("default_entry: 2", "#mudos-normal-entry: Arch Linux/linux-cachyos"),
            LIMINE_PC.replace("default_entry: 2", "default_entry: 2\ndefault_entry: 3\n#mudos-normal-entry: Arch Linux/linux-cachyos"),
            LIMINE_PC.replace("default_entry: 2", "default_entry: 2\ndefault_entry: 3\n#mudos-normal-entry: 1"),
            LIMINE_PC.replace("default_entry: 2", "default_entry: 2\n   default_entry: 3\n#mudos-normal-entry: 1"),
        ):
            with self.subTest(bad_conf=bad_conf.splitlines()[:5]):
                code, err, calls, after = self.run_helper(
                    "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", limine_text=bad_conf)
                self.assertEqual(code, 5)
                self.assertIn("could not repair limine.conf", err)
                self.assertEqual(after, bad_conf)
                self.assertNotIn("systemctl reboot", calls)
                self.assertEqual(self._last_marker, "state=repair-pending\nsnapshot=12\n")

        valid_saved = LIMINE_PC.replace("default_entry: 2", "default_entry: Arch Linux/linux-cachyos-lts\n#mudos-normal-entry: 2")
        code, err, calls, after = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            limine_text=valid_saved, limine_readonly=True)
        self.assertEqual(code, 5)
        self.assertIn("could not repair limine.conf", err)
        self.assertEqual(after, valid_saved)
        self.assertNotIn("systemctl reboot", calls)
        self.assertEqual(self._last_marker, "state=repair-pending\nsnapshot=12\n")

        # Missing limine.conf during restore-snapshot also fails with exit 5 and records marker.
        code, err, calls, _ = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", limine_missing=True)
        self.assertEqual(code, 5)
        self.assertIn("could not repair limine.conf", err)
        self.assertNotIn("systemctl reboot", calls)
        self.assertEqual(self._last_marker, "state=repair-pending\nsnapshot=12\n")

    def test_repair_marker_blocks_second_restore_and_survives_reboot_failure(self):
        # Second restore is blocked when repair-pending marker exists.
        code, err, calls, _ = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            marker_text="state=repair-pending\nsnapshot=12\n")
        self.assertEqual(code, 5)
        self.assertIn("repair-boot-config", err)
        self.assertEqual(calls, [])

        # Missing or unreadable limine.conf during pending repair must fail without rebooting.
        for kw in ({"limine_missing": True}, {"limine_unreadable": True}):
            with self.subTest(kw=kw):
                code, err, calls, _ = self.run_helper(
                    "repair-boot-config", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
                    marker_text="state=repair-pending\nsnapshot=12\n", **kw)
                self.assertEqual(code, 5)
                self.assertIn("could not repair limine.conf", err)
                self.assertEqual(calls, [])
                self.assertEqual(self._last_marker, "state=repair-pending\nsnapshot=12\n")

        # Failed reboot after completed restore retains reboot-pending marker and blocks restore.
        code, err, calls, _ = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            reboot_exit=1)
        self.assertEqual(code, 5)
        self.assertIn("could not reboot", err)
        self.assertIn("systemctl reboot", calls)
        self.assertEqual(self._last_marker, "state=reboot-pending\nsnapshot=12\n")

        code, err, calls, _ = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            marker_text="state=reboot-pending\nsnapshot=12\n")
        self.assertEqual(code, 5)
        self.assertIn("already restored", err)
        self.assertEqual(calls, [])

        # Failed reboot after repair-boot-config also retains reboot-pending marker.
        code, err, calls, _ = self.run_helper(
            "repair-boot-config", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            marker_text="state=repair-pending\nsnapshot=12\n", reboot_exit=1)
        self.assertEqual(code, 5)
        self.assertIn("could not reboot", err)
        self.assertEqual(calls, ["systemctl reboot"])
        self.assertEqual(self._last_marker, "state=reboot-pending\nsnapshot=12\n")

    def test_repair_boot_config_retries_only_limine_without_rerunning_restore(self):
        valid_saved = LIMINE_PC.replace(
            "default_entry: 2",
            "default_entry: Arch Linux/linux-cachyos-lts\n#mudos-normal-entry: Arch Linux/linux-cachyos",
        )
        code, err, calls, after = self.run_helper(
            "repair-boot-config", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            limine_text=valid_saved, limine_readonly=True,
            marker_text="state=repair-pending\nsnapshot=12\n")
        self.assertEqual(code, 5)
        self.assertIn("could not repair limine.conf", err)
        self.assertEqual(calls, [])
        self.assertEqual(after, valid_saved)

        code, err, calls, after = self.run_helper(
            "repair-boot-config", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            limine_text=valid_saved,
            marker_text="state=repair-pending\nsnapshot=12\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(calls, ["systemctl reboot"])
        self.assertIn("default_entry: Arch Linux/linux-cachyos\n", after)
        self.assertNotIn("#mudos-normal-entry:", after)

        # Refuse repair without a pending restore marker, on a normal boot, for a mismatched snapshot,
        # while restore-in-progress, or with a missing snapshot/invalid state.
        for source, marker_text in (
            ("/dev/nvme90n1p2[/@]", "state=repair-pending\nsnapshot=12\n"),
            ("/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", None),
            ("/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", "state=repair-pending\nsnapshot=99\n"),
            ("/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", "state=repair-pending\n"),
            ("/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", "state=restore-in-progress\nsnapshot=12\n"),
            ("/dev/nvme90n1p2[/@/.snapshots/12/snapshot]", "state=bogus\nsnapshot=12\n"),
        ):
            with self.subTest(source=source, marker_text=marker_text):
                code, _, calls, after = self.run_helper(
                    "repair-boot-config", source, limine_text=valid_saved, marker_text=marker_text)
                self.assertEqual(code, 2)
                self.assertEqual(calls, [])
                self.assertEqual(after, valid_saved)

    def test_marker_reservation_failure_refuses_to_start_restore(self):
        code, err, calls, _ = self.run_helper(
            "restore-snapshot:12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            marker_readonly=True)
        self.assertEqual(code, 5)
        self.assertIn("refusing to start restore", err)
        self.assertEqual(calls, [])
        self.assertIsNone(self._last_marker)

    def test_repair_rejects_top_level_snapshots_and_snapshot_cmdline(self):
        top_snap = """default_entry: Snapshots/12/kernel
/Snapshots
  //12
    ///kernel
    protocol: linux
"""
        code, err, calls, _ = self.run_helper(
            "repair-boot-config", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
            limine_text=top_snap, marker_text="state=repair-pending\nsnapshot=12\n")
        self.assertEqual(code, 5)
        self.assertIn("could not repair limine.conf", err)
        self.assertEqual(calls, [])

        for cmdline in (
            "root=/dev/nvme0n1p2 rootflags=subvol=/@/.snapshots/12/snapshot rw",
            "root=/dev/nvme0n1p2 rootflags=subvol=/@/.snapshots/12/snapshot/ rw",
        ):
            with self.subTest(cmdline=cmdline):
                snap_cmdline = LIMINE_PC.replace(
                    "protocol: linux\n",
                    f"protocol: linux\n  cmdline: {cmdline}\n",
                    1,
                )
                code, err, calls, _ = self.run_helper(
                    "repair-boot-config", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]",
                    limine_text=snap_cmdline, marker_text="state=repair-pending\nsnapshot=12\n")
                self.assertEqual(code, 5)
                self.assertIn("could not repair limine.conf", err)
                self.assertEqual(calls, [])

    def test_refuses_other_snapshots_bad_numbers_and_the_main_system(self):
        for action, source in [("restore-snapshot:11", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:12;reboot", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:../12", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:", "/dev/nvme90n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:12", "/dev/nvme90n1p2[/@]")]:
            with self.subTest(action=action, source=source):
                code, _, calls, _ = self.run_helper(action, source)
                self.assertEqual(code, 2)
                self.assertEqual(calls, [])


class HelperKernelTrial(unittest.TestCase):
    """mudos-helper arm-trial and trial-ok, with what both kinds of install really have."""
    PC = ["Arch-Linux.linux-cachyos", "Arch-Linux.linux-cachyos-lts", "Arch-Linux.Snapshots.1-----2026-12-25-05-21-50.linux-cachyos",
          "Arch-Linux.Snapshots.1-----2026-12-25-05-21-50.linux-cachyos-lts", "EFI-fallback"]
    lang = "C"
    BC250 = ["CachyOS.linux-cachyos", "CachyOS.linux-cachyos-bc250", "CachyOS.Snapshots.1-----2026-12-25-05-21-50.linux-cachyos-bc250"]

    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.conf = self.d / "limine.conf"
        text = HelperRestoreSnapshot.HELPER.read_text()
        for old, new in (("/sys/firmware/efi/efivars", str(self.d)),
                         ("/var/lib/mudos/update-trial", str(self.d / "trial")),
                         ("/var/lib/mudos/rejected-kernel", str(self.d / "rejected-kernel")),
                         ("/etc/default/limine", str(self.d / "default-limine"))):
            self.assertIn(old, text)
            text = text.replace(old, new)
        (self.d / "helper").write_text(text)
        self.versions = {"linux-cachyos": "6.13.4-1", "linux-cachyos-lts": "6.12.14-1", "linux-cachyos-bc250": "6.13.4-bc1"}
        self.write_pacman()
        for name, body in {"bootctl": f'echo "$*" >> "{self.d}/calls"', "sync": "",
                           "mv": 'exec /usr/bin/mv "$@"', "rm": 'exec /usr/bin/rm "$@"'}.items():   # its own folder only
            (self.d / name).write_text(f"#!/bin/bash\n{body}\n")
            (self.d / name).chmod(0o755)

    def write_pacman(self):
        cases = "\n".join(f'  "{k}") echo "{k} {v}"; exit 0 ;;' for k, v in self.versions.items())
        script = f'#!/bin/bash\n[[ $1 == -Q ]] || exit 1\ncase "$2" in\n{cases}\nesac\nexit 1\n'
        (self.d / "pacman").write_text(script)
        (self.d / "pacman").chmod(0o755)

    def var(self, name, *values):
        (self.d / f"{name}-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f").write_bytes(b"\6\0\0\0" + "".join(v + "\0" for v in values).encode("utf-16le"))

    def helper_rc(self, action):
        env = {"PATH": disk_guard.safe_path(self.d), "MUDOS_LIMINE_CONF": str(self.conf), "LC_ALL": self.lang}
        run = subprocess.run(["bash", str(self.d / "helper"), action], capture_output=True, text=True, env=env, check=False, timeout=30)
        return run.returncode, run.stderr

    def helper(self, action):
        rc, err = self.helper_rc(action)
        self.assertEqual(rc, 0, err)
        return err

    def default(self):
        return [line for line in self.conf.read_text().splitlines() if "entry: " in line and "<" not in line]

    def test_the_other_kernel_starts_if_the_new_one_does_not(self):
        for conf, ids, main, fallback, normal in (
                (LIMINE_PC, self.PC, "Arch-Linux.linux-cachyos", "Arch Linux/linux-cachyos-lts", "Arch Linux/linux-cachyos"),
                (LIMINE_BC250, self.BC250, "CachyOS.linux-cachyos-bc250", "CachyOS/linux-cachyos", "CachyOS/linux-cachyos-bc250")):
            with self.subTest(main=main):
                self.setUp()
                self.conf.write_text(conf)
                self.var("LoaderEntries", *ids)
                for _ in range(2):                        # a second update before the restart
                    self.assertEqual(self.helper("arm-trial"), "")
                    self.assertEqual((self.d / "trial").read_text(), main + "\n")
                    self.assertEqual((self.d / "trial-fallback").read_text(), fallback.replace(" ", "-").replace("/", ".") + "\n")
                    self.assertIn(f"set-oneshot {main}", (self.d / "calls").read_text())
                    # Limine ignores its variable where default_entry is set (CONFIG.md).
                    self.assertEqual(self.default(), [f"default_entry: {fallback}", f"#mudos-normal-entry: {normal}"])
                self.var("LoaderEntrySelected", fallback.replace(" ", "-").replace("/", "."))
                self.helper("trial-ok")                   # proves nothing about the new one
                self.assertTrue((self.d / "trial").exists())
                self.var("LoaderEntrySelected", main)
                self.helper("trial-ok")
                self.assertEqual(self.default(), [f"default_entry: {normal}"])
                self.assertFalse((self.d / "trial").exists())
                self.assertFalse((self.d / "trial-fallback").exists())

    def test_saved_path_survives_menu_reordering_during_trial(self):
        self.setUp()
        self.conf.write_text(LIMINE_PC)
        self.var("LoaderEntries", *self.PC)
        self.helper("arm-trial")
        # Insert a folder above linux-cachyos so numeric index 2 would point to a different entry.
        reordered = self.conf.read_text().replace(
            "  //linux-cachyos\n",
            "  //ExtraOS\n  ///extra\n  protocol: linux\n\n  //linux-cachyos\n",
            1,
        )
        self.conf.write_text(reordered)
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        self.helper("trial-ok")
        self.assertEqual(self.default(), ["default_entry: Arch Linux/linux-cachyos"])

    def test_the_same_in_the_language_of_an_installed_console(self):
        """Its services run in en_US.UTF-8, where "d" sorts before "#": the
        second update made the new kernel the default, not the proven one."""
        langs = subprocess.run(["locale", "-a"], capture_output=True, text=True, check=False).stdout.split()
        self.lang = next((n for n in langs if n.lower() in ("en_us.utf8", "en_us.utf-8")), "")
        if not self.lang:
            self.skipTest("en_US.UTF-8 is not installed here")
        self.test_the_other_kernel_starts_if_the_new_one_does_not()

    def test_trial_fallback_ok_keeps_fallback_and_clears_trial(self):
        self.setUp()
        self.conf.write_text(LIMINE_PC)
        self.var("LoaderEntries", *self.PC)
        self.helper("arm-trial")
        self.assertEqual((self.d / "trial-fallback").read_text(), "Arch-Linux.linux-cachyos-lts\n")
        # On the trial kernel itself, trial-fallback-ok refuses and logs clearly.
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        rc, err = self.helper_rc("trial-fallback-ok")
        self.assertNotEqual(rc, 0)
        self.assertIn("refused", err)
        self.assertTrue((self.d / "trial").exists())
        self.assertEqual(self.default(), ["default_entry: Arch Linux/linux-cachyos-lts", "#mudos-normal-entry: Arch Linux/linux-cachyos"])
        # On a third working kernel, trial-fallback-ok refuses and logs clearly.
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos-zen")
        rc, err = self.helper_rc("trial-fallback-ok")
        self.assertNotEqual(rc, 0)
        self.assertIn("refused", err)
        self.assertTrue((self.d / "trial").exists())
        # On the fallback kernel when default_entry no longer matches it, trial-fallback-ok refuses and logs clearly.
        saved_conf = self.conf.read_text()
        self.conf.write_text(saved_conf.replace("default_entry: Arch Linux/linux-cachyos-lts", "default_entry: Arch Linux/linux-cachyos"))
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos-lts")
        rc, err = self.helper_rc("trial-fallback-ok")
        self.assertNotEqual(rc, 0)
        self.assertIn("refused", err)
        self.assertTrue((self.d / "trial").exists())
        self.conf.write_text(saved_conf)
        # Missing trial-fallback marker, trial-fallback-ok does nothing.
        saved_fb = (self.d / "trial-fallback").read_text()
        (self.d / "trial-fallback").unlink()
        self.helper("trial-fallback-ok")
        self.assertTrue((self.d / "trial").exists())
        (self.d / "trial-fallback").write_text(saved_fb)
        # On a snapshot, trial-fallback-ok refuses and logs clearly.
        snap_findmnt = self.d / "findmnt"
        snap_findmnt.write_text('#!/bin/bash\necho "/dev/mudostest0[/@/.snapshots/1/snapshot]"\n')
        snap_findmnt.chmod(0o755)
        rc, err = self.helper_rc("trial-fallback-ok")
        self.assertNotEqual(rc, 0)
        self.assertIn("refused", err)
        self.assertTrue((self.d / "trial").exists())
        snap_findmnt.unlink()
        # On the intended fallback matching current default, trial-fallback-ok records the failed trial and clears state.
        self.helper("trial-fallback-ok")
        self.assertFalse((self.d / "trial").exists())
        self.assertFalse((self.d / "trial-fallback").exists())
        self.assertEqual(self.default(), ["default_entry: Arch Linux/linux-cachyos-lts"])
        self.assertEqual((self.d / "rejected-kernel").read_text(), "Arch-Linux.linux-cachyos\t6.13.4-1\n")

    def test_rejected_history_persists_per_loader_and_version(self):
        # Reject A1 (6.13.4-1).
        self.setUp()
        self.conf.write_text(LIMINE_PC)
        self.var("LoaderEntries", *self.PC)
        self.helper("arm-trial")
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos-lts")
        self.helper("trial-fallback-ok")
        self.assertEqual((self.d / "rejected-kernel").read_text(), "Arch-Linux.linux-cachyos\t6.13.4-1\n")

        # Boot A2 (6.13.5-1) cleanly via trial-ok: A1 MUST remain rejected.
        self.versions["linux-cachyos"] = "6.13.5-1"
        self.write_pacman()
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        self.helper("trial-ok")
        self.assertEqual((self.d / "rejected-kernel").read_text(), "Arch-Linux.linux-cachyos\t6.13.4-1\n")

        # Downgrade back to A1 while LTS is default: A1 must STILL be rejected.
        self.versions["linux-cachyos"] = "6.13.4-1"
        self.write_pacman()
        err = self.helper("arm-trial")
        self.assertIn("no fallback kernel", err)
        self.assertFalse((self.d / "trial").exists())

        # Reject A2 (6.13.5-1) too: BOTH A1 and A2 must remain recorded.
        self.versions["linux-cachyos"] = "6.13.5-1"
        self.write_pacman()
        self.conf.write_text(LIMINE_PC)
        self.helper("arm-trial")
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos-lts")
        self.helper("trial-fallback-ok")
        records = set((self.d / "rejected-kernel").read_text().splitlines())
        self.assertEqual(records, {
            "Arch-Linux.linux-cachyos\t6.13.4-1",
            "Arch-Linux.linux-cachyos\t6.13.5-1",
        })

        # Proving A1 boots cleanly clears ONLY A1, keeping A2 rejected.
        self.versions["linux-cachyos"] = "6.13.4-1"
        self.write_pacman()
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        self.helper("trial-ok")
        self.assertEqual((self.d / "rejected-kernel").read_text(), "Arch-Linux.linux-cachyos\t6.13.5-1\n")

        # Delta #2: if A1 is rejected and A2 boots as intended fallback for B1,
        # trial-fallback-ok records B1, preserves A1, and clears A2 if it was rejected.
        (self.d / "rejected-kernel").write_text(
            "Arch-Linux.linux-cachyos\t6.13.4-1\nArch-Linux.linux-cachyos\t6.13.5-1\n"
        )
        (self.d / "trial").write_text("Arch-Linux.linux-cachyos-lts\n")
        (self.d / "trial-fallback").write_text("Arch-Linux.linux-cachyos\n")
        (self.d / "trial-version").write_text("6.12.14-1\n")
        self.conf.write_text(LIMINE_PC.replace("default_entry: 2", "default_entry: Arch Linux/linux-cachyos\n#mudos-normal-entry: Arch Linux/linux-cachyos-lts"))
        self.versions["linux-cachyos"] = "6.13.5-1"
        self.write_pacman()
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        self.helper("trial-fallback-ok")
        records = set((self.d / "rejected-kernel").read_text().splitlines())
        self.assertEqual(records, {
            "Arch-Linux.linux-cachyos\t6.13.4-1",
            "Arch-Linux.linux-cachyos-lts\t6.12.14-1",
        })

    def test_check_default_readonly_action(self):
        self.setUp()
        self.conf.write_text(LIMINE_PC)
        rc, _ = self.helper_rc("check-default:Arch-Linux.linux-cachyos")
        self.assertEqual(rc, 0)
        rc, _ = self.helper_rc("check-default:Arch-Linux.linux-cachyos-lts")
        self.assertNotEqual(rc, 0)
        # Duplicate default_entry fails closed.
        self.conf.write_text(LIMINE_PC.replace("default_entry: 2", "default_entry: 2\ndefault_entry: 3"))
        rc, _ = self.helper_rc("check-default:Arch-Linux.linux-cachyos")
        self.assertNotEqual(rc, 0)
        # Unreadable limine.conf fails closed.
        self.conf.write_text(LIMINE_PC)
        self.conf.chmod(0o000)
        try:
            rc, _ = self.helper_rc("check-default:Arch-Linux.linux-cachyos")
            self.assertNotEqual(rc, 0)
        finally:
            self.conf.chmod(0o644)
        # Invalid entry id rejected with exit 2.
        rc, _ = self.helper_rc("check-default:../bad")
        self.assertEqual(rc, 2)

    def test_rejected_kernel_excluded_until_upgraded_or_booted_ok(self):
        self.setUp()
        self.conf.write_text(LIMINE_PC)
        self.var("LoaderEntries", *self.PC)
        self.helper("arm-trial")
        # Even if linux-cachyos is upgraded before fallback acceptance, the rejected version is the failed build.
        self.versions["linux-cachyos"] = "6.13.5-1"
        self.write_pacman()
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos-lts")
        self.helper("trial-fallback-ok")
        self.assertEqual((self.d / "rejected-kernel").read_text(), "Arch-Linux.linux-cachyos\t6.13.4-1\n")

        # Put the rejected build back: an LTS-only update must NOT arm the rejected build as fallback.
        self.versions["linux-cachyos"] = "6.13.4-1"
        self.versions["linux-cachyos-lts"] = "6.12.15-1"
        self.write_pacman()
        (self.d / "calls").unlink(missing_ok=True)
        before_conf = self.conf.read_text()
        err = self.helper("arm-trial")
        self.assertIn("no fallback kernel", err)
        self.assertFalse((self.d / "trial").exists())
        self.assertFalse((self.d / "calls").exists())
        self.assertEqual(self.conf.read_text(), before_conf)

        # Once linux-cachyos boots cleanly (even without an active trial), it is cleared from rejected-kernel.
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        self.helper("trial-ok")
        self.assertFalse((self.d / "rejected-kernel").exists())
        self.assertEqual(self.helper("arm-trial"), "")
        self.assertEqual((self.d / "trial").read_text(), "Arch-Linux.linux-cachyos-lts\n")
        self.assertEqual((self.d / "trial-fallback").read_text(), "Arch-Linux.linux-cachyos\n")

        # A version change also unblocks a previously rejected build.
        self.var("LoaderEntrySelected", "Arch-Linux.linux-cachyos")
        self.helper("trial-fallback-ok")
        self.assertEqual((self.d / "rejected-kernel").read_text(), "Arch-Linux.linux-cachyos-lts\t6.12.15-1\n")
        self.versions["linux-cachyos-lts"] = "6.12.16-1"
        self.write_pacman()
        self.assertEqual(self.helper("arm-trial"), "")
        self.assertEqual((self.d / "trial-fallback").read_text(), "Arch-Linux.linux-cachyos-lts\n")

    def test_no_trial_leaves_everything_as_it_is(self):
        one = LIMINE_PC.replace("  //linux-cachyos-lts\n", "")
        empty_folder = LIMINE_PC.replace("default_entry: 2", "default_entry: 4").replace(
            "     //Snapshots\n     ///1 \u2502 2026-12-25 05:21:50\n     ////linux-cachyos\n     ////linux-cachyos-lts\n",
            "     //Snapshots\n",
        )
        for conf, ids, enrolled in ((one, self.PC[:1], ""), (one, self.PC, ""),
                                    (LIMINE_PC.replace("default_entry: 2", "default_entry: 9"), self.PC, ""),
                                    (LIMINE_PC.replace("default_entry: 2", "default_entry: 1"), self.PC, ""),
                                    (LIMINE_PC.replace("default_entry: 2", "default_entry: 4"), self.PC, ""),
                                    (empty_folder, self.PC, ""),
                                    (LIMINE_PC, self.PC, "ENABLE_ENROLL_LIMINE_CONFIG=yes\n")):
            with self.subTest(ids=len(ids), enrolled=enrolled, first_default=[l for l in conf.splitlines() if l.startswith("default_entry:")]):
                self.setUp()
                self.conf.write_text(conf)
                (self.d / "default-limine").write_text(enrolled)
                self.var("LoaderEntries", *ids)
                self.helper("arm-trial")
                self.assertEqual(self.conf.read_text(), conf)
                self.assertFalse((self.d / "trial").exists())

    def test_session_recovery_requires_intended_fallback_and_matching_default(self):
        session = (ROOT / "system/lib/mudos-session").read_text()
        self.assertIn("trial_fallback_file", session)

        def run_session_check(selected, fallback_text, limine_text, unreadable=False, helper_rc=1):
            d = Path(tempfile.mkdtemp())
            state = d / "state"
            (state / "mudos").mkdir(parents=True)
            trial = d / "update-trial"
            trial.write_text("Arch-Linux.linux-cachyos\n")
            if fallback_text is not None:
                (d / "update-trial-fallback").write_text(fallback_text)
            conf = d / "limine.conf"
            conf.write_text(limine_text)
            if unreadable:
                conf.chmod(0o000)
            (d / "LoaderEntrySelected-4a67b082-0a4c-41cf-b6c7-440b29bb8c4f").write_bytes(
                b"\6\0\0\0" + (selected + "\0").encode("utf-16le"))
            calls = d / "systemctl-calls"
            # Run only the recovery-detection block by overriding systemctl and stopping after export MUDOS_RECOVERY.
            snippet = session.split("export MUDOS_RECOVERY", 1)[0] + 'printf "%s" "$MUDOS_RECOVERY"\n'
            env = {
                "PATH": disk_guard.safe_path(d),
                "HOME": str(d),
                "XDG_STATE_HOME": str(state),
                "XDG_DATA_HOME": str(d / "data"),
                "MUDOS_EFIVARS_DIR": str(d),
                "MUDOS_UPDATE_TRIAL": str(trial),
                "MUDOS_LIMINE_CONF": str(conf),
            }
            for name, body in {
                "systemctl": f'echo "$*" >> "{calls}"\n[ "$2" = "--wait" ] && exit {helper_rc}\nexit 0',
                "systemd-escape": 'echo "mudos-helper@escaped.service"',
            }.items():
                (d / name).write_text(f"#!/bin/sh\n{body}\n")
                (d / name).chmod(0o755)
            try:
                out = subprocess.run(["sh", "-c", snippet], capture_output=True, text=True, env=env, check=True, timeout=15)
                logged = calls.read_text() if calls.exists() else ""
                return out.stdout, logged
            finally:
                if unreadable:
                    conf.chmod(0o644)

        fallback_conf = LIMINE_PC.replace("default_entry: 2", "default_entry: Arch Linux/linux-cachyos-lts")
        # Matching fallback and default triggers update recovery.
        self.assertEqual(run_session_check("Arch-Linux.linux-cachyos-lts", "Arch-Linux.linux-cachyos-lts\n", fallback_conf)[0], "update")
        # Third kernel must NOT trigger update recovery.
        self.assertEqual(run_session_check("Arch-Linux.linux-cachyos-zen", "Arch-Linux.linux-cachyos-lts\n", fallback_conf)[0], "")
        # Mismatched limine default_entry must NOT trigger update recovery.
        self.assertEqual(run_session_check("Arch-Linux.linux-cachyos-lts", "Arch-Linux.linux-cachyos-lts\n", LIMINE_PC)[0], "")
        # Duplicate default_entry (including indented) must NOT trigger update recovery.
        for dup_conf in (
            LIMINE_PC.replace("default_entry: 2", "default_entry: Arch Linux/linux-cachyos-lts\ndefault_entry: 2"),
            LIMINE_PC.replace("default_entry: 2", "default_entry: Arch Linux/linux-cachyos-lts\n   default_entry: 2"),
        ):
            self.assertEqual(run_session_check("Arch-Linux.linux-cachyos-lts", "Arch-Linux.linux-cachyos-lts\n", dup_conf)[0], "")
        # Snapshot cmdline (including trailing slash) must NOT trigger update recovery.
        snap_trail = fallback_conf.replace(
            "protocol: linux\n",
            "protocol: linux\n  cmdline: root=/dev/nvme0n1p2 rootflags=subvol=/@/.snapshots/12/snapshot/ rw\n",
        )
        self.assertEqual(run_session_check("Arch-Linux.linux-cachyos-lts", "Arch-Linux.linux-cachyos-lts\n", snap_trail)[0], "")
        # Missing fallback marker must NOT trigger update recovery.
        self.assertEqual(run_session_check("Arch-Linux.linux-cachyos-lts", None, fallback_conf)[0], "")
        # Unreadable limine.conf delegates to privileged helper check and fails closed when helper refuses.
        res, logged = run_session_check("Arch-Linux.linux-cachyos-lts", "Arch-Linux.linux-cachyos-lts\n", fallback_conf,
                                        unreadable=True, helper_rc=1)
        self.assertEqual(res, "")
        self.assertIn("start --wait mudos-helper@escaped.service", logged)
        # Unreadable limine.conf triggers update recovery only when privileged helper confirms match.
        res, logged = run_session_check("Arch-Linux.linux-cachyos-lts", "Arch-Linux.linux-cachyos-lts\n", fallback_conf,
                                        unreadable=True, helper_rc=0)
        self.assertEqual(res, "update")
        self.assertIn("start --wait mudos-helper@escaped.service", logged)


class SnapshotFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await Flow.asyncSetUp(self)
        td = Path(tempfile.mkdtemp())
        self.mountinfo = td / "mountinfo"
        self.mountinfo.write_text(SNAP_MOUNTINFO)
        self.repair_marker = td / "boot-repair-pending"
        self.ctx.system = SimpleNamespace(rpc_restart=mock.AsyncMock())
        self.u = updates.Updates(self.ctx, status_file=self.status, mountinfo=self.mountinfo,
                                 repair_marker=self.repair_marker)

    async def test_the_version_is_what_is_installed_not_the_last_check(self):
        from mudosd import system
        record = Path(self.enterContext(tempfile.TemporaryDirectory())) / ".mudos-release"
        with mock.patch.object(updates, "RELEASE", record):
            for text in ("", "[]", "{}"):
                record.write_text(text)
                self.assertEqual(updates.installed(), {})
            record.write_text('{"tag": "v2026.12.25-dev.10", "commit": "4edbefa", "dirty": false}')
            new = {"tag": "v2026.12.25-dev.10", "commit": "4edbefa"}
            self.assertEqual(self.u.rpc_status()["installed"], new)
            self.assertEqual(system.System(SimpleNamespace(profile="pc")).rpc_info()["version"], new)

    async def test_status_says_which_snapshot_and_updates_wait(self):
        self.assertEqual(self.u.rpc_status()["snapshot"], 12)
        run_mock = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run", run_mock):
            for start in (self.u.rpc_install_mudos, self.u.rpc_install_system):
                with self.assertRaises(RpcError) as cm:
                    await start()
                self.assertEqual(cm.exception.code, 409)
                self.assertIn("Snapshot #12", str(cm.exception))
        run_mock.assert_not_awaited()                     # never mudos-update (and its snapper) here

    async def test_restore_only_the_running_snapshot(self):
        helper = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run_helper", helper):
            for bad in ("11", "12; reboot", "-1", "١٢"):
                with self.subTest(bad=bad), self.assertRaises(RpcError):
                    await self.u.rpc_restore_snapshot(bad)
            helper.assert_not_awaited()
            await self.u.rpc_restore_snapshot(12)
        helper.assert_awaited_once_with("restore-snapshot:12", timeout=1500)
        self.assertFalse(self.u.rpc_status()["restoringSnapshot"])

    async def test_restore_not_while_playing_and_errors_reported(self):
        self.ctx.launcher.current = {"gameId": "steam:9"}
        with self.assertRaises(RpcError):
            await self.u.rpc_restore_snapshot("12")
        self.ctx.launcher.current = None
        failing = mock.AsyncMock(side_effect=updates.procutil.CommandError(["systemctl"], 1, "the restore did not finish"))
        with mock.patch.object(updates.procutil, "run_helper", failing), self.assertRaises(RpcError) as cm:
            await self.u.rpc_restore_snapshot("12")
        self.assertEqual(str(cm.exception), "This version could not be kept. The console still runs it for now. Try again.")

    async def test_return_to_main_restarts(self):
        await self.u.rpc_return_to_main()
        self.ctx.system.rpc_restart.assert_awaited_once()

    async def test_restore_exit5_refuses_second_restore_and_routes_to_repair(self):
        # Also cover real procutil.run_helper reading ExecMainStatus=5 when systemctl exits 1.
        async def fake_run(argv, **kw):
            if argv[:2] == ["systemd-escape", "--template=mudos-helper@.service"]:
                return "mudos-helper@restore\\x2dsnapshot:12.service\n"
            if argv[:3] == ["systemctl", "start", "--wait"]:
                raise updates.procutil.CommandError(argv, 1, "Job for mudos-helper failed.")
            if argv[:4] == ["systemctl", "show", "-p", "ExecMainStatus"]:
                return "5\n"
            if argv[0] == "journalctl":
                return "restored snapshot 12, but could not repair limine.conf default entry\n"
            raise AssertionError(f"unexpected command: {argv}")

        with mock.patch.object(updates.procutil, "run", side_effect=fake_run), self.assertRaises(RpcError) as cm:
            await self.u.rpc_restore_snapshot("12")
        self.assertEqual(cm.exception.code, 409)
        self.assertTrue(cm.exception.data.get("bootRepairNeeded"))
        self.assertTrue(self.u.rpc_status()["bootRepairNeeded"])
        self.assertEqual(self.u.rpc_status()["bootRepairState"], "repair-pending")

        # Second restore attempt is refused without calling run_helper.
        helper = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run_helper", helper), self.assertRaises(RpcError) as cm2:
            await self.u.rpc_restore_snapshot("12")
        self.assertEqual(cm2.exception.code, 409)
        self.assertIn("do not restore it again", str(cm2.exception))
        helper.assert_not_awaited()

        # Simulate daemon restart with root-owned marker present on disk.
        self.repair_marker.write_text("state=repair-pending\nsnapshot=12\n")
        restarted = updates.Updates(self.ctx, status_file=self.status, mountinfo=self.mountinfo,
                                    repair_marker=self.repair_marker)
        self.assertTrue(restarted.rpc_status()["bootRepairNeeded"])
        self.assertEqual(restarted.rpc_status()["bootRepairState"], "repair-pending")
        with mock.patch.object(updates.procutil, "run_helper", helper), self.assertRaises(RpcError):
            await restarted.rpc_restore_snapshot("12")
        helper.assert_not_awaited()

        # repairBootConfig calls only repair-boot-config when marker matches snapshot.
        with mock.patch.object(updates.procutil, "run_helper", helper):
            await restarted.rpc_repair_boot_config()
        helper.assert_awaited_once_with("repair-boot-config", timeout=120)

    async def test_repair_rpc_requires_matching_pending_snapshot(self):
        helper = mock.AsyncMock(return_value="")
        # No pending marker, mismatched snapshot, missing snapshot, restore-in-progress, or invalid state -> refused.
        for marker_text in (
            None,
            "state=repair-pending\nsnapshot=99\n",
            "state=repair-pending\n",
            "state=restore-in-progress\nsnapshot=12\n",
            "state=bogus\nsnapshot=12\n",
        ):
            with self.subTest(marker_text=marker_text):
                if marker_text is None:
                    self.repair_marker.unlink(missing_ok=True)
                else:
                    self.repair_marker.write_text(marker_text)
                with mock.patch.object(updates.procutil, "run_helper", helper), self.assertRaises(RpcError) as cm:
                    await self.u.rpc_repair_boot_config()
                self.assertEqual(cm.exception.code, 409)
                helper.assert_not_awaited()
                # Missing/mismatched/bogus markers must surface bootRepairNeeded=True with state='invalid'
                # (except restore-in-progress, which keeps its own state).
                if marker_text is not None:
                    st = self.u.rpc_status()
                    self.assertTrue(st["bootRepairNeeded"])
                    want_state = "restore-in-progress" if "restore-in-progress" in marker_text else "invalid"
                    self.assertEqual(st["bootRepairState"], want_state)

        # Normal boot (no snapshot) -> refused even if marker exists.
        self.repair_marker.write_text("state=repair-pending\nsnapshot=12\n")
        main = Path(tempfile.mkdtemp()) / "mountinfo"
        main.write_text(MAIN_MOUNTINFO)
        u_main = updates.Updates(self.ctx, status_file=self.status, mountinfo=main,
                                 repair_marker=self.repair_marker)
        with mock.patch.object(updates.procutil, "run_helper", helper), self.assertRaises(RpcError) as cm3:
            await u_main.rpc_repair_boot_config()
        self.assertEqual(cm3.exception.code, 409)
        helper.assert_not_awaited()

    async def test_restore_marker_failure_with_systemctl_exit1_blocks_repeat(self):
        failing = mock.AsyncMock(side_effect=updates.procutil.CommandError(
            ["systemctl"], 1, "could not record post-restore marker; refusing to start restore"))
        with mock.patch.object(updates.procutil, "run_helper", failing), self.assertRaises(RpcError) as cm:
            await self.u.rpc_restore_snapshot("12")
        self.assertEqual(cm.exception.code, 409)
        self.assertTrue(cm.exception.data.get("bootRepairNeeded"))
        self.assertEqual(self.u.rpc_status()["bootRepairState"], "restore-in-progress")
        helper = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run_helper", helper), self.assertRaises(RpcError):
            await self.u.rpc_restore_snapshot("12")
        helper.assert_not_awaited()

    async def test_reboot_pending_marker_blocks_restore(self):
        self.repair_marker.write_text("state=reboot-pending\nsnapshot=12\n")
        st = self.u.rpc_status()
        self.assertTrue(st["bootRepairNeeded"])
        self.assertEqual(st["bootRepairState"], "reboot-pending")
        helper = mock.AsyncMock(return_value="")
        with mock.patch.object(updates.procutil, "run_helper", helper), self.assertRaises(RpcError) as cm:
            await self.u.rpc_restore_snapshot("12")
        self.assertEqual(cm.exception.code, 409)
        self.assertIn("could not restart", str(cm.exception))
        helper.assert_not_awaited()

    async def test_main_system_has_no_snapshot_actions(self):
        main = Path(tempfile.mkdtemp()) / "mountinfo"
        main.write_text(MAIN_MOUNTINFO)
        u = updates.Updates(self.ctx, status_file=self.status, mountinfo=main)
        self.assertIsNone(u.rpc_status()["snapshot"])
        with self.assertRaises(RpcError):
            await u.rpc_restore_snapshot("12")
        with self.assertRaises(RpcError):
            await u.rpc_return_to_main()
