"""The guard itself: what a test forgot to replace is refused."""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import disk_guard

REPO = Path(__file__).resolve().parents[2]
GONE = "/dev/mudostest0"


class Guard(unittest.TestCase):
    def test_a_device_is_never_opened(self):
        for opened in (lambda: open(GONE, "r+b"), lambda: open(GONE, "rb"), lambda: os.open(GONE, os.O_RDWR),
                       lambda: Path(GONE).write_bytes(b"x")):
            with self.assertRaises(disk_guard.RealDisk):
                opened()
        with tempfile.TemporaryDirectory() as td, open(os.devnull, "wb") as null:
            null.write(b"x")
            (Path(td) / "disk.img").write_bytes(b"x")

    def test_a_real_command_only_runs_in_the_tests_folder(self):
        with tempfile.TemporaryDirectory() as td:
            env = {"PATH": td}
            real = Path("/usr/bin/true")
            for tool in ("wipefs", "mkfs.ext4", "mount", "dd"):
                with self.assertRaises(disk_guard.RealDisk):
                    # `true` under the tool's name: harmless, were the guard gone.
                    subprocess.run([tool, GONE], executable=str(real), env={"PATH": "/usr/bin"})
            image = Path(td) / "disk.img"
            image.touch()
            self.assertEqual(disk_guard._refuse_command(["wipefs", str(image)], None), "")
            (Path(td) / "out").symlink_to("/etc")
            self.assertNotEqual(disk_guard._refuse_command(["mount", str(Path(td) / "out/x")], None), "")
            (Path(td) / "wipefs").write_text("#!/bin/sh\n")
            (Path(td) / "wipefs").chmod(0o755)
            self.assertEqual(disk_guard._refuse_command(["wipefs", GONE], env), "")

    def test_no_test_names_a_disk_a_pc_has(self):
        """The installer's, the USB writer's and the helpers' tests."""
        import re
        names = re.compile(r"\b(nvme[0-9]n[0-9]|sd[a-jl-z][0-9]*|mmcblk[0-9])\b")
        for path in sorted((REPO / "daemon/tests").glob("test_*.py")):
            text = path.read_text()
            if path.name == Path(__file__).name or not re.search(
                    r"mudos-helper|mudos-usb-writer|mudos-live-installer|mudos_dualboot|mudos-recovery|recovery_media", text):
                continue
            self.assertEqual(sorted(set(names.findall(text))), [], path.name)
