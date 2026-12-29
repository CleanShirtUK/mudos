"""Mudos's patched InputPlumber: started only for the package it was built for."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = ROOT / "builds/common/inputplumber"
WRAPPER = HERE / "mudos-inputplumber"


class WrapperTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        (self.dir / "pacman").write_text('#!/bin/sh\necho "inputplumber 0.86.1-1.1"\n')
        for name in ("patched", "stock"):
            (self.dir / name).write_text(f'#!/bin/sh\necho "{name} $*"\n')
        for f in self.dir.iterdir():
            f.chmod(0o755)

    def run_wrapper(self, version: str | None) -> subprocess.CompletedProcess:
        stamp = self.dir / "patched.version"
        if version is None:
            stamp.unlink(missing_ok=True)
        else:
            stamp.write_text(version + "\n")
        env = {**os.environ, "PATH": f"{self.dir}:{os.environ['PATH']}",
               "MUDOS_INPUTPLUMBER": str(self.dir / "patched"),
               "MUDOS_INPUTPLUMBER_STOCK": str(self.dir / "stock")}
        return subprocess.run(["sh", str(WRAPPER), "--flag"], check=False, env=env,
                              capture_output=True, text=True)

    def test_the_patched_build_runs_for_its_own_package(self):
        self.assertEqual(self.run_wrapper("0.86.1-1.1").stdout, "patched --flag\n")

    def test_another_package_version_runs_the_packages_own(self):
        result = self.run_wrapper("0.86.0-1")
        self.assertEqual(result.stdout, "stock --flag\n")
        self.assertIn("0.86.0-1", result.stderr)

    def test_no_patched_build_runs_the_packages_own(self):
        self.assertEqual(self.run_wrapper(None).stdout, "stock --flag\n")


class PatchesTest(unittest.TestCase):
    def test_the_patches_are_numbered_and_only_touch_the_unified_gamepad(self):
        patches = sorted((HERE / "patches").glob("*.patch"))
        self.assertEqual([p.name[:4] for p in patches], ["0001", "0002", "0003", "0004", "0005"])
        for p in patches:
            touched = set(re.findall(r"^diff --git a/(\S+)", p.read_text(), re.MULTILINE))
            self.assertTrue(touched)
            self.assertTrue(all("unified_gamepad" in path for path in touched), touched)


class InstallTest(unittest.TestCase):
    def test_inputplumber_runs_on_every_console_build_through_the_wrapper(self):
        text = (ROOT / "install.sh").read_text()
        self.assertNotIn("systemctl disable --now inputplumber", text)
        self.assertIn("systemctl enable inputplumber.service", text)
        self.assertIn("inputplumber.service.d/mudos.conf", text)
        self.assertIn("DEPS+=(inputplumber)", text)
        dropin = (ROOT / "system/systemd/system/inputplumber-mudos.conf").read_text()
        self.assertIn("ExecStart=\nExecStart=/usr/lib/mudos/bin/mudos-inputplumber", dropin)

    def test_the_installed_system_gets_the_package(self):
        self.assertIn('"inputplumber"', (ROOT / "builds/common/mudos-live-installer").read_text())


class InputEngineTest(unittest.TestCase):
    """No app reads a pad's raw HID: only the input engine hears the pads."""

    RULES = ROOT / "system/udev/rules.d"

    def test_no_rule_gives_the_console_user_raw_hid(self):
        for rules in self.RULES.glob("*.rules"):
            for line in rules.read_text().splitlines():
                if "hidraw" in line and not line.lstrip().startswith("#"):
                    self.assertNotIn('TAG+="uaccess"', line, f"{rules.name}: {line}")

    def test_rules_have_no_comments_at_line_ends(self):
        # udev drops the whole line ("Invalid key/value pair").
        for rules in self.RULES.glob("*.rules"):
            for line in rules.read_text().splitlines():
                if not line.lstrip().startswith("#"):
                    self.assertNotRegex(line, r'"\s+#', f"{rules.name}: {line}")

    def test_inputplumbers_own_grants_are_taken_back(self):
        text = (self.RULES / "71-mudos-input.rules").read_text()
        for vendor in ("28DE", "054C"):   # 60-inputplumber-uaccess.rules
            self.assertRegex(text, rf'KERNELS=="000\[356\]:{vendor}:\*", TAG-="uaccess"')
        self.assertRegex(text, r'0003:1D50:616A.*OWNER="mudos-input".*MODE="0600"')
        # It must sort before 73-seat-late.rules, which applies the tag.
        self.assertLess("71-mudos-input.rules", "73-seat-late.rules")

    def test_the_engine_is_installed_with_its_user_and_released_on_stop(self):
        text = (ROOT / "install.sh").read_text()
        self.assertIn("mudos-inputd.service", text)
        self.assertIn("rm -f /etc/udev/rules.d/70-mudos-controllers.rules", text)
        unit = (ROOT / "system/systemd/system/mudos-inputd.service").read_text()
        self.assertIn("User=mudos-input", unit)
        self.assertIn("ExecStopPost=/usr/lib/mudos/bin/mudos-inputd --release", unit)
        users = (ROOT / "system/sysusers.d/mudos-input.conf").read_text()
        self.assertIn("m mudos-input inputplumber", users)


class DevSshPolicyTest(unittest.TestCase):
    """Dev builds carry dev SSH until RC1; stable releases never do."""

    def test_one_policy_for_images_and_releases(self):
        policy = (ROOT / "builds/common/dev-ssh-policy").read_text()
        self.assertRegex(policy, r"(?m)^DEV_SSH_ON_DEV_BUILDS=[01]$")
        for script in ("builds/build-iso.sh", "builds/release.sh"):
            self.assertIn("builds/common/dev-ssh-policy", (ROOT / script).read_text(), script)

    def test_stable_releases_refuse_a_dev_ssh_image(self):
        text = (ROOT / "builds/release.sh").read_text()
        self.assertIn('[[ $STABLE == 1 || $IS_RC == 1 || $DEV_SSH_ON_DEV_BUILDS != 1 ]]', text)
        self.assertIn("--no-dev-ssh", (ROOT / "builds/build-iso.sh").read_text())


    def test_dev_ssh_survives_remote_access(self):
        # sshd keeps the first value it reads: the dev drop-in must sort
        # before Remote access's, which says "PermitRootLogin no".
        iso = (ROOT / "builds/build-iso.sh").read_text()
        self.assertIn("sshd_config.d/00-mudos-dev.conf", iso)
        self.assertLess("00-mudos-dev.conf", "00-mudos-remote.conf")
        self.assertIn("AllowUsers mudos root", iso)
        self.assertIn("sshd_config.d/00-mudos-dev.conf", (ROOT / "builds/common/mudos-live-installer").read_text())


class AureliaBuildTest(unittest.TestCase):
    HERE = ROOT / "builds/common/aurelia"

    def test_the_pin_the_patches_and_the_fallback_agree(self):
        version = (self.HERE / "version").read_text().strip()
        install = (ROOT / "install.sh").read_text()
        self.assertIn(f"Aurelia/releases/download/{version}/", install)
        self.assertTrue(sorted(self.HERE.glob("patches/*.patch")))
        stamp = subprocess.run(["bash", str(self.HERE / "stamp")], capture_output=True, text=True, check=True).stdout
        self.assertRegex(stamp, rf"^{re.escape(version)}\+[0-9a-f]{{12}}\n$")
        # A patched build is kept, never fetched over.
        self.assertIn('== "$aurelia_stamp" && -x $TOOLS_DIR/aurelia', install)


if __name__ == "__main__":
    unittest.main()
