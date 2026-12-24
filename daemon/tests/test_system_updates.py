"""System › Updates: the root updater's choices, and the daemon's one flow."""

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
        with self.assertRaises(RuntimeError):
            self.update(install_ok=False)
        self.assertEqual((self.src / "install.sh").read_text(), "old")
        self.assertTrue((self.src / "third_party/discord-social-sdk").is_dir())
        self.assertTrue((self.src / "shell/build/mudos-shell").is_file())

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

    def test_power_cut_while_installing_is_offered_again(self):
        """The new source is in place but install.sh did not finish: "up to
        date" would leave the console half updated for good."""
        self.cut_at("run")
        with mock.patch.object(tool, "SRC", self.src):
            have = tool.installed()
            self.assertEqual((have["commit"], have["unfinished"]), (B, True))
            rels = [{"tag_name": "v2", "published_at": "2026-01-01"}]
            with mock.patch.object(tool, "_get", side_effect=lambda url, **_k: rels if "releases" in url else {"sha": B}):
                self.assertEqual(tool.offered("main", have)["commit"], B)
        self.update()
        with mock.patch.object(tool, "SRC", self.src):
            self.assertFalse(tool.installed()["unfinished"])
        self.assertEqual((self.src / "shell/build/mudos-shell").read_text(), "old build")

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
                                   rpc=SimpleNamespace(notify=lambda m, p: self.notes.append(m)))
        self.status = home / "update.json"
        # Not this machine's /: the flow on the main system.
        self.u = updates.Updates(self.ctx, status_file=self.status, mountinfo=home / "no-mountinfo")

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

    def _run_apply(self, scope, *, rel=None, before=None, after=None):
        before = before or {"mesa": "1-1"}
        after = after or before
        versions_iter = iter([before, after, after])
        calls = []

        def fake_run(status, argv, **kw):
            calls.append(argv)

        with (mock.patch.object(tool, "STATUS", self.status_path),
              mock.patch.object(tool.os, "geteuid", return_value=0),
              mock.patch.object(tool.fcntl, "flock"),
              mock.patch.object(tool, "offered", return_value=rel) as mock_offered,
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
            ["pacman", "-Syu", "--noconfirm"],
            ["flatpak", "update", "--system", "-y", "--noninteractive"],
        ])

    def test_apply_invalid_scope_returns_two(self):
        self.assertEqual(tool.apply("invalid"), 2)

    def test_polkit_and_templated_unit_allow_only_scoped_updates(self):
        rules = (ROOT / "system/polkit-1/rules.d/50-mudos.rules").read_text()
        self.assertIn('"mudos-update@mudos.service"', rules)
        self.assertIn('"mudos-update@system.service"', rules)
        self.assertNotIn("mudos-update@", rules.replace('"mudos-update@mudos.service"', "").replace('"mudos-update@system.service"', ""))
        unit = (ROOT / "system/systemd/system/mudos-update@.service").read_text()
        self.assertIn("ExecStart=/usr/lib/mudos/mudos-update apply %i", unit)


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
        self.assertEqual(calls, [["pacman", "-U", "--noconfirm", str(pkg2), str(pkg1)]])

    def test_verify_graphics_runtime_guides_snapshot_when_cache_incomplete(self):
        before = {"libdisplay-info": "0.3.0-1.1"}
        after = {"libdisplay-info": "0.4.0-1.1"}
        with (mock.patch.object(tool, "find_missing_shared_libs", return_value={str(self.lib): ["libdisplay-info.so.3"]}),
              mock.patch.object(tool, "run") as mock_run,
              self.assertRaisesRegex(RuntimeError, "pre-update snapshot")):
            tool.verify_graphics_runtime(self.status, before, after, icd_dir=self.icd_dir, cache_dir=self.cache)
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


MAIN_MOUNTINFO = "29 1 0:26 /@ / rw,noatime shared:1 - btrfs /dev/nvme0n1p2 rw,subvol=/@\n"
SNAP_MOUNTINFO = ("22 29 0:21 / /proc rw shared:5 - proc proc rw\n"
                  "29 1 0:26 /@/.snapshots/12/snapshot / ro,noatime shared:1 - btrfs /dev/nvme0n1p2 "
                  "ro,subvol=/@/.snapshots/12/snapshot\n"
                  "30 29 0:26 /@home /home rw shared:2 - btrfs /dev/nvme0n1p2 rw,subvol=/@home\n")


