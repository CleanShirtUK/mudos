"""Mudos Desktop P2s: cached flatpak checks (P2-35), AUR packages kept out of
pacman -S (P2-40), the seed export written 0600 (P2-36), staging restarted
after a flash that kept the sign-ins (P2-37)."""

from __future__ import annotations

import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

DESKTOP = Path(__file__).resolve().parents[2] / "desktop"
sys.path.insert(0, str(DESKTOP))

from mudos_desktop import deps

try:
    import gi
    gi.require_version("Gtk", "4.0")
    gi.require_version("Adw", "1")
    from mudos_desktop.usb_creator import accounts, view
except (ImportError, ValueError):
    accounts = view = None


class FlatpakChecks(unittest.TestCase):
    def setUp(self):
        deps.forget_installed()
        self.addCleanup(deps.forget_installed)

    def test_one_question_per_app_while_fresh(self):
        done = SimpleNamespace(returncode=0)
        with patch.object(deps.shutil, "which", return_value="/usr/bin/flatpak"), \
             patch.object(deps.subprocess, "run", return_value=done) as run:
            for _ in range(5):
                self.assertTrue(deps.flatpak_installed("org.libretro.RetroArch"))
            self.assertEqual(run.call_count, 1)
            self.assertEqual(run.call_args.kwargs["timeout"], 10)
            deps.forget_installed()             # after an install: asked again
            deps.flatpak_installed("org.libretro.RetroArch")
            self.assertEqual(run.call_count, 2)

    def test_a_hung_flatpak_is_not_installed(self):
        with patch.object(deps.shutil, "which", return_value="/usr/bin/flatpak"), \
             patch.object(deps.subprocess, "run", side_effect=deps.subprocess.TimeoutExpired("flatpak", 10)):
            self.assertFalse(deps.flatpak_installed("com.valvesoftware.Steam"))


class AurPackages(unittest.TestCase):
    def test_xodus_is_a_note_not_part_of_the_pacman_line(self):
        with patch.object(deps, "detect_package_manager", return_value="pacman"), \
             patch.object(deps.shutil, "which", return_value="/usr/bin/pkexec"):
            argv, pretty = deps.package_install_command(["xodus", "rclone"], for_pkexec=True)
        self.assertNotIn("xodus-git", argv)
        self.assertIn("rclone", argv)
        self.assertIn("xodus-git (from the AUR", pretty)

    def test_only_xodus_means_nothing_to_run(self):
        with patch.object(deps, "detect_package_manager", return_value="pacman"):
            argv, pretty = deps.package_install_command(["xodus"])
        self.assertEqual(argv, [])
        self.assertIn("xodus-git", pretty)


