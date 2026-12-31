"""P2-41 and P2-43: the desktop install route (entries named after the app id,
an absolute Exec, --uninstall, --no-tools forwarded) and install.sh never
turning a desktop PC into a console without being told."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APP_ID = re.search(r'application_id="([^"]+)"', (ROOT / "desktop/mudos_desktop/app.py").read_text()).group(1)


def _fake(bin_dir: Path, name: str, body: str) -> None:
    p = bin_dir / name
    p.write_text("#!/bin/sh\n" + body + "\n")
    p.chmod(0o755)


class DesktopEntries(unittest.TestCase):
    def test_named_after_the_app_id_with_its_window_class(self):
        for name in (f"{APP_ID}.desktop", f"{APP_ID}.UsbCreator.desktop"):
            text = (ROOT / "desktop/data" / name).read_text()
            self.assertIn(f"StartupWMClass={APP_ID}\n", text)
            self.assertRegex(text, r"(?m)^Exec=mudos-desktop")   # made absolute on install

    def test_uninstall_removes_the_user_install(self):
        with tempfile.TemporaryDirectory() as home:
            prefix = Path(home) / ".local"
            made = [prefix / "bin/mudos-desktop", prefix / f"share/applications/{APP_ID}.desktop",
                    prefix / "share/applications/mudos-desktop.desktop",
                    prefix / "lib/mudos/daemon/mudosd/__init__.py", prefix / "lib/mudos/mudos-usb-writer"]
            tool = prefix / "lib/mudos/bin/legendary"
            for path in [*made, tool]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x")
            r = subprocess.run(["bash", str(ROOT / "desktop/install-desktop.sh"), "--user", "--uninstall"],
                               env={**os.environ, "HOME": home}, capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
            for path in made:
                self.assertFalse(path.exists(), path)
            self.assertTrue(tool.exists())     # the store tools stay, as it says


    def test_user_install_hides_an_older_system_installs_entries(self):
        # Only the function: a whole --user install copies the tree and fetches tools.
        script = (ROOT / "desktop/install-desktop.sh").read_text()
        func = re.search(r"(?ms)^mask_legacy_system_entries\(\).*?^}\n", script).group(0)
        with tempfile.TemporaryDirectory() as tmp:
            system, apps = Path(tmp) / "share", Path(tmp) / "user-apps"
            (system / "applications").mkdir(parents=True)
            apps.mkdir()
            (system / "applications/mudos-desktop.desktop").write_text("[Desktop Entry]\nName=Mudos\n")
            r = subprocess.run(["bash", "-c", f'SRC=/src\n{func}\nmask_legacy_system_entries "$1"', "_", str(apps)],
                               env={**os.environ, "XDG_DATA_DIRS": str(system)},
                               capture_output=True, text=True, check=False)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("Hidden=true\n", (apps / "mudos-desktop.desktop").read_text())
            self.assertFalse((apps / "mudos-usb-creator.desktop").exists())   # none to hide
            self.assertIn("--uninstall", r.stdout)


class TimeSync(unittest.TestCase):
    """install.sh turns systemd-timesyncd on, on installs and updates alike."""

    def enable(self, *enabled: str, can_enable: bool = True, in_chroot: bool = False) -> list[str]:
        text = (ROOT / "install.sh").read_text()
        live_fn = text[text.index("live_systemd() {"):text.index('\nlog "installing Mudos console profile:')]
        func = text[text.index("enable_time_sync() {"):text.index("\nenable_time_sync\n")]
        with tempfile.TemporaryDirectory() as td:
            calls = Path(td) / "calls"
            calls.touch()
            _fake(Path(td), "systemctl", f"""
case "$1" in
    is-enabled) for u in {' '.join(enabled)}; do [ "$3" = "$u.service" ] && exit 0; done; exit 1 ;;