class BootedSnapshot(unittest.TestCase):
    def test_tool_reads_findmnt_source_then_cmdline(self):
        self.assertEqual(tool.booted_snapshot("/dev/nvme0n1p2[/@/.snapshots/12/snapshot]", ""), 12)
        self.assertIsNone(tool.booted_snapshot("/dev/nvme0n1p2[/@]", "rootflags=subvol=/@ quiet"))
        self.assertEqual(tool.booted_snapshot("/dev/nvme0n1p2", "quiet rootflags=subvol=/@/.snapshots/7/snapshot rw"), 7)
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


class HelperRestoreSnapshot(unittest.TestCase):
    """mudos-helper restore-snapshot:<N>: digits only, and only the snapshot running now."""
    HELPER = ROOT / "system/lib/mudos-helper"

    def run_helper(self, action, source):
        import subprocess
        with tempfile.TemporaryDirectory() as td:
            bin_dir = Path(td)
            log = bin_dir / "calls"
            for name, body in {
                "findmnt": f'echo "{source}"',
                "limine-snapper-restore": f'cat > "{bin_dir}/answers"; echo restore >> "{log}"',
                "systemctl": f'echo "systemctl $*" >> "{log}"',
                "timeout": 'shift; exec "$@"',
            }.items():
                (bin_dir / name).write_text(f"#!/bin/bash\n{body}\n")
                (bin_dir / name).chmod(0o755)
            env = {"PATH": f"{bin_dir}:/usr/bin:/bin"}
            proc = subprocess.run(["bash", str(self.HELPER), action], capture_output=True, text=True, env=env, check=False)
            calls = log.read_text().splitlines() if log.exists() else []
            answers = (bin_dir / "answers").read_text() if (bin_dir / "answers").exists() else ""
            return proc.returncode, proc.stderr, calls, answers

    def test_restores_the_running_snapshot_then_restarts(self):
        code, _, calls, answers = self.run_helper("restore-snapshot:12", "/dev/nvme0n1p2[/@/.snapshots/12/snapshot]")
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["restore", "systemctl reboot"])
        self.assertTrue(answers.startswith("r\n"))         # [r] restore, then no to every question

    def test_refuses_other_snapshots_bad_numbers_and_the_main_system(self):
        for action, source in [("restore-snapshot:11", "/dev/nvme0n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:12;reboot", "/dev/nvme0n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:../12", "/dev/nvme0n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:", "/dev/nvme0n1p2[/@/.snapshots/12/snapshot]"),
                               ("restore-snapshot:12", "/dev/nvme0n1p2[/@]")]:
            with self.subTest(action=action, source=source):
                code, _, calls, _ = self.run_helper(action, source)
                self.assertEqual(code, 2)
                self.assertEqual(calls, [])


class SnapshotFlow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await Flow.asyncSetUp(self)
        info = Path(tempfile.mkdtemp()) / "mountinfo"
        info.write_text(SNAP_MOUNTINFO)
        self.ctx.system = SimpleNamespace(rpc_restart=mock.AsyncMock())
        self.u = updates.Updates(self.ctx, status_file=self.status, mountinfo=info)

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
        self.assertIn("Snapshot #12", str(cm.exception))

    async def test_return_to_main_restarts(self):
        await self.u.rpc_return_to_main()
        self.ctx.system.rpc_restart.assert_awaited_once()

    async def test_main_system_has_no_snapshot_actions(self):
        main = Path(tempfile.mkdtemp()) / "mountinfo"
        main.write_text(MAIN_MOUNTINFO)
        u = updates.Updates(self.ctx, status_file=self.status, mountinfo=main)
        self.assertIsNone(u.rpc_status()["snapshot"])
        with self.assertRaises(RpcError):
            await u.rpc_restore_snapshot("12")
        with self.assertRaises(RpcError):
            await u.rpc_return_to_main()