@unittest.skipIf(view is None, "GTK 4 / libadwaita not available")
class SeedExport(unittest.TestCase):
    def test_created_private_and_an_existing_file_narrowed(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = os.umask(0o022)
            try:
                path = Path(tmp) / "mudos-seed.json"
                view.write_private(path, '{"wifi": "secret"}')
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                path.chmod(0o644)
                view.write_private(path, "{}")
                self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
                self.assertEqual(path.read_text(), "{}")
            finally:
                os.umask(old)

    def test_a_link_is_not_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "elsewhere"
            target.write_text("keep")
            link = Path(tmp) / "mudos-seed.json"
            link.symlink_to(target)
            with self.assertRaises(OSError):
                view.write_private(link, "{}")
            self.assertEqual(target.read_text(), "keep")


@unittest.skipIf(view is None, "GTK 4 / libadwaita not available")
class SeedExportHasNoSecrets(unittest.TestCase):
    """"Save mudos-seed.json" writes a readable file: nothing in it signs in."""

    def _view(self, saved: Path, *, psk: str = "fake-wifi-pass"):
        from mudosd.seed import build_seed_payload
        v = view.UsbCreatorView.__new__(view.UsbCreatorView)
        v.parent_win = None
        v.on_toast = Mock()
        v.daemon = Mock()
        v.e_wifi_psk = SimpleNamespace(get_text=lambda: psk)
        v.build_seed = lambda: build_seed_payload(
            igdb_client_id="fake-id", igdb_client_secret="fake-igdb", sgdb_key="fake-sgdb",
            romm_url="https://romm.example", romm_token="fake-romm",
            ra_username="player", ra_api_key="fake-ra-key", ra_token="fake-ra-token",
            homesaves_host="nas.example", homesaves_user="player", homesaves_password="fake-hs",
            wifi_ssid="Home", wifi_psk=psk)
        chosen = Mock(get_path=lambda: str(saved))

        class FileDialog:
            def __init__(self, **_kw): pass
            def save(self, _win, _cancel, done): done(Mock(save_finish=lambda _r: chosen), None)
        return v, FileDialog

    def _save(self, wifi: bool) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "mudos-seed.json"
            v, dialog = self._view(out)
            with patch.object(view.Gtk, "FileDialog", dialog):
                v._choose_seed_file(wifi)
            # No SSH key is made for a plain file.
            v.daemon.call.assert_not_called()
            self.assertEqual(stat.S_IMODE(out.stat().st_mode), 0o600)
            return out.read_text()

    def test_no_secret_is_written(self):
        text = self._save(False)
        self.assertNotIn("fake-", text)
        self.assertNotIn("consoleKey", text)
        self.assertIn("https://romm.example", text)

    def test_a_sign_in_inside_a_server_address_is_left_out(self):
        for address, left in (("https://player:fake-pw@romm.example:8080/r", "https://romm.example:8080/r"),
                              ("player:fake-p/w@d@romm.example", "romm.example"),
                              ("https://romm.example/?token=fake-t#fake", "https://romm.example/"),
                              ("http://192.168.0.10:8080", "http://192.168.0.10:8080"), ("nas.local", "nas.local")):
            self.assertEqual(view.plain_address(address), left)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "mudos-seed.json"
            v, dialog = self._view(out)
            seed = v.build_seed()
            seed["romm"]["url"], seed["homesaves"]["host"] = "https://player:fake-pw@romm.example", "player:fake-pw@nas"
            v.build_seed = lambda: seed
            with patch.object(view.Gtk, "FileDialog", dialog):
                v._choose_seed_file(False)
            self.assertNotIn("fake-", out.read_text())
            self.assertIn('"https://romm.example"', out.read_text())
            self.assertIn("server address was left out", v.on_toast.call_args.args[0])

    def test_wifi_password_only_when_chosen(self):
        text = self._save(True)
        self.assertIn("fake-wifi-pass", text)
        self.assertEqual(text.count("fake-"), 1)

    def test_a_wifi_password_is_asked_about_first(self):
        v, _ = self._view(Path("/nonexistent"))
        v._choose_seed_file = Mock()
        with patch.object(view.Adw, "AlertDialog") as dialog:
            v._save_seed_only()
        dialog.return_value.present.assert_called_once()
        v._choose_seed_file.assert_not_called()
        v, _ = self._view(Path("/nonexistent"), psk="")
        v._choose_seed_file = Mock()
        v._save_seed_only()
        v._choose_seed_file.assert_called_once_with(False)


@unittest.skipIf(accounts is None, "GTK 4 / libadwaita not available")
class StagingAfterFlash(unittest.TestCase):
    def _group(self, *, active: bool, client):
        group = accounts.AccountsGroup.__new__(accounts.AccountsGroup)
        group.enable = SimpleNamespace(get_active=lambda: active)
        group.staging = SimpleNamespace(client=client)
        group._on_enabled = Mock()
        return group

    def test_switch_still_on_and_staging_stopped_starts_it_again(self):
        group = self._group(active=True, client=None)
        group.resume()
        group._on_enabled.assert_called_once()

    def test_switched_off_or_still_running_is_left(self):
        for group in (self._group(active=False, client=None), self._group(active=True, client=object())):
            group.resume()
            group._on_enabled.assert_not_called()


LEFT_OFF = {"ubisoft-runtime": "Ubisoft can't be carried", "xodus": "Xbox can't be carried"}


@unittest.skipIf(accounts is None, "GTK 4 / libadwaita not available")
class ConnectLeftOff(unittest.TestCase):
    """The USB creator says when Connect's sign-in is not on the stick."""

    def _group(self, carried: dict):
        group = accounts.AccountsGroup.__new__(accounts.AccountsGroup)
        group.staging = SimpleNamespace(home=Path("/nowhere"), collect=lambda *_a, **_k: {"accounts": carried})
        group._busy = None
        group._providers = {"ubisoft": {"account": {"name": "x"}, "client": {"signedIn": True}}}
        group._rows = {f"{pid}-runtime": (Mock(), Mock()) for pid, _name in accounts.RUNTIMES}
        sa = SimpleNamespace(Roots=SimpleNamespace(for_home=lambda h: h), uncarried=lambda _r: dict(LEFT_OFF),
                             encrypt_bundle=lambda *_a: b"bundle")
        pt = patch.object(accounts, "_seed_accounts", return_value=sa)
        pt.start()
        self.addCleanup(pt.stop)
        return group

    def test_its_row_says_so_before_writing(self):
        group = self._group({})
        group._show_runtimes()
        said = group._rows["ubisoft-runtime"][0].set_subtitle.call_args.args[0]
        self.assertIn("can&apos;t be carried", said.replace("&#39;", "&apos;"))
        self.assertNotIn("carried", group._rows["battlenet-runtime"][0].set_subtitle.call_args.args[0])
        self.assertNotIn("xodus", group._uncarried(), "Xbox is not signed in here")

    def test_a_written_stick_without_it_is_known(self):
        for carried, runtimes, want in (({"epic": {}}, True, LEFT_OFF["ubisoft-runtime"]),
                                        ({"epic": {}, "ubisoft-runtime": {}}, True, ""),
                                        ({"epic": {}}, False, "")):
            group = self._group(carried)
            self.assertEqual(group.build_bundle(None, pin="123456", runtimes=runtimes), b"bundle")
            self.assertEqual(group.connect_left_off, want)


if __name__ == "__main__":
    unittest.main()