esac
echo "$*" >> {calls}
[ "$1" != enable ] || {str(can_enable).lower()}
""")
            env = {"PATH": f"{td}:/usr/bin"}
            if in_chroot:
                env["SYSTEMD_IN_CHROOT"] = "1"
            subprocess.run(["bash", "-euo", "pipefail", "-c", f"log() {{ :; }}\n{live_fn}\n{func}\nenable_time_sync"],
                           env=env, check=True)
            return calls.read_text().splitlines()

    def test_on_unless_another_service_keeps_the_time(self):
        self.assertIn("enable systemd-timesyncd.service", self.enable())
        for other in ("chronyd", "ntpd", "openntpd"):
            self.assertEqual(self.enable(other), [])

    def test_a_masked_unit_does_not_stop_the_install(self):
        self.assertEqual(self.enable(can_enable=False), ["enable systemd-timesyncd.service"])

    def test_chroot_does_not_start_timesyncd(self):
        self.assertEqual(self.enable(in_chroot=True), ["enable systemd-timesyncd.service"])

    def test_nothing_waits_for_the_clock_at_boot(self):
        for path in [ROOT / "install.sh", *(ROOT / "system").rglob("*.service"), *(ROOT / "builds").rglob("*.service")]:
            self.assertNotIn("time-wait-sync", path.read_text(errors="replace"), path)
            self.assertNotIn("time-sync.target", path.read_text(errors="replace"), path)


class InstallProfileGuard(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.bin = self.root / "bin"
        self.bin.mkdir()
        # A checkout with install.sh, and a desktop installer that says what it got.
        self.src = self.root / "src"
        (self.src / "desktop").mkdir(parents=True)
        shutil.copy(ROOT / "install.sh", self.src / "install.sh")
        _fake(self.src / "desktop", "install-desktop.sh", 'echo "desktop-installer $*"')
        _fake(self.bin, "lspci", "exit 0")

    def run_install(self, *args, display_manager: bool):
        _fake(self.bin, "systemctl", f'[ "$1" = is-enabled ] && exit {0 if display_manager else 1}; exit 0')
        env = {**os.environ, "PATH": f"{self.bin}:{os.environ['PATH']}"}
        return subprocess.run(["bash", str(self.src / "install.sh"), *args], env=env, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, check=False, timeout=30)

    def test_a_desktop_login_needs_the_profile_named(self):
        r = self.run_install(display_manager=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("starts a desktop login", r.stderr)
        self.assertIn("--profile", r.stderr)

    def test_no_display_manager_goes_on_as_before(self):
        r = self.run_install(display_manager=False)
        self.assertNotIn("desktop login", r.stderr)

    def test_desktop_profile_forwards_no_tools(self):
        r = self.run_install("--profile", "desktop", "--no-tools", display_manager=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "desktop-installer --no-tools")


class InstallChrootGuard(unittest.TestCase):
    """install.sh must never treat arch-chroot's bind-mounted /run as live systemd."""

    def test_live_systemd_is_false_under_systemd_in_chroot(self):
        text = (ROOT / "install.sh").read_text()
        live_fn = text[text.index("live_systemd() {"):text.index('\nlog "installing Mudos console profile:')]
        r = subprocess.run(["bash", "-euo", "pipefail", "-c", f"{live_fn}\nlive_systemd"],
                           env={**os.environ, "SYSTEMD_IN_CHROOT": "1"},
                           capture_output=True, text=True, check=False)
        self.assertNotEqual(r.returncode, 0)

    def test_install_sh_uses_live_systemd_and_orders_remote_on_after_user_creation(self):
        text = (ROOT / "install.sh").read_text()
        live_fn = text[text.index("live_systemd() {"):text.index('\nlog "installing Mudos console profile:')]
        rest = text.replace(live_fn, "", 1)
        self.assertNotIn("/run/systemd/system", rest)
        self.assertIn('if live_systemd && systemctl is-active --quiet sshd.service; then', rest)
        self.assertIn('if live_systemd && systemctl --user -M "$CONSOLE_USER@" is-active --quiet mudosd.service', rest)
        console_user_pos = rest.index('useradd --create-home --user-group --shell /bin/bash --comment "Mudos console" "$CONSOLE_USER"')
        admin_pos = rest.index("if ! id admin >/dev/null 2>&1; then")
        remote_on_pos = rest.index('"$PREFIX/lib/mudos/mudos-helper" remote-on')
        self.assertGreater(remote_on_pos, console_user_pos)
        self.assertGreater(remote_on_pos, admin_pos)


if __name__ == "__main__":
    unittest.main()
